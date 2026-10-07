"""Export closed bars + indicator values from MT5 for comparison with TradingView / MT5 chart.

Usage: python -m tools.export_indicator [--last 50]
Writes tests/fixtures/bars.csv (all warm-up bars) and data/indicator_export.csv (last N bars with values).
Copy rows you verified into tests/fixtures/confirmed_values.csv (columns: time,basis,upper,lower,rsi,signal,tol).
"""
from __future__ import annotations

import argparse
import csv
import threading
import time

from bot.config import ROOT, load_config
from bot.indicator import ReversalTrap
from bot.mt5_client import Mt5Client
from bot.strategy import signal_direction


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--last", type=int, default=50)
    args = ap.parse_args()
    cfg = load_config()
    client = Mt5Client(cfg, threading.Event())
    if not client.ensure():
        raise SystemExit("cannot connect to MT5")
    rates = client.rates(0, cfg.warmup_bars + 1)
    client.shutdown()
    closed = rates[:-1]
    fx = ROOT / "tests" / "fixtures"
    fx.mkdir(parents=True, exist_ok=True)
    with open(fx / "bars.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["time", "open", "high", "low", "close"])
        for b in closed:
            w.writerow([b.time, b.open, b.high, b.low, b.close])
    ind = ReversalTrap(cfg.indicator)
    pts = [ind.update(b, len(closed) - i) for i, b in enumerate(closed)]
    out = ROOT / "data" / "indicator_export.csv"
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["time", "utc", "close", "basis", "upper", "lower", "rsi", "signal", "win_prob"])
        for b, p in list(zip(closed, pts))[-args.last:]:
            w.writerow([p.time, time.strftime("%Y-%m-%d %H:%M", time.gmtime(p.time)), b.close, f"{p.basis:.3f}",
                        f"{p.upper:.3f}", f"{p.lower:.3f}", f"{p.rsi:.2f}", signal_direction(p) or "", p.win_prob])
    print(f"{len(closed)} bars -> {fx / 'bars.csv'}\nlast {args.last} values -> {out}")


if __name__ == "__main__":
    main()
