from types import SimpleNamespace as NS

from bot.config import Config
from bot.executor import RETCODE_DONE, Executor
from bot.notify import NullNotifier
from bot.storage import Storage


class Capture(NullNotifier):
    def __init__(self):
        super().__init__()
        self.msgs = []

    def send(self, text):
        self.msgs.append(text)


INFO = NS(digits=3, point=0.001, trade_stops_level=0, filling_mode=1, volume_min=0.01, volume_max=100,
          volume_step=0.01, trade_contract_size=100)


class Client:
    info = INFO

    def __init__(self):
        self.t = NS(bid=2650.0, ask=2650.2, time=1)
        self.results = [NS(retcode=RETCODE_DONE, comment="", order=9, deal=0, price=2650.5),
                        NS(retcode=RETCODE_DONE, comment="")]

    def tick(self):
        return self.t

    def symbol_info(self):
        return INFO

    def order_send(self, req):
        return self.results.pop(0)

    def position(self, ticket):
        return NS(price_open=2650.5, sl=2635.2, tp=2665.2)

    def calc_profit(self, is_buy, volume, o, c):
        return (c - o) * (1 if is_buy else -1) * volume * 100

    def err(self):
        return ""


def test_live_open_sends_moved_and_opened(tmp_path):
    cfg = Config()
    cfg.dry_run = False
    tg = Capture()
    ex = Executor(cfg, Client(), Storage(str(tmp_path / "t.db")), cfg.po3.trade, "po3", notifier=tg)
    ex.open("BUY", 0, {}, sl_dist=15, tp_dist=10)
    assert "DỜI SL/TP" in tg.msgs[0] and "2635.200 → <code>2635.500" in tg.msgs[0]
    assert "VÀO LỆNH BUY" in tg.msgs[1] and "PO3" in tg.msgs[1]
    assert "<code>2650.500</code>" in tg.msgs[1] and "2635.500" in tg.msgs[1] and "2660.500" in tg.msgs[1]


def test_dry_tp_and_error_messages(tmp_path):
    cfg = Config()
    tg = Capture()
    c = Client()
    ex = Executor(cfg, c, Storage(str(tmp_path / "t.db")), cfg.trendlines.trade, "trendlines", notifier=tg)
    ex.open("SELL", 0, {}, sl_dist=15, tp_dist=15)  # dry: entry 2650.0, TP 15 below
    c.t = NS(bid=2634.8, ask=2635.0, time=2)
    ex.sync(c.t)
    assert "VÀO LỆNH SELL" in tg.msgs[0] and "Trendlines" in tg.msgs[0]
    assert "TAKE PROFIT" in tg.msgs[-1] and "+15.00 giá" in tg.msgs[-1]
    ex._fail("boom <x>")
    assert "LỖI" in tg.msgs[-1] and "&lt;x&gt;" in tg.msgs[-1]


def test_atr_channel_alerts(tmp_path):
    cfg = Config()
    tg = Capture()
    c = Client()
    ex = Executor(cfg, c, Storage(str(tmp_path / "t.db")), cfg.atr_channel.trade, "atr_channel", notifier=tg)
    ex.open("BUY", 0, {}, sl_dist=25, tp_dist=15)  # dry: entry 2650.2
    assert "VÀO LỆNH BUY" in tg.msgs[0] and "ATR Channel" in tg.msgs[0]
    assert "2625.200" in tg.msgs[0] and "2665.200" in tg.msgs[0]
    pos = ex.sync(c.tick())[0]
    ex.close(pos, "REVERSE")  # opposite signal
    assert "ĐẢO LỆNH" in tg.msgs[-1] and "ATR Channel" in tg.msgs[-1]
    ex.open("SELL", 900, {}, sl_dist=25, tp_dist=15)  # entry 2650.0, TP 2635.0
    c.t = NS(bid=2634.8, ask=2634.9, time=2)
    ex.sync(c.t)
    assert "TAKE PROFIT" in tg.msgs[-1] and "ATR Channel" in tg.msgs[-1]
