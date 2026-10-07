from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable

from .candles import Bar
from .config import Config

try:
    import MetaTrader5 as mt5
except ImportError:  # tests / non-Windows
    mt5 = None

log = logging.getLogger("mt5")

TIMEFRAMES = {
    "M1": "TIMEFRAME_M1", "M2": "TIMEFRAME_M2", "M3": "TIMEFRAME_M3", "M4": "TIMEFRAME_M4",
    "M5": "TIMEFRAME_M5", "M6": "TIMEFRAME_M6", "M10": "TIMEFRAME_M10", "M12": "TIMEFRAME_M12",
    "M15": "TIMEFRAME_M15", "M20": "TIMEFRAME_M20", "M30": "TIMEFRAME_M30", "H1": "TIMEFRAME_H1",
    "H2": "TIMEFRAME_H2", "H3": "TIMEFRAME_H3", "H4": "TIMEFRAME_H4", "H6": "TIMEFRAME_H6",
    "H8": "TIMEFRAME_H8", "H12": "TIMEFRAME_H12", "D1": "TIMEFRAME_D1",
}


class Mt5Client:
    def __init__(self, cfg: Config, stop: threading.Event, api: Any = None,
                 on_status: Callable[[bool, str], None] | None = None):
        self.cfg = cfg
        self.stop = stop
        self.mt5 = api if api is not None else mt5
        if self.mt5 is None:
            raise RuntimeError("MetaTrader5 package not installed")
        self.on_status = on_status or (lambda ok, msg: None)
        self.connected = False
        self.info: Any = None
        self.tick_none = 0
        self._last_health = 0.0

    @property
    def symbol(self) -> str:
        return self.cfg.symbol

    @property
    def timeframe(self) -> int:
        return getattr(self.mt5, TIMEFRAMES[self.cfg.timeframe])

    def err(self) -> str:
        code, msg = self.mt5.last_error()
        return f"{code} {msg}"

    def _initialize(self) -> bool:
        s = self.cfg.secrets
        kw: dict[str, Any] = {"timeout": 15000}
        if s.login:
            kw.update(login=s.login, password=s.password, server=s.server)
        ok = self.mt5.initialize(s.path, **kw) if s.path else self.mt5.initialize(**kw)
        if not ok:
            log.error("initialize() failed: %s", self.err())
            return False
        ti = self.mt5.terminal_info()
        if ti is None or not ti.connected:
            log.error("terminal not connected to trade server")
            return False
        if not self.mt5.symbol_select(self.symbol, True):
            log.error("symbol_select(%s) failed: %s", self.symbol, self.err())
            return False
        self.info = self.mt5.symbol_info(self.symbol)
        if self.info is None:
            log.error("symbol_info(%s) is None: %s", self.symbol, self.err())
            return False
        if not getattr(ti, "trade_allowed", True) and not self.cfg.dry_run:
            log.error("Algo Trading is OFF in the MT5 terminal: orders will be rejected (retcode 10027)")
        acc = self.mt5.account_info()
        if acc is not None and acc.trade_mode != 0 and not self.cfg.allow_real_account and not self.cfg.dry_run:
            log.error("Account %s is NOT a demo account and allow_real_account=false: orders will be refused",
                      acc.login)
        log.info("MT5 connected: account=%s server=%s symbol=%s digits=%s trade_mode=%s",
                 getattr(acc, "login", "?"), getattr(acc, "server", "?"), self.symbol,
                 self.info.digits, getattr(acc, "trade_mode", "?"))
        return True

    def ensure(self) -> bool:
        """Block (with backoff) until connected or stop is set."""
        if self.connected:
            now = time.monotonic()
            if now - self._last_health < 5:
                return True
            self._last_health = now
            ti = self.mt5.terminal_info()
            if ti is not None and ti.connected:
                return True
            log.warning("terminal lost connection, reconnecting")
            self.mark_down("terminal disconnected")
        delay = self.cfg.reconnect.base_delay_sec
        while not self.stop.is_set():
            try:
                self.mt5.shutdown()
            except Exception:
                pass
            if self._initialize():
                self.connected = True
                self.tick_none = 0
                self._last_health = time.monotonic()
                self.on_status(True, "connected")
                return True
            self.on_status(False, f"reconnect failed, retry in {delay:.0f}s")
            self.stop.wait(delay)
            delay = min(delay * 2, self.cfg.reconnect.max_delay_sec)
        return False

    def mark_down(self, reason: str) -> None:
        self.connected = False
        self.on_status(False, reason)

    def tick(self) -> Any:
        t = self.mt5.symbol_info_tick(self.symbol)
        if t is None:
            self.tick_none += 1
            if self.tick_none >= self.cfg.reconnect.tick_none_threshold:
                log.error("symbol_info_tick None x%d: %s", self.tick_none, self.err())
                self.mark_down("tick None")
            return None
        self.tick_none = 0
        return t

    def rates(self, start_pos: int, count: int) -> list[Bar] | None:
        r = self.mt5.copy_rates_from_pos(self.symbol, self.timeframe, start_pos, count)
        if r is None:
            log.error("copy_rates_from_pos failed: %s", self.err())
            return None
        return [Bar.from_rate(x) for x in r]

    def symbol_info(self) -> Any:
        info = self.mt5.symbol_info(self.symbol)
        if info is not None:
            self.info = info
        return self.info

    def positions(self, magic: int) -> list[Any] | None:
        p = self.mt5.positions_get(symbol=self.symbol)
        if p is None:
            log.error("positions_get failed: %s", self.err())
            return None
        return [x for x in p if x.magic == magic]

    def deals_for_position(self, ticket: int) -> list[Any]:
        d = self.mt5.history_deals_get(position=ticket)
        return list(d) if d else []

    def position(self, ticket: int) -> Any:
        p = self.mt5.positions_get(ticket=ticket)
        return p[0] if p else None

    def deals_for_ticket(self, deal: int) -> list[Any]:
        d = self.mt5.history_deals_get(ticket=deal)
        return list(d) if d else []

    def deals_between(self, t_from: Any, t_to: Any, magic: int) -> list[Any]:
        d = self.mt5.history_deals_get(t_from, t_to)
        return [x for x in (d or []) if x.magic == magic]

    def account(self) -> Any:
        return self.mt5.account_info()

    def calc_profit(self, is_buy: bool, volume: float, open_price: float, close_price: float) -> float | None:
        action = self.mt5.ORDER_TYPE_BUY if is_buy else self.mt5.ORDER_TYPE_SELL
        return self.mt5.order_calc_profit(action, self.symbol, volume, open_price, close_price)

    def order_send(self, request: dict) -> Any:
        return self.mt5.order_send(request)

    def shutdown(self) -> None:
        try:
            self.mt5.shutdown()
        except Exception:
            pass
