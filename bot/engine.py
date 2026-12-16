from __future__ import annotations

import logging
import math
import threading
import time
from typing import Any

from .api import Hub
from .atr_channel import AtrChannel, ChannelPoint
from .candles import Bar, CandleBook
from .config import Config
from .executor import Executor
from .mt5_client import Mt5Client
from .notify import NullNotifier, Telegram
from .po3 import Po3, Po3Point, Po3Sim, reverse_plan, sltp_distances
from .storage import Storage
from .strategy import SimTrades
from .trendlines import TrendBreaks, TrendPoint

log = logging.getLogger("bot")
NAMES = {"trendlines": "Trendlines", "po3": "PO3", "atr_channel": "ATR Channel"}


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
        self.tl_exec = Executor(cfg, self.client, self.db, cfg.trendlines.trade, "trendlines", notifier=self.tg)
        self.po3_exec = Executor(cfg, self.client, self.db, cfg.po3.trade, "po3", notifier=self.tg)
        self.atc_exec = Executor(cfg, self.client, self.db, cfg.atr_channel.trade, "atr_channel", notifier=self.tg)
        self.executors = (self.tl_exec, self.po3_exec, self.atc_exec)
        self.tl: TrendBreaks | None = None
        self.tl_sim: Po3Sim | SimTrades | None = None
        self.po3: Po3 | None = None
        self.po3_sim: Po3Sim | None = None
        self.atc: AtrChannel | None = None
        self.atc_sim: Po3Sim | None = None
        self._last: tuple[TrendPoint, Po3Point, ChannelPoint] | None = None
        self.book = CandleBook(cfg.tf_seconds, cfg.warmup_bars + 10)
        self.positions: list[dict] = []
        self.last_tick: Any = None
        self._last_tick_pub = 0.0
        self._last_slow = 0.0
        self._history_sig: Any = None
        self.need_warmup = True
        hub.config = {k: v for k, v in cfg.public().items() if k in ("symbol", "timeframe", "dry_run", "trendlines",
                                                                       "po3", "atr_channel")}
        hub.config["tf_seconds"] = cfg.tf_seconds
        self._set_status(dry_run=cfg.dry_run, symbol=cfg.symbol, timeframe=cfg.timeframe, mt5_connected=False,
                         mt5_status="starting")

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
                self._serve_replay()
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
        n = max(self.cfg.warmup_bars, self.cfg.web.stats_bars)
        rates = self.client.rates(0, n + 1)
        if not rates or len(rates) < 2:
            log.error("warmup: no rates")
            self.stop.wait(5)
            return
        closed, forming = rates[:-1], rates[-1]
        info = self.client.symbol_info()
        point, digits = (info.point, info.digits) if info is not None else (0.001, 3)
        self.hub.config["digits"] = digits
        self.hub.config["stats_from"] = closed[0].time
        self._build(point, digits)
        points = [self._step(b) for b in closed]
        self.book.load(closed, forming)
        keep = self.cfg.web.shown_bars
        with self.hub.lock:
            self.hub.candles.clear()
            self.hub.candles.extend(b.to_dict() for b in closed[-keep:])
            for name in ("tl", "po3", "atc"):
                getattr(self.hub, name).clear()
            for t, q, c in points[-keep:]:
                self.hub.tl.append(t.to_dict())
                self.hub.po3.append(q.to_dict())
                self.hub.atc.append(c.to_dict())
            self.hub.forming = forming.to_dict()
        self._update_sim()
        self.need_warmup = False
        self._announce()
        log.info("warmup done: %d bars, last=%s", len(closed), time.strftime("%Y-%m-%d %H:%M", time.gmtime(closed[-1].time)))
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
        states = ", ".join(f"{label} {'BẬT' if t.get(k) else 'TẮT'}" for k, label in NAMES.items())
        self.tg.info(f"Bot khởi động: {self.cfg.symbol} {self.cfg.timeframe}, {states}")  # no account number: may be a public channel
        if acc:
            log.info("account %s", acc.login)

    def _build(self, point: float, digits: int, keep: int = 5000) -> None:
        """Fresh indicators and chart simulations."""
        ct, c3, ca = self.cfg.trendlines, self.cfg.po3, self.cfg.atr_channel
        self.tl = TrendBreaks(ct.length, ct.mult)
        self.tl_sim = (Po3Sim(point, digits, keep) if ct.mode == "reverse"
                       else SimTrades(ct.sl, ct.tp, point, digits, self.cfg.tf_seconds, keep=keep))
        self.po3 = Po3(c3.accum_bars, c3.atr_period, c3.trail_mult, c3.session_tz_hours, c3.session,
                       c3.day_start_utc, c3.anchor_day)
        self.po3_sim = Po3Sim(point, digits, keep)
        self.atc = AtrChannel(ca.length, ca.mult, 14, ca.ema_filter)
        self.atc_sim = Po3Sim(point, digits, keep, max_daily_loss=ca.max_daily_loss)

    def _serve_replay(self) -> None:
        """Hand closed bars to a waiting replay request (MT5 is only touched from this thread)."""
        req = self.hub.replay_req
        if req is None or req.done.is_set():
            return
        bars = self.client.rates(1, req.count)
        info = self.client.symbol_info()
        req.result = (bars or [], *((info.point, info.digits) if info is not None else (0.001, 3)))
        req.done.set()

    def _step(self, b: Bar) -> tuple[TrendPoint, Po3Point, ChannelPoint]:
        """Advance every indicator and its chart simulation by one closed bar."""
        assert self.tl and self.tl_sim and self.po3 and self.po3_sim and self.atc and self.atc_sim
        self.tl_sim.on_bar(b)
        self.po3_sim.on_bar(b)
        self.atc_sim.on_bar(b)
        t = self.tl.update(b)
        if t.event:
            ct = self.cfg.trendlines
            if isinstance(self.tl_sim, Po3Sim):
                self.tl_sim.on_signal(t.event, t.time, ct.sl or None, ct.tp or None)
            elif not ct.max_open or len(self.tl_sim.open) + len(self.tl_sim.pending) < ct.max_open:
                self.tl_sim.on_signal("BUY" if t.event == 1 else "SELL", t.time)
        q = self.po3.update(b)
        dist = self._po3_dist(q) if q.event else None
        if dist:
            self.po3_sim.on_signal(q.event, q.time, *dist)
        c = self.atc.update(b)
        if c.event:
            dist = self._atc_dist(c)
            if dist:
                self.atc_sim.on_signal(c.event, c.time, *dist, open_new=not c.blocked)
        self._last = (t, q, c)
        return t, q, c

    def _update_sim(self) -> None:
        with self.hub.lock:
            # the web backtest table covers up to 1 year, so send a little over a year of simulated trades
            start = self.hub.candles[-1]["time"] - 380 * 86400 if self.hub.candles else 0
            for name, sim in (("tl", self.tl_sim), ("po3", self.po3_sim), ("atc", self.atc_sim)):
                setattr(self.hub, f"{name}_sim", sim.all(start) if sim else [])
                setattr(self.hub, f"{name}_stats", sim.stats(start) if sim else {})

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
        if self.tl is None:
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
        t, q, c = self._step(b)
        with self.hub.lock:
            self.hub.candles.append(b.to_dict())
            self.hub.tl.append(t.to_dict())
            self.hub.po3.append(q.to_dict())
            self.hub.atc.append(c.to_dict())
        self._update_sim()
        h = self.hub
        self.hub.publish({"type": "bar", "candle": b.to_dict(), "tl": t.to_dict(), "po3": q.to_dict(),
                          "atc": c.to_dict(), "tl_sim": h.tl_sim, "tl_stats": h.tl_stats, "po3_sim": h.po3_sim,
                          "po3_stats": h.po3_stats, "atc_sim": h.atc_sim, "atc_stats": h.atc_stats})
        log.info("bar %s O%.3f H%.3f L%.3f C%.3f | trendlines %s | PO3 %s | ATR Channel %s",
                 time.strftime("%Y-%m-%d %H:%M", time.gmtime(b.time)), b.open, b.high, b.low, b.close,
                 {1: "B", -1: "S"}.get(t.event, "-"), {1: "blue", -1: "red"}.get(q.event, "-"),
                 {1: "B", -1: "S"}.get(c.event, "-"))
        if t.event:
            self.on_tl_event(b, t, latest)
        if q.event:
            self.on_po3_event(b, q, latest)
        if c.event:
            self.on_atc_event(b, c, latest)

    # ---- per indicator ----

    def on_tl_event(self, b: Bar, t: TrendPoint, latest: bool) -> None:
        ct = self.cfg.trendlines
        direction = "BUY" if t.event == 1 else "SELL"
        log.info("Trendlines %s break on bar %s", "B" if t.event == 1 else "S",
                 time.strftime("%Y-%m-%d %H:%M", time.gmtime(b.time)))
        dist = (ct.sl or None, ct.tp or None)
        if ct.mode == "reverse":
            self._reverse_trade("trendlines", "Trendlines", self.tl_exec, ct.max_spread, ct.trade.max_signal_age_sec,
                                t.event, b, latest, dist, {})
            return
        if not self.enabled("trendlines"):
            log.info("Trendlines disabled, %s not traded", direction)
            return
        tick = self._fresh_tick(b, f"Trendlines {direction}", ct.trade.max_signal_age_sec, latest)
        if tick is None:
            return
        if ct.max_spread > 0 and tick.ask - tick.bid > ct.max_spread:
            log.info("Trendlines %s skipped: spread %.3f > %s", direction, tick.ask - tick.bid, ct.max_spread)
            return
        if not self._sync_positions(tick):
            self.tg.error(f"Trendlines {direction}: không đọc được lệnh đang mở từ MT5, bỏ qua tín hiệu")
            return
        mine = [x for x in self.positions if x["source"] == "trendlines"]
        if ct.max_open and len(mine) >= ct.max_open:
            log.info("Trendlines %s skipped: %d/%d positions open", direction, len(mine), ct.max_open)
            return
        self._open(self.tl_exec, "trendlines", direction, b, tick, dist, {})

    def _po3_dist(self, q: Po3Point) -> tuple[float, float | None] | None:
        c3 = self.cfg.po3
        return sltp_distances(c3.sltp_mode, q.atr, c3.trail_mult, c3.sl_atr, c3.tp_atr,
                              c3.trade.sl_distance, c3.trade.tp_distance)

    def on_po3_event(self, b: Bar, q: Po3Point, latest: bool) -> None:
        log.info("PO3 %s line (%s) on bar %s, trail=%s", "blue" if q.event == 1 else "red", q.phase,
                 time.strftime("%Y-%m-%d %H:%M", time.gmtime(b.time)), q.trail)
        self._reverse_trade("po3", "PO3", self.po3_exec, self.cfg.po3.max_spread, self.cfg.po3.trade.max_signal_age_sec,
                            q.event, b, latest, self._po3_dist(q), {"phase": q.phase, "atr": q.atr})

    def _atc_dist(self, c: ChannelPoint) -> tuple[float | None, float | None] | None:
        ca = self.cfg.atr_channel
        tp = ca.tp if ca.tp > 0 else None
        if ca.sl_atr > 0:
            if math.isnan(c.atr14) or c.atr14 <= 0:
                return None
            sl = ca.sl_atr * c.atr14
            return (min(sl, ca.sl) if ca.sl > 0 else sl), tp
        return (ca.sl if ca.sl > 0 else None), tp

    def on_atc_event(self, b: Bar, c: ChannelPoint, latest: bool) -> None:
        log.info("ATR Channel %s flip on bar %s%s", "B" if c.event == 1 else "S",
                 time.strftime("%Y-%m-%d %H:%M", time.gmtime(b.time)), " (against EMA: close only)" if c.blocked else "")
        ca = self.cfg.atr_channel
        self._reverse_trade("atr_channel", "ATR Channel", self.atc_exec, ca.max_spread, ca.trade.max_signal_age_sec,
                            c.event, b, latest, self._atc_dist(c), {"atr14": c.atr14, "ema": c.ema},
                            open_new=not c.blocked, max_daily_loss=ca.max_daily_loss)

    # ---- order flow ----

    def _reverse_trade(self, source: str, label: str, ex: Executor, max_spread: float, max_age: int, event: int,
                       b: Bar, latest: bool, dist: tuple[float | None, float | None] | None, meta: dict,
                       open_new: bool = True, max_daily_loss: float = 0.0) -> None:
        """One position per indicator: same-side signal keeps it, opposite signal closes it and opens the new side."""
        direction = "BUY" if event == 1 else "SELL"
        if not self.enabled(source):
            log.info("%s disabled, %s not traded", label, direction)
            return
        tick = self._fresh_tick(b, f"{label} {direction}", max_age, latest)
        if tick is None:
            return
        if max_spread > 0 and tick.ask - tick.bid > max_spread:
            log.info("%s %s skipped: spread %.3f > %s", label, direction, tick.ask - tick.bid, max_spread)
            return
        if not self._sync_positions(tick):
            self.tg.error(f"{label} {direction}: không đọc được lệnh đang mở từ MT5, bỏ qua tín hiệu")
            return
        if dist is None:
            log.error("%s %s: ATR not ready, not traded", label, direction)
            return
        mine = [x for x in self.positions if x["source"] == source]
        to_close, do_open = reverse_plan(direction, mine)
        if not do_open:
            log.info("%s %s: already holding %s, keep it", label, direction, direction)
            return
        for x in to_close:
            if not ex.close(x, "REVERSE"):
                log.error("%s: could not close %s %s, new %s not opened", label, x["direction"], x["ticket"], direction)
                return
        if not open_new:
            log.info("%s %s: filtered (against trend), opposite trade closed, nothing opened", label, direction)
            self._sync_positions(self.client.tick() or tick)
            self._publish_history(force=True)
            return
        if max_daily_loss > 0:
            day = int(tick.time) // 86400
            pnl = ex.day_pnl(day * 86400, [x for x in self.positions if x["source"] == source])
            if pnl <= -max_daily_loss:
                log.info("%s %s skipped: daily loss %.2f <= -%s", label, direction, pnl, max_daily_loss)
                self.tg.info(f"{label}: đã lỗ {pnl:.2f} USD hôm nay, ngừng mở lệnh mới tới hết ngày")
                return
        self._open(ex, source, direction, b, tick, dist, meta)

    def _open(self, ex: Executor, source: str, direction: str, b: Bar, tick: Any,
              dist: tuple[float | None, float | None], meta: dict) -> None:
        sl_d, tp_d = dist
        log.info("%s %s: SL dist %s, TP dist %s", source, direction, f"{sl_d:.3f}" if sl_d else "none",
                 f"{tp_d:.3f}" if tp_d else "none")
        res = ex.open(direction, b.time, {**meta, "sl_dist": sl_d, "tp_dist": tp_d},
                      sl_dist=sl_d, tp_dist=tp_d, use_tp=tp_d is not None, use_sl=sl_d is not None)
        self._sync_positions(self.client.tick() or tick)
        self.hub.publish({"type": "order", "ok": bool(res), "direction": direction, "source": source,
                          **(res or {"reason": ex.last_error})})
        self._publish_history(force=True)

    # ---- periodic ----

    def _sync_positions(self, tick: Any) -> bool:
        """Refresh positions; on an MT5 error keep the last known list and return False."""
        parts = [ex.sync(tick) for ex in self.executors]
        if any(p is None for p in parts):
            log.error("positions_get failed, keeping last known positions")
            return False
        self.positions = [x for p in parts for x in p]
        with self.hub.lock:
            self.hub.positions = self.positions
        return True

    def slow_update(self) -> None:
        tick = self.last_tick
        if tick is None:
            return
        if not self.cfg.dry_run:
            self._sync_positions(tick)
        day_start = int(tick.time) // 86400 * 86400
        day_pnl = sum(ex.day_pnl(day_start, [x for x in self.positions if x["source"] == ex.source])
                      for ex in self.executors)
        acc = self.client.account()
        if self.tg.url:
            self._set_status(telegram_url=self.tg.url)
        self._set_status(
            day_pnl=round(day_pnl, 2), server_time=int(tick.time), spread=round(tick.ask - tick.bid, 5),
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


def replay_data(cfg: Config, bars: list[Bar], point: float, digits: int) -> dict:
    """Indicators and simulated trades over a long history, for the web bar replay. Pure computation, no MT5."""
    m = Bot.__new__(Bot)
    m.cfg = cfg
    m._build(point, digits, keep=len(bars) + 10)
    out: dict[str, Any] = {"candles": [b.to_dict() for b in bars], "tl": [], "po3": [], "atc": []}
    for b in bars:
        t, q, c = m._step(b)
        out["tl"].append(t.to_dict())
        out["po3"].append(q.to_dict())
        out["atc"].append(c.to_dict())
    for name, sim in (("tl", m.tl_sim), ("po3", m.po3_sim), ("atc", m.atc_sim)):
        out[f"{name}_sim"] = sim.all(0) if sim else []
    return out
