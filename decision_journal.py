from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

from decision_quality import DECISION_QUALITY_FIELDS, NUMERIC_QUALITY_FIELDS
from safe_log_writer import safe_append_jsonl
from time_utils import today_budapest, ts_budapest

REQUIRED_DECISION_FIELDS = [
    "decision_id",
    "timestamp_hu",
    "cycle",
    "symbol",
    "market",
    "side",
    "strategy_name",
    "strategy_version",
    "market_regime",
    "source",
    "source_timestamp",
    "source_freshness_seconds",
    "market_data_source",
    "confidence",
    "risk_level",
    "risk_reasons",
    "loose_reason",
    "strict_would_reject",
    "strict_reject_reason",
    "loose_rules_applied",
    "hard_rule_result",
    "final_action",
    "execution_status",
    "entry",
    "sl",
    "tp1",
    "tp2",
    "rr_raw",
    "rr_after_fee_slippage",
    "invalidation",
    "next_check_at",
    "next_check_condition",
    "outcome",
    "notes",
    *DECISION_QUALITY_FIELDS,
]


class DecisionJournal:
    def __init__(self, log_dir: str | Path) -> None:
        self.base_dir = Path(log_dir) / "decision_journal"
        self.path = self.base_dir / f"{today_budapest()}_decisions.jsonl"

    def log(self, event_type: str, payload: dict[str, Any]) -> Path:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        row = canonical_decision_record(event_type, payload)
        safe_append_jsonl(self.path, row)
        return self.path


def canonical_decision_record(event_type: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = dict(payload or {})
    candidate = payload.get("candidate") if isinstance(payload.get("candidate"), dict) else {}
    candidate_metadata = candidate.get("metadata") if isinstance(candidate.get("metadata"), dict) else {}
    payload_metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    candidate_metadata = {**candidate_metadata, **payload_metadata}
    position_size = payload.get("position_size") if isinstance(payload.get("position_size"), dict) else {}
    order = payload.get("paper_order") if isinstance(payload.get("paper_order"), dict) else {}
    risk_decision = payload.get("risk_decision") if isinstance(payload.get("risk_decision"), dict) else {}
    risk_reasons = payload.get("risk_reasons")
    if risk_reasons is None:
        reason = payload.get("reason") or risk_decision.get("reason") or payload.get("notes") or ""
        risk_reasons = [str(reason)] if reason else []

    loose_reason = str(
        payload.get("loose_reason")
        or candidate.get("loose_reason")
        or candidate_metadata.get("loose_reason")
        or ""
    )
    strict_reject_reason = str(
        payload.get("strict_reject_reason")
        or candidate.get("strict_reject_reason")
        or candidate_metadata.get("strict_reject_reason")
        or ""
    )
    strict_would_reject_raw = payload.get("strict_would_reject")
    if strict_would_reject_raw is None:
        strict_would_reject_raw = candidate.get("strict_would_reject")
    if strict_would_reject_raw is None:
        strict_would_reject_raw = candidate_metadata.get("strict_would_reject")
    strict_would_reject = _bool_value(strict_would_reject_raw, default=bool(strict_reject_reason))

    loose_rules_raw = payload.get("loose_rules_applied")
    if loose_rules_raw is None:
        loose_rules_raw = candidate.get("loose_rules_applied")
    if loose_rules_raw is None:
        loose_rules_raw = candidate_metadata.get("loose_rules_applied")
    loose_rules_applied = _string_list(loose_rules_raw)

    final_action = str(payload.get("final_action") or _default_final_action(event_type, payload)).upper()
    hard_rule_result = str(payload.get("hard_rule_result") or ("FAIL" if final_action in {"REJECT", "NO_TRADE"} and risk_reasons else "PASS")).upper()
    if hard_rule_result == "FAIL" and final_action in {"PAPER_PENDING", "PAPER_OPEN"}:
        final_action = "REJECT"

    record = {
        "decision_id": str(payload.get("decision_id") or candidate.get("decision_id") or candidate.get("metadata", {}).get("decision_id") or order.get("decision_id") or f"DR-{uuid4().hex}"),
        "timestamp_hu": str(payload.get("timestamp_hu") or ts_budapest()),
        "cycle": int(payload.get("cycle") if payload.get("cycle") is not None else 0),
        "symbol": str(payload.get("symbol") or candidate.get("symbol") or order.get("symbol") or ""),
        "market": str(payload.get("market") or candidate.get("market") or order.get("market") or ""),
        "side": str(payload.get("side") or candidate.get("side") or candidate.get("direction") or order.get("direction") or ""),
        "strategy_name": str(payload.get("strategy_name") or candidate.get("strategy_name") or candidate.get("strategy") or order.get("strategy") or ""),
        "strategy_version": str(payload.get("strategy_version") or candidate.get("strategy_version") or ""),
        "market_regime": str(payload.get("market_regime") or candidate.get("market_regime") or ""),
        "source": str(payload.get("source") or event_type),
        "source_timestamp": str(payload.get("source_timestamp") or candidate.get("next_check_at") or ""),
        "source_freshness_seconds": _number(payload.get("source_freshness_seconds"), 0),
        "market_data_source": str(payload.get("market_data_source") or candidate.get("market_data_source") or "UNKNOWN"),
        "confidence": _number(payload.get("confidence", candidate.get("confidence")), 0.0),
        "risk_level": str(payload.get("risk_level") or _risk_level(risk_reasons, hard_rule_result)),
        "risk_reasons": list(risk_reasons),
        "loose_reason": loose_reason,
        "strict_would_reject": strict_would_reject,
        "strict_reject_reason": strict_reject_reason,
        "loose_rules_applied": loose_rules_applied,
        "hard_rule_result": hard_rule_result,
        "final_action": final_action,
        "execution_status": str(payload.get("execution_status") or _default_execution_status(final_action)).upper(),
        "entry": _nullable_number(payload.get("entry", order.get("entry", candidate.get("entry", position_size.get("entry_mid"))))),
        "sl": _nullable_number(payload.get("sl", order.get("sl", candidate.get("sl")))),
        "tp1": _nullable_number(payload.get("tp1", order.get("tp1", candidate.get("tp1")))),
        "tp2": _nullable_number(payload.get("tp2", order.get("tp2", candidate.get("tp2")))),
        "rr_raw": _nullable_number(payload.get("rr_raw", order.get("rr_raw", candidate.get("rr_raw")))),
        "rr_after_fee_slippage": _nullable_number(payload.get("rr_after_fee_slippage", order.get("rr_after_fee_slippage", candidate.get("rr_after_fee_slippage")))),
        "invalidation": str(payload.get("invalidation") or order.get("invalidation") or candidate.get("invalidation") or ""),
        "next_check_at": str(payload.get("next_check_at") or candidate.get("next_check_at") or ""),
        "next_check_condition": str(payload.get("next_check_condition") or candidate.get("next_check_condition") or payload.get("reason") or event_type),
        "outcome": str(payload.get("outcome") or ""),
        "notes": str(payload.get("notes") or payload.get("reason") or ""),
        "event_type": event_type,
    }

    for key in DECISION_QUALITY_FIELDS:
        if key == "unique_setup":
            raw_value = payload.get(key)
            if raw_value is None:
                raw_value = candidate.get(key)
            if raw_value is None:
                raw_value = candidate_metadata.get(key)
            record[key] = _bool_value(raw_value, default=False)
            continue
        if key == "indicator_snapshot":
            raw_value = payload.get(key)
            if raw_value is None:
                raw_value = candidate.get(key)
            if raw_value is None:
                raw_value = candidate_metadata.get(key)
            record[key] = raw_value if isinstance(raw_value, dict) else {}
            continue

        raw_value = payload.get(key)
        if raw_value is None:
            raw_value = candidate.get(key)
        if raw_value is None:
            raw_value = candidate_metadata.get(key)

        if key in NUMERIC_QUALITY_FIELDS:
            record[key] = _nullable_number(raw_value)
        else:
            record[key] = str(raw_value or "")

    for key in (
        "volume_ratio",
        "atr_ratio",
        "breakout_level",
        "retest_zone_low",
        "retest_zone_high",
        "current_distance",
        "atr",
        "timeout_started_at",
        "timeout_ends_after_seconds",
        "competing_strategies",
        "winner_strategy",
        "conflict_rule",
        "loser_reasons",
        "trend_15m",
        "trend_5m",
        "ema25_15m",
        "ema99_15m",
        "ema9_5m",
        "ema21_5m",
        "atr_1m",
        "distance_from_ema21_atr",
        "retest_confirmed",
        "gate_result",
        "reject_reason",
    ):
        if key in payload:
            record[key] = payload[key]
        elif key in candidate:
            record[key] = candidate[key]
        elif key in candidate_metadata:
            record[key] = candidate_metadata[key]
    nullable_fields = {
        "entry",
        "sl",
        "tp1",
        "tp2",
        "rr_raw",
        "rr_after_fee_slippage",
        *NUMERIC_QUALITY_FIELDS,
    }
    for field in REQUIRED_DECISION_FIELDS:
        if field == "unique_setup":
            record.setdefault(field, False)
        elif field == "indicator_snapshot":
            record.setdefault(field, {})
        else:
            record.setdefault(field, None if field in nullable_fields else "")
    for key, value in payload.items():
        if key not in record and key not in {"candidate", "position_size", "paper_order", "risk_decision"}:
            record[key] = value
    return record


def _default_final_action(event_type: str, payload: dict[str, Any]) -> str:
    if event_type == "paper_order_placed":
        return "PAPER_PENDING"
    if event_type in {"candidate_risk_accepted", "candidate_accepted"}:
        return "SHADOW"
    if event_type in {"cycle_summary"}:
        return payload.get("final_action", "NO_TRADE")
    return "REJECT"


def _default_execution_status(final_action: str) -> str:
    if final_action in {"PAPER_PENDING", "PAPER_OPEN"}:
        return "PAPER"
    if final_action == "SHADOW":
        return "SHADOW"
    if final_action == "REJECT":
        return "REJECTED"
    return "NOT_EXECUTED"


def _risk_level(reasons: list[Any], hard_rule_result: str) -> str:
    if hard_rule_result == "FAIL":
        return "CRITICAL"
    return "LOW" if not reasons else "MEDIUM"


def _bool_value(value: Any, default: bool = False) -> bool:
    if value is None:
        return bool(default)
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    normalized = str(value).strip().lower()
    if normalized in {"1", "true", "yes", "y", "on"}:
        return True
    if normalized in {"0", "false", "no", "n", "off", ""}:
        return False
    return bool(default)


def _string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    return [text] if text else []


def _number(value: Any, default: float | int) -> float | int:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _nullable_number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
