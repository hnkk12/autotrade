from __future__ import annotations

from .config import RiskCfg


class RiskManager:
    def __init__(self, cfg: RiskCfg, tf_seconds: int):
        self.cfg = cfg
        self.tf = tf_seconds
        self.last_order_bar: int | None = None
        self.halted_day: int | None = None

    def is_halted(self, day: int) -> bool:
        return self.halted_day == day

    def update_daily(self, day: int, day_pnl: float) -> bool:
        """Halt for the rest of `day` once loss reaches the limit. Returns True if halted."""
        if self.halted_day is not None and self.halted_day != day:
            self.halted_day = None
        if self.cfg.max_daily_loss > 0 and day_pnl <= -self.cfg.max_daily_loss:
            self.halted_day = day
        return self.halted_day == day

    def sl_blocked(self, bar_time: int, last_sl_bar: int | None) -> bool:
        n = self.cfg.sl_cooldown_bars
        return n > 0 and last_sl_bar is not None and (bar_time - last_sl_bar) // self.tf < n

    def check(self, direction: str, bar_time: int, spread: float, open_dirs: list[str],
              day: int, day_pnl: float, last_sl_bar: int | None = None) -> str | None:
        c = self.cfg
        if self.update_daily(day, day_pnl):
            return f"daily loss limit reached ({day_pnl:.2f} <= -{c.max_daily_loss})"
        if self.sl_blocked(bar_time, last_sl_bar):
            return f"SL hit {(bar_time - last_sl_bar) // self.tf} bars ago (< {c.sl_cooldown_bars})"
        if c.max_spread > 0 and spread > c.max_spread:
            return f"spread {spread:.3f} > {c.max_spread}"
        if c.max_open_positions > 0 and len(open_dirs) >= c.max_open_positions:
            return f"max open positions {len(open_dirs)}/{c.max_open_positions}"
        if c.block_same_direction and direction in open_dirs:
            return f"already have {direction} position"
        if c.cooldown_bars > 0 and self.last_order_bar is not None:
            bars = (bar_time - self.last_order_bar) // self.tf
            if bars < c.cooldown_bars:
                return f"cooldown {bars}/{c.cooldown_bars} bars"
        return None

    def record_order(self, bar_time: int) -> None:
        self.last_order_bar = bar_time
