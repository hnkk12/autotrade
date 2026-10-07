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


class IndicatorCfg(BaseModel):
    envelope_len: int = 55
    multiplier: float = 4.0
    trap_window: int = 10
    signal_gap: int = 10
    rsi_len: int = 20
    stop_mult: float = 0.5
    max_bars: int = 5000


class TradeCfg(BaseModel):
    lot: float = 0.01
    sl_distance: float = 15.0
    tp_distance: float = 15.0
    deviation: int = 20
    magic: int = 260601
    comment: str = "reversal_trap"
    max_signal_age_sec: int = 120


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


class RiskCfg(BaseModel):
    max_open_positions: int = 3
    block_same_direction: bool = False
    max_spread: float = 0.5
    cooldown_bars: int = 0
    sl_cooldown_bars: int = 20
    trend_filter_bars: int = 20
    trend_filter_atr: float = 1.0
    max_daily_loss: float = 50.0


class WebCfg(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8000
    chart_bars: int = 5000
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
    indicator: IndicatorCfg = IndicatorCfg()
    trade: TradeCfg = TradeCfg()
    po3: Po3Cfg = Po3Cfg()
    enabled: dict[str, bool] = {"reversal_trap": True, "po3": False}
    risk: RiskCfg = RiskCfg()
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
