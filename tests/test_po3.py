from bot.candles import Bar
from bot.po3 import Po3, reverse_plan

DAY0 = 1_790_000_000 - (1_790_000_000 + 7 * 3600) % 86400  # 00:00 Vietnam time (17:00 UTC)


class Const:
    def __init__(self, v):
        self.v = v

    def update(self, *_):
        return self.v


def make(atr=1.0):
    p = Po3(accum_bars=10, atr_period=14, trail_mult=3.0, session_tz_hours=7, session="1D")
    p.atr = Const(atr)  # trailing distance = 3
    return p


def bar(i, o, h, l, c, day=0):
    return Bar(DAY0 + day * 86400 + i * 900, o, h, l, c)


def start_session(p, day=1):
    p.update(bar(-1, 100, 100, 100, 100, day - 1))  # last bar of previous session
    return p.update(bar(0, 100, 130, 70, 100, day))  # first bar: only its open seeds the range


def test_session_starts_at_midnight_vietnam_time():
    p = make()
    assert p.session_key(DAY0 - 1) != p.session_key(DAY0)
    assert p.session_key(DAY0) == p.session_key(DAY0 + 86399)
    assert (DAY0 % 86400) == 17 * 3600  # 17:00 UTC


def test_first_bar_range_ignored_and_no_breakout_during_accumulation():
    p = make()
    start_session(p)
    for i in range(1, 11):  # bars 1..10 build the range 98..102
        q = p.update(bar(i, 100, 102, 98, 101.5, 1))
        assert q.event == 0
    assert (p.top, p.bot) == (102, 98)  # first bar's 130/70 not included


def test_breakout_blue_then_distribution_red_then_done():
    p = make()
    start_session(p)
    for i in range(1, 11):
        p.update(bar(i, 100, 102, 98, 100, 1))
    q = p.update(bar(11, 100, 104, 100, 103, 1))  # close above 102 -> BUY, trail 100
    assert (q.event, q.phase, q.direction) == (1, "manipulation", 1)
    assert q.trail is None and p.trail == 100  # line starts on next bar (Pine plots na on direction change)
    q = p.update(bar(12, 103, 106, 103, 105, 1))  # trail ratchets to 102
    assert q.event == 0 and q.trail == 102
    q = p.update(bar(13, 105, 105, 101, 101.5, 1))  # close < 102 -> distribution SELL, trail 104.5
    assert (q.event, q.phase, q.direction) == (-1, "distribution", -1)
    assert p.trail == 104.5
    q = p.update(bar(14, 101, 106, 101, 105, 1))  # close > 104.5 -> session done, no new signal
    assert q.event == 0 and p.session_done and q.trail is None
    q = p.update(bar(15, 105, 120, 60, 70, 1))
    assert q.event == 0


def test_bearish_breakout_and_new_session_reset():
    p = make()
    start_session(p)
    for i in range(1, 11):
        p.update(bar(i, 100, 102, 98, 100, 1))
    q = p.update(bar(11, 100, 100, 96, 97, 1))
    assert (q.event, q.direction) == (-1, -1) and p.trail == 100
    q = p.update(bar(0, 97, 97, 97, 97, 2))  # next Vietnam day
    assert q.event == 0 and q.direction == 0 and not p.manipulated and p.top == p.bot == 97


def test_reverse_plan():
    buy = {"direction": "BUY", "ticket": 1}
    sell = {"direction": "SELL", "ticket": 2}
    assert reverse_plan("SELL", [buy]) == ([buy], True)  # flip: close BUY, open SELL
    assert reverse_plan("BUY", [buy]) == ([], False)  # same side: keep
    assert reverse_plan("BUY", []) == ([], True)
    assert reverse_plan("BUY", [sell]) == ([sell], True)


def test_close_position_request(tmp_path):
    from types import SimpleNamespace as NS

    from bot.config import Config
    from bot.executor import RETCODE_DONE, Executor
    from bot.storage import Storage

    sent = []

    class C:
        info = NS(digits=3, point=0.001, trade_stops_level=0, filling_mode=1, volume_min=0.01, volume_max=100,
                  volume_step=0.01, trade_contract_size=100)

        def tick(self):
            return NS(bid=2650.0, ask=2650.2, time=1)

        def symbol_info(self):
            return self.info

        def order_send(self, req):
            sent.append(dict(req))
            return NS(retcode=RETCODE_DONE, comment="", price=2650.0)

        def err(self):
            return ""

    cfg = Config()
    cfg.dry_run = False
    ex = Executor(cfg, C(), Storage(str(tmp_path / "t.db")), cfg.po3.trade, "po3")
    assert ex.close({"ticket": 777, "direction": "BUY", "volume": 0.01, "open_price": 2640.0, "id": 1})
    r = sent[0]
    assert r["position"] == 777 and r["type"] == 1 and r["price"] == 2650.0  # SELL at bid closes the BUY
    assert r["magic"] == 260602 and r["comment"].startswith("po3")


def test_2d_sessions_match_tradingview_pairs():
    import calendar
    p = Po3(session="2D", day_start_utc=22, anchor_day="2026-10-06")
    t = lambda *a: calendar.timegm(a)
    tue = p.session_key(t(2026, 10, 5, 22, 0, 0))  # Mon 22:00 UTC = start of Tue trading day
    assert p.session_key(t(2026, 10, 5, 21, 45, 0)) == tue - 1  # Mon trading day -> previous session (Fri+Mon)
    assert p.session_key(t(2026, 10, 7, 20, 45, 0)) == tue  # Wed still same session
    assert p.session_key(t(2026, 10, 7, 22, 0, 0)) == tue + 1  # Thu starts next
    assert p.session_key(t(2026, 10, 1, 22, 0, 0)) == tue - 1  # Fri 10-02 trading day
    assert p.session_key(t(2026, 10, 4, 22, 0, 0)) == tue - 1  # Sunday reopen = Mon trading day, same session as Fri
    assert p.session_key(t(2026, 10, 1, 21, 45, 0)) == tue - 2  # Thu trading day -> Wed+Thu session


def test_po3_sim_reverse_keep_and_tp():
    from bot.po3 import Po3Sim

    s = Po3Sim(point=0.001, digits=3)
    s.on_signal(1, 0, 15, 10)
    s.on_bar(Bar(900, 100.0, 101, 99, 100))  # BUY @100, SL 85, TP 110
    assert s.open["direction"] == "BUY" and (s.open["sl"], s.open["tp"]) == (85.0, 110.0)
    s.on_signal(1, 900, 15, 10)  # same side: keep
    s.on_bar(Bar(1800, 101.0, 102, 100, 101))
    assert s.open["open_time"] == 900 and not s.closed
    s.on_signal(-1, 1800, 15, 10)  # opposite: close BUY at open, open SELL
    s.on_bar(Bar(2700, 104.0, 105, 103, 104))
    assert s.closed[-1]["result"] == "REV" and s.closed[-1]["pnl"] == 4.0
    assert s.open["direction"] == "SELL" and s.open["open_price"] == 104.0
    s.on_bar(Bar(3600, 100.0, 100, 93, 95))  # SELL TP 94
    assert s.closed[-1]["result"] == "TP" and s.closed[-1]["pnl"] == 10.0 and s.open is None


def test_sltp_distances_modes():
    from bot.po3 import sltp_distances

    assert sltp_distances("atr", 4.0, 3.0, 3.0, 2.0, 15, 10) == (12.0, 8.0)
    assert sltp_distances("line", 4.0, 3.0, 3.0, 2.0, 15, 10) == (12.0, None)
    assert sltp_distances("fixed", float("nan"), 3.0, 3.0, 2.0, 15, 10) == (15, 10)
    assert sltp_distances("atr", float("nan"), 3.0, 3.0, 2.0, 15, 10) is None


def test_po3_sim_without_tp_waits_for_sl_or_reverse():
    from bot.po3 import Po3Sim

    s = Po3Sim(point=0.001, digits=3)
    s.on_signal(1, 0, 12, None)
    s.on_bar(Bar(900, 100.0, 150, 99, 140))
    assert s.open is not None and s.open["tp"] is None and not s.closed


def test_executor_atr_distances_and_no_tp(tmp_path):
    from types import SimpleNamespace as NS

    from bot.config import Config
    from bot.executor import RETCODE_DONE, Executor
    from bot.storage import Storage

    sent = []

    class C:
        info = NS(digits=3, point=0.001, trade_stops_level=0, filling_mode=1, volume_min=0.01, volume_max=100,
                  volume_step=0.01, trade_contract_size=100)

        def tick(self):
            return NS(bid=2650.0, ask=2650.2, time=1)

        def symbol_info(self):
            return self.info

        def order_send(self, req):
            sent.append(dict(req))
            return NS(retcode=RETCODE_DONE, comment="", order=5, deal=0, price=2650.2)

        def err(self):
            return ""

    cfg = Config()
    cfg.dry_run = False
    ex = Executor(cfg, C(), Storage(str(tmp_path / "t.db")), cfg.po3.trade, "po3")
    ex.open("BUY", 0, {}, sl_dist=12.345, tp_dist=8.23)
    assert sent[-1]["sl"] == 2637.855 and sent[-1]["tp"] == 2658.43
    ex.open("SELL", 900, {}, sl_dist=12.0, use_tp=False)
    assert sent[-1]["sl"] == 2662.0 and sent[-1]["tp"] == 0.0
