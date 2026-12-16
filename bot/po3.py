"""Port of Pine v6 "HTF Power of 3 (PO3) with Trailing Stop" (BigBeluga), trailing-line logic only.

HTF session (TradingView Auto HTF on M15 = "2D"):
- "2D": two consecutive trading days; a trading day starts at `day_start_utc` (22:00 UTC, the gold daily reopen),
  weekends skipped, pairs aligned so that `anchor_day` (a trading day date) starts a session.
- "1D": one calendar day starting 00:00 at UTC+`session_tz_hours`.
Emits an event whenever a new trailing line appears: +1 (blue, BUY) or -1 (red, SELL).
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from datetime import date

from .candles import Bar
from .indicator import Atr

NAN = float("nan")


@dataclass
class Po3Point:
    time: int
    trail: float | None  # value to plot (None = gap, like Pine plot na)
    direction: int  # 1 blue, -1 red, 0 none
    event: int  # 1 BUY, -1 SELL, 0 nothing
    phase: str  # "", "manipulation", "distribution"
    atr: float = NAN  # ATR(atr_period) of this bar

    def to_dict(self) -> dict:
        return {"time": self.time, "value": self.trail, "dir": self.direction, "event": self.event, "phase": self.phase}


class Po3:
    def __init__(self, accum_bars: int = 10, atr_period: int = 14, trail_mult: float = 3.0,
                 session_tz_hours: float = 7.0, session: str = "2D", day_start_utc: float = 22.0,
                 anchor_day: str = "2026-10-06"):
        self.accum_bars = accum_bars
        self.mult = trail_mult
        self.tz = int(session_tz_hours * 3600)
        self.mode = session
        self.day_start = int(day_start_utc * 3600)
        self.anchor_w = _weekdays_before(date.fromisoformat(anchor_day).toordinal() - date(1970, 1, 1).toordinal())
        self.atr = Atr(atr_period)
        self.i = -1
        self.session: int | None = None
        self.htf_open = NAN
        self.accum_active = False
        self.accum_x1 = 0
        self.top = NAN
        self.bot = NAN
        self.manipulated = False
        self.session_done = False
        self.in_dist = False
        self.dir = 0
        self.trail = NAN
        self.prev_dir = 0

    def session_key(self, t: int) -> int:
        if self.mode == "1D":
            return (t + self.tz) // 86400
        trading_day = (t - self.day_start) // 86400 + 1  # bars from 22:00 UTC belong to the next day
        return (_weekdays_before(trading_day) - self.anchor_w) // 2

    def update(self, b: Bar) -> Po3Point:
        self.i += 1
        atr = self.atr.update(b.high, b.low, b.close)
        key = self.session_key(b.time)
        is_new = self.session is not None and key != self.session
        self.session = key
        event, phase = 0, ""

        if is_new:
            self.htf_open = b.open
            self.manipulated = self.session_done = self.in_dist = False
            self.dir = 0
            self.trail = NAN
            self.accum_active = True
            self.accum_x1 = self.i
            self.top = self.bot = b.open
        else:
            if self.accum_active and not self.manipulated:
                if self.i - self.accum_x1 <= self.accum_bars:
                    self.top = max(self.top, b.high)
                    self.bot = min(self.bot, b.low)
                if b.close > self.top:
                    self.manipulated, self.dir, self.accum_active = True, 1, False
                    self.trail = b.close - atr * self.mult
                    event, phase = 1, "manipulation"
                elif b.close < self.bot:
                    self.manipulated, self.dir, self.accum_active = True, -1, False
                    self.trail = b.close + atr * self.mult
                    event, phase = -1, "manipulation"

            if self.manipulated and not self.session_done:
                stop_hit = (self.dir == 1 and b.close < self.trail) or (self.dir == -1 and b.close > self.trail)
                if stop_hit:
                    if not self.in_dist:
                        self.in_dist = True
                        self.dir = -self.dir
                        self.trail = b.close + atr * self.mult if self.dir == -1 else b.close - atr * self.mult
                        event, phase = self.dir, "distribution"
                    else:
                        self.trail = NAN
                        self.session_done = True
                if not self.session_done and not math.isnan(self.trail):
                    if self.dir == 1:
                        self.trail = max(self.trail, b.close - atr * self.mult)
                    elif self.dir == -1:
                        self.trail = min(self.trail, b.close + atr * self.mult)

        plot = None if self.dir != self.prev_dir or math.isnan(self.trail) else self.trail
        self.prev_dir = self.dir
        return Po3Point(b.time, plot, self.dir, event, phase, atr)


def sltp_distances(mode: str, atr: float, trail_mult: float, sl_atr: float, tp_atr: float,
                   fixed_sl: float, fixed_tp: float) -> tuple[float, float | None] | None:
    """(SL distance, TP distance or None) from the signal bar; None if ATR is not ready."""
    if mode == "fixed":
        return fixed_sl, fixed_tp
    if math.isnan(atr) or atr <= 0:
        return None
    if mode == "line":  # the PO3 line starts trail_mult x ATR away from the signal close
        return trail_mult * atr, None
    return sl_atr * atr, tp_atr * atr


def _weekdays_before(day: int) -> int:
    """Number of Mon-Fri days before `day` (days since 1970-01-01, a Thursday); Sat/Sun map to the next Monday."""
    d = day + 3  # 1969-12-29 was a Monday
    return d // 7 * 5 + min(d % 7, 5)


def reverse_plan(direction: str, mine: list[dict]) -> tuple[list[dict], bool]:
    """Positions to close and whether to open: keep a same-side position, flip an opposite one."""
    if any(p["direction"] == direction for p in mine):
        return [], False
    return list(mine), True


class Po3Sim:
    """Hypothetical PO3 trades on bar data, mirroring the live rules.

    Entry at the next bar open after a new line (BUY adds bar spread). An opposite line closes the open trade at
    that open ("REV"); a same-side line keeps it. SL/TP checked on bar ranges, SL first if both are hit.
    """

    def __init__(self, point: float, digits: int, keep: int = 2000, max_daily_loss: float = 0.0):
        self.point, self.digits = point, digits
        self.max_daily_loss = max_daily_loss  # price units; stop opening for the rest of the UTC day
        self.day_pnl: dict[int, float] = {}
        self.pending_open = True
        self.pending = 0
        self.pending_time = 0
        self.pending_dist: tuple[float, float | None] = (0.0, None)
        self.open: dict | None = None
        self.closed: deque[dict] = deque(maxlen=keep)

    def on_signal(self, event: int, signal_time: int, sl_dist: float | None, tp_dist: float | None,
                  open_new: bool = True) -> None:
        """open_new=False: the signal only closes an opposite trade (e.g. filtered signal)."""
        self.pending, self.pending_time, self.pending_dist = event, signal_time, (sl_dist, tp_dist)
        self.pending_open = open_new

    def _close(self, t: dict, time_: int, px: float, result: str) -> None:
        sign = 1 if t["direction"] == "BUY" else -1
        t.update(close_time=time_, close_price=round(px, self.digits), result=result,
                 pnl=round((px - t["open_price"]) * sign, self.digits))
        self.closed.append(t)
        day = time_ // 86400
        self.day_pnl[day] = self.day_pnl.get(day, 0.0) + t["pnl"]

    def on_bar(self, b: Bar) -> None:
        spr = b.spread * self.point
        if self.pending:
            d = "BUY" if self.pending == 1 else "SELL"
            if self.open and self.open["direction"] != d:
                self._close(self.open, b.time, b.open if self.open["direction"] == "BUY" else b.open + spr, "REV")
                self.open = None
            halted = self.max_daily_loss > 0 and self.day_pnl.get(b.time // 86400, 0.0) <= -self.max_daily_loss
            if self.open is None and self.pending_open and not halted:
                e = b.open + spr if d == "BUY" else b.open
                s = 1 if d == "BUY" else -1
                sl_d, tp_d = self.pending_dist
                self.open = {"signal_time": self.pending_time, "direction": d, "open_time": b.time,
                             "open_price": round(e, self.digits),
                             "sl": round(e - s * sl_d, self.digits) if sl_d else None,
                             "tp": round(e + s * tp_d, self.digits) if tp_d else None}
            self.pending = 0
        t = self.open
        if t is None:
            return
        has_tp, has_sl = t["tp"] is not None, t["sl"] is not None
        if t["direction"] == "BUY":
            hit_sl, hit_tp = has_sl and b.low <= t["sl"], has_tp and b.high >= t["tp"]
        else:
            hit_sl, hit_tp = has_sl and b.high + spr >= t["sl"], has_tp and b.low + spr <= t["tp"]
        if hit_sl or hit_tp:
            self._close(t, b.time, t["sl"] if hit_sl else t["tp"], "SL" if hit_sl else "TP")
            self.open = None

    def all(self, since: int = 0) -> list[dict]:
        return [t for t in list(self.closed) + ([self.open] if self.open else []) if t["open_time"] >= since]

    def stats(self, since: int = 0) -> dict:
        done = [t for t in self.closed if t["open_time"] >= since]
        return {"trades": len(done), "wins": sum(t["pnl"] > 0 for t in done),
                "pnl": round(sum(t["pnl"] for t in done), 3)}
