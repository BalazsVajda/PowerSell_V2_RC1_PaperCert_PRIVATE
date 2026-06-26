from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import shutil
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from zoneinfo import ZoneInfo

REPORT_SCHEMA_VERSION = 1
HU_TZ = ZoneInfo("Europe/Budapest")
EXPECTED_BRANCH_DEFAULT = "codex/shadow-outcome-audit-report-v1"
ALLOWED_STATUSES = {"OPEN", "TP1_HIT", "RESOLVED"}
ALLOWED_MARKETS = {"SPOT", "FUTURES"}
ALLOWED_SIDES = {"LONG", "SHORT"}
GROUP_DIMENSIONS = (
    "strategy_name",
    "symbol",
    "market_regime",
    "reject_reason",
    "market",
    "side",
)
EMA_PERIODS = (7, 25, 50, 99, 200)
TIMEFRAMES = ("1m", "5m", "15m")
QUALITY_COLUMNS = tuple(
    [f"source_candle_time_{tf}" for tf in TIMEFRAMES]
    + [f"price_{tf}" for tf in TIMEFRAMES]
    + [f"rsi_{tf}" for tf in TIMEFRAMES]
    + [f"atr_14_{tf}" for tf in TIMEFRAMES]
    + [f"ema{period}_{tf}" for tf in TIMEFRAMES for period in EMA_PERIODS]
    + [f"price_to_ema25_pct_{tf}" for tf in TIMEFRAMES]
)
SETUP_COLUMNS = (
    "report_schema_version",
    "setup_id",
    "decision_id",
    "source_status",
    "symbol",
    "market",
    "side",
    "strategy_name",
    "strategy_version",
    "market_regime",
    "market_data_source",
    "reject_reason",
    "hypothesis_source",
    "primary_timeframe",
    "source_candle_time_utc",
    "source_candle_time_hu",
    "registered_at_utc",
    "registered_at_hu",
    "expires_at_utc",
    "expires_at_hu",
    "status",
    "first_hit",
    "first_hit_at_utc",
    "first_hit_at_hu",
    "outcome_reason",
    "resolved_at_utc",
    "resolved_at_hu",
    "entry",
    "sl",
    "tp1",
    "tp2",
    "risk_distance",
    "expected_tp1_r",
    "expected_tp2_r",
    "shadow_outcome_r",
    "mfe_r",
    "mae_r",
    "duration_seconds",
    "candles_processed",
    "tp1_hit",
    "tp2_hit",
    "sl_hit",
    "last_error",
    "decision_quality_match_count",
    "decision_quality_conflict",
    *QUALITY_COLUMNS,
)
GROUP_COLUMNS = (
    "report_schema_version",
    "group_dimension",
    "group_value",
    "total_count",
    "resolved_count",
    "open_count",
    "tp1_hit_open_count",
    "wins",
    "losses",
    "breakeven",
    "win_rate_resolved",
    "average_shadow_r",
    "median_shadow_r",
    "population_stdev_shadow_r",
    "profit_factor_r",
    "profit_factor_state",
    "positive_r_sum",
    "negative_r_abs_sum",
    "average_mfe_r",
    "median_mfe_r",
    "average_mae_r",
    "median_mae_r",
    "attained_1r_count",
    "attained_1_5r_count",
    "attained_2r_count",
    "sample_warning",
)
INVALID_COLUMNS = (
    "source_type",
    "source_file",
    "line_number",
    "setup_id",
    "error_code",
    "error_message",
    "raw_excerpt",
)


class AuditError(RuntimeError):
    """Raised when the audit cannot safely produce a report."""


class SourceChangedError(AuditError):
    """Raised when an input or protected file changes during the audit."""


@dataclass(frozen=True)
class FileSnapshot:
    path: str
    sha256: str
    size: int
    mtime_ns: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "sha256": self.sha256,
            "size": self.size,
            "mtime_ns": self.mtime_ns,
        }


@dataclass
class LoadedAuditData:
    setups: list[dict[str, Any]]
    event_rows: list[dict[str, Any]]
    quality_rows: list[dict[str, Any]]
    invalid_records: list[dict[str, Any]]
    state_schema_version: int
    state_created_at: str
    state_updated_at: str


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def snapshot_file(path: Path) -> FileSnapshot:
    try:
        data = path.read_bytes()
        stat = path.stat()
    except OSError as exc:
        raise AuditError(f"Cannot read source file: {path}: {exc}") from exc
    return FileSnapshot(
        path=str(path.resolve()),
        sha256=sha256_bytes(data),
        size=len(data),
        mtime_ns=stat.st_mtime_ns,
    )


def snapshot_files(paths: Iterable[Path]) -> dict[str, FileSnapshot]:
    snapshots: dict[str, FileSnapshot] = {}
    for path in sorted({item.resolve() for item in paths}, key=lambda item: str(item).lower()):
        snap = snapshot_file(path)
        snapshots[snap.path] = snap
    return snapshots


def verify_unchanged(before: Mapping[str, FileSnapshot]) -> None:
    changed: list[str] = []
    missing: list[str] = []
    for raw_path, old in before.items():
        path = Path(raw_path)
        if not path.exists():
            missing.append(raw_path)
            continue
        current = snapshot_file(path)
        if current.sha256 != old.sha256 or current.size != old.size:
            changed.append(raw_path)
    if missing or changed:
        detail = []
        if missing:
            detail.append("missing=" + ", ".join(missing))
        if changed:
            detail.append("changed=" + ", ".join(changed))
        raise SourceChangedError(
            "Source/protected files changed during audit; reports were not published: "
            + "; ".join(detail)
        )


def discover_paths(data_dir: Path) -> tuple[Path, list[Path], list[Path], list[Path]]:
    log_dir = data_dir / "logs"
    state_path = log_dir / "shadow_outcome" / "shadow_outcome_state.json"
    if not state_path.is_file():
        raise AuditError(f"Shadow outcome state not found: {state_path}")

    event_paths = sorted((log_dir / "shadow_outcome").glob("*_shadow_outcomes.jsonl"))
    quality_paths = sorted((log_dir / "decision_quality").glob("*_decision_quality.jsonl"))

    protected_candidates = (
        data_dir / "data" / "paper_state.json",
        data_dir / "state" / "paper_state.json",
        data_dir / "paper_state.json",
    )
    protected_paths = [path for path in protected_candidates if path.is_file()]
    return state_path, event_paths, quality_paths, protected_paths


def invalid_record(
    *,
    source_type: str,
    source_file: Path,
    line_number: int | str,
    setup_id: str = "",
    error_code: str,
    error_message: str,
    raw: Any = "",
) -> dict[str, Any]:
    if isinstance(raw, str):
        excerpt = raw.replace("\r", " ").replace("\n", " ")[:500]
    else:
        try:
            excerpt = json.dumps(raw, ensure_ascii=False, sort_keys=True)[:500]
        except Exception:
            excerpt = repr(raw)[:500]
    return {
        "source_type": source_type,
        "source_file": str(source_file.resolve()),
        "line_number": line_number,
        "setup_id": setup_id,
        "error_code": error_code,
        "error_message": error_message,
        "raw_excerpt": excerpt,
    }


def parse_datetime_utc(value: Any, *, field: str) -> datetime:
    if value in (None, ""):
        raise ValueError(f"{field} is empty")
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{field} is not ISO-8601: {value}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def iso_utc(value: Any, *, field: str, optional: bool = False) -> str:
    if optional and value in (None, ""):
        return ""
    dt = parse_datetime_utc(value, field=field)
    return dt.isoformat().replace("+00:00", "Z")


def iso_hu_from_utc(utc_text: str) -> str:
    if not utc_text:
        return ""
    dt = parse_datetime_utc(utc_text, field="timestamp")
    return dt.astimezone(HU_TZ).isoformat()


def finite_number(value: Any, *, field: str, optional: bool = False) -> float | None:
    if optional and value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} is not numeric") from exc
    if not math.isfinite(number):
        raise ValueError(f"{field} is not finite")
    return number


def integer_value(value: Any, *, field: str, optional: bool = False) -> int | None:
    if optional and value in (None, ""):
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field} is not an integer")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} is not an integer") from exc
    return number


def bool_value(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def validate_setup(setup_key: str, raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ValueError("setup record must be an object")

    setup_id = str(raw.get("setup_id") or "")
    if not setup_id:
        raise ValueError("setup_id is empty")
    if setup_id != setup_key:
        raise ValueError(f"setup_id mismatch: key={setup_key}, record={setup_id}")

    status = str(raw.get("status") or "").upper()
    market = str(raw.get("market") or "").upper()
    side = str(raw.get("side") or "").upper()
    if status not in ALLOWED_STATUSES:
        raise ValueError(f"unsupported status: {status}")
    if market not in ALLOWED_MARKETS:
        raise ValueError(f"unsupported market: {market}")
    if side not in ALLOWED_SIDES:
        raise ValueError(f"unsupported side: {side}")

    entry = finite_number(raw.get("entry"), field="entry")
    sl = finite_number(raw.get("sl"), field="sl")
    tp1 = finite_number(raw.get("tp1"), field="tp1")
    tp2 = finite_number(raw.get("tp2"), field="tp2")
    risk_distance = finite_number(raw.get("risk_distance"), field="risk_distance")
    assert entry is not None and sl is not None and tp1 is not None and tp2 is not None
    assert risk_distance is not None
    if risk_distance <= 0:
        raise ValueError("risk_distance must be positive")
    if side == "LONG" and not (sl < entry < tp1 <= tp2):
        raise ValueError("invalid LONG price level ordering")
    if side == "SHORT" and not (sl > entry > tp1 >= tp2):
        raise ValueError("invalid SHORT price level ordering")

    source_utc = iso_utc(raw.get("source_candle_time"), field="source_candle_time")
    registered_utc = iso_utc(raw.get("registered_at"), field="registered_at")
    expires_utc = iso_utc(raw.get("expires_at"), field="expires_at")
    first_hit_utc = iso_utc(raw.get("first_hit_at"), field="first_hit_at", optional=True)
    resolved_utc = iso_utc(raw.get("resolved_at"), field="resolved_at", optional=True)

    outcome_r = finite_number(raw.get("shadow_outcome_r"), field="shadow_outcome_r", optional=True)
    if status == "RESOLVED":
        if outcome_r is None:
            raise ValueError("RESOLVED setup requires shadow_outcome_r")
        if not resolved_utc:
            raise ValueError("RESOLVED setup requires resolved_at")
        if not str(raw.get("outcome_reason") or ""):
            raise ValueError("RESOLVED setup requires outcome_reason")
    elif outcome_r is not None:
        raise ValueError("non-RESOLVED setup must not contain shadow_outcome_r")

    mfe_r = finite_number(raw.get("mfe_r", 0.0), field="mfe_r")
    mae_r = finite_number(raw.get("mae_r", 0.0), field="mae_r")
    assert mfe_r is not None and mae_r is not None
    if mfe_r < 0 or mae_r < 0:
        raise ValueError("mfe_r and mae_r must be non-negative")

    record = {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "setup_id": setup_id,
        "decision_id": str(raw.get("decision_id") or ""),
        "source_status": str(raw.get("source_status") or ""),
        "symbol": str(raw.get("symbol") or "").upper(),
        "market": market,
        "side": side,
        "strategy_name": str(raw.get("strategy_name") or ""),
        "strategy_version": str(raw.get("strategy_version") or ""),
        "market_regime": str(raw.get("market_regime") or ""),
        "market_data_source": str(raw.get("market_data_source") or "UNKNOWN"),
        "reject_reason": str(raw.get("reject_reason") or ""),
        "hypothesis_source": str(raw.get("hypothesis_source") or ""),
        "primary_timeframe": str(raw.get("primary_timeframe") or ""),
        "source_candle_time_utc": source_utc,
        "source_candle_time_hu": iso_hu_from_utc(source_utc),
        "registered_at_utc": registered_utc,
        "registered_at_hu": iso_hu_from_utc(registered_utc),
        "expires_at_utc": expires_utc,
        "expires_at_hu": iso_hu_from_utc(expires_utc),
        "status": status,
        "first_hit": str(raw.get("first_hit") or ""),
        "first_hit_at_utc": first_hit_utc,
        "first_hit_at_hu": iso_hu_from_utc(first_hit_utc),
        "outcome_reason": str(raw.get("outcome_reason") or ""),
        "resolved_at_utc": resolved_utc,
        "resolved_at_hu": iso_hu_from_utc(resolved_utc),
        "entry": entry,
        "sl": sl,
        "tp1": tp1,
        "tp2": tp2,
        "risk_distance": risk_distance,
        "expected_tp1_r": finite_number(raw.get("expected_tp1_r"), field="expected_tp1_r"),
        "expected_tp2_r": finite_number(raw.get("expected_tp2_r"), field="expected_tp2_r"),
        "shadow_outcome_r": outcome_r,
        "mfe_r": mfe_r,
        "mae_r": mae_r,
        "duration_seconds": finite_number(raw.get("duration_seconds"), field="duration_seconds", optional=True),
        "candles_processed": integer_value(raw.get("candles_processed", 0), field="candles_processed"),
        "tp1_hit": bool_value(raw.get("tp1_hit")),
        "tp2_hit": bool_value(raw.get("tp2_hit")),
        "sl_hit": bool_value(raw.get("sl_hit")),
        "last_error": str(raw.get("last_error") or ""),
        "decision_quality_match_count": 0,
        "decision_quality_conflict": False,
    }
    for column in QUALITY_COLUMNS:
        record[column] = ""
    return record


def load_jsonl(
    paths: Sequence[Path],
    *,
    source_type: str,
    invalid_records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise AuditError(f"Cannot read {source_type} file: {path}: {exc}") from exc
        for line_number, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError as exc:
                invalid_records.append(
                    invalid_record(
                        source_type=source_type,
                        source_file=path,
                        line_number=line_number,
                        error_code="INVALID_JSON",
                        error_message=str(exc),
                        raw=line,
                    )
                )
                continue
            if not isinstance(payload, dict):
                invalid_records.append(
                    invalid_record(
                        source_type=source_type,
                        source_file=path,
                        line_number=line_number,
                        error_code="NOT_OBJECT",
                        error_message="JSONL row must be an object",
                        raw=payload,
                    )
                )
                continue
            payload = dict(payload)
            payload["_source_file"] = str(path.resolve())
            payload["_line_number"] = line_number
            rows.append(payload)
    return rows


def load_audit_data(
    state_path: Path,
    event_paths: Sequence[Path],
    quality_paths: Sequence[Path],
) -> LoadedAuditData:
    invalid_records: list[dict[str, Any]] = []
    try:
        state_payload = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AuditError(f"Invalid shadow outcome state: {state_path}: {exc}") from exc
    if not isinstance(state_payload, dict):
        raise AuditError("Shadow outcome state root must be an object")
    setup_map = state_payload.get("setups")
    if not isinstance(setup_map, dict):
        raise AuditError("Shadow outcome state 'setups' must be an object")

    setups: list[dict[str, Any]] = []
    for setup_key in sorted(setup_map):
        raw = setup_map[setup_key]
        try:
            setups.append(validate_setup(str(setup_key), raw))
        except ValueError as exc:
            raw_setup_id = str(raw.get("setup_id") or "") if isinstance(raw, Mapping) else ""
            invalid_records.append(
                invalid_record(
                    source_type="shadow_state",
                    source_file=state_path,
                    line_number=f"setups.{setup_key}",
                    setup_id=raw_setup_id or str(setup_key),
                    error_code="INVALID_SETUP",
                    error_message=str(exc),
                    raw=raw,
                )
            )

    event_rows = load_jsonl(
        event_paths,
        source_type="shadow_event",
        invalid_records=invalid_records,
    )
    quality_rows = load_jsonl(
        quality_paths,
        source_type="decision_quality",
        invalid_records=invalid_records,
    )

    enrich_with_quality(setups, quality_rows, invalid_records)
    return LoadedAuditData(
        setups=sorted(setups, key=lambda row: row["setup_id"]),
        event_rows=event_rows,
        quality_rows=quality_rows,
        invalid_records=invalid_records,
        state_schema_version=int(state_payload.get("schema_version", 0) or 0),
        state_created_at=str(state_payload.get("created_at") or ""),
        state_updated_at=str(state_payload.get("updated_at") or ""),
    )


def quality_identity(row: Mapping[str, Any]) -> tuple[str, ...]:
    return tuple(
        str(row.get(field) or "")
        for field in (
            "symbol",
            "market",
            "side",
            "strategy_name",
            "market_regime",
            "primary_timeframe",
            "source_candle_time",
        )
    )


def enrich_with_quality(
    setups: list[dict[str, Any]],
    quality_rows: Sequence[dict[str, Any]],
    invalid_records: list[dict[str, Any]],
) -> None:
    index: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in quality_rows:
        setup_id = str(row.get("setup_id") or "")
        if not setup_id:
            invalid_records.append(
                invalid_record(
                    source_type="decision_quality",
                    source_file=Path(str(row.get("_source_file") or ".")),
                    line_number=row.get("_line_number", ""),
                    error_code="MISSING_SETUP_ID",
                    error_message="decision-quality row has no setup_id",
                    raw=row,
                )
            )
            continue
        index[setup_id].append(row)

    for setup in setups:
        matches = sorted(
            index.get(setup["setup_id"], []),
            key=lambda row: (
                0 if bool_value(row.get("unique_setup")) else 1,
                str(row.get("timestamp_hu") or ""),
                str(row.get("_source_file") or ""),
                int(row.get("_line_number") or 0),
            ),
        )
        setup["decision_quality_match_count"] = len(matches)
        if not matches:
            continue

        identities = {quality_identity(row) for row in matches}
        if len(identities) > 1:
            setup["decision_quality_conflict"] = True
            first = matches[0]
            invalid_records.append(
                invalid_record(
                    source_type="decision_quality",
                    source_file=Path(str(first.get("_source_file") or ".")),
                    line_number=first.get("_line_number", ""),
                    setup_id=setup["setup_id"],
                    error_code="CONFLICTING_DUPLICATE_SETUP",
                    error_message="same setup_id has conflicting identity fields",
                    raw={"identities": sorted(identities)},
                )
            )

        selected = matches[0]
        nested = selected.get("indicator_snapshot")
        for column in QUALITY_COLUMNS:
            value = selected.get(column, "")
            if value in (None, "") and isinstance(nested, Mapping):
                value = nested_quality_value(nested, column)
            setup[column] = value if value is not None else ""


def nested_quality_value(snapshot: Mapping[str, Any], column: str) -> Any:
    for tf in TIMEFRAMES:
        suffix = f"_{tf}"
        if not column.endswith(suffix):
            continue
        frame = snapshot.get(tf)
        if not isinstance(frame, Mapping):
            return ""
        stem = column[: -len(suffix)]
        mapping = {
            "source_candle_time": "source_candle_time",
            "price": "price",
            "rsi": "rsi_14",
            "atr_14": "atr_14",
            "price_to_ema25_pct": "price_to_ema25_pct",
        }
        if stem.startswith("ema") and stem[3:].isdigit():
            return frame.get(f"ema_{stem[3:]}", "")
        return frame.get(mapping.get(stem, stem), "")
    return ""


def safe_mean(values: Sequence[float]) -> float | None:
    return round(statistics.fmean(values), 8) if values else None


def safe_median(values: Sequence[float]) -> float | None:
    return round(float(statistics.median(values)), 8) if values else None


def safe_pstdev(values: Sequence[float]) -> float | None:
    return round(float(statistics.pstdev(values)), 8) if values else None


def profit_factor(values: Sequence[float]) -> tuple[float | None, str, float, float]:
    positive = round(sum(value for value in values if value > 0), 8)
    negative_abs = round(abs(sum(value for value in values if value < 0)), 8)
    if negative_abs > 0:
        return round(positive / negative_abs, 8), "FINITE", positive, negative_abs
    if positive > 0:
        return None, "INFINITE_NO_NEGATIVE_R", positive, negative_abs
    return None, "UNDEFINED_NO_POSITIVE_OR_NEGATIVE_R", positive, negative_abs


def max_consecutive_losses(resolved: Sequence[dict[str, Any]]) -> int:
    ordered = sorted(
        resolved,
        key=lambda row: (row.get("resolved_at_utc") or "", row["setup_id"]),
    )
    current = 0
    maximum = 0
    for row in ordered:
        outcome = float(row["shadow_outcome_r"])
        if outcome < 0:
            current += 1
            maximum = max(maximum, current)
        else:
            current = 0
    return maximum


def metric_block(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    resolved = [row for row in rows if row["status"] == "RESOLVED"]
    outcomes = [float(row["shadow_outcome_r"]) for row in resolved]
    mfe_values = [float(row["mfe_r"]) for row in resolved]
    mae_values = [float(row["mae_r"]) for row in resolved]
    wins = sum(value > 0 for value in outcomes)
    losses = sum(value < 0 for value in outcomes)
    breakeven = sum(value == 0 for value in outcomes)
    pf, pf_state, positive_sum, negative_abs = profit_factor(outcomes)
    return {
        "resolved_count": len(resolved),
        "wins": wins,
        "losses": losses,
        "breakeven": breakeven,
        "win_rate_resolved": round(wins / len(resolved), 8) if resolved else None,
        "average_shadow_r": safe_mean(outcomes),
        "median_shadow_r": safe_median(outcomes),
        "population_stdev_shadow_r": safe_pstdev(outcomes),
        "profit_factor_r": pf,
        "profit_factor_state": pf_state,
        "positive_r_sum": positive_sum,
        "negative_r_abs_sum": negative_abs,
        "average_mfe_r": safe_mean(mfe_values),
        "median_mfe_r": safe_median(mfe_values),
        "average_mae_r": safe_mean(mae_values),
        "median_mae_r": safe_median(mae_values),
    }


def compute_groups(setups: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: list[dict[str, Any]] = []
    for dimension in GROUP_DIMENSIONS:
        buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for setup in setups:
            value = str(setup.get(dimension) or "(EMPTY)")
            buckets[value].append(setup)
        for value in sorted(buckets):
            rows = buckets[value]
            metrics = metric_block(rows)
            groups.append(
                {
                    "report_schema_version": REPORT_SCHEMA_VERSION,
                    "group_dimension": dimension,
                    "group_value": value,
                    "total_count": len(rows),
                    **metrics,
                    "open_count": sum(row["status"] == "OPEN" for row in rows),
                    "tp1_hit_open_count": sum(row["status"] == "TP1_HIT" for row in rows),
                    "attained_1r_count": sum(float(row["mfe_r"]) >= 1.0 for row in rows),
                    "attained_1_5r_count": sum(float(row["mfe_r"]) >= 1.5 for row in rows),
                    "attained_2r_count": sum(float(row["mfe_r"]) >= 2.0 for row in rows),
                    "sample_warning": "LOW_SAMPLE_LT_30_RESOLVED"
                    if metrics["resolved_count"] < 30
                    else "",
                }
            )
    return groups


def count_distribution(rows: Sequence[Mapping[str, Any]], field: str) -> dict[str, int]:
    counter = Counter(str(row.get(field) or "(EMPTY)") for row in rows)
    return dict(sorted(counter.items()))


def source_fingerprint(snapshots: Mapping[str, FileSnapshot]) -> str:
    payload = "\n".join(
        f"{path}|{snapshots[path].sha256}|{snapshots[path].size}"
        for path in sorted(snapshots)
    ).encode("utf-8")
    return sha256_bytes(payload)


def git_value(project_path: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(project_path), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise AuditError(f"Cannot execute git: {exc}") from exc
    if result.returncode != 0:
        raise AuditError(
            f"git {' '.join(args)} failed: {(result.stderr or result.stdout).strip()}"
        )
    return result.stdout.strip()


def assert_git_context(project_path: Path, expected_branch: str) -> tuple[str, str]:
    branch = git_value(project_path, "branch", "--show-current")
    head = git_value(project_path, "rev-parse", "HEAD")
    if branch != expected_branch:
        raise AuditError(f"Wrong branch. Expected={expected_branch}, actual={branch}")
    return branch, head


def compute_summary(
    *,
    project_path: Path,
    data_dir: Path,
    output_dir: Path,
    branch: str,
    head: str,
    loaded: LoadedAuditData,
    source_snapshots: Mapping[str, FileSnapshot],
    protected_snapshots: Mapping[str, FileSnapshot],
) -> dict[str, Any]:
    setups = loaded.setups
    resolved = [row for row in setups if row["status"] == "RESOLVED"]
    overall = metric_block(setups)
    source_times = [row["source_candle_time_utc"] for row in setups if row["source_candle_time_utc"]]
    event_type_distribution = count_distribution(loaded.event_rows, "event_type")
    evaluation_error_events = sum(
        str(row.get("event_type") or "") == "EVALUATION_ERROR"
        for row in loaded.event_rows
    )
    setups_with_current_error = sum(bool(row.get("last_error")) for row in setups)
    market_sources = count_distribution(setups, "market_data_source")
    market_data_source = next(iter(market_sources)) if len(market_sources) == 1 else "MIXED"

    attainment_denominator = len(setups)
    attainment = {}
    for label, threshold in (("1r", 1.0), ("1_5r", 1.5), ("2r", 2.0)):
        count = sum(float(row["mfe_r"]) >= threshold for row in setups)
        attainment[label] = {
            "threshold_r": threshold,
            "count": count,
            "rate_all_valid_setups": round(count / attainment_denominator, 8)
            if attainment_denominator
            else None,
            "denominator": attainment_denominator,
        }

    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "report_generated_at_hu": datetime.now(HU_TZ).isoformat(),
        "report_period_start_utc": min(source_times) if source_times else "",
        "report_period_end_utc": max(source_times) if source_times else "",
        "project_path": str(project_path.resolve()),
        "git_branch": branch,
        "git_head": head,
        "data_directory": str(data_dir.resolve()),
        "output_directory": str(output_dir.resolve()),
        "market_data_source": market_data_source,
        "market_data_source_distribution": market_sources,
        "mode": "PAPER",
        "execution": False,
        "live_blocked": True,
        "shadow_result_notice": "Hypothetical shadow R; not paper P&L and not live P&L.",
        "state_schema_version": loaded.state_schema_version,
        "state_created_at": loaded.state_created_at,
        "state_updated_at": loaded.state_updated_at,
        "source_snapshot_fingerprint": source_fingerprint(source_snapshots),
        "source_file_list": [source_snapshots[path].as_dict() for path in sorted(source_snapshots)],
        "protected_file_list": [protected_snapshots[path].as_dict() for path in sorted(protected_snapshots)],
        "source_record_count": {
            "valid_state_setups": len(setups),
            "shadow_event_rows": len(loaded.event_rows),
            "decision_quality_rows": len(loaded.quality_rows),
        },
        "invalid_record_count": len(loaded.invalid_records),
        "setup_counts": {
            "total_valid": len(setups),
            "unique_setup_ids": len({row["setup_id"] for row in setups}),
            "open": sum(row["status"] == "OPEN" for row in setups),
            "tp1_hit_open": sum(row["status"] == "TP1_HIT" for row in setups),
            "resolved": len(resolved),
        },
        "resolved_outcome_metrics": {
            **overall,
            "max_consecutive_losses": max_consecutive_losses(resolved),
        },
        "outcome_reason_distribution": count_distribution(resolved, "outcome_reason"),
        "first_hit_distribution": count_distribution(setups, "first_hit"),
        "status_distribution": count_distribution(setups, "status"),
        "mfe_attainment": attainment,
        "tracker_errors": {
            "evaluation_error_event_count": evaluation_error_events,
            "setups_with_current_last_error": setups_with_current_error,
            "event_type_distribution": event_type_distribution,
        },
        "sample_size_policy": {
            "warning_threshold_resolved_per_group": 30,
            "decision_threshold_guidance": "Prefer 30-50+ resolved unique setups per decision group and multiple regimes.",
        },
    }


def write_json_temp(path: Path, payload: Mapping[str, Any]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, sort_keys=True, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())


def write_csv_temp(path: Path, rows: Sequence[Mapping[str, Any]], columns: Sequence[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in columns})
        handle.flush()
        os.fsync(handle.fileno())


def publish_staged_files(staged: Mapping[Path, Path]) -> None:
    rollback: dict[Path, Path] = {}
    published: list[Path] = []
    token = f"{os.getpid()}"
    try:
        for target in staged:
            if target.exists():
                backup = target.with_name(f".{target.name}.rollback.{token}")
                shutil.copy2(target, backup)
                rollback[target] = backup
        for target, temp in staged.items():
            os.replace(temp, target)
            published.append(target)
    except Exception:
        for target in reversed(published):
            backup = rollback.get(target)
            try:
                if backup and backup.exists():
                    os.replace(backup, target)
                elif target.exists():
                    target.unlink()
            except OSError:
                pass
        raise
    finally:
        for temp in staged.values():
            if temp.exists():
                try:
                    temp.unlink()
                except OSError:
                    pass
        for backup in rollback.values():
            if backup.exists():
                try:
                    backup.unlink()
                except OSError:
                    pass


def run_audit(
    *,
    project_path: Path,
    data_dir: Path,
    expected_branch: str = EXPECTED_BRANCH_DEFAULT,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    project_path = project_path.resolve()
    data_dir = data_dir.resolve()
    if not project_path.is_dir():
        raise AuditError(f"Project directory not found: {project_path}")
    if not data_dir.is_dir():
        raise AuditError(f"Data directory not found: {data_dir}")

    branch, head = assert_git_context(project_path, expected_branch)
    state_path, event_paths, quality_paths, protected_paths = discover_paths(data_dir)
    source_paths = [state_path, *event_paths, *quality_paths]
    source_before = snapshot_files(source_paths)
    protected_before = snapshot_files(protected_paths)

    loaded = load_audit_data(state_path, event_paths, quality_paths)
    groups = compute_groups(loaded.setups)
    output_dir = (output_dir or data_dir / "reports" / "shadow_outcome_audit").resolve()
    summary = compute_summary(
        project_path=project_path,
        data_dir=data_dir,
        output_dir=output_dir,
        branch=branch,
        head=head,
        loaded=loaded,
        source_snapshots=source_before,
        protected_snapshots=protected_before,
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    token = f"{os.getpid()}"
    targets = {
        output_dir / "shadow_outcome_summary.json": output_dir / f".shadow_outcome_summary.json.tmp.{token}",
        output_dir / "shadow_outcome_setups.csv": output_dir / f".shadow_outcome_setups.csv.tmp.{token}",
        output_dir / "shadow_outcome_groups.csv": output_dir / f".shadow_outcome_groups.csv.tmp.{token}",
        output_dir / "shadow_outcome_invalid_records.csv": output_dir / f".shadow_outcome_invalid_records.csv.tmp.{token}",
    }

    try:
        write_json_temp(targets[output_dir / "shadow_outcome_summary.json"], summary)
        write_csv_temp(
            targets[output_dir / "shadow_outcome_setups.csv"],
            loaded.setups,
            SETUP_COLUMNS,
        )
        write_csv_temp(
            targets[output_dir / "shadow_outcome_groups.csv"],
            groups,
            GROUP_COLUMNS,
        )
        write_csv_temp(
            targets[output_dir / "shadow_outcome_invalid_records.csv"],
            loaded.invalid_records,
            INVALID_COLUMNS,
        )
        verify_unchanged(source_before)
        verify_unchanged(protected_before)
        publish_staged_files(targets)
    except Exception:
        for temp in targets.values():
            if temp.exists():
                try:
                    temp.unlink()
                except OSError:
                    pass
        raise

    return {
        "summary": summary,
        "output_files": [str(path) for path in targets],
        "groups_count": len(groups),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only PowerSell shadow outcome audit report generator."
    )
    parser.add_argument("--project-path", required=True, type=Path)
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument(
        "--expected-branch",
        default=EXPECTED_BRANCH_DEFAULT,
    )
    parser.add_argument("--output-dir", type=Path, default=None)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = run_audit(
            project_path=args.project_path,
            data_dir=args.data_dir,
            expected_branch=args.expected_branch,
            output_dir=args.output_dir,
        )
    except AuditError as exc:
        print(f"SHADOW_OUTCOME_AUDIT_FAILED: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(
            f"SHADOW_OUTCOME_AUDIT_FAILED: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 3

    summary = result["summary"]
    counts = summary["setup_counts"]
    metrics = summary["resolved_outcome_metrics"]
    print("SHADOW_OUTCOME_AUDIT_OK")
    print(f"BRANCH: {summary['git_branch']}")
    print(f"HEAD: {summary['git_head']}")
    print(f"DATA DIRECTORY: {summary['data_directory']}")
    print(f"OUTPUT DIRECTORY: {summary['output_directory']}")
    print(f"VALID SETUPS: {counts['total_valid']}")
    print(f"RESOLVED: {counts['resolved']}")
    print(f"OPEN/TP1_HIT: {counts['open']}/{counts['tp1_hit_open']}")
    print(f"INVALID RECORDS: {summary['invalid_record_count']}")
    print(f"AVERAGE SHADOW R: {metrics['average_shadow_r']}")
    print(f"PROFIT FACTOR R: {metrics['profit_factor_r']}")
    print("MODE=PAPER | EXECUTION=false | LIVE_BLOCKED=true")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
