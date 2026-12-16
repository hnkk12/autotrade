import math
import random

import pytest

from bot.indicator import Atr, Ema, Rma, Rsi, pine_round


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
