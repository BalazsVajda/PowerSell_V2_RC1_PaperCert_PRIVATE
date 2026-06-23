from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from config import SETTINGS
from fee_slippage import estimate_rr_after_fee_slippage
from kill_switch import KillSwitchState, evaluate_kill_switch
from market_data_guard import MarketDataFreshness
from models import TradeSetup
from safe_log_writer import LogWriteResult, safe_append_jsonl
from time_utils import today_budapest, ts_budapest

REQUIRED_LIVE_ARM_PHRASE = "I understand PowerSell live trading risk and manually arm live execution"


@dataclass(frozen=True)
class LiveReadinessResult:
    live_ready: bool = False
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    can_place_live_order: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "live_ready": self.live_ready,
            "reasons": list(self.reasons),
            "warnings": list(self.warnings),
            "can_place_live_order": False,
        }


def check_live_readiness(
    *,
    settings: Any = SETTINGS,
    config_dir: str | Path = "config",
    setup: TradeSetup | None = None,
    position_size: Any = None,
    rule_based_decision: str = "NO_TRADE",
    llm_allows: bool = True,
    daily_stop: bool = False,
    emergency_stop: bool = False,
    open_count: int = 0,
    pending_count: int = 0,
    data_freshness: MarketDataFreshness | dict[str, Any] | None = None,
    exchange_filter_result: Any = None,
    kill_switch_state: KillSwitchState | None = None,
) -> LiveReadinessResult:
    reasons: list[str] = []
    warnings: list[str] = []
    config_path = Path(config_dir)
    mode = str(getattr(settings, "trading_mode", "PAPER")).upper().replace("-", "_")

    if not bool(getattr(settings, "enable_execution", False)):
        reasons.append("EXECUTION_FALSE")
    if mode != "LIVE":
        reasons.append("TRADING_MODE_NOT_LIVE")
    if not bool(getattr(settings, "live_trading_enabled", False)):
        reasons.append("LIVE_TRADING_ENABLED_FALSE")
    if str(getattr(settings, "live_arm_phrase", "")) != REQUIRED_LIVE_ARM_PHRASE:
        reasons.append("LIVE_ARM_PHRASE_INVALID")
    if not (config_path / "LIVE_ARMED.ok").exists():
        reasons.append("LIVE_ARMED_FILE_MISSING")
    if rule_based_decision == "NO_TRADE":
        reasons.append("RULE_BASED_SUPERVISOR_NO_TRADE")
    if not llm_allows:
        reasons.append("LLM_ADVISOR_BLOCKED")

    if setup is None:
        reasons.extend(["ENTRY_MISSING", "SL_MISSING", "TP_MISSING", "RR_AFTER_FEE_SLIPPAGE_MISSING"])
    else:
        _validate_protected_exit(setup, reasons)
        rr_estimate = estimate_rr_after_fee_slippage(setup)
        warnings.extend(rr_estimate.warnings)
        if rr_estimate.rr_after_fee_slippage < 2.0:
            reasons.append("RR_AFTER_FEE_SLIPPAGE_LOW")
    if position_size is None:
        reasons.append("POSITION_SIZE_MISSING")

    if daily_stop:
        reasons.append("DAILY_STOP_ACTIVE")
    kill_switch_state = kill_switch_state or evaluate_kill_switch(config_dir=config_path)
    if emergency_stop or kill_switch_state.active:
        reasons.append("EMERGENCY_STOP_ACTIVE")
        warnings.extend(kill_switch_state.reasons)
    if open_count or pending_count:
        reasons.append("OPEN_OR_PENDING_CONFLICT")
    if data_freshness is not None:
        fresh = data_freshness.get("fresh", False) if isinstance(data_freshness, dict) else data_freshness.fresh
        if not fresh:
            reasons.append("MARKET_DATA_NOT_FRESH")
    else:
        warnings.append("MARKET_DATA_FRESHNESS_NOT_PROVIDED")
    if exchange_filter_result is not None:
        valid = exchange_filter_result.get("valid", False) if isinstance(exchange_filter_result, dict) else exchange_filter_result.valid
        if not valid:
            reasons.append("EXCHANGE_FILTER_VALIDATION_FAILED")
    else:
        warnings.append("EXCHANGE_FILTER_VALIDATION_NOT_PROVIDED")

    return LiveReadinessResult(live_ready=not reasons, reasons=sorted(set(reasons)), warnings=warnings, can_place_live_order=False)


def log_live_readiness_report(
    result: LiveReadinessResult,
    *,
    log_dir: str | Path = "logs",
    trading_mode: str = "PAPER",
    execution_enabled: bool = False,
    open_count: int = 0,
    pending_count: int = 0,
    equity: float | None = None,
    kill_switch_state: Any = None,
    data_freshness: Any = None,
    exchange_filter_result: Any = None,
) -> LogWriteResult:
    out_dir = Path(log_dir) / "live_readiness"
    path = out_dir / f"{today_budapest()}_live_readiness.jsonl"
    row = {
        "timestamp_budapest": ts_budapest(),
        "trading_mode": trading_mode,
        "execution_enabled": execution_enabled,
        "live_ready": result.live_ready,
        "can_place_live_order": False,
        "reasons": result.reasons,
        "warnings": result.warnings,
        "open": open_count,
        "pending": pending_count,
        "equity": equity,
        "kill_switch_state": _to_jsonable(kill_switch_state),
        "data_freshness": _to_jsonable(data_freshness),
        "exchange_filter_result": _to_jsonable(exchange_filter_result),
    }
    return safe_append_jsonl(path, row)


def _validate_protected_exit(setup: TradeSetup, reasons: list[str]) -> None:
    if setup.entry_mid() <= 0:
        reasons.append("ENTRY_MISSING")
    if setup.sl <= 0:
        reasons.append("SL_MISSING")
    if setup.tp1 <= 0:
        reasons.append("TP1_MISSING")
    if setup.tp2 <= 0:
        reasons.append("TP2_OR_EXIT_PLAN_MISSING")
    if setup.rr < 2.0:
        reasons.append("RR_LOW")


def _to_jsonable(value: Any) -> Any:
    if value is None:
        return None
    if hasattr(value, "to_dict"):
        return value.to_dict()
    if isinstance(value, dict):
        return value
    return str(value)
