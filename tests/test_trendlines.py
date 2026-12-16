from bot.candles import Bar
from bot.trendlines import TrendBreaks


class Const:
    def __init__(self, v):
        self.v = v

    def update(self, *_):
        return self.v


def make():
    tb = TrendBreaks(length=2, mult=1.0)
    tb.atr = Const(2.0)  # slope = 2 / 2 * 1 = 1 per bar
    return tb


T = [0]


def bar(h, l, c):
    T[0] += 900
    return Bar(T[0], c, h, l, c)


def test_pivot_high_then_upward_break_is_b_once():
    tb = make()
    for h in (1, 2, 5, 2):
        assert tb.update(bar(h, h - 0.5, h - 0.2)).event == 0
    p = tb.update(bar(1, 0.5, 0.8))  # confirms pivot high 5 two bars back
    assert p.upper is None and tb.upper == 5 and tb.slope_ph == 1.0 and p.event == 0
    p = tb.update(bar(3, 2, 2.5))  # line now 4, projected to this bar 4 - 2 = 2 -> close 2.5 breaks above
    assert p.event == 1 and p.line_time is not None
    p = tb.update(bar(4, 3, 3.5))  # still above, but upos already 1 -> no repeated B
    assert p.event == 0


def test_pivot_low_then_downward_break_is_s():
    tb = make()
    for low in (9, 8, 5, 8):
        tb.update(bar(low + 0.5, low, low + 0.2))
    tb.update(bar(9.5, 9, 9.2))  # confirms pivot low 5
    assert tb.lower == 5
    p = tb.update(bar(8, 7, 7.5))  # lower 6, projected 6 + 2 = 8 -> close 7.5 breaks below
    assert p.event == -1


def test_no_signal_before_any_pivot():
    tb = make()
    events = [tb.update(bar(100 + i % 3, 99 + i % 3, 99.5 + i % 3)).event for i in range(4)]
    assert events == [0, 0, 0, 0]
