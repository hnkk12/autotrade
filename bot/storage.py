from __future__ import annotations

import json
import sqlite3
import threading
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket INTEGER,
    dry_run INTEGER NOT NULL,
    symbol TEXT NOT NULL,
    direction TEXT NOT NULL,
    volume REAL NOT NULL,
    signal_time INTEGER NOT NULL,
    open_time INTEGER NOT NULL,
    open_price REAL NOT NULL,
    sl REAL NOT NULL,
    tp REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    close_time INTEGER,
    close_price REAL,
    profit REAL,
    result TEXT,
    retcode INTEGER,
    indicator TEXT,
    source TEXT NOT NULL DEFAULT 'reversal_trap'
);
CREATE INDEX IF NOT EXISTS ix_trades_status ON trades(status);
CREATE INDEX IF NOT EXISTS ix_trades_open_time ON trades(open_time);
"""


class Storage:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.executescript(SCHEMA)
            cols = {r[1] for r in self.conn.execute("PRAGMA table_info(trades)")}
            if "source" not in cols:
                self.conn.execute("ALTER TABLE trades ADD COLUMN source TEXT NOT NULL DEFAULT 'reversal_trap'")

    def insert_trade(self, **f: Any) -> int:
        if isinstance(f.get("indicator"), dict):
            f["indicator"] = json.dumps(f["indicator"])
        cols = ",".join(f)
        with self.lock:
            cur = self.conn.execute(f"INSERT INTO trades ({cols}) VALUES ({','.join('?' * len(f))})",
                                    tuple(f.values()))
            return int(cur.lastrowid)

    def close_trade(self, trade_id: int, close_time: int, close_price: float | None,
                    profit: float | None, result: str) -> None:
        with self.lock:
            self.conn.execute(
                "UPDATE trades SET status='closed', close_time=?, close_price=?, profit=?, result=? WHERE id=?",
                (close_time, close_price, profit, result, trade_id))

    def signal_traded(self, source: str, signal_time: int, dry_run: bool) -> bool:
        with self.lock:
            return self.conn.execute("SELECT 1 FROM trades WHERE source=? AND signal_time=? AND dry_run=? LIMIT 1",
                                     (source, signal_time, int(dry_run))).fetchone() is not None

    def update_entry(self, trade_id: int, open_price: float, sl: float, tp: float) -> None:
        with self.lock:
            self.conn.execute("UPDATE trades SET open_price=?, sl=?, tp=? WHERE id=?", (open_price, sl, tp, trade_id))

    def open_trades(self, dry_run: bool, source: str) -> list[dict]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT * FROM trades WHERE status='open' AND dry_run=? AND source=? ORDER BY id",
                (int(dry_run), source)).fetchall()
        return [dict(r) for r in rows]

    def recent_trades(self, limit: int, dry_run: bool) -> list[dict]:
        with self.lock:
            rows = self.conn.execute("SELECT * FROM trades WHERE dry_run=? ORDER BY id DESC LIMIT ?",
                                     (int(dry_run), limit)).fetchall()
        return [dict(r) for r in rows]

    def closed_since(self, ts: int, dry_run: bool) -> list[dict]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT * FROM trades WHERE status='closed' AND dry_run=? AND open_time>=? ORDER BY id",
                (int(dry_run), ts)).fetchall()
        return [dict(r) for r in rows]

    def last_sl_time(self, dry_run: bool, source: str) -> int | None:
        with self.lock:
            v = self.conn.execute("SELECT MAX(close_time) FROM trades WHERE result='SL' AND dry_run=? AND source=?",
                                  (int(dry_run), source)).fetchone()[0]
        return int(v) if v is not None else None

    def closed_profit_since(self, ts: int, dry_run: bool, source: str) -> float:
        with self.lock:
            v = self.conn.execute(
                "SELECT COALESCE(SUM(profit),0) FROM trades WHERE status='closed' AND dry_run=? AND source=? "
                "AND close_time>=?", (int(dry_run), source, ts)).fetchone()[0]
        return float(v)
