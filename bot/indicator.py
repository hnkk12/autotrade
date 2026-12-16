"""Pine-compatible building blocks (ta.sma / ta.ema / ta.rma / ta.atr / ta.rsi), one closed bar at a time.

NaN plays the role of Pine `na`: every comparison with NaN is False, as in Pine.
"""
from __future__ import annotations

import math
from collections import deque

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
