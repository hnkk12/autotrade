from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Any

from .api import Hub
from .candles import Bar, CandleBook
from .config import Config
from .executor import Executor
from .indicator import IndicatorPoint, ReversalTrap
from .mt5_client import Mt5Client
from .notify import NullNotifier, Telegram
from .po3 import Po3, Po3Point, Po3Sim, reverse_plan, sltp_distances
from .risk import RiskManager
from .storage import Storage
from .strategy import SimTrades, entry_snapshot, signal_direction, signal_event, trend_blocked

log = logging.getLogger("bot")


def _ind_dict(p: IndicatorPoint) -> dict:
    d = p.to_dict()
    return {"time": d["time"], "basis": d["basis"], "upper": d["upper"], "lower": d["lower"]}


class Bot:
    def __init__(self, cfg: Config, hub: Hub, stop: threading.Event, client: Any = None,
                 storage: Storage | None = None, notifier: Telegram | None = None):
        self.cfg = cfg
        self.tg = notifier or NullNotifier()
        self._mt5_ok: bool | None = None
        self._announced = False
        self.hub = hub
        self.stop = stop
        self.client = client or Mt5Client(cfg, stop, on_status=self._on_mt5_status)
        self.db = storage or Storage(str(cfg.storage.db_path))
        self.exec = Executor(cfg, self.client, self.db, notifier=self.tg)
        self.po3_exec = Executor(cfg, self.client, self.db, cfg.po3.trade, "po3", notifier=self.tg)
        self.po3: Po3 | None = None
        self.po3_sim: Po3Sim | None = None
        self.risk = RiskManager(cfg.risk, cfg.tf_seconds)
        self.book = CandleBook(cfg.tf_seconds, cfg.warmup_bars + 10)
        self.ind: ReversalTrap | None = None
        self.sim: SimTrades | None = None
        self.basis_hist: deque[float] = deque(maxlen=cfg.risk.trend_filter_bars + 1)
        self.trend_block = False
        self.positions: list[dict] = []
        self.last_tick: Any = None
        self._last_tick_pub = 0.0
        self._last_slow = 0.0
        self._history_sig: Any = None
        self.need_warmup = True
        hub.config = {k: v for k, v in cfg.public().items() if k in ("symbol", "timeframe", "dry_run", "trade",
                                                                       "risk", "indicator", "po3")}
        hub.config["tf_seconds"] = cfg.tf_seconds
        self._set_status(dry_run=cfg.dry_run, symbol=cfg.symbol, timeframe=cfg.timeframe, mt5_connected=False,
                         mt5_status="starting", halted=False)

    # ---- helpers ----

    def _set_status(self, **kv: Any) -> None:
        with self.hub.lock:
            self.hub.status.update(kv)

    def enabled(self, name: str) -> bool:
        with self.hub.lock:
            return bool(self.hub.toggles.get(name))

    def _on_mt5_status(self, ok: bool, msg: str) -> None:
        self._set_status(mt5_connected=ok, mt5_status=msg)
        if self.cfg.telegram.notify_connection and self._mt5_ok is not None and ok != self._mt5_ok:
            self.tg.info("MT5 đã kết nối lại" if ok else f"MT5 mất kết nối: {msg}")
        if ok or self._mt5_ok:
            self._mt5_ok = ok
        self.hub.publish({"type": "status", "status": self.hub.status})

    # ---- lifecycle ----

    def run(self) -> None:
        poll = self.cfg.poll_interval_ms / 1000
        while not self.stop.is_set():
            try:
                if not self.client.ensure():
                    break
                if self.need_warmup:
                    self.warmup()
                tick = self.client.tick()
                if tick is not None:
                    self.on_tick(tick)
                now = time.monotonic()
                if now - self._last_slow >= 1.0:
                    self._last_slow = now
                    self.check_bars()
                    self.slow_update()
            except Exception as e:
                log.exception("bot loop error: %r", e)
                self.stop.wait(1)
            self.stop.wait(poll)
        self.client.shutdown()
        log.info("bot stopped")

    def warmup(self) -> None:
        n = self.cfg.warmup_bars
        rates = self.client.rates(0, n + 1)
        if not rates or len(rates) < 2:
            log.error("warmup: no rates")
            self.stop.wait(5)
            return
        closed, forming = rates[:-1], rates[-1]
        info = self.client.symbol_info()
        if info is not None:
            self.hub.config["digits"] = info.digits
        self.ind = ReversalTrap(self.cfg.indicator)
        c3 = self.cfg.po3
        self.po3 = Po3(c3.accum_bars, c3.atr_period, c3.trail_mult, c3.session_tz_hours, c3.session,
                       c3.day_start_utc, c3.anchor_day)
        self.po3_sim = Po3Sim(info.point if info else 0.001, info.digits if info else 3)
        self.basis_hist.clear()
        t = self.cfg.trade
        self.sim = SimTrades(t.sl_distance, t.tp_distance, info.point if info else 0.001, info.digits if info else 3,
                             self.cfg.tf_seconds, self.cfg.risk.sl_cooldown_bars)
        points, po3_points = [], []
        for i, b in enumerate(closed):
            p, q = self._step(b, len(closed) - i)
            points.append(p)
            po3_points.append(q)
        self.book.load(closed, forming)
        keep = self.cfg.web.chart_bars
        first_time = closed[-keep].time if len(closed) >= keep else closed[0].time
        with self.hub.lock:
            self.hub.candles.clear()
            self.hub.candles.extend(b.to_dict() for b in closed[-keep:])
            self.hub.indicator.clear()
            self.hub.indicator.extend(_ind_dict(p) for p in points[-keep:])
            self.hub.po3.clear()
            self.hub.po3.extend(q.to_dict() for q in po3_points[-keep:])
            self.hub.signals.clear()
            for p in points:
                if p.time >= first_time:
                    self.hub.signals.extend(signal_event(p))
            self.hub.forming = forming.to_dict()
        self._update_sim()
        self.need_warmup = False
        self._announce()
        last = points[-1]
        log.info("warmup done: %d bars, last=%s basis=%.3f upper=%.3f lower=%.3f rsi=%.2f", len(closed),
                 time.strftime("%Y-%m-%d %H:%M", time.gmtime(last.time)), last.basis, last.upper, last.lower,
                 last.rsi)
        self.hub.publish(self.hub.snapshot())

    def _announce(self) -> None:
        if self._announced:
            return
        self._announced = True
        acc = self.client.account()
        demo = acc is not None and acc.trade_mode == 0
        self.tg.mode_label = " · DRY_RUN" if self.cfg.dry_run else (" · DEMO" if demo else " · TÀI KHOẢN THẬT")
        with self.hub.lock:
            t = dict(self.hub.toggles)
        self.tg.info(f"Bot khởi động: {self.cfg.symbol} {self.cfg.timeframe}, "
                     f"Reversal Trap {'BẬT' if t.get('reversal_trap') else 'TẮT'}, PO3 {'BẬT' if t.get('po3') else 'TẮT'}"
                     + (f", tài khoản {acc.login}" if acc else ""))

    def _step(self, b: Bar, bars_from_live: int) -> tuple[IndicatorPoint, Po3Point]:
        assert self.ind is not None and self.sim is not None and self.po3 is not None and self.po3_sim is not None
        self.po3_sim.on_bar(b)
        q = self.po3.update(b)
        dist = self._po3_dist(q) if q.event else None
        if dist:
            self.po3_sim.on_signal(q.event, q.time, *dist)
        self.sim.on_bar(b)
        p = self.ind.update(b, bars_from_live)
        self.basis_hist.append(p.basis)
        d = signal_direction(p)
        self.trend_block = bool(d) and self._trend_blocked(d, p)
        if self.trend_block:
            self.sim.skip(p.time, "trend")
        elif d:
            self.sim.on_signal(d, p.time)
        return p, q

    def _trend_blocked(self, direction: str, p: IndicatorPoint) -> bool:
        r = self.cfg.risk
        if r.trend_filter_bars <= 0 or len(self.basis_hist) <= r.trend_filter_bars:
            return False
        atr = (p.upper - p.basis) / self.cfg.indicator.multiplier
        return trend_blocked(direction, p.basis, self.basis_hist[0], atr, r.trend_filter_atr)

    def _update_sim(self) -> None:
        assert self.sim is not None
        with self.hub.lock:
            start = self.hub.candles[0]["time"] if self.hub.candles else 0
            self.hub.sim = self.sim.all(start)
            self.hub.sim_skipped = [list(x) for x in self.sim.skipped if x[0] >= start]
            self.hub.sim_stats = self.sim.stats(start)
            self.hub.po3_sim = self.po3_sim.all(start) if self.po3_sim else []
            self.hub.po3_stats = self.po3_sim.stats(start) if self.po3_sim else {}

    def on_tick(self, tick: Any) -> None:
        self.last_tick = tick
        bar, rolled = self.book.on_tick(int(tick.time), float(tick.bid))
        if rolled:
            self.check_bars()
        if self.cfg.dry_run:
            self._sync_positions(tick)
        now = time.monotonic()
        if now - self._last_tick_pub >= self.cfg.web.tick_throttle_ms / 1000:
            self._last_tick_pub = now
            t = {"time": int(tick.time), "bid": tick.bid, "ask": tick.ask, "spread": round(tick.ask - tick.bid, 5)}
            f = self.book.forming
            with self.hub.lock:
                self.hub.tick = t
                self.hub.forming = f.to_dict() if f else None
                self.hub.status["spread"] = t["spread"]
            self.hub.publish({"type": "tick", "tick": t, "candle": self.hub.forming})

    def check_bars(self) -> None:
        if self.ind is None:
            return
        head = self.client.rates(0, 2)
        if not head:
            return
        forming = head[-1]
        last = self.book.last_closed_time
        if forming.time > last and head[0].time > last:
            gap = (forming.time - last) // self.cfg.tf_seconds
            if gap > self.cfg.warmup_bars:
                log.warning("gap of %d bars, re-warming", gap)
                self.need_warmup = True
                return
            fetched = self.client.rates(1, int(gap) + 1) or []
            new = self.book.add_closed(fetched)
            for i, b in enumerate(new):
                self.on_closed_bar(b, latest=i == len(new) - 1)
        f = self.book.forming
        if f is None or forming.time > f.time:
            self.book.set_forming(forming)
        elif forming.time == f.time:
            f.high, f.low = max(f.high, forming.high), min(f.low, forming.low)

    def _fresh_tick(self, b: Bar, what: str, max_age: int, latest: bool) -> Any:
        """Tick to trade on, or None if the signal is from a catch-up bar or too old."""
        if not latest:
            log.warning("%s on catch-up bar %s, not traded", what, b.time)
            return None
        tick = self.client.tick()
        if tick is None:
            log.error("%s: no tick, not traded", what)
            return None
        f = self.book.forming
        next_open = max(b.time + self.cfg.tf_seconds, f.time if f else 0)  # after a market break: the reopen bar
        age = int(tick.time) - next_open
        if age > max_age:
            log.warning("%s stale (%ds after bar close), not traded", what, age)
            return None
        return tick

    def on_closed_bar(self, b: Bar, latest: bool) -> None:
        p, q = self._step(b, 0)
        ev = signal_event(p)
        with self.hub.lock:
            self.hub.candles.append(b.to_dict())
            self.hub.indicator.append(_ind_dict(p))
            self.hub.po3.append(q.to_dict())
            self.hub.signals.extend(ev)
        self._update_sim()
        self.hub.publish({"type": "bar", "candle": b.to_dict(), "indicator": _ind_dict(p), "signals": ev,
                          "po3": q.to_dict(), "sim": self.hub.sim, "sim_stats": self.hub.sim_stats,
                          "sim_skipped": self.hub.sim_skipped, "po3_sim": self.hub.po3_sim,
                          "po3_stats": self.hub.po3_stats})
        self.on_trap_signal(b, p, latest)
        if q.event:
            self.on_po3_event(b, q, latest)

    def _po3_dist(self, q: Po3Point) -> tuple[float, float | None] | None:
        c3 = self.cfg.po3
        return sltp_distances(c3.sltp_mode, q.atr, c3.trail_mult, c3.sl_atr, c3.tp_atr,
                              c3.trade.sl_distance, c3.trade.tp_distance)

    def on_po3_event(self, b: Bar, q: Po3Point, latest: bool) -> None:
        direction = "BUY" if q.event == 1 else "SELL"
        log.info("PO3 %s line (%s) on bar %s, trail=%s", "blue" if q.event == 1 else "red", q.phase,
                 time.strftime("%Y-%m-%d %H:%M", time.gmtime(b.time)), q.trail)
        if not self.enabled("po3"):
            log.info("PO3 disabled, %s not traded", direction)
            return
        tick = self._fresh_tick(b, f"PO3 {direction}", self.cfg.po3.trade.max_signal_age_sec, latest)
        if tick is None:
            return
        c3 = self.cfg.po3
        if c3.max_spread > 0 and tick.ask - tick.bid > c3.max_spread:
            log.info("PO3 %s skipped: spread %.3f > %s", direction, tick.ask - tick.bid, c3.max_spread)
            return
        if not self._sync_positions(tick):
            self.tg.error(f"PO3 {direction}: không đọc được lệnh đang mở từ MT5, bỏ qua tín hiệu")
            return
        dist = self._po3_dist(q)
        if dist is None:
            log.error("PO3 %s: ATR not ready, not traded", direction)
            return
        to_close, do_open = reverse_plan(direction, [x for x in self.positions if x["source"] == "po3"])
        if not do_open:
            log.info("PO3 %s: already holding %s, keep it", direction, direction)
            return
        for x in to_close:
            if not self.po3_exec.close(x, "REVERSE"):
                log.error("PO3: could not close %s %s, new %s not opened", x["direction"], x["ticket"], direction)
                return
        sl_d, tp_d = dist
        log.info("PO3 %s: mode=%s ATR14=%.3f -> SL dist %.3f, TP dist %s", direction, self.cfg.po3.sltp_mode, q.atr,
                 sl_d, f"{tp_d:.3f}" if tp_d else "none")
        res = self.po3_exec.open(direction, b.time, {"phase": q.phase, "atr": q.atr, "sl_dist": sl_d, "tp_dist": tp_d},
                                 sl_dist=sl_d, tp_dist=tp_d, use_tp=tp_d is not None)
        self._sync_positions(self.client.tick() or tick)
        self.hub.publish({"type": "order", "ok": bool(res), "direction": direction, "source": "po3",
                          **(res or {"reason": self.po3_exec.last_error})})
        self._publish_history(force=True)

    def on_trap_signal(self, b: Bar, p: IndicatorPoint, latest: bool) -> None:
        log.info("bar %s O%.3f H%.3f L%.3f C%.3f basis=%.3f up=%.3f lo=%.3f rsi=%.2f bull=%s bear=%s",
                 time.strftime("%Y-%m-%d %H:%M", time.gmtime(b.time)), b.open, b.high, b.low, b.close,
                 p.basis, p.upper, p.lower, p.rsi, p.bull_signal, p.bear_signal)
        if p.bull_signal and p.bear_signal:
            log.warning("both BUY and SELL signals on %s, skipped", b.time)
            return
        direction = signal_direction(p)
        if direction is None:
            return
        if not self.enabled("reversal_trap"):
            log.info("Reversal Trap disabled, %s not traded", direction)
            return
        log.info("SIGNAL %s on bar %s (win_prob=%s rsi=%.1f)", direction,
                 time.strftime("%Y-%m-%d %H:%M", time.gmtime(b.time)), p.win_prob, p.rsi)
        if self.trend_block:
            slope = p.basis - self.basis_hist[0]
            log.info("signal %s skipped: counter-trend (basis moved %+.3f in %d bars, limit %.1f x ATR55)", direction,
                     slope, self.cfg.risk.trend_filter_bars, self.cfg.risk.trend_filter_atr)
            self.hub.publish({"type": "order", "ok": False, "direction": direction, "reason": "counter-trend"})
            return
        tick = self._fresh_tick(b, f"signal {direction}", self.cfg.trade.max_signal_age_sec, latest)
        if tick is not None:
            self.handle_signal(direction, b, p, tick)

    def handle_signal(self, direction: str, b: Bar, p: IndicatorPoint, tick: Any) -> None:
        if not self._sync_positions(tick):
            self.tg.error(f"Reversal Trap {direction}: không đọc được lệnh đang mở từ MT5, bỏ qua tín hiệu")
            return
        mine = self._rt_positions()
        day = int(tick.time) // 86400
        day_pnl = self.exec.day_pnl(day * 86400, mine)
        last_sl = [x for x in (self.sim.last_sl_bar if self.sim else None,
                               self.db.last_sl_time(self.cfg.dry_run, "reversal_trap")) if x is not None]
        last_sl_bar = self.book.bar_time(max(last_sl)) if last_sl else None
        reason = self.risk.check(direction, b.time, tick.ask - tick.bid,
                                 [x["direction"] for x in mine], day, day_pnl, last_sl_bar)
        if reason:
            log.info("signal %s skipped: %s", direction, reason)
            self.hub.publish({"type": "order", "ok": False, "direction": direction, "reason": reason})
            return
        res = self.exec.open(direction, b.time, entry_snapshot(p))
        if res:
            self.risk.record_order(b.time)
            self._sync_positions(self.client.tick() or tick)
            self.hub.publish({"type": "order", "ok": True, **res})
        else:
            self.hub.publish({"type": "order", "ok": False, "direction": direction, "reason": self.exec.last_error})
        self._publish_history(force=True)

    # ---- periodic ----

    def _rt_positions(self) -> list[dict]:
        return [x for x in self.positions if x["source"] == "reversal_trap"]

    def _sync_positions(self, tick: Any) -> bool:
        """Refresh positions; on an MT5 error keep the last known list and return False."""
        rt, po3 = self.exec.sync(tick), self.po3_exec.sync(tick)
        if rt is None or po3 is None:
            log.error("positions_get failed, keeping last known positions")
            return False
        self.positions = rt + po3
        with self.hub.lock:
            self.hub.positions = self.positions
        return True

    def slow_update(self) -> None:
        tick = self.last_tick
        if tick is None:
            return
        if not self.cfg.dry_run:
            self._sync_positions(tick)
        day = int(tick.time) // 86400
        day_pnl = self.exec.day_pnl(day * 86400, self._rt_positions())
        was_halted = self.risk.is_halted(day)
        halted = self.risk.update_daily(day, day_pnl)
        if halted and not was_halted:
            self.tg.info(f"Reversal Trap ngừng vào lệnh hết ngày: lỗ {day_pnl:.2f} USD "
                         f"(giới hạn {self.cfg.risk.max_daily_loss})")
        acc = self.client.account()
        if self.tg.url:
            self._set_status(telegram_url=self.tg.url)
        self._set_status(
            halted=halted, day_pnl=round(day_pnl, 2), server_time=int(tick.time),
            spread=round(tick.ask - tick.bid, 5),
            account={"login": acc.login, "balance": acc.balance, "equity": acc.equity, "currency": acc.currency,
                     "server": acc.server} if acc else None,
        )
        self.hub.publish({"type": "positions", "positions": self.positions})
        self.hub.publish({"type": "status", "status": self.hub.status})
        self._publish_history()

    def _publish_history(self, force: bool = False) -> None:
        h = self.db.recent_trades(self.cfg.web.history_limit, self.cfg.dry_run)
        for r in h:
            r.pop("indicator", None)
        sig = [(r["id"], r["status"]) for r in h]
        if force or sig != self._history_sig:
            self._history_sig = sig
            with self.hub.lock:
                start = self.hub.candles[0]["time"] if self.hub.candles else 0
            trades = self.db.closed_since(start, self.cfg.dry_run)
            for r in trades:
                r.pop("indicator", None)
            with self.hub.lock:
                self.hub.history = h
                self.hub.trades = trades
            self.hub.publish({"type": "history", "history": h, "trades": trades})

