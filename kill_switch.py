from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class KillSwitchState:
    active: bool
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"active": self.active, "reasons": list(self.reasons), "warnings": list(self.warnings)}


def evaluate_kill_switch(
    *,
    config_dir: str | Path = "config",
    daily_pnl_usdc: float = 0.0,
    daily_loss_limit_usdc: float | None = None,
    rejected_or_failed_orders: int = 0,
    max_rejected_or_failed_orders: int = 3,
    api_error_count: int = 0,
    max_api_error_count: int = 3,
    market_data_fresh: bool = True,
    state_consistent: bool = True,
    open_count: int = 0,
    pending_count: int = 0,
    max_open_pending: int = 2,
) -> KillSwitchState:
    reasons: list[str] = []
    config_path = Path(config_dir)
    if (config_path / "KILL_SWITCH_ON").exists():
        reasons.append("KILL_SWITCH_FILE_PRESENT")
    if daily_loss_limit_usdc is not None and daily_pnl_usdc <= -abs(daily_loss_limit_usdc):
        reasons.append("DAILY_LOSS_LIMIT_REACHED")
    if rejected_or_failed_orders >= max_rejected_or_failed_orders:
        reasons.append("TOO_MANY_REJECTED_OR_FAILED_ORDERS")
    if api_error_count >= max_api_error_count:
        reasons.append("API_ERROR_SERIES")
    if not market_data_fresh:
        reasons.append("MARKET_DATA_STALE")
    if not state_consistent:
        reasons.append("PAPER_LIVE_STATE_INCONSISTENT")
    if open_count + pending_count > max_open_pending:
        reasons.append("OPEN_PENDING_LIMIT_TOO_HIGH")
    warnings = [] if reasons else ["KILL_SWITCH_CLEAR"]
    return KillSwitchState(active=bool(reasons), reasons=reasons, warnings=warnings)
