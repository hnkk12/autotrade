from __future__ import annotations

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent

TIMEFRAME_SECONDS = {
    "M1": 60, "M2": 120, "M3": 180, "M4": 240, "M5": 300, "M6": 360, "M10": 600, "M12": 720,
    "M15": 900, "M20": 1200, "M30": 1800, "H1": 3600, "H2": 7200, "H3": 10800, "H4": 14400,
    "H6": 21600, "H8": 28800, "H12": 43200, "D1": 86400,
}


class TradeCfg(BaseModel):
    lot: float = 0.01
    sl_distance: float = 15.0
    tp_distance: float = 15.0
    deviation: int = 20
    magic: int = 260600
    comment: str = "autotrade"
    max_signal_age_sec: int = 120


class TrendlinesCfg(BaseModel):
    length: int = 14  # swing detection lookback
    mult: float = 1.0  # slope = ATR(length) / length * mult
    sl: float = 10.0  # price units, 0 = no SL
    tp: float = 10.0  # price units, 0 = no TP
    mode: str = "reverse"  # reverse: opposite signal closes and flips | independent: every signal its own order
    max_open: int = 1  # independent mode only: max open positions, 0 = unlimited
    max_spread: float = 0.0
    trade: TradeCfg = TradeCfg(sl_distance=10.0, tp_distance=10.0, magic=260604, comment="trendlines")


class Po3Cfg(BaseModel):
    session: str = "2D"
    day_start_utc: float = 22.0
    anchor_day: str = "2026-10-06"
    session_tz_hours: float = 7.0
    accum_bars: int = 10
    atr_period: int = 14
    trail_mult: float = 3.0
    max_spread: float = 0.0
    sltp_mode: str = "atr"  # atr | line | fixed
    sl_atr: float = 3.0
    tp_atr: float = 2.0
    trade: TradeCfg = TradeCfg(sl_distance=15.0, tp_distance=10.0, magic=260602, comment="po3")


class AtrChannelCfg(BaseModel):
    length: int = 100
    mult: float = 2.5
    tp: float = 0.0  # fixed TP distance in price units, 0 = no TP (exit on SL or the opposite signal)
    sl_atr: float = 3.0  # SL = sl_atr x ATR14 ...
    sl: float = 25.0  # ... capped at this many price units (sl_atr 0 -> fixed SL of this size), 0 = no SL
    ema_filter: int = 800  # only BUY above / SELL below this EMA of close (M15 EMA800 ~ H1 EMA200), 0 = off
    max_daily_loss: float = 50.0  # stop opening new ATR Channel trades for the rest of the day, 0 = off
    max_spread: float = 0.0
    trade: TradeCfg = TradeCfg(sl_distance=0.0, tp_distance=15.0, magic=260603, comment="atr_channel")


class WebCfg(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8000
    chart_bars: int = 5000
    replay_bars: int = 30000  # history loaded for the web bar replay (~15 months of M15)
    stats_bars: int = 26000   # bars simulated at startup for the backtest table (~1 year of M15)

    @property
    def shown_bars(self) -> int:
        """Bars on the live chart: the whole backtest year, so the table and the chart match."""
        return max(self.chart_bars, self.stats_bars)
    history_limit: int = 50
    tick_throttle_ms: int = 250


class StorageCfg(BaseModel):
    db_path: str = "data/trades.db"
    log_dir: str = "logs"
    log_backup_days: int = 30


class ReconnectCfg(BaseModel):
    base_delay_sec: float = 2
    max_delay_sec: float = 60
    tick_none_threshold: int = 20


class TelegramCfg(BaseModel):
    enabled: bool = True
    notify_connection: bool = True


class Secrets(BaseModel):
    login: int | None = None
    password: str = ""
    server: str = ""
    path: str = ""
    web_token: str = ""
    telegram_token: str = ""
    telegram_chat_id: str = ""


class Config(BaseModel):
    symbol: str = "XAUUSDm"
    timeframe: str = "M15"
    warmup_bars: int = 5000
    poll_interval_ms: int = 100
    dry_run: bool = True
    allow_real_account: bool = False
    trade: TradeCfg = TradeCfg()  # defaults for tools/tests; each indicator has its own trade section
    po3: Po3Cfg = Po3Cfg()
    atr_channel: AtrChannelCfg = AtrChannelCfg()
    trendlines: TrendlinesCfg = TrendlinesCfg()
    enabled: dict[str, bool] = {"trendlines": False, "po3": False, "atr_channel": False}
    web: WebCfg = WebCfg()
    storage: StorageCfg = StorageCfg()
    reconnect: ReconnectCfg = ReconnectCfg()
    telegram: TelegramCfg = TelegramCfg()
    secrets: Secrets = Secrets()

    @property
    def tf_seconds(self) -> int:
        return TIMEFRAME_SECONDS[self.timeframe]

    def public(self) -> dict:
        return self.model_dump(exclude={"secrets"})


def _bool(v: str | None, default: bool) -> bool:
    if v is None or v.strip() == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def load_config(path: str | Path | None = None) -> Config:
    load_dotenv(ROOT / ".env")
    p = Path(path) if path else ROOT / "config.yaml"
    data = yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}
    cfg = Config(**(data or {}))
    if cfg.timeframe not in TIMEFRAME_SECONDS:
        raise ValueError(f"Unsupported timeframe {cfg.timeframe}")
    login = os.getenv("MT5_LOGIN", "").strip()
    cfg.secrets = Secrets(
        login=int(login) if login else None,
        password=os.getenv("MT5_PASSWORD", ""),
        server=os.getenv("MT5_SERVER", ""),
        path=os.getenv("MT5_PATH", ""),
        web_token=os.getenv("WEB_TOKEN", ""),
        telegram_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", ""),
    )
    cfg.dry_run = _bool(os.getenv("DRY_RUN"), True)
    for rel in (cfg.storage.log_dir, Path(cfg.storage.db_path).parent):
        (ROOT / rel).mkdir(parents=True, exist_ok=True)
    return cfg
