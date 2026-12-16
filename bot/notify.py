"""Telegram alerts. Messages are queued and sent from a background thread, so trading never waits on Telegram."""
from __future__ import annotations

import html
import json
import logging
import queue
import ssl
import threading
import time
import urllib.error
import urllib.request
from typing import Any

log = logging.getLogger("telegram")


def _ssl_context() -> ssl.SSLContext:
    """Mozilla CA bundle (certifi): fresh Windows Server installs often lack the root Telegram's chain needs."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


SSL_CTX = _ssl_context()

SOURCE_NAME = {"reversal_trap": "Reversal Trap", "trendlines": "Trendlines", "po3": "PO3", "atr_channel": "ATR Channel",
               "test": "TEST"}
RESULT = {"TP": ("✅", "TAKE PROFIT"), "SL": ("❌", "STOP LOSS"), "REVERSE": ("🔄", "ĐẢO LỆNH (đóng sớm)"),
          "STOP_OUT": ("🛑", "STOP OUT"), "CLOSED": ("⏹", "ĐÓNG LỆNH"), "unknown": ("❔", "ĐÓNG (không rõ lý do)")}


def esc(v: Any) -> str:
    return html.escape(str(v))


class Telegram:
    def __init__(self, token: str, chat_id: str, enabled: bool = True):
        self.token = token.strip()
        self.chat_id = chat_id.strip()
        self.enabled = enabled and bool(self.token) and bool(self.chat_id)
        self.username: str | None = None
        self.q: queue.Queue[str] = queue.Queue(maxsize=500)
        self.mode_label = ""
        if self.token:
            threading.Thread(target=self._worker, name="telegram", daemon=True).start()

    @property
    def url(self) -> str | None:
        return f"https://t.me/{self.username}" if self.username else None

    def api(self, method: str, payload: dict | None = None, timeout: float = 15) -> dict:
        data = json.dumps(payload or {}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{self.token}/{method}", data=data,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
            return json.loads(r.read().decode())

    def send(self, text: str) -> None:
        if not self.enabled:
            return
        try:
            self.q.put_nowait(text)
        except queue.Full:
            log.warning("telegram queue full, message dropped")

    def _worker(self) -> None:
        try:
            self.username = self.api("getMe")["result"]["username"]
            log.info("telegram bot @%s ready (alerts %s)", self.username, "ON" if self.enabled else "OFF: no chat id")
        except Exception as e:
            log.warning("telegram getMe failed: %r", e)
        while True:
            text = self.q.get()
            delay = 2.0
            for _ in range(6):
                try:
                    self.api("sendMessage", {"chat_id": self.chat_id, "text": text, "parse_mode": "HTML",
                                             "disable_web_page_preview": True})
                    break
                except urllib.error.HTTPError as e:
                    body = e.read().decode(errors="replace")[:200]
                    if e.code == 429:
                        delay = float(json.loads(body or "{}").get("parameters", {}).get("retry_after", delay))
                    elif 400 <= e.code < 500:
                        log.warning("telegram rejected message (%s): %s", e.code, body)
                        break
                except Exception as e:
                    log.warning("telegram send failed: %r", e)
                time.sleep(delay)
                delay = min(delay * 2, 60)
            time.sleep(0.05)

    # ---- message builders ----

    def _head(self, source: str) -> str:
        return f"<b>{esc(SOURCE_NAME.get(source, source))}</b>{esc(self.mode_label)}"

    def opened(self, source: str, symbol: str, direction: str, lot: float, entry: float, sl: float, tp: float,
               ticket: Any, digits: int) -> None:
        icon = "🟢" if direction == "BUY" else "🔴"
        sign = 1 if direction == "BUY" else -1
        tp_txt = f"{tp:.{digits}f} ({(tp - entry) * sign:+.2f})" if tp else "không đặt"
        sl_txt = f"{sl:.{digits}f} ({(sl - entry) * sign:+.2f})" if sl else "KHÔNG ĐẶT"
        self.send(f"{icon} <b>VÀO LỆNH {direction}</b> · {self._head(source)}\n"
                  f"{esc(symbol)} {lot} lot @ <code>{entry:.{digits}f}</code>\n"
                  f"SL <code>{sl_txt}</code>\n"
                  f"TP <code>{tp_txt}</code>\n"
                  f"Ticket {esc(ticket if ticket is not None else 'DRY')}")

    def closed(self, source: str, symbol: str, direction: str, ticket: Any, result: str, open_price: float,
               close_price: float | None, profit: float | None, digits: int) -> None:
        icon, title = RESULT.get(result, ("⏹", result))
        sign = 1 if direction == "BUY" else -1
        move = f" ({(close_price - open_price) * sign:+.2f} giá)" if close_price is not None else ""
        px = f"<code>{close_price:.{digits}f}</code>" if close_price is not None else "?"
        pnl = f"{profit:+.2f} USD" if profit is not None else "?"
        self.send(f"{icon} <b>{title}</b> · {self._head(source)}\n"
                  f"{esc(symbol)} {direction} #{esc(ticket if ticket is not None else 'DRY')}\n"
                  f"Vào <code>{open_price:.{digits}f}</code> → Đóng {px}{move}\n"
                  f"P/L: <b>{pnl}</b>")

    def moved(self, source: str, ticket: Any, direction: str, fill: float, old: tuple[float, float],
              new: tuple[float, float], digits: int) -> None:
        def f(v: float) -> str:
            return f"{v:.{digits}f}" if v else "không"
        self.send(f"🛠 <b>DỜI SL/TP</b> · {self._head(source)}\n"
                  f"{direction} #{esc(ticket)} khớp @ <code>{fill:.{digits}f}</code>\n"
                  f"SL {f(old[0])} → <code>{f(new[0])}</code>\n"
                  f"TP {f(old[1])} → <code>{f(new[1])}</code>")

    def error(self, text: str) -> None:
        self.send(f"⚠️ <b>LỖI</b>{esc(self.mode_label)}\n{esc(text)[:900]}")

    def info(self, text: str) -> None:
        self.send(f"ℹ️ {esc(text)}{esc(self.mode_label)}")


class NullNotifier(Telegram):
    def __init__(self) -> None:  # noqa: D107 - no network, no thread
        self.enabled = False
        self.username = None
        self.mode_label = ""

    def send(self, text: str) -> None:
        pass
