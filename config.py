from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Tuple

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")
load_dotenv()
DATA_ROOT = Path(os.getenv("POWERSELL_DATA_DIR", "C:/PowerSellDataV2")).expanduser()


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, str(default)).strip().lower()
    return raw in ("1", "true", "yes", "y", "on")


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)).replace(",", "."))
    except (AttributeError, TypeError, ValueError):
        return default


def _int(name: str, default: int) -> int:
    try:
        return int(float(os.getenv(name, str(default)).replace(",", ".")))
    except (AttributeError, TypeError, ValueError):
        return default


def _symbols() -> Tuple[str, ...]:
    raw = os.getenv("SYMBOLS", "BTCUSDC,ETHUSDC,SOLUSDC,BNBUSDC,XRPUSDC,ADAUSDC,LINKUSDC,AVAXUSDC")
    symbols: list[str] = []
    for part in raw.split(","):
        symbol = part.strip().replace("/", "").upper()
        if symbol:
            symbols.append(symbol)
    return tuple(dict.fromkeys(symbols))


def _quick_scalp_symbols() -> Tuple[str, ...]:
    raw = os.getenv("QUICK_SCALP_SYMBOLS", "BTCUSDC,ETHUSDC,SOLUSDC,XRPUSDC")
    symbols: list[str] = []
    for part in raw.split(","):
        symbol = part.strip().replace("/", "").upper()
        if symbol:
            symbols.append(symbol)
    return tuple(dict.fromkeys(symbols))


def _path(name: str, default: str) -> Path:
    raw = Path(os.getenv(name, default))
    if raw.is_absolute():
        return raw
    return PROJECT_ROOT / raw


def _data_path(name: str, default: str) -> Path:
    raw = Path(os.getenv(name, default))
    if raw.is_absolute():
        return raw
    return DATA_ROOT / raw


@dataclass(frozen=True)
class Settings:
    version: str = "2.0.0-multi-strategy-paper-only"

    dry_run: bool = _bool("DRY_RUN", True)
    enable_execution: bool = False
    trading_mode: str = "PAPER"
    live_trading_enabled: bool = False
    live_arm_phrase: str = os.getenv("LIVE_ARM_PHRASE", "")
    enable_scanner: bool = _bool("ENABLE_SCANNER", True)
    enable_paper_trade: bool = _bool("ENABLE_PAPER_TRADE", True)
    offline_mode: bool = _bool("OFFLINE_MODE", False)
    llm_advisor_enabled: bool = _bool("LLM_ADVISOR_ENABLED", False)
    llm_advisor_model: str = os.getenv("LLM_ADVISOR_MODEL", "gpt-4.1-mini")

    enable_spot: bool = _bool("ENABLE_SPOT", True)
    enable_futures: bool = _bool("ENABLE_FUTURES", True)

    paper_total_equity_usdc: float = _float("PAPER_TOTAL_EQUITY_USDC", 700.0)
    paper_spot_equity_usdc: float = _float("PAPER_SPOT_EQUITY_USDC", 350.0)
    paper_futures_equity_usdc: float = _float("PAPER_FUTURES_EQUITY_USDC", 350.0)

    max_daily_loss_pct: float = _float("MAX_DAILY_LOSS_PCT", 3.0)
    max_risk_per_trade_pct: float = _float("MAX_RISK_PER_TRADE_PCT", 1.0)
    max_leverage: int = _int("MAX_LEVERAGE", 5)
    simulated_futures_leverage: int = _int("SIMULATED_FUTURES_LEVERAGE", 2)
    max_active_positions: int = _int("MAX_ACTIVE_POSITIONS", 2)
    min_rr: float = _float("MIN_RR", 2.0)
    min_notional_usdc: float = _float("MIN_NOTIONAL_USDC", 10.0)
    max_spot_notional_per_trade_usdc: float = _float("MAX_SPOT_NOTIONAL_PER_TRADE_USDC", 150.0)
    max_futures_margin_per_trade_usdc: float = _float("MAX_FUTURES_MARGIN_PER_TRADE_USDC", 100.0)
    min_sl_distance_pct: float = _float("MIN_SL_DISTANCE_PCT", 0.05)
    max_sl_distance_pct: float = _float("MAX_SL_DISTANCE_PCT", 5.0)
    fee_rate: float = _float("FEE_RATE", 0.0004)
    slippage_rate: float = _float("SLIPPAGE_RATE", 0.0002)

    symbols: Tuple[str, ...] = _symbols()
    max_symbols: int = _int("MAX_SYMBOLS", 8)
    quick_scalp_enabled: bool = _bool("QUICK_SCALP_ENABLED", False)
    quick_scalp_symbols: Tuple[str, ...] = _quick_scalp_symbols()
    breakout_momentum_enabled: bool = _bool("BREAKOUT_MOMENTUM_ENABLED", False)
    breakout_lookback_candles: int = _int("BREAKOUT_LOOKBACK_CANDLES", 20)
    breakout_volume_multiplier: float = _float("BREAKOUT_VOLUME_MULTIPLIER", 1.5)
    breakout_max_risk_pct: float = _float("BREAKOUT_MAX_RISK_PCT", 0.25)
    breakout_max_notional_pct: float = _float("BREAKOUT_MAX_NOTIONAL_PCT", 0.20)
    breakout_retest_timeout_seconds: int = _int("BREAKOUT_RETEST_TIMEOUT_SECONDS", 300)
    breakout_max_duration_seconds: int = _int("BREAKOUT_MAX_DURATION_SECONDS", 1800)
    breakout_cooldown_seconds: int = _int("BREAKOUT_COOLDOWN_SECONDS", 900)
    breakout_max_open_positions: int = _int("BREAKOUT_MAX_OPEN_POSITIONS", 1)
    primary_interval: str = os.getenv("PRIMARY_INTERVAL", "5m")
    context_interval: str = os.getenv("CONTEXT_INTERVAL", "15m")
    kline_limit: int = _int("KLINE_LIMIT", 300)

    spot_base_url: str = os.getenv("SPOT_BASE_URL", "https://api.binance.com")
    futures_base_url: str = os.getenv("FUTURES_BASE_URL", "https://fapi.binance.com")
    request_timeout_sec: int = _int("REQUEST_TIMEOUT_SEC", 12)

    loop_interval_seconds: int = _int("LOOP_INTERVAL_SECONDS", 60)
    quick_scalp_pending_ttl_seconds: int = _int("QUICK_SCALP_PENDING_TTL_SECONDS", 900)
    normal_pending_ttl_seconds: int = _int("NORMAL_PENDING_TTL_SECONDS", 86400)

    data_dir: Path = DATA_ROOT
    log_dir: Path = _data_path("LOG_DIR", "logs")
    paper_state_path: Path = _data_path("PAPER_STATE_PATH", "state/paper_state.json")
    runtime_dir: Path = _data_path("POWERSELL_RUNTIME_DIR", "runtime")

    def __post_init__(self) -> None:
        if self.paper_total_equity_usdc <= 0:
            raise ValueError("PAPER_TOTAL_EQUITY_USDC pozitív kell legyen")
        if self.max_leverage > 5:
            raise ValueError("PowerSell V1 max leverage: 5x")
        if self.trading_mode not in ("PAPER", "SHADOW", "TESTNET", "LIVE_DRY_RUN", "LIVE"):
            raise ValueError(f"TRADING_MODE invalid: {self.trading_mode}")

    @property
    def daily_loss_limit_usdc(self) -> float:
        return self.paper_total_equity_usdc * self.max_daily_loss_pct / 100.0

    @property
    def trade_risk_limit_usdc(self) -> float:
        return self.paper_total_equity_usdc * self.max_risk_per_trade_pct / 100.0

    def snapshot(self) -> dict:
        return {
            "version": self.version,
            "dry_run": self.dry_run,
            "enable_execution": self.enable_execution,
            "trading_mode": self.trading_mode,
            "live_trading_enabled": self.live_trading_enabled,
            "can_live_execute": False,
            "enable_scanner": self.enable_scanner,
            "enable_paper_trade": self.enable_paper_trade,
            "offline_mode": self.offline_mode,
            "llm_advisor_enabled": self.llm_advisor_enabled,
            "llm_advisor_model": self.llm_advisor_model,
            "enable_spot": self.enable_spot,
            "enable_futures": self.enable_futures,
            "paper_total_equity_usdc": self.paper_total_equity_usdc,
            "paper_spot_equity_usdc": self.paper_spot_equity_usdc,
            "paper_futures_equity_usdc": self.paper_futures_equity_usdc,
            "max_daily_loss_pct": self.max_daily_loss_pct,
            "daily_loss_limit_usdc": self.daily_loss_limit_usdc,
            "max_risk_per_trade_pct": self.max_risk_per_trade_pct,
            "trade_risk_limit_usdc": self.trade_risk_limit_usdc,
            "max_leverage": self.max_leverage,
            "simulated_futures_leverage": self.simulated_futures_leverage,
            "max_active_positions": self.max_active_positions,
            "min_rr": self.min_rr,
            "symbols": list(self.symbols),
            "max_symbols": self.max_symbols,
            "quick_scalp_enabled": self.quick_scalp_enabled,
            "quick_scalp_symbols": list(self.quick_scalp_symbols),
            "breakout_momentum_enabled": self.breakout_momentum_enabled,
            "breakout_lookback_candles": self.breakout_lookback_candles,
            "breakout_volume_multiplier": self.breakout_volume_multiplier,
            "breakout_max_risk_pct": self.breakout_max_risk_pct,
            "breakout_max_notional_pct": self.breakout_max_notional_pct,
            "breakout_retest_timeout_seconds": self.breakout_retest_timeout_seconds,
            "breakout_max_duration_seconds": self.breakout_max_duration_seconds,
            "breakout_cooldown_seconds": self.breakout_cooldown_seconds,
            "breakout_max_open_positions": self.breakout_max_open_positions,
            "primary_interval": self.primary_interval,
            "context_interval": self.context_interval,
            "log_dir": str(self.log_dir),
            "paper_state_path": str(self.paper_state_path),
            "runtime_dir": str(self.runtime_dir),
            "data_dir": str(self.data_dir),
            "loop_interval_seconds": self.loop_interval_seconds,
            "quick_scalp_pending_ttl_seconds": self.quick_scalp_pending_ttl_seconds,
            "normal_pending_ttl_seconds": self.normal_pending_ttl_seconds,
        }


SETTINGS = Settings()
