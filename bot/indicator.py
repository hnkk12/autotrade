"""Port of the Pine v6 indicator "Reversal Trap_HNK".

Processes one closed bar at a time; state carries over exactly like Pine `var` variables.
NaN plays the role of Pine `na`: every comparison with NaN is False, as in Pine.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import asdict, dataclass

from .candles import Bar
from .config import IndicatorCfg

NAN = float("nan")


def pine_round(x: float) -> float:
    return NAN if math.isnan(x) else float(math.floor(x + 0.5))


class Sma:
    def __init__(self, length: int):
        self.length = length
        self.buf: deque[float] = deque(maxlen=length)

    def update(self, x: float) -> float:
        self.buf.append(x)
        if len(self.buf) < self.length or any(math.isnan(v) for v in self.buf):
            return NAN
        return sum(self.buf) / self.length


class _Smoothed:
    """Exponential smoothing seeded with SMA, i.e. Pine ta.ema / ta.rma."""

    def __init__(self, length: int, alpha: float):
        self.alpha = alpha
        self.sma = Sma(length)
        self.value = NAN

    def update(self, x: float) -> float:
        seed = self.sma.update(x)
        if math.isnan(self.value):
            self.value = seed
        else:
            self.value = self.alpha * x + (1 - self.alpha) * self.value
        return self.value


class Ema(_Smoothed):
    def __init__(self, length: int):
        super().__init__(length, 2 / (length + 1))


class Rma(_Smoothed):
    def __init__(self, length: int):
        super().__init__(length, 1 / length)


class Atr:
    def __init__(self, length: int):
        self.rma = Rma(length)
        self.prev_close = NAN

    def update(self, high: float, low: float, close: float) -> float:
        if math.isnan(self.prev_close):
            tr = high - low
        else:
            tr = max(high - low, abs(high - self.prev_close), abs(low - self.prev_close))
        self.prev_close = close
        return self.rma.update(tr)


class Rsi:
    def __init__(self, length: int):
        self.up = Rma(length)
        self.down = Rma(length)
        self.prev = NAN

    def update(self, x: float) -> float:
        ch = x - self.prev
        self.prev = x
        u = self.up.update(NAN if math.isnan(ch) else max(ch, 0.0))
        d = self.down.update(NAN if math.isnan(ch) else max(-ch, 0.0))
        if math.isnan(u) or math.isnan(d):
            return NAN
        if d == 0:
            return 100.0
        if u == 0:
            return 0.0
        return 100 - 100 / (1 + u / d)


@dataclass
class IndicatorPoint:
    time: int
    basis: float
    upper: float
    lower: float
    rsi: float
    atr: float
    rsi_bucket: float
    raw_bull: bool
    raw_bear: bool
    bull_signal: bool
    bear_signal: bool
    win_prob: float | None

    def to_dict(self) -> dict:
        return {k: (None if isinstance(v, float) and math.isnan(v) else v) for k, v in asdict(self).items()}


@dataclass
class _Tracker:
    active: bool = False
    target: float = NAN
    stop: float = NAN
    bucket: int = 0


class ReversalTrap:
    def __init__(self, cfg: IndicatorCfg):
        self.cfg = cfg
        self.ema = Ema(cfg.envelope_len)
        self.vola = Atr(cfg.envelope_len)
        self.rsi = Rsi(cfg.rsi_len)
        self.atr100 = Atr(100)
        self.bar_index = -1
        self.prev: Bar | None = None
        self.above_count = 0
        self.below_count = 0
        self.last_signal_bar = -1000
        self.bull_total = [0] * 11
        self.bull_wins = [0] * 11
        self.bear_total = [0] * 11
        self.bear_wins = [0] * 11
        self.bull = _Tracker()
        self.bear = _Tracker()

    def update(self, bar: Bar, bars_from_live: int = 0) -> IndicatorPoint:
        c = self.cfg
        self.bar_index += 1
        i = self.bar_index
        prev = self.prev
        close1 = prev.close if prev else NAN

        basis = self.ema.update(bar.close)
        vola = self.vola.update(bar.high, bar.low, bar.close)
        rsi = self.rsi.update(bar.close)
        upper = basis + c.multiplier * vola
        lower = basis - c.multiplier * vola
        rsi_bucket = pine_round(rsi / 10)
        if not math.isnan(rsi_bucket):
            rsi_bucket = max(0.0, min(10.0, rsi_bucket))
        atr = self.atr100.update(bar.high, bar.low, bar.close) * c.stop_mult
        allowed = bars_from_live <= c.max_bars

        raw_bear = False
        if bar.close < upper:
            if bar.high > upper and close1 < upper and self.above_count <= c.trap_window:
                raw_bear = True
            elif close1 > upper and self.above_count <= c.trap_window:
                raw_bear = True
        self.above_count = self.above_count + 1 if bar.high > upper else 0

        raw_bull = False
        if bar.close > lower:
            if bar.low < lower and close1 > lower and self.below_count <= c.trap_window:
                raw_bull = True
            elif close1 < lower and self.below_count <= c.trap_window:
                raw_bull = True
        self.below_count = self.below_count + 1 if bar.low < lower else 0

        can_fire = (i - self.last_signal_bar) >= c.signal_gap
        bull_trap = raw_bull and can_fire
        bear_trap = raw_bear and can_fire
        if bull_trap or bear_trap:
            self.last_signal_bar = i

        bull_stop = (min(bar.low, prev.low) if prev else NAN) - atr
        bear_stop = (max(bar.high, prev.high) if prev else NAN) + atr
        win_prob: float | None = None

        bull_signal = False
        if bull_trap and not self.bull.active and allowed and not math.isnan(rsi_bucket):
            b = int(rsi_bucket)
            self.bull = _Tracker(True, basis, bull_stop, b)
            bull_signal = True
            if self.bull_total[b] > 0:
                win_prob = pine_round(self.bull_wins[b] / self.bull_total[b] * 100)
        if self.bull.active and i - self.last_signal_bar > 1:
            t = self.bull
            if bar.high >= t.target:
                self.bull_total[t.bucket] += 1
                self.bull_wins[t.bucket] += 1
                t.active = False
            elif bar.low < t.stop:
                self.bull_total[t.bucket] += 1
                t.active = False

        bear_signal = False
        if bear_trap and not self.bear.active and allowed and not math.isnan(rsi_bucket):
            b = int(rsi_bucket)
            self.bear = _Tracker(True, basis, bear_stop, b)
            bear_signal = True
            if self.bear_total[b] > 0:
                win_prob = pine_round(self.bear_wins[b] / self.bear_total[b] * 100)
        if self.bear.active and i - self.last_signal_bar > 1:
            t = self.bear
            if bar.low <= t.target:
                self.bear_total[t.bucket] += 1
                self.bear_wins[t.bucket] += 1
                t.active = False
            elif bar.high > t.stop:
                self.bear_total[t.bucket] += 1
                t.active = False

        self.prev = bar
        return IndicatorPoint(
            time=bar.time, basis=basis, upper=upper, lower=lower, rsi=rsi, atr=atr,
            rsi_bucket=rsi_bucket, raw_bull=raw_bull, raw_bear=raw_bear,
            bull_signal=bull_signal, bear_signal=bear_signal, win_prob=win_prob,
        )
