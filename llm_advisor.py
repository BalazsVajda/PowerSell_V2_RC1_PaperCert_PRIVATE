from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping


LLM_DECISIONS = {
    "NO_TRADE",
    "WATCH",
    "SHADOW_ONLY",
    "PAPER_REVIEW",
    "HUMAN_CONFIRM_REQUIRED",
}

DEFAULT_LLM_LOG_DIR = Path("logs") / "llm_advisor"


def _bool_from_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, str(default)).strip().lower()
    return raw in ("1", "true", "yes", "y", "on")


def llm_advisor_output(
    llm_decision: str,
    confidence: float,
    market_comment: str = "",
    risk_warning: str = "",
    what_would_i_wait_for: str = "",
) -> dict[str, Any]:
    if llm_decision not in LLM_DECISIONS:
        llm_decision = "NO_TRADE"
    return {
        "llm_decision": llm_decision,
        "confidence": max(0.0, min(1.0, float(confidence))),
        "market_comment": market_comment,
        "risk_warning": risk_warning,
        "what_would_i_wait_for": what_would_i_wait_for,
        "can_live_execute": False,
    }


class LLMAdvisor:
    """Optional OpenAI-backed market reviewer with no order or paper-broker rights."""

    def __init__(
        self,
        *,
        enabled: bool | None = None,
        api_key: str | None = None,
        model: str | None = None,
        log_dir: str | Path = DEFAULT_LLM_LOG_DIR,
    ):
        self.enabled = _bool_from_env("LLM_ADVISOR_ENABLED", False) if enabled is None else bool(enabled)
        self.api_key = api_key if api_key is not None else os.getenv("OPENAI_API_KEY", "")
        self.model = model or os.getenv("LLM_ADVISOR_MODEL", "gpt-4.1-mini")
        self.log_dir = Path(log_dir)

    def is_available(self) -> bool:
        return bool(self.enabled and self.api_key)

    def advise_if_needed(
        self,
        payload: Mapping[str, Any],
        *,
        has_shadow_trade: bool = False,
        has_serious_candidate: bool = False,
        rule_based_decision: str = "",
    ) -> dict[str, Any] | None:
        should_run = (
            has_shadow_trade
            or has_serious_candidate
            or rule_based_decision == "HUMAN_CONFIRM_REQUIRED"
        )
        if not should_run:
            return None

        if not self.enabled:
            print("LLM Advisor kikapcsolva")
            return self._off_result(payload, "LLM_ADVISOR_ENABLED=false")
        if not self.api_key:
            print("LLM Advisor kikapcsolva")
            return self._off_result(payload, "OPENAI_API_KEY hianyzik")

        result = self._call_openai(payload)
        self.write_log(payload, result)
        return result

    def write_log(self, payload: Mapping[str, Any], result: Mapping[str, Any]) -> Path:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        timestamp = str(payload.get("timestamp_hu") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        date_prefix = timestamp[:10] if len(timestamp) >= 10 else datetime.now().strftime("%Y-%m-%d")
        log_path = self.log_dir / f"{date_prefix}_llm_advisor.jsonl"
        record = {
            "logged_at": datetime.now().isoformat(timespec="seconds"),
            "input": dict(payload),
            "llm_advisor": dict(result, can_live_execute=False),
        }
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True, default=str) + "\n")
        return log_path

    def _off_result(self, payload: Mapping[str, Any], reason: str) -> dict[str, Any]:
        result = llm_advisor_output(
            "WATCH",
            0.0,
            "LLM Advisor kikapcsolva, RuleBasedSupervisor V1.5 mod aktiv.",
            reason,
            "Varj RuleBasedSupervisor jelzesre vagy emberi ellenorzesre.",
        )
        self.write_log(payload, result)
        return result

    def _call_openai(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        try:
            from openai import OpenAI
        except ImportError:
            return llm_advisor_output(
                "WATCH",
                0.0,
                "OpenAI SDK nincs telepitve, LLM elemzes kihagyva.",
                "Nincs order jog, RuleBasedSupervisor marad aktiv.",
                "Telepitsd az openai csomagot, ha LLM elemzest akarsz.",
            )

        try:
            client = OpenAI(api_key=self.api_key)
            response = client.responses.create(
                model=self.model,
                input=[
                    {
                        "role": "system",
                        "content": (
                            "You are PowerSell LLMAdvisor. You may only provide risk review. "
                            "Never place orders, never call brokers, never modify paper equity. "
                            "Return only JSON with can_live_execute=false."
                        ),
                    },
                    {
                        "role": "user",
                        "content": json.dumps(dict(payload), ensure_ascii=False, sort_keys=True),
                    },
                ],
            )
            text = getattr(response, "output_text", "") or ""
            parsed = json.loads(text)
        except Exception as exc:
            return llm_advisor_output(
                "WATCH",
                0.0,
                "LLM elemzes nem elerheto.",
                f"OpenAI hivas sikertelen vagy nem JSON valaszt adott: {exc}",
                "RuleBasedSupervisor V1.5 dontes marad ervenyben.",
            )

        return llm_advisor_output(
            str(parsed.get("llm_decision", "WATCH")),
            float(parsed.get("confidence", 0.0)),
            str(parsed.get("market_comment", "")),
            str(parsed.get("risk_warning", "")),
            str(parsed.get("what_would_i_wait_for", "")),
        )
