from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


DECISIONS = {
    "NO_TRADE",
    "WATCH",
    "SHADOW_ONLY",
    "PAPER_ALLOWED",
    "HUMAN_CONFIRM_REQUIRED",
}

REQUIRED_INPUT_FIELDS = (
    "timestamp_hu",
    "cycle",
    "symbol",
    "market",
    "side",
    "trend_5m",
    "trend_15m",
    "reject_reason",
    "shadow_reason",
    "entry",
    "sl",
    "tp1",
    "tp2",
    "rr",
    "paper_equity",
    "open_positions",
    "pending_positions",
)


@dataclass(frozen=True)
class SupervisorInput:
    timestamp_hu: str
    cycle: int
    symbol: str
    market: str
    side: str
    trend_5m: str
    trend_15m: str
    reject_reason: str
    shadow_reason: str
    entry: float | None
    sl: float | None
    tp1: float | None
    tp2: float | None
    rr: float | None
    paper_equity: float | None
    open_positions: int
    pending_positions: int


def _optional_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    return float(value)


def _int_value(value: Any) -> int:
    if value in (None, ""):
        return 0
    return int(value)


def build_supervisor_input(payload: Mapping[str, Any]) -> SupervisorInput:
    missing = [field for field in REQUIRED_INPUT_FIELDS if field not in payload]
    if missing:
        raise ValueError(f"Missing supervisor input fields: {', '.join(missing)}")

    return SupervisorInput(
        timestamp_hu=str(payload["timestamp_hu"]),
        cycle=_int_value(payload["cycle"]),
        symbol=str(payload["symbol"]).upper(),
        market=str(payload["market"]).upper(),
        side=str(payload["side"]).upper(),
        trend_5m=str(payload["trend_5m"]).upper(),
        trend_15m=str(payload["trend_15m"]).upper(),
        reject_reason=str(payload["reject_reason"] or ""),
        shadow_reason=str(payload["shadow_reason"] or ""),
        entry=_optional_float(payload["entry"]),
        sl=_optional_float(payload["sl"]),
        tp1=_optional_float(payload["tp1"]),
        tp2=_optional_float(payload["tp2"]),
        rr=_optional_float(payload["rr"]),
        paper_equity=_optional_float(payload["paper_equity"]),
        open_positions=_int_value(payload["open_positions"]),
        pending_positions=_int_value(payload["pending_positions"]),
    )


def supervisor_decision(
    decision: str,
    confidence: float,
    reason: str,
    risk_warning: str = "",
    required_human_action: str = "",
) -> dict[str, Any]:
    if decision not in DECISIONS:
        raise ValueError(f"Invalid supervisor decision: {decision}")

    return {
        "decision": decision,
        "confidence": max(0.0, min(1.0, float(confidence))),
        "reason": reason,
        "risk_warning": risk_warning,
        "required_human_action": required_human_action,
        "can_live_execute": False,
    }
