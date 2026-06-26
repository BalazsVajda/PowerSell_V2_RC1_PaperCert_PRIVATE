from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from safe_log_writer import safe_append_jsonl
from time_utils import today_budapest, ts_budapest

STATE_SCHEMA_VERSION = 1
DEFAULT_TIMEOUT_SECONDS = 3600
TIMEOUT_SECONDS_BY_STRATEGY = {
    "quick_scalp_pullback": 900,
    "breakout_momentum": 1800,
    "pullback_ema25": 3600,
}
TERMINAL_STATUS = "RESOLVED"


class ShadowOutcomeStateError(RuntimeError):
    pass


class ShadowOutcomeTracker:
    """Diagnostic-only hypothetical setup replay.

    This tracker never reads or writes the paper broker state and never places
    an order. Its state is stored below logs/shadow_outcome.
    """

    def __init__(self, log_dir: str | Path, client: Any) -> None:
        self.log_dir = Path(log_dir)
        self.client = client
        self.base_dir = self.log_dir / "shadow_outcome"
        self.state_path = self.base_dir / "shadow_outcome_state.json"
        self.backup_path = self.base_dir / "shadow_outcome_state.json.bak"
        self.event_path = (
            self.base_dir
            / f"{today_budapest()}_shadow_outcomes.jsonl"
        )
        self.state = self._load_state()
        self.registered_this_run = 0

    def bootstrap_from_quality_logs(self) -> int:
        quality_dir = self.log_dir / "decision_quality"
        if not quality_dir.exists():
            return 0

        added_ids: list[str] = []
        for path in sorted(quality_dir.glob("*_decision_quality.jsonl")):
            try:
                with path.open("r", encoding="utf-8") as handle:
                    for line in handle:
                        try:
                            row = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if self.register(
                            row,
                            persist=False,
                            log_event=False,
                        ):
                            added_ids.append(str(row.get("setup_id") or ""))
            except OSError:
                continue

        if added_ids:
            self._save_state()
            self._append_event(
                "BOOTSTRAP_REGISTERED",
                {
                    "setup_ids": [item for item in added_ids if item],
                    "count": len(added_ids),
                },
            )
        return len(added_ids)

    def register(
        self,
        record: Mapping[str, Any],
        *,
        persist: bool = True,
        log_event: bool = True,
    ) -> bool:
        if not _truthy(record.get("unique_setup")):
            return False

        setup = _canonical_setup(record)
        if setup is None:
            return False

        setup_id = setup["setup_id"]
        setups = self.state.setdefault("setups", {})
        if setup_id in setups:
            return False

        setups[setup_id] = setup
        self.registered_this_run += 1

        if persist:
            self._save_state()
        if log_event:
            self._append_event("REGISTERED", setup)
        return True

    def evaluate_all(self) -> dict[str, Any]:
        setups = self.state.setdefault("setups", {})
        active_before = sum(
            1 for setup in setups.values()
            if setup.get("status") != TERMINAL_STATUS
        )
        summary = {
            "registered_new": self.registered_this_run,
            "active_before": active_before,
            "updated": 0,
            "resolved_now": 0,
            "errors": 0,
            "candles_processed": 0,
            "active_after": active_before,
            "resolved_total": sum(
                1 for setup in setups.values()
                if setup.get("status") == TERMINAL_STATUS
            ),
            "state_path": str(self.state_path),
        }

        cache: dict[tuple[str, str, str], pd.DataFrame] = {}
        dirty = False
        pending_events: list[tuple[str, dict[str, Any]]] = []

        for setup_id in sorted(setups):
            setup = setups[setup_id]
            if setup.get("status") == TERMINAL_STATUS:
                continue

            key = (
                str(setup.get("symbol") or ""),
                str(setup.get("market") or "").lower(),
                str(setup.get("primary_timeframe") or "5m"),
            )
            try:
                if key not in cache:
                    cache[key] = self.client.klines(
                        key[0],
                        key[2],
                        market=key[1],
                        limit=300,
                    )
                result = self._evaluate_setup(setup, cache[key])
                if result["changed"]:
                    dirty = True
                    summary["updated"] += 1
                summary["candles_processed"] += result[
                    "candles_processed"
                ]
                if result["resolved"]:
                    summary["resolved_now"] += 1
                pending_events.extend(result["events"])
                setup["last_error"] = ""
            except Exception as exc:  # diagnostic layer must not stop scanner
                summary["errors"] += 1
                message = f"{type(exc).__name__}: {exc}"
                if setup.get("last_error") != message:
                    setup["last_error"] = message
                    dirty = True
                    pending_events.append(
                        (
                            "EVALUATION_ERROR",
                            {
                                "setup_id": setup_id,
                                "symbol": setup.get("symbol", ""),
                                "market": setup.get("market", ""),
                                "error": message,
                            },
                        )
                    )

        if dirty:
            self._save_state()

        for event_type, payload in pending_events:
            self._append_event(event_type, payload)

        summary["active_after"] = sum(
            1 for setup in setups.values()
            if setup.get("status") != TERMINAL_STATUS
        )
        summary["resolved_total"] = sum(
            1 for setup in setups.values()
            if setup.get("status") == TERMINAL_STATUS
        )
        return summary

    def _evaluate_setup(
        self,
        setup: dict[str, Any],
        frame: pd.DataFrame,
    ) -> dict[str, Any]:
        required = {"open_time", "close_time", "high", "low", "close"}
        missing = required.difference(frame.columns)
        if missing:
            raise ValueError(
                f"Missing candle columns: {', '.join(sorted(missing))}"
            )

        source_time = _timestamp(setup["source_candle_time"])
        last_evaluated = _timestamp_optional(
            setup.get("last_evaluated_close_time")
        )
        after_time = max(
            item for item in (source_time, last_evaluated)
            if item is not None
        )

        candles = frame.copy()
        candles["open_time"] = pd.to_datetime(
            candles["open_time"], utc=True, errors="coerce"
        )
        candles["close_time"] = pd.to_datetime(
            candles["close_time"], utc=True, errors="coerce"
        )
        for column in ("high", "low", "close"):
            candles[column] = pd.to_numeric(
                candles[column], errors="coerce"
            )
        candles = candles.dropna(
            subset=["open_time", "close_time", "high", "low", "close"]
        )
        candles = candles[candles["close_time"] > after_time]
        candles = candles.sort_values("close_time")

        changed = False
        resolved_now = False
        processed = 0
        events: list[tuple[str, dict[str, Any]]] = []

        for _, candle in candles.iterrows():
            open_time = _timestamp(candle["open_time"])
            close_time = _timestamp(candle["close_time"])
            close_price = float(candle["close"])

            expires_at = _timestamp(setup["expires_at"])
            if open_time >= expires_at:
                self._resolve_timeout(
                    setup,
                    price=float(setup.get("last_price") or setup["entry"]),
                    resolved_at=expires_at,
                )
                changed = True
                resolved_now = True
                events.append(("RESOLVED", dict(setup)))
                break

            processed += 1
            changed = True
            setup["candles_processed"] = (
                int(setup.get("candles_processed", 0)) + 1
            )
            setup["last_evaluated_close_time"] = close_time.isoformat()
            setup["last_price"] = round(close_price, 10)

            self._update_excursions(
                setup,
                high=float(candle["high"]),
                low=float(candle["low"]),
            )

            sl_hit, tp1_hit, tp2_hit = _hits(
                setup,
                high=float(candle["high"]),
                low=float(candle["low"]),
            )

            if sl_hit and (tp1_hit or tp2_hit):
                if not setup.get("first_hit"):
                    setup["first_hit"] = "AMBIGUOUS_SL_AND_TP"
                    setup["first_hit_at"] = close_time.isoformat()
                self._resolve(
                    setup,
                    reason="AMBIGUOUS_SL_AND_TP",
                    outcome_r=-1.0,
                    resolved_at=close_time,
                )
                resolved_now = True
                events.append(("RESOLVED", dict(setup)))
                break

            if sl_hit:
                if not setup.get("first_hit"):
                    setup["first_hit"] = "SL"
                    setup["first_hit_at"] = close_time.isoformat()
                setup["sl_hit"] = True
                self._resolve(
                    setup,
                    reason="SL",
                    outcome_r=-1.0,
                    resolved_at=close_time,
                )
                resolved_now = True
                events.append(("RESOLVED", dict(setup)))
                break

            if tp2_hit:
                if not setup.get("first_hit"):
                    setup["first_hit"] = "TP1_TP2_SAME_CANDLE"
                    setup["first_hit_at"] = close_time.isoformat()
                setup["tp1_hit"] = True
                setup["tp2_hit"] = True
                self._resolve(
                    setup,
                    reason="TP2",
                    outcome_r=float(setup["expected_tp2_r"]),
                    resolved_at=close_time,
                )
                resolved_now = True
                events.append(("RESOLVED", dict(setup)))
                break

            if tp1_hit and not setup.get("tp1_hit"):
                setup["tp1_hit"] = True
                setup["status"] = "TP1_HIT"
                if not setup.get("first_hit"):
                    setup["first_hit"] = "TP1"
                    setup["first_hit_at"] = close_time.isoformat()
                events.append(("TP1_HIT", dict(setup)))

            if close_time >= expires_at:
                self._resolve_timeout(
                    setup,
                    price=close_price,
                    resolved_at=expires_at,
                )
                resolved_now = True
                events.append(("RESOLVED", dict(setup)))
                break

        return {
            "changed": changed,
            "resolved": resolved_now,
            "candles_processed": processed,
            "events": events,
        }

    def _update_excursions(
        self,
        setup: dict[str, Any],
        *,
        high: float,
        low: float,
    ) -> None:
        entry = float(setup["entry"])
        risk = float(setup["risk_distance"])
        side = str(setup["side"])

        if side == "LONG":
            favorable = max(0.0, (high - entry) / risk)
            adverse = max(0.0, (entry - low) / risk)
        else:
            favorable = max(0.0, (entry - low) / risk)
            adverse = max(0.0, (high - entry) / risk)

        setup["mfe_r"] = round(
            max(float(setup.get("mfe_r", 0.0)), favorable),
            8,
        )
        setup["mae_r"] = round(
            max(float(setup.get("mae_r", 0.0)), adverse),
            8,
        )

    def _resolve_timeout(
        self,
        setup: dict[str, Any],
        *,
        price: float,
        resolved_at: pd.Timestamp,
    ) -> None:
        self._resolve(
            setup,
            reason="TIMEOUT",
            outcome_r=_price_r(setup, price),
            resolved_at=resolved_at,
        )

    def _resolve(
        self,
        setup: dict[str, Any],
        *,
        reason: str,
        outcome_r: float,
        resolved_at: pd.Timestamp,
    ) -> None:
        setup["status"] = TERMINAL_STATUS
        setup["outcome_reason"] = reason
        setup["shadow_outcome_r"] = round(float(outcome_r), 8)
        setup["resolved_at"] = resolved_at.isoformat()
        source = _timestamp(setup["source_candle_time"])
        setup["duration_seconds"] = max(
            0.0,
            round((resolved_at - source).total_seconds(), 3),
        )

    def _load_state(self) -> dict[str, Any]:
        if not self.state_path.exists():
            return _empty_state()

        try:
            return _validate_state(
                json.loads(self.state_path.read_text(encoding="utf-8"))
            )
        except Exception as primary_exc:
            if self.backup_path.exists():
                try:
                    return _validate_state(
                        json.loads(
                            self.backup_path.read_text(encoding="utf-8")
                        )
                    )
                except Exception as backup_exc:
                    raise ShadowOutcomeStateError(
                        "Shadow outcome primary and backup state are invalid: "
                        f"primary={primary_exc}; backup={backup_exc}"
                    ) from backup_exc
            raise ShadowOutcomeStateError(
                f"Shadow outcome state is invalid: {primary_exc}"
            ) from primary_exc

    def _save_state(self) -> None:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.state["schema_version"] = STATE_SCHEMA_VERSION
        self.state["updated_at"] = ts_budapest()

        temp_path = self.state_path.with_suffix(".json.tmp")
        payload = json.dumps(
            self.state,
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
        )
        try:
            if self.state_path.exists():
                shutil.copy2(self.state_path, self.backup_path)
            temp_path.write_text(payload, encoding="utf-8")
            os.replace(temp_path, self.state_path)
        except Exception as exc:
            raise ShadowOutcomeStateError(
                f"Shadow outcome state write failed: {exc}"
            ) from exc
        finally:
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass

    def _append_event(
        self,
        event_type: str,
        payload: Mapping[str, Any],
    ) -> None:
        row = {
            "timestamp_hu": ts_budapest(),
            "event_type": event_type,
            **dict(payload),
        }
        safe_append_jsonl(self.event_path, row)


def _canonical_setup(
    record: Mapping[str, Any],
) -> dict[str, Any] | None:
    setup_id = str(record.get("setup_id") or "")
    symbol = str(record.get("symbol") or "").upper()
    market = str(record.get("market") or "").upper()
    side = str(record.get("side") or "").upper()
    timeframe = str(record.get("primary_timeframe") or "5m")
    source_time_raw = str(record.get("source_candle_time") or "")

    entry = _number(record.get("hypothetical_entry"))
    sl = _number(record.get("hypothetical_sl"))
    tp1 = _number(record.get("hypothetical_tp1"))
    tp2 = _number(record.get("hypothetical_tp2"))

    if (
        not setup_id
        or not symbol
        or market not in {"SPOT", "FUTURES"}
        or side not in {"LONG", "SHORT"}
        or timeframe not in {"1m", "3m", "5m", "15m"}
        or not source_time_raw
        or None in {entry, sl, tp1, tp2}
    ):
        return None

    assert entry is not None
    assert sl is not None
    assert tp1 is not None
    assert tp2 is not None

    if side == "LONG":
        valid_levels = sl < entry < tp1 <= tp2
    else:
        valid_levels = sl > entry > tp1 >= tp2
    if not valid_levels:
        return None

    source_time = _timestamp(source_time_raw)
    strategy = str(record.get("strategy_name") or "")
    timeout_seconds = int(
        TIMEOUT_SECONDS_BY_STRATEGY.get(
            strategy,
            DEFAULT_TIMEOUT_SECONDS,
        )
    )
    expires_at = source_time + pd.Timedelta(seconds=timeout_seconds)
    risk = abs(entry - sl)

    return {
        "setup_id": setup_id,
        "decision_id": str(record.get("decision_id") or ""),
        "source_status": str(record.get("status") or ""),
        "symbol": symbol,
        "market": market,
        "side": side,
        "strategy_name": strategy,
        "strategy_version": str(record.get("strategy_version") or ""),
        "market_regime": str(record.get("market_regime") or ""),
        "market_data_source": str(
            record.get("market_data_source") or "UNKNOWN"
        ),
        "reject_reason": str(record.get("reject_reason") or ""),
        "hypothesis_source": str(
            record.get("hypothesis_source") or ""
        ),
        "primary_timeframe": timeframe,
        "source_candle_time": source_time.isoformat(),
        "registered_at": ts_budapest(),
        "expires_at": expires_at.isoformat(),
        "timeout_seconds": timeout_seconds,
        "entry": round(entry, 10),
        "sl": round(sl, 10),
        "tp1": round(tp1, 10),
        "tp2": round(tp2, 10),
        "risk_distance": round(risk, 10),
        "expected_tp1_r": round(abs(tp1 - entry) / risk, 8),
        "expected_tp2_r": round(abs(tp2 - entry) / risk, 8),
        "status": "OPEN",
        "first_hit": "",
        "first_hit_at": "",
        "tp1_hit": False,
        "tp2_hit": False,
        "sl_hit": False,
        "mfe_r": 0.0,
        "mae_r": 0.0,
        "shadow_outcome_r": None,
        "outcome_reason": "",
        "resolved_at": "",
        "duration_seconds": None,
        "candles_processed": 0,
        "last_evaluated_close_time": "",
        "last_price": round(entry, 10),
        "last_error": "",
    }


def _hits(
    setup: Mapping[str, Any],
    *,
    high: float,
    low: float,
) -> tuple[bool, bool, bool]:
    side = str(setup["side"])
    sl = float(setup["sl"])
    tp1 = float(setup["tp1"])
    tp2 = float(setup["tp2"])

    if side == "LONG":
        return low <= sl, high >= tp1, high >= tp2
    return high >= sl, low <= tp1, low <= tp2


def _price_r(setup: Mapping[str, Any], price: float) -> float:
    entry = float(setup["entry"])
    risk = float(setup["risk_distance"])
    if str(setup["side"]) == "LONG":
        return round((price - entry) / risk, 8)
    return round((entry - price) / risk, 8)


def _empty_state() -> dict[str, Any]:
    return {
        "schema_version": STATE_SCHEMA_VERSION,
        "created_at": ts_budapest(),
        "updated_at": ts_budapest(),
        "setups": {},
    }


def _validate_state(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("state root must be an object")
    if int(payload.get("schema_version", 0)) != STATE_SCHEMA_VERSION:
        raise ValueError("unsupported state schema")
    if not isinstance(payload.get("setups"), dict):
        raise ValueError("state setups must be an object")
    return payload


def _timestamp(value: Any) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        ts = ts.tz_localize(timezone.utc)
    else:
        ts = ts.tz_convert(timezone.utc)
    return ts


def _timestamp_optional(value: Any) -> pd.Timestamp | None:
    if value in (None, ""):
        return None
    return _timestamp(value)


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if pd.isna(number):
        return None
    return number


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}
