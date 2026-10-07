import csv
import math
import random
from pathlib import Path

import pytest

from bot.candles import Bar
from bot.config import IndicatorCfg
from bot.indicator import Atr, Ema, ReversalTrap, Rma, Rsi, pine_round
from bot.strategy import signal_direction

FIXTURES = Path(__file__).parent / "fixtures"


# ---------- building blocks vs. reference / textbook values ----------

def ref_ema(xs, n):
    out, prev = [], math.nan
    a = 2 / (n + 1)
    for i, x in enumerate(xs):
        if i < n - 1:
            out.append(math.nan)
        elif i == n - 1:
            prev = sum(xs[:n]) / n
            out.append(prev)
        else:
            prev = a * x + (1 - a) * prev
            out.append(prev)
    return out


def test_ema_matches_reference():
    random.seed(1)
    xs = [2650 + random.gauss(0, 3) for _ in range(300)]
    e = Ema(55)
    got = [e.update(x) for x in xs]
    for g, r in zip(got, ref_ema(xs, 55)):
        assert (math.isnan(g) and math.isnan(r)) or g == pytest.approx(r, abs=1e-9)


def ref_wilder_rsi(closes, n):
    ch = [b - a for a, b in zip(closes, closes[1:])]
    g = sum(max(c, 0) for c in ch[:n]) / n
    l = sum(max(-c, 0) for c in ch[:n]) / n
    out = [math.nan] * n + [100 - 100 / (1 + g / l)]
    for c in ch[n:]:
        g = (g * (n - 1) + max(c, 0)) / n
        l = (l * (n - 1) + max(-c, 0)) / n
        out.append(100 - 100 / (1 + g / l))
    return out


def test_rsi_wilder_textbook():
    # Classic Wilder RSI(14) data (StockCharts). Textbook shows 70.53 using rounded averages; exact is 70.464.
    closes = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28,
              46.28, 46.00, 46.03, 46.41, 46.22, 45.64]
    r = Rsi(14)
    vals = [r.update(c) for c in closes]
    assert all(math.isnan(v) for v in vals[:14])
    assert vals[14] == pytest.approx(70.464, abs=0.001)
    for got, ref in zip(vals[14:], ref_wilder_rsi(closes, 14)[14:]):
        assert got == pytest.approx(ref, abs=1e-9)


def test_atr_first_value_is_sma_of_true_range():
    bars = [(10, 8, 9), (11, 9, 10.5), (12, 10, 11), (11.5, 10.5, 11)]
    a = Atr(3)
    vals = [a.update(h, l, c) for h, l, c in bars]
    assert math.isnan(vals[0]) and math.isnan(vals[1])
    assert vals[2] == pytest.approx(2.0)
    assert vals[3] == pytest.approx((2 * 2 + 1) / 3)


def test_rma_alpha():
    r = Rma(2)
    assert math.isnan(r.update(1))
    assert r.update(3) == 2
    assert r.update(6) == pytest.approx(0.5 * 6 + 0.5 * 2)


def test_pine_round_half_up():
    assert pine_round(2.5) == 3 and pine_round(3.5) == 4 and pine_round(4.49) == 4


# ---------- trap logic with fixed bands ----------

class Const:
    def __init__(self, v):
        self.v = v

    def update(self, *_):
        return self.v


def fixed(basis=100.0, vola=1.0, rsi=50.0, atr100=2.0, **kw) -> ReversalTrap:
    """upper = basis + 4*vola = 104, lower = 96, stop padding = atr100*0.5 = 1."""
    ind = ReversalTrap(IndicatorCfg(**kw))
    ind.ema, ind.vola, ind.rsi, ind.atr100 = Const(basis), Const(vola), Const(rsi), Const(atr100)
    return ind


T = [0]


def bar(h, l, c, o=None):
    T[0] += 900
    return Bar(T[0], o if o is not None else c, h, l, c)


def flat(ind, n=3, h=101, l=99, c=100):
    return [ind.update(bar(h, l, c)) for _ in range(n)][-1]


def test_bear_wick_rejection_fires_sell():
    ind = fixed()
    flat(ind)
    p = ind.update(bar(105, 100, 102))  # wick above 104, closes back inside
    assert p.raw_bear and p.bear_signal and not p.bull_signal
    assert signal_direction(p) == "SELL"
    assert p.win_prob is None


def test_bull_wick_rejection_fires_buy():
    ind = fixed()
    flat(ind)
    p = ind.update(bar(100, 95, 98))
    assert p.raw_bull and p.bull_signal
    assert signal_direction(p) == "BUY"


def test_close_back_inside_after_close_outside():
    ind = fixed()
    flat(ind)
    p = ind.update(bar(106, 103, 105))  # closes outside -> no signal yet
    assert not p.raw_bear
    p = ind.update(bar(105.5, 102, 103))
    assert p.raw_bear and p.bear_signal


@pytest.mark.parametrize("n_outside, expected", [(10, True), (11, False)])
def test_trap_window(n_outside, expected):
    ind = fixed(trap_window=10)
    flat(ind)
    for _ in range(n_outside):
        ind.update(bar(106, 104.5, 105))
    assert ind.above_count == n_outside
    p = ind.update(bar(105, 102, 103))
    assert p.raw_bear is expected


def test_signal_gap_blocks_second_signal():
    ind = fixed(signal_gap=10)
    flat(ind)
    assert ind.update(bar(105, 100, 102)).bear_signal
    for _ in range(4):
        ind.update(bar(103, 101, 102))
    p = ind.update(bar(105, 101, 102))
    assert p.raw_bear and not p.bear_signal


def test_active_virtual_trade_blocks_same_side_and_win_prob():
    ind = fixed(signal_gap=2)
    flat(ind)
    assert ind.update(bar(105, 100.5, 102)).bear_signal  # target 100, stop max(105,101)+1 = 106
    ind.update(bar(103, 101, 102))
    ind.update(bar(103, 101, 102))
    p = ind.update(bar(105, 101, 102))  # raw trap, gap ok, but virtual SELL still active
    assert p.raw_bear and not p.bear_signal
    assert ind.bear.active
    ind.update(bar(103, 101, 102))
    ind.update(bar(103, 101, 102))
    ind.update(bar(102, 99.5, 100))  # low <= target -> win
    assert not ind.bear.active
    assert sum(ind.bear_total) == 1 and sum(ind.bear_wins) == 1
    ind.update(bar(103, 101, 102))
    p = ind.update(bar(105, 101, 102))
    assert p.bear_signal and p.win_prob == 100


def test_resolution_skipped_on_bar_after_signal():
    ind = fixed(signal_gap=10)
    flat(ind)
    ind.update(bar(105, 100.5, 102))
    ind.update(bar(102, 99, 100))  # touches target but bar_index - last_signal_bar == 1
    assert ind.bear.active
    ind.update(bar(102, 99, 100))
    assert not ind.bear.active and sum(ind.bear_wins) == 1


def test_loss_counts_total_only():
    ind = fixed(signal_gap=10)
    flat(ind)
    ind.update(bar(105, 100.5, 102))  # stop 106
    ind.update(bar(103, 101, 102))
    ind.update(bar(106.5, 101, 102))  # high > stop
    assert not ind.bear.active
    assert sum(ind.bear_total) == 1 and sum(ind.bear_wins) == 0


def test_both_sides_same_bar_not_traded():
    ind = fixed()
    flat(ind)
    p = ind.update(bar(105, 95, 100))
    assert p.bull_signal and p.bear_signal
    assert signal_direction(p) is None


def test_max_bars_limits_history_only():
    ind = fixed(max_bars=5)
    flat(ind)
    p = ind.update(bar(105, 100, 102), bars_from_live=6)
    assert p.raw_bear and not p.bear_signal


# ---------- user-confirmed values (exported via tools/export_indicator.py) ----------

@pytest.mark.skipif(not (FIXTURES / "confirmed_values.csv").exists(), reason="no confirmed values fixture yet")
def test_confirmed_values():
    with open(FIXTURES / "bars.csv", newline="") as f:
        bars = [Bar(int(r["time"]), float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]))
                for r in csv.DictReader(f)]
    ind = ReversalTrap(IndicatorCfg())
    pts = {p.time: p for p in (ind.update(b, len(bars) - i) for i, b in enumerate(bars))}
    with open(FIXTURES / "confirmed_values.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows
    for r in rows:
        p = pts[int(r["time"])]
        for k in ("basis", "upper", "lower", "rsi"):
            if r.get(k):
                assert getattr(p, k) == pytest.approx(float(r[k]), abs=float(r.get("tol") or 0.01)), (r["time"], k)
        if r.get("signal"):
            assert signal_direction(p) == (r["signal"] or None), r["time"]
