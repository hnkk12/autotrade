from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
from typing import Iterable


@dataclass
class Bar:
    time: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    spread: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_rate(cls, r) -> "Bar":
        try:
            spread = float(r["spread"])
        except (KeyError, ValueError, IndexError):
            spread = 0.0
        return cls(int(r["time"]), float(r["open"]), float(r["high"]), float(r["low"]),
                   float(r["close"]), float(r["tick_volume"]), spread)


class CandleBook:
    """Closed bars plus the forming bar, built from MT5 rates and updated by ticks (bid)."""

    def __init__(self, tf_seconds: int, maxlen: int):
        self.tf = tf_seconds
        self.closed: deque[Bar] = deque(maxlen=maxlen)
        self.forming: Bar | None = None

    def bar_time(self, ts: int) -> int:
        return ts - ts % self.tf

    @property
    def last_closed_time(self) -> int:
        return self.closed[-1].time if self.closed else 0

    def load(self, closed: Iterable[Bar], forming: Bar | None) -> None:
        self.closed.clear()
        self.closed.extend(closed)
        self.forming = forming

    def add_closed(self, bars: Iterable[Bar]) -> list[Bar]:
        added = [b for b in bars if b.time > self.last_closed_time]
        self.closed.extend(added)
        return added

    def set_forming(self, bar: Bar | None) -> None:
        if bar and bar.time > self.last_closed_time:
            self.forming = bar

    def on_tick(self, ts: int, price: float) -> tuple[Bar, bool]:
        """Update forming bar from a tick. Returns (bar, period_rolled)."""
        t = self.bar_time(ts)
        f = self.forming
        if f is None or t > f.time:
            self.forming = Bar(t, price, price, price, price, 1)
            return self.forming, f is not None
        if t == f.time:
            f.high = max(f.high, price)
            f.low = min(f.low, price)
            f.close = price
            f.volume += 1
        return f, False
