from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from ai_supervisor_schema import SupervisorInput, build_supervisor_input, supervisor_decision


DEFAULT_LOG_DIR = Path("logs") / "ai_supervisor"


class RuleBasedSupervisor:
    """RuleBasedSupervisor V1.5: deterministic safety gate, no execution rights."""

    version = "RuleBasedSupervisor V1.5"

    def evaluate(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        return evaluate_ai_supervisor(payload)

    def evaluate_and_log(
        self,
        payload: Mapping[str, Any],
        log_dir: str | Path = DEFAULT_LOG_DIR,
    ) -> dict[str, Any]:
        return evaluate_and_log_ai_supervisor(payload, log_dir=log_dir)


def evaluate_ai_supervisor(payload: Mapping[str, Any]) -> dict[str, Any]:
    try:
        data = build_supervisor_input(payload)
    except (TypeError, ValueError) as exc:
        return supervisor_decision(
            "NO_TRADE",
            0.0,
            f"Hibas vagy hianyos supervisor input: {exc}",
            "Input validacio sikertelen, kereskedes tiltva.",
            "Ellenorizd a supervisor input mezoket.",
        )

    decision = _decide(data)
    decision["can_live_execute"] = False
    return decision


def evaluate_and_log_ai_supervisor(
    payload: Mapping[str, Any],
    log_dir: str | Path = DEFAULT_LOG_DIR,
) -> dict[str, Any]:
    decision = evaluate_ai_supervisor(payload)
    write_ai_supervisor_log(payload, decision, log_dir)
    return decision


def write_ai_supervisor_log(
    payload: Mapping[str, Any],
    decision: Mapping[str, Any],
    log_dir: str | Path = DEFAULT_LOG_DIR,
) -> Path:
    target_dir = Path(log_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    timestamp = str(payload.get("timestamp_hu") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    date_prefix = timestamp[:10] if len(timestamp) >= 10 else datetime.now().strftime("%Y-%m-%d")
    log_path = target_dir / f"{date_prefix}_ai_supervisor_decisions.jsonl"

    record = {
        "logged_at": datetime.now().isoformat(timespec="seconds"),
        "input": dict(payload),
        "decision": dict(decision, can_live_execute=False),
    }
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")

    return log_path


def print_ai_supervisor_console(decision: Mapping[str, Any]) -> None:
    print("RULE BASED SUPERVISOR V1.5:")
    print(f"- decision: {decision.get('decision', 'NO_TRADE')}")
    print(f"- confidence: {float(decision.get('confidence', 0.0)):.2f}")
    print(f"- reason: {decision.get('reason', '')}")
    print("- can_live_execute: false")


def _decide(data: SupervisorInput) -> dict[str, Any]:
    if data.reject_reason:
        return supervisor_decision(
            "NO_TRADE",
            0.92,
            data.reject_reason,
            "A strategia reject okot adott, belepes tiltva.",
            "",
        )

    if data.shadow_reason:
        return supervisor_decision(
            "SHADOW_ONLY",
            0.72,
            data.shadow_reason,
            "Csak shadow minosites engedett, paper/live belepes tiltva.",
            "",
        )

    if data.trend_5m and data.trend_15m and data.trend_5m != data.trend_15m:
        return supervisor_decision(
            "SHADOW_ONLY",
            0.72,
            "5m es 15m trend nem egyezik, ezert nincs paper/live belepo",
            "Trend konfliktus miatt csak shadow megfigyeles engedett.",
            "",
        )

    if data.rr is None or data.rr <= 0:
        return supervisor_decision(
            "NO_TRADE",
            0.85,
            "Ervenytelen vagy hianyzo RR, belepes tiltva",
            "Kockazat/hozam arany nem ellenorizheto.",
            "Ellenorizd az entry, SL es TP szinteket.",
        )

    if data.rr < 1.5:
        return supervisor_decision(
            "WATCH",
            0.68,
            "RR alacsony, csak megfigyeles javasolt",
            "A hozam/kockazat arany nem eleg eros paper belepeshez.",
            "",
        )

    if data.paper_equity is None or data.paper_equity <= 0:
        return supervisor_decision(
            "NO_TRADE",
            0.9,
            "Paper equity ervenytelen, paper belepes tiltva",
            "A paper szamla allapota nem biztonsagosan ellenorizheto.",
            "Ellenorizd a paper broker allapotat.",
        )

    if data.open_positions + data.pending_positions >= 3:
        return supervisor_decision(
            "HUMAN_CONFIRM_REQUIRED",
            0.74,
            "Magas pozicio terheles, emberi jovahagyas szukseges",
            "Tobb nyitott vagy fuggoben levo pozicio noveli a portfolio kockazatot.",
            "Hagyd jova vagy utasitsd el a paper jelzest.",
        )

    return supervisor_decision(
        "PAPER_ALLOWED",
        0.81,
        "Trend es RR megfelel a paper minositeshez",
        "Live execution tovabbra is tiltva ebben a verzioban.",
        "",
    )
