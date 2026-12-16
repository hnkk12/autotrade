"""Port of the Pine v6 indicator "ATR Trend Channel Signals" (trend-flip logic and outer bands).

Channel = hl2 +/- mult x ATR(length), seeded at bar_index == length and re-centred on every close outside it.
A close above the upper band sets the trend up (flip -> "B"), below the lower band sets it down (flip -> "S").
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .candles import Bar
from .indicator import Atr, Ema

NAN = float("nan")


@dataclass
class ChannelPoint:
    time: int
    upper: float | None  # plotted only in an uptrend while the band is unchanged (Pine plot na otherwise)
    lower: float | None  # plotted only in a downtrend while the band is unchanged
    trend: int  # 1 up, -1 down, 0 not seeded
    event: int  # 1 = B (BUY), -1 = S (SELL), 0 nothing
    atr: float = NAN  # ATR(length) of the channel
    atr14: float = NAN  # ATR used for SL sizing
    ema: float = NAN  # trend-filter EMA of close
    close: float = NAN
    blocked: bool = False  # signal against the EMA trend: closes the opposite trade but opens nothing

    def to_dict(self) -> dict:
        return {"time": self.time, "upper": self.upper, "lower": self.lower, "trend": self.trend,
                "event": self.event, "blocked": self.blocked}


class AtrChannel:
    def __init__(self, length: int = 100, mult: float = 2.5, sl_atr_period: int = 14, ema_len: int = 800):
        self.length = length
        self.mult = mult
        self.atr = Atr(length)
        self.atr14 = Atr(sl_atr_period)
        self.ema = Ema(ema_len) if ema_len > 0 else None
        self.i = -1
        self.upper = NAN
        self.lower = NAN
        self.trend = False
        self.seeded = False
        self.prev_upper = NAN
        self.prev_lower = NAN

    def update(self, b: Bar) -> ChannelPoint:
        self.i += 1
        atr = self.atr.update(b.high, b.low, b.close)
        atr14 = self.atr14.update(b.high, b.low, b.close)
        ema = self.ema.update(b.close) if self.ema else NAN
        dist = atr * self.mult
        src = (b.high + b.low) / 2
        if self.i == self.length:
            self.upper, self.lower, self.seeded = src + dist, src - dist, True

        flip_up = flip_dn = False
        if b.close > self.upper:
            flip_up = not self.trend
            self.trend = True
            self.upper, self.lower = src + dist, src - dist
        if b.close < self.lower:
            flip_dn = self.trend
            self.trend = False
            self.upper, self.lower = src + dist, src - dist

        upper_plot = None if (not self.trend or self.upper != self.prev_upper or math.isnan(self.upper)) else self.upper
        lower_plot = None if (self.trend or self.lower != self.prev_lower or math.isnan(self.lower)) else self.lower
        self.prev_upper, self.prev_lower = self.upper, self.lower
        event = 1 if flip_up else -1 if flip_dn else 0
        trend = (1 if self.trend else -1) if self.seeded else 0
        blocked = bool(event) and self.ema is not None and (math.isnan(ema) or (b.close > ema) != (event == 1))
        return ChannelPoint(b.time, upper_plot, lower_plot, trend, event, atr, atr14, ema, b.close, blocked)
