from types import SimpleNamespace as NS

from bot.atr_channel import AtrChannel
from bot.candles import Bar
from bot.config import Config
from bot.executor import RETCODE_DONE, Executor, calc_sltp, check_stops
from bot.po3 import Po3Sim
from bot.storage import Storage


class Const:
    def __init__(self, v):
        self.v = v

    def update(self, *_):
        return self.v


def make(length=3):
    ch = AtrChannel(length=length, mult=2.5)
    ch.atr = Const(2.0)  # dist = 5
    return ch


T = [0]


def bar(h, l, c):
    T[0] += 900
    return Bar(T[0], c, h, l, c)


def seeded():
    ch = make()
    for _ in range(4):
        ch.update(bar(101, 99, 100))  # bar 3 == length seeds upper 105 / lower 95
    return ch


def test_seed_then_first_breakout_up_is_b():
    ch = seeded()
    assert (ch.upper, ch.lower) == (105, 95)
    p = ch.update(bar(107, 104, 106))  # close 106 > 105 -> trend up, B, re-centre on hl2 105.5
    assert p.event == 1 and p.trend == 1 and (ch.upper, ch.lower) == (110.5, 100.5)


def test_continuation_is_not_a_signal_then_s():
    ch = seeded()
    ch.update(bar(107, 104, 106))
    p = ch.update(bar(112, 109, 111))  # still up, band moves, no signal
    assert p.event == 0 and p.trend == 1 and ch.upper == 115.5
    p = ch.update(bar(106, 104, 105))  # close < lower 105.5 -> S
    assert p.event == -1 and p.trend == -1


def test_first_breakout_down_is_not_s():
    ch = seeded()
    p = ch.update(bar(96, 93, 94))
    assert p.event == 0 and p.trend == -1


def test_plot_gaps_like_pine():
    ch = seeded()
    p = ch.update(bar(107, 104, 106))
    assert p.upper is None and p.lower is None
    p = ch.update(bar(108, 106, 107))
    assert p.upper == 110.5 and p.lower is None


def test_no_sl_order_math():
    s = calc_sltp("BUY", 2650.0, 2650.2, None, 15, 3)
    assert (s.entry, s.sl, s.tp) == (2650.2, 0.0, 2665.2)
    assert check_stops("BUY", 2650.0, 2650.2, 0.0, 2665.2, 0, 0.001) is None


def test_sim_no_sl_exits_on_reverse_or_tp():
    s = Po3Sim(point=0.001, digits=3)
    s.on_signal(1, 0, None, 15)
    s.on_bar(Bar(900, 100.0, 101, 60, 70))  # huge drop, no SL -> still open
    assert s.open is not None and s.open["sl"] is None and not s.closed
    s.on_signal(-1, 900, None, 15)
    s.on_bar(Bar(1800, 80.0, 81, 79, 80))  # reverse: close BUY at 80 (-20), open SELL
    assert s.closed[-1]["result"] == "REV" and s.closed[-1]["pnl"] == -20.0
    s.on_bar(Bar(2700, 70.0, 70, 64, 66))  # SELL TP at 65
    assert s.closed[-1]["result"] == "TP" and s.closed[-1]["pnl"] == 15.0


def test_live_order_without_sl(tmp_path):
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
            return NS(retcode=RETCODE_DONE, comment="", order=7, deal=0, price=2650.2)

        def err(self):
            return ""

    cfg = Config()
    cfg.dry_run = False
    ex = Executor(cfg, C(), Storage(str(tmp_path / "t.db")), cfg.atr_channel.trade, "atr_channel")
    assert ex.open("BUY", 0, {}, sl_dist=None, tp_dist=15, use_sl=False) is not None
    assert sent[0]["sl"] == 0.0 and sent[0]["tp"] == 2665.2 and sent[0]["magic"] == 260603


def test_engine_distances_from_config():
    from bot.engine import Bot

    cfg = Config()
    me = NS(cfg=cfg)
    assert Bot._atc_dist(me, NS(atr14=5.0)) == (15.0, None)  # 3 x 5, no TP
    assert Bot._atc_dist(me, NS(atr14=20.0)) == (25.0, None)  # capped at 25
    cfg.atr_channel.sl_atr, cfg.atr_channel.tp = 0, 15
    assert Bot._atc_dist(me, NS(atr14=5.0)) == (25.0, 15.0)  # fixed SL mode


def test_ema_filter_blocks_counter_trend_signal():
    ch = AtrChannel(length=3, mult=2.5, ema_len=2)
    ch.atr = Const(2.0)
    ch.ema = Const(200.0)  # price far below the EMA -> downtrend
    for _ in range(4):
        ch.update(bar(101, 99, 100))
    p = ch.update(bar(107, 104, 106))  # B while below EMA -> blocked
    assert p.event == 1 and p.blocked


def test_sim_filtered_signal_only_closes_and_daily_limit():
    s = Po3Sim(point=0.001, digits=3, max_daily_loss=20)
    s.on_signal(1, 0, 25, None)
    s.on_bar(Bar(900, 100.0, 101, 99, 100))  # BUY @100
    s.on_signal(-1, 900, 25, None, open_new=False)  # filtered S: close BUY, open nothing
    s.on_bar(Bar(1800, 90.0, 91, 89, 90))
    assert s.closed[-1]["result"] == "REV" and s.closed[-1]["pnl"] == -10.0 and s.open is None
    s.on_signal(1, 1800, 25, None)
    s.on_bar(Bar(2700, 90.0, 91, 60, 65))  # BUY @90, SL 65 hit: day loss -10 -35 = -35 <= -20
    assert s.closed[-1]["result"] == "SL"
    s.on_signal(1, 2700, 25, None)
    s.on_bar(Bar(3600, 66.0, 67, 65, 66))  # same day, limit reached -> no new trade
    assert s.open is None
