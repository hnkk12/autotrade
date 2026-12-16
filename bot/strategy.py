from __future__ import annotations

from collections import deque

from .candles import Bar


class SimTrades:
    """Hypothetical fixed SL/TP trade per signal: entry at next bar open, outcome from bar ranges.

    Bars are bid; BUY entry adds bar spread, SELL exits are checked on ask (bid + spread).
    If SL and TP are both inside one bar the result is counted as SL (conservative).
    A signal within `sl_cooldown_bars` bars after any SL is skipped.
    """

    def __init__(self, sl_dist: float, tp_dist: float, point: float, digits: int, tf: int = 900,
                 sl_cooldown_bars: int = 0, keep: int = 2000):
        self.sl, self.tp, self.point, self.digits = sl_dist, tp_dist, point, digits
        self.tf, self.sl_cooldown = tf, sl_cooldown_bars
        self.last_sl_bar: int | None = None
        self.skipped: deque[tuple[int, str]] = deque(maxlen=keep)
        self.pending: list[dict] = []
        self.open: list[dict] = []
        self.closed: deque[dict] = deque(maxlen=keep)

    def blocked(self, signal_time: int) -> bool:
        return (self.sl_cooldown > 0 and self.last_sl_bar is not None
                and (signal_time - self.last_sl_bar) // self.tf < self.sl_cooldown)

    def on_signal(self, direction: str, signal_time: int) -> bool:
        if self.blocked(signal_time):
            self.skipped.append((signal_time, "sl"))
            return False
        self.pending.append({"signal_time": signal_time, "direction": direction})
        return True

    def skip(self, signal_time: int, reason: str) -> None:
        self.skipped.append((signal_time, reason))

    def on_bar(self, b: Bar) -> None:
        spr = b.spread * self.point
        for t in self.pending:
            buy = t["direction"] == "BUY"
            e = b.open + spr if buy else b.open
            t.update(open_time=b.time, open_price=round(e, self.digits),
                     sl=round(e - self.sl if buy else e + self.sl, self.digits),
                     tp=round(e + self.tp if buy else e - self.tp, self.digits))
            self.open.append(t)
        self.pending = []
        still = []
        for t in self.open:
            if t["direction"] == "BUY":
                hit_sl, hit_tp = b.low <= t["sl"], b.high >= t["tp"]
            else:
                hit_sl, hit_tp = b.high + spr >= t["sl"], b.low + spr <= t["tp"]
            if hit_sl or hit_tp:
                res = "SL" if hit_sl else "TP"
                px = t["sl"] if hit_sl else t["tp"]
                sign = 1 if t["direction"] == "BUY" else -1
                t.update(close_time=b.time, close_price=px, result=res,
                         pnl=round((px - t["open_price"]) * sign, self.digits))
                self.closed.append(t)
                if hit_sl:
                    self.last_sl_bar = b.time
            else:
                still.append(t)
        self.open = still

    def all(self, since: int = 0) -> list[dict]:
        return [t for t in list(self.closed) + self.open if t["open_time"] >= since]

    def stats(self, since: int = 0) -> dict:
        done = [t for t in self.closed if t["open_time"] >= since]
        wins = sum(t["result"] == "TP" for t in done)
        return {"trades": len(done), "wins": wins, "pnl": round(sum(t["pnl"] for t in done), 3)}
