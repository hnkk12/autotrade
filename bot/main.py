from __future__ import annotations

import logging
import signal
import sys
import threading
import time
from logging.handlers import TimedRotatingFileHandler

from .api import Hub, load_toggles, run_web
from .config import ROOT, Config, load_config
from .engine import Bot
from .notify import Telegram


def single_instance_lock():
    """Exclusive lock on data/bot.lock; exits if another bot is already running."""
    import msvcrt

    f = open(ROOT / "data" / "bot.lock", "a+")
    try:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        print("Bot dang chay o cua so khac (data/bot.lock). Tat no truoc khi chay lai.")
        sys.exit(1)
    return f


class LastErrorHandler(logging.Handler):
    def __init__(self, hub: Hub):
        super().__init__(logging.ERROR)
        self.hub = hub

    def emit(self, record: logging.LogRecord) -> None:
        if record.name == "asyncio":  # Windows socket noise when a browser tab disconnects
            return
        msg = f"{time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(record.created))}Z {record.getMessage()}"
        with self.hub.lock:
            self.hub.status["last_error"] = msg[:500]


def _not_disconnect_noise(record: logging.LogRecord) -> bool:
    """Drop asyncio's ConnectionResetError traceback when a browser tab closes (Windows Proactor quirk)."""
    exc = record.exc_info[1] if record.exc_info else None
    return not (record.name == "asyncio" and isinstance(exc, ConnectionResetError))


def setup_logging(cfg: Config, hub: Hub) -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)-8s %(message)s")
    fh = TimedRotatingFileHandler(ROOT / cfg.storage.log_dir / "bot.log", when="midnight",
                                  backupCount=cfg.storage.log_backup_days, encoding="utf-8")
    sh = logging.StreamHandler(sys.stdout)
    for h in (fh, sh):
        h.setFormatter(fmt)
        h.addFilter(_not_disconnect_noise)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for h in (fh, sh, LastErrorHandler(hub)):
        root.addHandler(h)


def main() -> None:
    cfg = load_config()
    _lock = single_instance_lock()  # noqa: F841 (held for process lifetime)
    hub = Hub(cfg.web.shown_bars)
    hub.toggles = load_toggles(cfg.enabled)
    setup_logging(cfg, hub)
    log = logging.getLogger("main")
    log.info("indicators: %s", ", ".join(f"{k}={'ON' if v else 'OFF'}" for k, v in hub.toggles.items()))
    log.info("starting: symbol=%s tf=%s DRY_RUN=%s lot=%s SL=%s TP=%s magic=%s", cfg.symbol, cfg.timeframe,
             cfg.dry_run, cfg.trade.lot, cfg.trade.sl_distance, cfg.trade.tp_distance, cfg.trade.magic)
    if not cfg.dry_run:
        log.warning("DRY_RUN=false: REAL ORDERS WILL BE SENT")

    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())

    if cfg.secrets.web_token:
        threading.Thread(target=run_web, args=(hub, cfg, stop), name="web", daemon=True).start()
    else:
        log.error("WEB_TOKEN missing in .env, web UI disabled")

    tg = Telegram(cfg.secrets.telegram_token, cfg.secrets.telegram_chat_id, cfg.telegram.enabled)
    if not tg.enabled:
        log.info("telegram alerts off (set TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID in .env)")
    hub.notifier = tg
    bot = Bot(cfg, hub, stop, notifier=tg)
    bot.run()


if __name__ == "__main__":
    main()
