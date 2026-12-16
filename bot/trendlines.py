"""Port of the Pine v5 indicator "Trendlines with Breaks HNK" (ATR slope method).

Pivot highs/lows (length bars each side, confirmed `length` bars later) start a trendline that slopes by
ATR(length)/length*mult per bar. "B" when the close breaks above the falling upper line, "S" when it breaks below
the rising lower line. Signals are evaluated on the confirmed bar (no look-ahead); only the line drawing is
back-shifted by `length` bars like the Pine `backpaint` option.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

from .candles import Bar
from .indicator import Atr

NAN = float("nan")


@dataclass
class TrendPoint:
    time: int
    line_time: int | None  # bar the line values belong to (backpaint: `length` bars earlier)
    upper: float | None  # None on a pivot bar (Pine color na -> gap)
    lower: float | None
    event: int  # 1 = B (upward break), -1 = S (downward break), 0 nothing
    both: bool = False  # B and S on the same bar

    def to_dict(self) -> dict:
        return {"time": self.time, "line_time": self.line_time, "upper": self.upper, "lower": self.lower,
                "event": self.event}


class TrendBreaks:
    def __init__(self, length: int = 14, mult: float = 1.0):
        self.length = length
        self.mult = mult
        self.atr = Atr(length)
        self.win: deque[Bar] = deque(maxlen=2 * length + 1)
        self.upper = 0.0
        self.lower = 0.0
        self.slope_ph = 0.0
        self.slope_pl = 0.0
        self.upos = 0
        self.dnos = 0
        self.first = True
        self.seen_ph = self.seen_pl = False  # lines are only drawn after their first pivot

    def _pivot(self, high: bool) -> float | None:
        """Pine ta.pivothigh/low(length, length): the bar `length` ago beats every bar on both sides."""
        if len(self.win) < self.win.maxlen:
            return None
        bars = list(self.win)
        mid = bars[self.length]
        if high:
            v = mid.high
            ok = all(v > b.high for i, b in enumerate(bars) if i != self.length)
        else:
            v = mid.low
            ok = all(v < b.low for i, b in enumerate(bars) if i != self.length)
        return v if ok else None

    def update(self, b: Bar) -> TrendPoint:
        n = self.length
        self.win.append(b)
        atr = self.atr.update(b.high, b.low, b.close)
        slope = atr / n * self.mult if not math.isnan(atr) else NAN
        ph, pl = self._pivot(True), self._pivot(False)

        if ph is not None:
            self.slope_ph, self.seen_ph = slope, True
        if pl is not None:
            self.slope_pl, self.seen_pl = slope, True
        self.upper = ph if ph is not None else self.upper - self.slope_ph
        self.lower = pl if pl is not None else self.lower + self.slope_pl

        prev_up, prev_dn = self.upos, self.dnos
        if ph is not None:
            self.upos = 0
        elif b.close > self.upper - self.slope_ph * n:
            self.upos = 1
        if pl is not None:
            self.dnos = 0
        elif b.close < self.lower + self.slope_pl * n:
            self.dnos = 1
        first, self.first = self.first, False  # Pine: x > x[1] is false on the first bar (x[1] is na)
        up_break = not first and self.upos > prev_up
        dn_break = not first and self.dnos > prev_dn

        line_time = list(self.win)[-1 - n].time if len(self.win) > n else None
        clean = lambda v: None if v is None or math.isnan(v) else v  # noqa: E731
        return TrendPoint(
            time=b.time, line_time=line_time,
            upper=None if ph is not None or not self.seen_ph else clean(self.upper),
            lower=None if pl is not None or not self.seen_pl else clean(self.lower),
            event=1 if up_break and not dn_break else -1 if dn_break and not up_break else 0,
            both=up_break and dn_break,
        )
