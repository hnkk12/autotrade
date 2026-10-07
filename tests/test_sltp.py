from types import SimpleNamespace as NS

import pytest

from bot.config import Config, RiskCfg
from bot.executor import (ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN, RETCODE_DONE,
                          RETCODE_INVALID_FILL, Executor, calc_sltp, check_stops, filling_candidates)
from bot.risk import RiskManager
from bot.storage import Storage

INFO = NS(digits=3, point=0.001, trade_stops_level=0, filling_mode=1, volume_min=0.01, volume_max=200,
          volume_step=0.01, trade_contract_size=100)


# ---------- pure SL/TP ----------

def test_buy_uses_ask_price_units():
    s = calc_sltp("BUY", bid=2650.000, ask=2650.200, sl_dist=15, tp_dist=10, digits=3)
    assert (s.entry, s.sl, s.tp) == (2650.2, 2635.2, 2660.2)


def test_sell_uses_bid_price_units():
    s = calc_sltp("SELL", bid=2650.000, ask=2650.200, sl_dist=15, tp_dist=10, digits=3)
    assert (s.entry, s.sl, s.tp) == (2650.0, 2665.0, 2640.0)


def test_rounding_to_digits():
    s = calc_sltp("BUY", bid=2650.1234, ask=2650.1236, sl_dist=15, tp_dist=10, digits=3)
    assert s.entry == 2650.124 and s.sl == 2635.124 and s.tp == 2660.124


def test_stops_level_ok_and_too_close():
    assert check_stops("BUY", 2650.0, 2650.2, 2635.2, 2660.2, stops_level=100, point=0.001) is None
    err = check_stops("BUY", 2650.0, 2650.2, 2635.2, 2660.2, stops_level=20000, point=0.001)
    assert err and "too close" in err
    err = check_stops("SELL", 2650.0, 2650.2, 2665.0, 2640.0, stops_level=15000, point=0.001)
    assert err and "too close" in err  # SELL SL measured from ask: 14.8 < 15


def test_stops_wrong_side():
    assert "wrong side" in check_stops("BUY", 2650, 2650.2, 2651, 2660, 0, 0.001)


def test_filling_candidates_from_symbol_flags():
    assert filling_candidates(1) == [ORDER_FILLING_FOK, ORDER_FILLING_RETURN]
    assert filling_candidates(2) == [ORDER_FILLING_IOC, ORDER_FILLING_RETURN]
    assert filling_candidates(3) == [ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN]
    assert filling_candidates(0) == [ORDER_FILLING_RETURN]


# ---------- executor with mocked MT5 ----------

class FakeClient:
    def __init__(self, bid=2650.0, ask=2650.2, info=INFO, results=None):
        self.t = NS(bid=bid, ask=ask, time=1_700_000_000)
        self.info = info
        self.results = list(results or [])
        self.sent = []

    def tick(self):
        return self.t

    def symbol_info(self):
        return self.info

    def order_send(self, req):
        self.sent.append(dict(req))
        return self.results.pop(0)

    def deals_for_ticket(self, deal):
        return [NS(position_id=555)]

    def calc_profit(self, is_buy, volume, open_price, close_price):
        return (close_price - open_price) * (1 if is_buy else -1) * volume * 100

    def err(self):
        return "1 ok"


@pytest.fixture
def db(tmp_path):
    return Storage(str(tmp_path / "t.db"))


def cfg(dry):
    c = Config()
    c.dry_run = dry
    return c


def test_live_request_fields(db):
    client = FakeClient(results=[NS(retcode=RETCODE_DONE, comment="done", order=777, deal=888, price=2650.25)])
    ex = Executor(cfg(False), client, db)
    res = ex.open("BUY", 1_699_999_100, {"basis": 1.0})
    req = client.sent[0]
    assert req["type"] == 0 and req["price"] == 2650.2
    assert req["sl"] == 2635.2 and req["tp"] == 2665.2
    assert req["type_filling"] == ORDER_FILLING_FOK
    assert req["magic"] == 260601 and req["deviation"] == 20 and req["volume"] == 0.01
    assert res["ticket"] == 555 and res["entry"] == 2650.25
    row = db.open_trades(False, "reversal_trap")[0]
    assert row["ticket"] == 555 and row["direction"] == "BUY" and '"basis"' in row["indicator"]


def test_live_invalid_fill_falls_back(db):
    info = NS(**{**INFO.__dict__, "filling_mode": 3})
    client = FakeClient(info=info, results=[NS(retcode=RETCODE_INVALID_FILL, comment="bad fill"),
                                            NS(retcode=RETCODE_DONE, comment="", order=1, deal=0, price=0)])
    Executor(cfg(False), client, db).open("SELL", 0, {})
    assert [r["type_filling"] for r in client.sent] == [ORDER_FILLING_FOK, ORDER_FILLING_IOC]
    assert client.sent[1]["sl"] == 2665.0 and client.sent[1]["tp"] == 2635.0


def test_live_error_retcode_logged_no_db(db):
    client = FakeClient(results=[NS(retcode=10019, comment="No money")])
    ex = Executor(cfg(False), client, db)
    assert ex.open("BUY", 0, {}) is None
    assert "retcode=10019" in ex.last_error and "No money" in ex.last_error
    assert db.open_trades(False, "reversal_trap") == []


def test_stops_too_close_skips_send(db):
    info = NS(**{**INFO.__dict__, "trade_stops_level": 20000})
    client = FakeClient(info=info)
    ex = Executor(cfg(False), client, db)
    assert ex.open("BUY", 0, {}) is None
    assert client.sent == [] and "too close" in ex.last_error


def test_dry_run_never_sends_and_closes_on_tp(db):
    client = FakeClient()
    ex = Executor(cfg(True), client, db)
    res = ex.open("BUY", 0, {})
    assert res["dry_run"] and client.sent == []
    client.t = NS(bid=2655.0, ask=2655.2, time=1_700_000_100)
    pos = ex.sync(client.t)
    assert len(pos) == 1 and pos[0]["profit"] == pytest.approx((2655.0 - 2650.2) * 0.01 * 100)
    client.t = NS(bid=2665.3, ask=2665.5, time=1_700_000_200)
    assert ex.sync(client.t) == []
    row = db.recent_trades(1, True)[0]
    assert row["result"] == "TP" and row["status"] == "closed" and row["profit"] > 0


def test_dry_run_sell_closes_on_sl(db):
    client = FakeClient()
    ex = Executor(cfg(True), client, db)
    ex.open("SELL", 0, {})  # entry 2650.0, SL 2665.0 on ask
    client.t = NS(bid=2664.9, ask=2665.1, time=1_700_000_300)
    ex.sync(client.t)
    row = db.recent_trades(1, True)[0]
    assert row["result"] == "SL" and row["profit"] < 0


# ---------- risk ----------

def test_risk_rules():
    r = RiskManager(RiskCfg(max_open_positions=1, max_spread=0.5, cooldown_bars=2, max_daily_loss=50,
                            block_same_direction=True), 900)
    assert r.check("BUY", 9000, 0.6, [], 1, 0) .startswith("spread")
    assert r.check("BUY", 9000, 0.2, ["SELL"], 1, 0).startswith("max open")
    r.cfg.max_open_positions = 5
    assert r.check("BUY", 9000, 0.2, ["BUY"], 1, 0).startswith("already")
    assert r.check("BUY", 9000, 0.2, [], 1, 0) is None
    r.record_order(9000)
    assert r.check("BUY", 9900, 0.2, [], 1, 0).startswith("cooldown")
    assert r.check("BUY", 10800, 0.2, [], 1, 0) is None
    assert r.check("BUY", 10800, 0.2, [], 1, -50).startswith("daily loss")
    assert r.check("BUY", 10800, 0.2, [], 1, 10).startswith("daily loss")  # still halted same day
    assert r.check("BUY", 10800, 0.2, [], 2, 0) is None  # next day resumes


# ---------- simulated SL/TP for historical signals ----------

def test_sim_trades_entry_next_open_and_outcomes():
    from bot.candles import Bar
    from bot.strategy import SimTrades

    s = SimTrades(15, 10, point=0.001, digits=3)
    s.on_signal("BUY", 0)
    s.on_bar(Bar(900, 2650.0, 2655.0, 2645.0, 2652.0, spread=200))  # entry 2650.2, sl 2635.2, tp 2660.2
    t = s.open[0]
    assert (t["open_price"], t["sl"], t["tp"]) == (2650.2, 2635.2, 2660.2)
    s.on_bar(Bar(1800, 2652.0, 2661.0, 2650.0, 2660.0, spread=200))
    assert s.closed[-1]["result"] == "TP" and s.closed[-1]["pnl"] == 10.0
    s.on_signal("SELL", 1800)
    s.on_bar(Bar(2700, 2660.0, 2662.0, 2658.0, 2660.0, spread=200))  # entry 2660, sl 2675, tp 2650
    s.on_bar(Bar(3600, 2660.0, 2674.9, 2649.0, 2660.0, spread=200))  # ask high 2675.1 >= sl and ask low hits tp
    assert s.closed[-1]["result"] == "SL" and s.closed[-1]["pnl"] == -15.0
    assert s.stats() == {"trades": 2, "wins": 1, "pnl": -5.0}


def test_signal_skipped_within_20_bars_after_sl():
    from bot.candles import Bar
    from bot.strategy import SimTrades

    s = SimTrades(15, 10, point=0.001, digits=3, tf=900, sl_cooldown_bars=20)
    assert s.on_signal("BUY", 0)
    s.on_bar(Bar(900, 2650.0, 2651.0, 2649.0, 2650.0))
    s.on_bar(Bar(1800, 2650.0, 2651.0, 2630.0, 2635.0))  # SL hit on bar 1800
    assert s.last_sl_bar == 1800
    assert not s.on_signal("BUY", 1800 + 19 * 900)  # 19 bars later -> skipped
    assert not s.on_signal("SELL", 1800 + 5 * 900)  # any direction
    assert s.on_signal("BUY", 1800 + 20 * 900)  # 20 bars later -> allowed
    assert list(s.skipped) == [(1800 + 19 * 900, "sl"), (1800 + 5 * 900, "sl")]


def test_risk_blocks_after_recent_sl():
    r = RiskManager(RiskCfg(sl_cooldown_bars=20, max_spread=0), 900)
    assert r.check("BUY", 19 * 900, 0.2, [], 1, 0, last_sl_bar=0).startswith("SL hit 19 bars ago")
    assert r.check("BUY", 20 * 900, 0.2, [], 1, 0, last_sl_bar=0) is None
    assert r.check("BUY", 20 * 900, 0.2, [], 1, 0, last_sl_bar=None) is None


def test_trend_filter_blocks_counter_trend_only():
    from bot.strategy import trend_blocked

    # basis rose 6 over the window, ATR 5, k=1 -> uptrend: SELL blocked, BUY allowed
    assert trend_blocked("SELL", 106, 100, 5, 1.0)
    assert not trend_blocked("BUY", 106, 100, 5, 1.0)
    assert not trend_blocked("SELL", 104, 100, 5, 1.0)
    assert trend_blocked("BUY", 94, 100, 5, 1.0)
    assert not trend_blocked("SELL", 94, 100, 5, 1.0)



def test_sltp_aligned_to_actual_fill(db):
    client = FakeClient(results=[NS(retcode=RETCODE_DONE, comment="", order=777, deal=888, price=2650.37),
                                 NS(retcode=RETCODE_DONE, comment="")])
    client.position = lambda ticket: NS(price_open=2650.37, sl=2635.2, tp=2660.2)
    ex = Executor(cfg(False), client, db)
    res = ex.open("BUY", 0, {})
    mod = client.sent[1]
    assert mod["action"] == 6 and mod["position"] == 555
    assert (mod["sl"], mod["tp"]) == (2635.37, 2665.37)  # 15 / 15 from the real fill (Config default TP 15)
    assert (res["entry"], res["sl"], res["tp"]) == (2650.37, 2635.37, 2665.37)
    row = db.open_trades(False, "reversal_trap")[0]
    assert (row["open_price"], row["sl"], row["tp"]) == (2650.37, 2635.37, 2665.37)


def test_real_account_refused_unless_allowed(db):
    client = FakeClient(results=[NS(retcode=RETCODE_DONE, comment="", order=1, deal=0, price=2650.2)])
    client.account = lambda: NS(login=1, trade_mode=2)
    c = cfg(False)
    ex = Executor(c, client, db)
    assert ex.open("BUY", 0, {}) is None and client.sent == []
    assert "not demo" in ex.last_error
    c.allow_real_account = True
    assert ex.open("BUY", 0, {}) is not None


def test_live_sync_failure_is_not_empty(db):
    client = FakeClient()
    client.positions = lambda magic: None  # MT5 error
    ex = Executor(cfg(False), client, db)
    assert ex.sync(client.tick()) is None



def test_one_order_per_signal(db):
    client = FakeClient(results=[NS(retcode=RETCODE_DONE, comment="", order=1, deal=0, price=2650.2)] * 3)
    ex = Executor(cfg(False), client, db)
    assert ex.open("BUY", 1_699_999_100, {}) is not None
    assert ex.open("BUY", 1_699_999_100, {}) is None  # same signal again -> refused
    assert "duplicate" in ex.last_error and len(client.sent) == 1
    assert ex.open("BUY", 1_699_999_100 + 900, {}) is not None  # next signal ok
