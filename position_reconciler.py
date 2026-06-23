from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ReconciliationResult:
    consistent: bool
    decision: str
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    kill_switch_recommended: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "consistent": self.consistent,
            "decision": self.decision,
            "reasons": list(self.reasons),
            "warnings": list(self.warnings),
            "kill_switch_recommended": self.kill_switch_recommended,
        }


def reconcile_positions(
    *,
    internal_state: dict[str, Any] | None,
    exchange_open_orders: list[dict[str, Any]] | None = None,
    exchange_positions: list[dict[str, Any]] | None = None,
    require_exchange: bool = False,
) -> ReconciliationResult:
    reasons: list[str] = []
    warnings: list[str] = []
    internal_state = internal_state or {}
    internal_pending = internal_state.get("pending_orders", [])
    internal_open = internal_state.get("open_positions", [])
    if require_exchange and exchange_open_orders is None:
        reasons.append("EXCHANGE_OPEN_ORDERS_MISSING")
    if require_exchange and exchange_positions is None:
        reasons.append("EXCHANGE_POSITIONS_MISSING")
    if exchange_open_orders is not None and len(internal_pending) != len(exchange_open_orders):
        reasons.append("PENDING_ORDER_COUNT_MISMATCH")
    if exchange_positions is not None and len(internal_open) != len(exchange_positions):
        reasons.append("OPEN_POSITION_COUNT_MISMATCH")
    internal_symbols = sorted((p.get("symbol"), p.get("market"), p.get("direction")) for p in internal_open)
    exchange_symbols = sorted((p.get("symbol"), p.get("market"), p.get("direction")) for p in (exchange_positions or []))
    if exchange_positions is not None and internal_symbols != exchange_symbols:
        reasons.append("OPEN_POSITION_IDENTITY_MISMATCH")
    if not reasons:
        warnings.append("RECONCILIATION_OK")
    return ReconciliationResult(not reasons, "OK" if not reasons else "NO_TRADE", reasons, warnings, bool(reasons))
