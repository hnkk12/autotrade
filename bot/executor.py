from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .config import Config, TradeCfg
from .notify import NullNotifier, Telegram
from .storage import Storage

log = logging.getLogger("executor")

# MT5 constants (identical values in the MetaTrader5 package)
TRADE_ACTION_DEAL = 1
TRADE_ACTION_SLTP = 6
ACCOUNT_TRADE_MODE_DEMO = 0
ORDER_TYPE_BUY, ORDER_TYPE_SELL = 0, 1
ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN = 0, 1, 2
SYMBOL_FILLING_FOK, SYMBOL_FILLING_IOC = 1, 2
ORDER_TIME_GTC = 0
RETCODE_PLACED, RETCODE_DONE, RETCODE_INVALID_FILL = 10008, 10009, 10030
DEAL_ENTRY_OUT, DEAL_ENTRY_INOUT, DEAL_ENTRY_OUT_BY = 1, 2, 3
DEAL_REASON = {3: "REVERSE", 4: "SL", 5: "TP", 6: "STOP_OUT"}
POSITION_TYPE_BUY = 0


@dataclass
class SlTp:
    entry: float
    sl: float
    tp: float


def calc_sltp(direction: str, bid: float, ask: float, sl_dist: float | None, tp_dist: float | None,
              digits: int) -> SlTp:
    """sl_dist / tp_dist None or 0 -> no SL / no TP (0.0, as MT5 expects)."""
    if direction == "BUY":
        e = ask
        return SlTp(round(e, digits), round(e - sl_dist, digits) if sl_dist else 0.0,
                    round(e + tp_dist, digits) if tp_dist else 0.0)
    e = bid
    return SlTp(round(e, digits), round(e + sl_dist, digits) if sl_dist else 0.0,
                round(e - tp_dist, digits) if tp_dist else 0.0)


def check_stops(direction: str, bid: float, ask: float, sl: float, tp: float,
                stops_level: int, point: float) -> str | None:
    """MT5 rule: BUY SL/TP measured from bid, SELL from ask, each >= stops_level points."""
    min_dist = stops_level * point
    if direction == "BUY":
        d_sl, d_tp = bid - sl, tp - bid
    else:
        d_sl, d_tp = sl - ask, ask - tp
    if not tp:
        d_tp = float("inf")
    if not sl:
        d_sl = float("inf")
    eps = point / 2
    if d_sl <= 0 or d_tp <= 0:
        return f"SL/TP on wrong side of price (sl_dist={d_sl:.5f}, tp_dist={d_tp:.5f})"
    if d_sl + eps < min_dist or d_tp + eps < min_dist:
        return (f"SL/TP too close: sl_dist={d_sl:.5f} tp_dist={d_tp:.5f} "
                f"< stops_level {stops_level} pts ({min_dist:.5f})")
    return None


def filling_candidates(filling_mode: int) -> list[int]:
    out = []
    if filling_mode & SYMBOL_FILLING_FOK:
        out.append(ORDER_FILLING_FOK)
    if filling_mode & SYMBOL_FILLING_IOC:
        out.append(ORDER_FILLING_IOC)
    out.append(ORDER_FILLING_RETURN)
    return out


def check_volume(volume: float, info: Any) -> str | None:
    if volume < info.volume_min - 1e-9 or volume > info.volume_max + 1e-9:
        return f"lot {volume} outside [{info.volume_min}, {info.volume_max}]"
    steps = volume / info.volume_step
    if abs(steps - round(steps)) > 1e-6:
        return f"lot {volume} not a multiple of step {info.volume_step}"
    return None


class Executor:
    def __init__(self, cfg: Config, client: Any, storage: Storage, trade: TradeCfg | None = None,
                 source: str = "default", notifier: Telegram | None = None):
        self.cfg = cfg
        self.tg = notifier or NullNotifier()
        self.t = trade or cfg.trade
        self.source = source
        self.client = client
        self.db = storage
        self.last_error: str | None = None
        self._unresolved: dict[int, int] = {}

    @property
    def dry(self) -> bool:
        return self.cfg.dry_run

    def _fail(self, msg: str) -> None:
        self.last_error = f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}Z {msg}"
        log.error(msg)
        self.tg.error(msg)

    @property
    def digits(self) -> int:
        info = getattr(self.client, "info", None)
        return getattr(info, "digits", 3) if info is not None else 3

    def _notify_closed(self, tr: dict, result: str, close_price: float | None, profit: float | None) -> None:
        self.tg.closed(self.source, self.cfg.symbol, tr["direction"], tr.get("ticket"), result, tr["open_price"],
                       close_price, profit, self.digits)

    def open(self, direction: str, signal_time: int, indicator: dict, sl_dist: float | None = None,
             tp_dist: float | None = None, use_tp: bool = True, use_sl: bool = True) -> dict | None:
        """Distances default to the configured fixed ones; use_tp / use_sl False sends no TP / no SL."""
        t = self.t
        if self.db.signal_traded(self.source, signal_time, self.dry):
            self._fail(f"[{self.source}] {direction}: signal {signal_time} already has an order, duplicate skipped")
            return None
        tick = self.client.tick()
        info = self.client.symbol_info()
        if tick is None or info is None:
            self._fail(f"{direction}: no tick/symbol_info, order skipped")
            return None
        lv = check_volume(t.lot, info)
        if lv:
            self._fail(f"{direction}: {lv}, order skipped")
            return None
        sl_d = (sl_dist if sl_dist is not None else t.sl_distance) if use_sl else None
        tp_d = (tp_dist if tp_dist is not None else t.tp_distance) if use_tp else None
        s = calc_sltp(direction, tick.bid, tick.ask, sl_d, tp_d, info.digits)
        bad = check_stops(direction, tick.bid, tick.ask, s.sl, s.tp, info.trade_stops_level, info.point)
        if bad:
            self._fail(f"{direction}: {bad}, order skipped")
            return None
        common = dict(dry_run=int(self.dry), symbol=self.cfg.symbol, direction=direction, volume=t.lot,
                      signal_time=signal_time, sl=s.sl, tp=s.tp, indicator=indicator, source=self.source)
        if self.dry:
            tid = self.db.insert_trade(ticket=None, open_time=int(tick.time), open_price=s.entry, **common)
            log.info("[DRY_RUN] [%s] %s %.2f %s @ %.*f SL %.*f TP %.*f", self.source, direction, t.lot,
                     self.cfg.symbol,
                     info.digits, s.entry, info.digits, s.sl, info.digits, s.tp)
            self.tg.opened(self.source, self.cfg.symbol, direction, t.lot, s.entry, s.sl, s.tp, None, info.digits)
            return {"id": tid, "direction": direction, "entry": s.entry, "sl": s.sl, "tp": s.tp, "dry_run": True}
        acc = self.client.account() if hasattr(self.client, "account") else None
        if acc is not None and acc.trade_mode != ACCOUNT_TRADE_MODE_DEMO and not self.cfg.allow_real_account:
            log.error("account %s is not demo", acc.login)
            self._fail(f"[{self.source}] {direction}: account is not demo and allow_real_account=false, order refused")
            return None
        return self._send(direction, s, info, int(tick.time), common, sl_d, tp_d)

    def _send(self, direction: str, s: SlTp, info: Any, tick_time: int, common: dict, sl_d: float | None,
              tp_d: float | None) -> dict | None:
        t = self.t
        req = {
            "action": TRADE_ACTION_DEAL, "symbol": self.cfg.symbol, "volume": t.lot,
            "type": ORDER_TYPE_BUY if direction == "BUY" else ORDER_TYPE_SELL,
            "price": s.entry, "sl": s.sl, "tp": s.tp, "deviation": t.deviation, "magic": t.magic,
            "comment": t.comment[:31], "type_time": ORDER_TIME_GTC,
        }
        res = self._order_send(req, info, direction)
        if res is None:
            return None
        ticket = self._position_id(res)
        price = res.price or s.entry
        tid = self.db.insert_trade(ticket=ticket, open_time=tick_time, open_price=price,
                                   retcode=res.retcode, **common)
        log.info("[%s] %s %.2f %s filled @ %s SL %s TP %s ticket=%s retcode=%s", self.source,
                 direction, t.lot, self.cfg.symbol, price, s.sl, s.tp, ticket, res.retcode)
        price, sl, tp = self._align_to_fill(tid, ticket, direction, sl_d, tp_d, info, (price, s.sl, s.tp))
        self.tg.opened(self.source, self.cfg.symbol, direction, t.lot, price, sl, tp, ticket, info.digits)
        return {"id": tid, "ticket": ticket, "direction": direction, "entry": price, "sl": sl, "tp": tp,
                "dry_run": False}

    def _align_to_fill(self, tid: int, ticket: int, direction: str, sl_d: float | None, tp_d: float | None, info: Any,
                       current: tuple[float, float, float]) -> tuple[float, float, float]:
        """Move SL/TP so their distances are measured from the actual fill price, not the quote."""
        get = getattr(self.client, "position", None)
        pos = get(ticket) if get else None
        if pos is None:
            return current
        want = calc_sltp(direction, pos.price_open, pos.price_open, sl_d, tp_d, info.digits)
        if abs(want.sl - pos.sl) < info.point and abs(want.tp - pos.tp) < info.point:
            self.db.update_entry(tid, pos.price_open, pos.sl, pos.tp)
            return pos.price_open, pos.sl, pos.tp
        tick = self.client.tick()
        bad = check_stops(direction, tick.bid, tick.ask, want.sl, want.tp, info.trade_stops_level, info.point) \
            if tick else "no tick"
        if bad:
            log.warning("[%s] ticket %s: keep original SL/TP, cannot align to fill (%s)", self.source, ticket, bad)
            self.db.update_entry(tid, pos.price_open, pos.sl, pos.tp)
            return pos.price_open, pos.sl, pos.tp
        req = {"action": TRADE_ACTION_SLTP, "symbol": self.cfg.symbol, "position": int(ticket),
               "sl": want.sl, "tp": want.tp, "magic": self.t.magic}
        res = self.client.order_send(req)
        if res is None or res.retcode not in (RETCODE_DONE, RETCODE_PLACED):
            log.warning("[%s] ticket %s: SL/TP align failed retcode=%s %s, original SL/TP kept", self.source, ticket,
                        getattr(res, "retcode", None), getattr(res, "comment", self.client.err()))
            self.db.update_entry(tid, pos.price_open, pos.sl, pos.tp)
            return pos.price_open, pos.sl, pos.tp
        log.info("[%s] ticket %s: SL/TP aligned to fill %s -> SL %s TP %s", self.source, ticket, pos.price_open,
                 want.sl, want.tp)
        self.tg.moved(self.source, ticket, direction, pos.price_open, (pos.sl, pos.tp), (want.sl, want.tp),
                      info.digits)
        self.db.update_entry(tid, pos.price_open, want.sl, want.tp)
        return pos.price_open, want.sl, want.tp

    def _order_send(self, req: dict, info: Any, what: str) -> Any:
        res = None
        for fill in filling_candidates(info.filling_mode):
            req["type_filling"] = fill
            res = self.client.order_send(req)
            if res is None:
                self._fail(f"[{self.source}] {what}: order_send returned None: {self.client.err()} req={req}")
                return None
            if res.retcode != RETCODE_INVALID_FILL:
                break
            log.warning("filling mode %s rejected, trying next", fill)
        if res.retcode not in (RETCODE_DONE, RETCODE_PLACED):
            self._fail(f"[{self.source}] {what}: order_send retcode={res.retcode} comment='{res.comment}' req={req}")
            return None
        return res

    def close(self, pos: dict, reason: str = "REVERSE") -> bool:
        """Close one of this executor's positions at market."""
        tick = self.client.tick()
        info = self.client.symbol_info()
        if tick is None or info is None:
            self._fail(f"[{self.source}] close {pos['ticket']}: no tick/symbol_info")
            return False
        buy = pos["direction"] == "BUY"
        px = tick.bid if buy else tick.ask
        if self.dry:
            profit = self._profit(buy, pos["volume"], pos["open_price"], px)
            self.db.close_trade(pos["id"], int(tick.time), px, profit, reason)
            log.info("[DRY_RUN] [%s] trade %s %s closed (%s) @ %s profit %.2f", self.source, pos["id"],
                     pos["direction"], reason, px, profit)
            self._notify_closed({**pos, "ticket": None}, reason, px, profit)
            return True
        req = {
            "action": TRADE_ACTION_DEAL, "symbol": self.cfg.symbol, "volume": pos["volume"],
            "type": ORDER_TYPE_SELL if buy else ORDER_TYPE_BUY, "position": int(pos["ticket"]), "price": px,
            "deviation": self.t.deviation, "magic": self.t.magic, "comment": f"{self.t.comment}-{reason}"[:31],
            "type_time": ORDER_TIME_GTC,
        }
        res = self._order_send(req, info, f"close {pos['ticket']}")
        if res is None:
            return False
        log.info("[%s] position %s %s closed (%s) @ %s", self.source, pos["ticket"], pos["direction"], reason,
                 res.price)
        return True

    def _position_id(self, res: Any) -> int:
        if res.deal:
            for d in self.client.deals_for_ticket(res.deal):
                if d.position_id:
                    return int(d.position_id)
        return int(res.order)

    # ---- position tracking ----

    def _profit(self, is_buy: bool, volume: float, open_price: float, price: float) -> float:
        p = self.client.calc_profit(is_buy, volume, open_price, price)
        if p is None:
            info = self.client.info
            p = (price - open_price) * (1 if is_buy else -1) * volume * info.trade_contract_size
        return float(p)

    def sync(self, tick: Any) -> list[dict] | None:
        """Update open positions, close finished ones in DB. None if MT5 could not be asked."""
        return self._sync_dry(tick) if self.dry else self._sync_live()

    def _sync_dry(self, tick: Any) -> list[dict]:
        out = []
        for tr in self.db.open_trades(True, self.source):
            buy = tr["direction"] == "BUY"
            px = tick.bid if buy else tick.ask
            hit = None
            if buy:
                hit = "SL" if tr["sl"] and px <= tr["sl"] else "TP" if tr["tp"] and px >= tr["tp"] else None
            else:
                hit = "SL" if tr["sl"] and px >= tr["sl"] else "TP" if tr["tp"] and px <= tr["tp"] else None
            profit = self._profit(buy, tr["volume"], tr["open_price"], px)
            if hit:
                self.db.close_trade(tr["id"], int(tick.time), px, profit, hit)
                log.info("[DRY_RUN] [%s] trade %s %s closed by %s @ %s profit %.2f", self.source, tr["id"],
                         tr["direction"], hit, px, profit)
                self._notify_closed(tr, hit, px, profit)
                continue
            out.append(self._pos_dict(tr, tr["id"], px, profit))
        return out

    def _sync_live(self) -> list[dict] | None:
        positions = self.client.positions(self.t.magic)
        if positions is None:
            return None
        by_ticket = {p.ticket: p for p in positions}
        db_open = {tr["ticket"]: tr for tr in self.db.open_trades(False, self.source)}
        for ticket, tr in db_open.items():
            if ticket not in by_ticket:
                self._resolve_closed(tr)
        out = []
        for p in positions:
            tr = db_open.get(p.ticket) or {
                "id": None, "direction": "BUY" if p.type == POSITION_TYPE_BUY else "SELL", "volume": p.volume,
                "open_price": p.price_open, "open_time": int(p.time), "signal_time": None,
            }
            d = self._pos_dict(tr, p.ticket, p.price_current, p.profit + p.swap)
            d.update(sl=p.sl, tp=p.tp, volume=p.volume, open_price=p.price_open)
            out.append(d)
        return out

    def _resolve_closed(self, tr: dict) -> None:
        deals = self.client.deals_for_position(tr["ticket"])
        outs = [d for d in deals if d.entry in (DEAL_ENTRY_OUT, DEAL_ENTRY_INOUT, DEAL_ENTRY_OUT_BY)]
        if not outs:
            n = self._unresolved.get(tr["id"], 0) + 1
            self._unresolved[tr["id"]] = n
            if n < 30:
                return
            self.db.close_trade(tr["id"], int(time.time()), None, None, "unknown")
            self._notify_closed(tr, "unknown", None, None)
            log.warning("trade %s ticket %s closed but no exit deal found", tr["id"], tr["ticket"])
            return
        self._unresolved.pop(tr["id"], None)
        last = outs[-1]
        profit = sum(d.profit + d.commission + d.swap + getattr(d, "fee", 0.0) for d in deals)
        result = DEAL_REASON.get(last.reason, "CLOSED")
        self.db.close_trade(tr["id"], int(last.time), last.price, profit, result)
        self._notify_closed(tr, result, last.price, profit)
        log.info("[%s] trade %s ticket %s closed by %s @ %s profit %.2f", self.source, tr["id"], tr["ticket"],
                 result, last.price, profit)

    def _pos_dict(self, tr: dict, ticket: Any, price: float, profit: float) -> dict:
        return {
            "source": self.source,
            "id": tr["id"], "ticket": ticket, "direction": tr["direction"], "volume": tr["volume"],
            "open_price": tr["open_price"], "sl": tr.get("sl"), "tp": tr.get("tp"), "price": price,
            "profit": round(profit, 2), "open_time": tr["open_time"], "signal_time": tr.get("signal_time"),
        }

    def day_pnl(self, day_start: int, positions: list[dict]) -> float:
        floating = sum(p["profit"] for p in positions)
        if self.dry:
            return self.db.closed_profit_since(day_start, True, self.source) + floating
        t0 = datetime.fromtimestamp(day_start, tz=timezone.utc)
        t1 = datetime.fromtimestamp(day_start + 2 * 86400, tz=timezone.utc)
        realized = sum(d.profit + d.commission + d.swap + getattr(d, "fee", 0.0)
                       for d in self.client.deals_between(t0, t1, self.t.magic) if d.time >= day_start)
        return realized + floating
