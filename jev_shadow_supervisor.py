from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping

import requests


JEV_SHADOW_VERSION = "JevShadowSupervisor V0.1"
DEFAULT_ENDPOINT = "https://api.typesafe.ai/v1/systemone"
DEFAULT_MODEL = "jev-latest"
DEFAULT_LOG_DIR = Path("logs") / "jev_shadow"

_STATE_FIELDS = (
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
    "candidate_reason",
)

_ALLOWED_CHOICES = {
    "action": {"REJECT", "WATCH", "PAPER_CANDIDATE", "UNCERTAIN"},
    "setup_quality": {"POOR", "MEDIUM", "STRONG", "UNCERTAIN"},
    "regime_fit": {"BAD", "UNCLEAR", "GOOD"},
    "signal_conflict": {"LOW", "MEDIUM", "HIGH"},
}

_FALLBACK_CHOICES = {
    "action": "UNCERTAIN",
    "setup_quality": "UNCERTAIN",
    "regime_fit": "UNCLEAR",
    "signal_conflict": "HIGH",
}

QUESTIONS = {
    "action": {
        "type": "choice",
        "instructions": (
            "Classify this trading setup for shadow evaluation only. "
            "Do not infer execution permission. Choose the best review action."
        ),
        "criteria": {
            "REJECT": "The setup should be rejected based on the supplied state.",
            "WATCH": "The setup is not strong enough for a paper candidate but is worth monitoring.",
            "PAPER_CANDIDATE": "The setup appears suitable for paper evaluation if deterministic safety rules also allow it.",
            "UNCERTAIN": "The supplied state is insufficient or too ambiguous to classify reliably.",
        },
    },
    "setup_quality": {
        "type": "choice",
        "instructions": "Rate the overall technical quality of the supplied setup state.",
        "criteria": {
            "POOR": "Weak, internally inconsistent, or clearly low-quality setup.",
            "MEDIUM": "Mixed evidence or only moderate setup quality.",
            "STRONG": "Clear, coherent setup with strong supporting evidence in the supplied state.",
            "UNCERTAIN": "Not enough information to assess setup quality.",
        },
    },
    "regime_fit": {
        "type": "choice",
        "instructions": "How well does this setup fit the market context visible in the supplied state?",
        "criteria": {
            "BAD": "The supplied context conflicts with the setup.",
            "UNCLEAR": "The supplied context does not establish a clear fit.",
            "GOOD": "The supplied context is consistent with the setup.",
        },
    },
    "signal_conflict": {
        "type": "choice",
        "instructions": "How much conflict exists among the supplied setup signals?",
        "criteria": {
            "LOW": "Signals are mostly aligned.",
            "MEDIUM": "There is meaningful but not dominant conflict.",
            "HIGH": "Signals materially contradict each other or the setup.",
        },
    },
}


def _bool_from_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, str(default)).strip().lower()
    return raw in ("1", "true", "yes", "y", "on")


def _float_from_env(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)).replace(",", "."))
    except (AttributeError, TypeError, ValueError):
        return default


def _safe_confidence(value: Any) -> float:
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return 0.0


def sanitize_state(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Only fields explicitly approved for the external shadow call may leave PowerSell."""
    state: dict[str, Any] = {}
    for key in _STATE_FIELDS:
        if key not in payload:
            continue
        value = payload.get(key)
        if isinstance(value, (str, int, float, bool)) or value is None:
            state[key] = value
    return state


def _empty_choice(name: str) -> dict[str, Any]:
    return {"choice": _FALLBACK_CHOICES[name], "confidence": 0.0, "probabilities": {}}


def _parse_choice(answers: Mapping[str, Any], name: str) -> dict[str, Any]:
    raw = answers.get(name)
    if not isinstance(raw, Mapping):
        return _empty_choice(name)

    choice = str(raw.get("choice", "")).upper()
    if choice not in _ALLOWED_CHOICES[name]:
        return _empty_choice(name)

    probabilities_raw = raw.get("probabilities", {})
    probabilities: dict[str, float] = {}
    if isinstance(probabilities_raw, Mapping):
        for key, value in probabilities_raw.items():
            option = str(key).upper()
            if option not in _ALLOWED_CHOICES[name]:
                continue
            try:
                probabilities[option] = max(0.0, min(1.0, float(value)))
            except (TypeError, ValueError):
                continue

    return {
        "choice": choice,
        "confidence": _safe_confidence(raw.get("confidence", 0.0)),
        "probabilities": probabilities,
    }


def _base_result(*, status: str, source_kind: str, baseline_decision: str, model: str, error: str = "") -> dict[str, Any]:
    return {
        "version": JEV_SHADOW_VERSION,
        "status": status,
        "source_kind": source_kind,
        "baseline_decision": baseline_decision,
        "model": model,
        "action": _empty_choice("action"),
        "setup_quality": _empty_choice("setup_quality"),
        "regime_fit": _empty_choice("regime_fit"),
        "signal_conflict": _empty_choice("signal_conflict"),
        "usage": {},
        "error": error,
        "can_influence_trading": False,
        "can_place_paper_order": False,
        "can_live_execute": False,
    }


class JevShadowSupervisor:
    """TypeSafe/Jev shadow-only reviewer. It has zero paper/live execution rights."""

    def __init__(
        self,
        *,
        enabled: bool | None = None,
        api_key: str | None = None,
        model: str | None = None,
        endpoint: str | None = None,
        timeout_sec: float | None = None,
        log_dir: str | Path = DEFAULT_LOG_DIR,
        http_post: Callable[..., Any] | None = None,
    ):
        self.enabled = _bool_from_env("JEV_SHADOW_ENABLED", False) if enabled is None else bool(enabled)
        self.api_key = api_key if api_key is not None else os.getenv("TYPESAFE_API_KEY", "")
        self.model = model or os.getenv("JEV_SHADOW_MODEL", DEFAULT_MODEL)
        self.endpoint = endpoint or os.getenv("JEV_SHADOW_ENDPOINT", DEFAULT_ENDPOINT)
        self.timeout_sec = timeout_sec if timeout_sec is not None else _float_from_env("JEV_SHADOW_TIMEOUT_SEC", 2.5)
        self.log_dir = Path(log_dir)
        self._http_post = http_post or requests.post

    def evaluate_if_enabled(
        self,
        payload: Mapping[str, Any],
        *,
        baseline_decision: str,
        source_kind: str,
    ) -> dict[str, Any] | None:
        if not self.enabled:
            return None

        if not self.api_key:
            result = _base_result(
                status="UNAVAILABLE",
                source_kind=source_kind,
                baseline_decision=baseline_decision,
                model=self.model,
                error="TYPESAFE_API_KEY missing",
            )
            self.write_log(payload, result)
            return result

        state = sanitize_state(payload)
        try:
            response = self._http_post(
                self.endpoint,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "state": json.dumps(state, ensure_ascii=False, sort_keys=True),
                    "model": self.model,
                    "questions": QUESTIONS,
                },
                timeout=self.timeout_sec,
            )
            response.raise_for_status()
            body = response.json()
            if not isinstance(body, Mapping):
                raise ValueError("TypeSafe response is not an object")
            answers = body.get("answers", {})
            if not isinstance(answers, Mapping):
                raise ValueError("TypeSafe response.answers is not an object")

            result = _base_result(
                status="OK",
                source_kind=source_kind,
                baseline_decision=baseline_decision,
                model=str(body.get("model") or self.model),
            )
            result["action"] = _parse_choice(answers, "action")
            result["setup_quality"] = _parse_choice(answers, "setup_quality")
            result["regime_fit"] = _parse_choice(answers, "regime_fit")
            result["signal_conflict"] = _parse_choice(answers, "signal_conflict")
            usage = body.get("usage", {})
            result["usage"] = dict(usage) if isinstance(usage, Mapping) else {}

            if any(result[name]["confidence"] == 0.0 and not result[name]["probabilities"] for name in _ALLOWED_CHOICES):
                result["status"] = "DEGRADED"
                result["error"] = "One or more Jev answers were missing or invalid"
        except Exception as exc:
            result = _base_result(
                status="ERROR",
                source_kind=source_kind,
                baseline_decision=baseline_decision,
                model=self.model,
                error=f"{type(exc).__name__}: {exc}",
            )

        self.write_log(payload, result)
        return result

    def write_log(self, payload: Mapping[str, Any], result: Mapping[str, Any]) -> Path:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        state = sanitize_state(payload)
        timestamp = str(state.get("timestamp_hu") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        date_prefix = timestamp[:10] if len(timestamp) >= 10 else datetime.now().strftime("%Y-%m-%d")
        log_path = self.log_dir / f"{date_prefix}_jev_shadow.jsonl"
        record = {
            "logged_at": datetime.now().isoformat(timespec="seconds"),
            "state": state,
            "jev_shadow": dict(result),
        }
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True, default=str) + "\n")
        return log_path


def print_jev_shadow_console(result: Mapping[str, Any]) -> None:
    action = result.get("action", {})
    quality = result.get("setup_quality", {})
    print("JEV SHADOW SUPERVISOR V0.1:")
    print(f"- status: {result.get('status', 'ERROR')}")
    print(
        f"- action: {action.get('choice', 'UNCERTAIN')} "
        f"| confidence: {float(action.get('confidence', 0.0)):.2f}"
    )
    print(
        f"- setup_quality: {quality.get('choice', 'UNCERTAIN')} "
        f"| confidence: {float(quality.get('confidence', 0.0)):.2f}"
    )
    print(f"- baseline_decision: {result.get('baseline_decision', '')}")
    print("- can_influence_trading: false")
    print("- can_place_paper_order: false")
    print("- can_live_execute: false")
