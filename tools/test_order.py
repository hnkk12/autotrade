"""End-to-end order test on a DEMO account: open 0.01 BUY with SL/TP, verify in MT5, close it, verify the result.

Usage: .venv\\Scripts\\python -m tools.test_order
Uses its own magic (260699) and its own DB (data/test_order.db), so it never touches the bot's trades.
Refuses to run on a real (non-demo) account.
"""
from __future__ import annotations

import threading
import time

from bot.config import ROOT, TradeCfg, load_config
from bot.executor import Executor
from bot.mt5_client import Mt5Client
from bot.storage import Storage

ACCOUNT_TRADE_MODE_DEMO = 0


def check(ok: bool, msg: str) -> bool:
    print(("  PASS  " if ok else "  FAIL  ") + msg)
    return ok


def main() -> None:
    cfg = load_config()
    cfg.dry_run = False
    client = Mt5Client(cfg, threading.Event())
    if not client.ensure():
        raise SystemExit("Cannot connect to MT5")
    acc = client.account()
    if acc.trade_mode != ACCOUNT_TRADE_MODE_DEMO:
        client.shutdown()
        raise SystemExit(f"Account {acc.login} is NOT a demo account - test aborted.")
    ti = client.mt5.terminal_info()
    if not ti.trade_allowed:
        client.shutdown()
        raise SystemExit("Algo Trading is OFF in MT5 - turn it on and run again.")

    trade = TradeCfg(lot=0.01, sl_distance=15.0, tp_distance=10.0, deviation=20, magic=260699, comment="bot-test")
    db = Storage(str(ROOT / "data" / "test_order.db"))
    ex = Executor(cfg, client, db, trade, "test")
    print(f"Account {acc.login} ({acc.server}) DEMO, symbol {cfg.symbol}")

    t0 = client.tick()
    print(f"\n1) Open BUY 0.01, quote ask={t0.ask} bid={t0.bid}")
    res = ex.open("BUY", int(t0.time), {"test": True})
    if not check(res is not None, f"order_send accepted: {res or ex.last_error}"):
        client.shutdown()
        return
    slip = res["entry"] - t0.ask
    print(f"     filled @ {res['entry']} (slippage {slip:+.3f}), SL {res['sl']}, TP {res['tp']}, ticket {res['ticket']}")

    time.sleep(2)
    print("\n2) Check the position in MT5")
    pos = [p for p in (client.positions(trade.magic) or []) if p.ticket == res["ticket"]]
    ok = check(len(pos) == 1, f"position {res['ticket']} visible with magic {trade.magic}")
    if ok:
        p = pos[0]
        check(abs(p.sl - res["sl"]) < 1e-6 and abs(p.tp - res["tp"]) < 1e-6, f"SL/TP on server: {p.sl} / {p.tp}")
        check(p.comment.startswith("bot-test"), f"comment '{p.comment}'")
        print(f"     SL distance from fill {p.price_open - p.sl:.3f}, TP distance {p.tp - p.price_open:.3f}")

    print("\n3) Close it the way PO3 closes on a reverse signal")
    live = ex.sync(client.tick())
    mine = [x for x in live if x["ticket"] == res["ticket"]]
    check(len(mine) == 1 and ex.close(mine[0], "TEST"), "close order accepted")

    time.sleep(2)
    print("\n4) Check it is closed and recorded")
    still = [p for p in (client.positions(trade.magic) or []) if p.ticket == res["ticket"]]
    check(not still, "position gone from MT5")
    for _ in range(10):  # exit deal can take a moment to appear in history
        ex.sync(client.tick())
        row = db.recent_trades(1, False)[0]
        if row["status"] == "closed":
            break
        time.sleep(1)
    check(row["status"] == "closed", f"DB: status={row['status']} result={row['result']} "
                                     f"close={row['close_price']} profit={row['profit']}")
    client.shutdown()
    print("\nDone. Check the History tab in MT5: one BUY 0.01 'bot-test' opened and closed.")


if __name__ == "__main__":
    main()
