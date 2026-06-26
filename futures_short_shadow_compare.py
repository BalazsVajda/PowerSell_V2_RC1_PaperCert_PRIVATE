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
from typing import Any, Callable, Iterable, Mapping, Sequence
from zoneinfo import ZoneInfo

import pandas as pd

REPORT_SCHEMA_VERSION = 1
HU_TZ = ZoneInfo("Europe/Budapest")
EXPECTED_BRANCH_DEFAULT = "codex/futures-short-shadow-compare-v1"
SOURCE_REJECT_REASON = "SPOT_SHORT_TILOS"
SOURCE_MARKET = "SPOT"
SOURCE_SIDE = "SHORT"
ALLOWED_TIMEFRAMES = {"1m", "3m", "5m", "15m"}
TERMINAL_STATUS = "RESOLVED"
MIN_SAMPLE_WARNING = 30
DEFAULT_KLINE_LIMIT = 1500

DETAIL_COLUMNS = (
    "report_schema_version",
    "setup_id",
    "symbol",
    "strategy_name",
    "market_regime",
    "reject_reason",
    "primary_timeframe",
    "source_candle_time_utc",
    "source_candle_time_hu",
    "expires_at_utc",
    "expires_at_hu",
    "spot_status",
    "spot_outcome_reason",
    "spot_shadow_outcome_r",
    "spot_entry",
    "spot_sl",
    "spot_tp1",
    "spot_tp2",
    "futures_entry_time_utc",
    "futures_entry_time_hu",
    "futures_entry",
    "futures_sl",
    "futures_tp1",
    "futures_tp2",
    "entry_basis_bps",
    "risk_pct",
    "expected_tp1_r",
    "expected_tp2_r",
    "cost_r",
    "futures_status",
    "futures_first_hit",
    "futures_outcome_reason",
    "futures_resolved_at_utc",
    "futures_resolved_at_hu",
    "futures_gross_outcome_r",
    "futures_net_outcome_r",
    "delta_net_r_vs_spot",
    "futures_mfe_r",
    "futures_mae_r",
    "candles_processed",
    "source_alignment_seconds",
    "last_evaluated_close_time_utc",
    "last_error",
)

GROUP_COLUMNS = (
    "report_schema_version",
    "group_dimension",
    "group_value",
    "total_count",
    "resolved_count",
    "open_count",
    "tp1_hit_open_count",
    "wins_net",
    "losses_net",
    "breakeven_net",
    "win_rate_net_resolved",
    "average_gross_r",
    "average_net_r",
    "median_net_r",
    "population_stdev_net_r",
    "profit_factor_net_r",
    "profit_factor_state",
    "average_delta_net_r_vs_spot",
    "average_mfe_r",
    "average_mae_r",
    "sample_warning",
)

INVALID_COLUMNS = (
    "source_file",
    "setup_id",
    "error_code",
    "error_message",
    "raw_excerpt",
)


class CompareError(RuntimeError):
    """Raised when the comparison cannot safely complete."""


class SourceChangedError(CompareError):
    """Raised when protected source data changes during the comparison."""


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
class LoadedSource:
    setups: list[dict[str, Any]]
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
        raise CompareError(f"Cannot read protected source: {path}: {exc}") from exc
    return FileSnapshot(
        path=str(path.resolve()),
        sha256=sha256_bytes(data),
        size=len(data),
        mtime_ns=stat.st_mtime_ns,
    )


def snapshot_files(paths: Iterable[Path]) -> dict[str, FileSnapshot]:
    result: dict[str, FileSnapshot] = {}
    for path in sorted({item.resolve() for item in paths}, key=lambda item: str(item).lower()):
        snap = snapshot_file(path)
        result[snap.path] = snap
    return result


def verify_unchanged(before: Mapping[str, FileSnapshot]) -> None:
    changed: list[str] = []
    missing: list[str] = []
    for raw_path, old in before.items():
        path = Path(raw_path)
        if not path.is_file():
            missing.append(raw_path)
            continue
        current = snapshot_file(path)
        if current.sha256 != old.sha256 or current.size != old.size:
            changed.append(raw_path)
    if missing or changed:
        pieces: list[str] = []
        if missing:
            pieces.append("missing=" + ", ".join(missing))
        if changed:
            pieces.append("changed=" + ", ".join(changed))
        raise SourceChangedError(
            "Protected source changed during comparison; reports were not published: "
            + "; ".join(pieces)
        )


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
    return parse_datetime_utc(value, field=field).isoformat().replace("+00:00", "Z")


def iso_hu(utc_text: str) -> str:
    if not utc_text:
        return ""
    return parse_datetime_utc(utc_text, field="timestamp").astimezone(HU_TZ).isoformat()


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


def truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def invalid_record(
    *,
    source_file: Path,
    setup_id: str,
    error_code: str,
    error_message: str,
    raw: Any,
) -> dict[str, Any]:
    try:
        excerpt = json.dumps(raw, ensure_ascii=False, sort_keys=True)[:500]
    except Exception:
        excerpt = repr(raw)[:500]
    return {
        "source_file": str(source_file.resolve()),
        "setup_id": setup_id,
        "error_code": error_code,
        "error_message": error_message,
        "raw_excerpt": excerpt,
    }


def discover_paths(data_dir: Path) -> tuple[Path, list[Path]]:
    state_path = data_dir / "logs" / "shadow_outcome" / "shadow_outcome_state.json"
    if not state_path.is_file():
        raise CompareError(f"Shadow outcome state not found: {state_path}")
    protected_candidates = (
        data_dir / "state" / "paper_state.json",
        data_dir / "data" / "paper_state.json",
        data_dir / "paper_state.json",
    )
    protected = [path for path in protected_candidates if path.is_file()]
    return state_path, protected


def validate_source_setup(setup_key: str, raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ValueError("setup record must be an object")
    setup_id = str(raw.get("setup_id") or "")
    if not setup_id:
        raise ValueError("setup_id is empty")
    if setup_id != setup_key:
        raise ValueError(f"setup_id mismatch: key={setup_key}, record={setup_id}")

    symbol = str(raw.get("symbol") or "").upper()
    market = str(raw.get("market") or "").upper()
    side = str(raw.get("side") or "").upper()
    reject_reason = str(raw.get("reject_reason") or "").upper()
    timeframe = str(raw.get("primary_timeframe") or "")
    if not symbol:
        raise ValueError("symbol is empty")
    if timeframe not in ALLOWED_TIMEFRAMES:
        raise ValueError(f"unsupported timeframe: {timeframe}")

    entry = finite_number(raw.get("entry"), field="entry")
    sl = finite_number(raw.get("sl"), field="sl")
    tp1 = finite_number(raw.get("tp1"), field="tp1")
    tp2 = finite_number(raw.get("tp2"), field="tp2")
    assert entry is not None and sl is not None and tp1 is not None and tp2 is not None
    if not (sl > entry > tp1 >= tp2):
        raise ValueError("invalid SHORT level ordering")

    source_utc = iso_utc(raw.get("source_candle_time"), field="source_candle_time")
    expires_utc = iso_utc(raw.get("expires_at"), field="expires_at")
    spot_outcome = finite_number(raw.get("shadow_outcome_r"), field="shadow_outcome_r", optional=True)

    return {
        "setup_id": setup_id,
        "symbol": symbol,
        "market": market,
        "side": side,
        "strategy_name": str(raw.get("strategy_name") or ""),
        "market_regime": str(raw.get("market_regime") or ""),
        "reject_reason": reject_reason,
        "primary_timeframe": timeframe,
        "source_candle_time_utc": source_utc,
        "expires_at_utc": expires_utc,
        "spot_status": str(raw.get("status") or "").upper(),
        "spot_outcome_reason": str(raw.get("outcome_reason") or ""),
        "spot_shadow_outcome_r": spot_outcome,
        "spot_entry": entry,
        "spot_sl": sl,
        "spot_tp1": tp1,
        "spot_tp2": tp2,
    }


def load_source_setups(state_path: Path) -> LoadedSource:
    try:
        payload = json.loads(state_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise CompareError(f"Cannot parse shadow state: {state_path}: {exc}") from exc
    if not isinstance(payload, Mapping):
        raise CompareError("Shadow state root must be an object")
    setups_raw = payload.get("setups")
    if not isinstance(setups_raw, Mapping):
        raise CompareError("Shadow state setups must be an object")

    valid: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    seen: set[str] = set()

    for setup_key in sorted(str(key) for key in setups_raw):
        raw = setups_raw.get(setup_key)
        raw_id = str(raw.get("setup_id") or "") if isinstance(raw, Mapping) else ""
        if isinstance(raw, Mapping):
            preliminary_market = str(raw.get("market") or "").upper()
            preliminary_side = str(raw.get("side") or "").upper()
            preliminary_reason = str(raw.get("reject_reason") or "").upper()
            if (
                preliminary_market != SOURCE_MARKET
                or preliminary_side != SOURCE_SIDE
                or preliminary_reason != SOURCE_REJECT_REASON
            ):
                continue
        try:
            setup = validate_source_setup(setup_key, raw)
        except Exception as exc:
            invalid.append(
                invalid_record(
                    source_file=state_path,
                    setup_id=raw_id or setup_key,
                    error_code="INVALID_SOURCE_SETUP",
                    error_message=str(exc),
                    raw=raw,
                )
            )
            continue

        if (
            setup["market"] != SOURCE_MARKET
            or setup["side"] != SOURCE_SIDE
            or setup["reject_reason"] != SOURCE_REJECT_REASON
        ):
            continue
        if setup["setup_id"] in seen:
            invalid.append(
                invalid_record(
                    source_file=state_path,
                    setup_id=setup["setup_id"],
                    error_code="DUPLICATE_SETUP_ID",
                    error_message="Duplicate eligible setup_id",
                    raw=raw,
                )
            )
            continue
        seen.add(setup["setup_id"])
        valid.append(setup)

    return LoadedSource(
        setups=valid,
        invalid_records=invalid,
        state_schema_version=int(payload.get("schema_version", 0) or 0),
        state_created_at=str(payload.get("created_at") or ""),
        state_updated_at=str(payload.get("updated_at") or ""),
    )


def interval_seconds(interval: str) -> int:
    unit = interval[-1:]
    try:
        amount = int(interval[:-1])
    except ValueError as exc:
        raise ValueError(f"Invalid interval: {interval}") from exc
    factors = {"m": 60, "h": 3600, "d": 86400}
    if unit not in factors or amount <= 0:
        raise ValueError(f"Invalid interval: {interval}")
    return amount * factors[unit]


def prepare_frame(frame: pd.DataFrame) -> pd.DataFrame:
    required = {"open_time", "close_time", "open", "high", "low", "close"}
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError("Missing candle columns: " + ", ".join(sorted(missing)))
    result = frame.copy()
    result["open_time"] = pd.to_datetime(result["open_time"], utc=True, errors="coerce")
    result["close_time"] = pd.to_datetime(result["close_time"], utc=True, errors="coerce")
    for column in ("open", "high", "low", "close"):
        result[column] = pd.to_numeric(result[column], errors="coerce")
    result = result.dropna(subset=["open_time", "close_time", "open", "high", "low", "close"])
    result = result.sort_values("close_time").drop_duplicates(subset=["close_time"], keep="last")
    return result.reset_index(drop=True)


def select_entry_candle(frame: pd.DataFrame, source_time: datetime, timeframe: str) -> pd.Series:
    source_ts = pd.Timestamp(source_time)
    tolerance = pd.Timedelta(seconds=interval_seconds(timeframe))
    candidates = frame[frame["close_time"] >= source_ts]
    if candidates.empty:
        raise ValueError("No futures candle at or after source candle time")
    row = candidates.iloc[0]
    skew = row["close_time"] - source_ts
    if skew < pd.Timedelta(0) or skew > tolerance:
        raise ValueError(f"Futures source alignment outside tolerance: {skew.total_seconds()}s")
    return row


def map_short_levels(setup: Mapping[str, Any], futures_entry: float) -> dict[str, float]:
    spot_entry = float(setup["spot_entry"])
    spot_sl = float(setup["spot_sl"])
    spot_tp1 = float(setup["spot_tp1"])
    spot_tp2 = float(setup["spot_tp2"])
    if not (spot_sl > spot_entry > spot_tp1 >= spot_tp2):
        raise ValueError("Invalid source SHORT levels")
    if futures_entry <= 0:
        raise ValueError("futures_entry must be positive")

    risk_pct = (spot_sl - spot_entry) / spot_entry
    tp1_pct = (spot_entry - spot_tp1) / spot_entry
    tp2_pct = (spot_entry - spot_tp2) / spot_entry
    if risk_pct <= 0 or tp1_pct <= 0 or tp2_pct < tp1_pct:
        raise ValueError("Invalid normalized SHORT distances")

    futures_sl = futures_entry * (1.0 + risk_pct)
    futures_tp1 = futures_entry * (1.0 - tp1_pct)
    futures_tp2 = futures_entry * (1.0 - tp2_pct)
    risk_distance = futures_sl - futures_entry
    return {
        "futures_entry": round(futures_entry, 10),
        "futures_sl": round(futures_sl, 10),
        "futures_tp1": round(futures_tp1, 10),
        "futures_tp2": round(futures_tp2, 10),
        "risk_pct": round(risk_pct, 10),
        "risk_distance": round(risk_distance, 10),
        "expected_tp1_r": round((futures_entry - futures_tp1) / risk_distance, 8),
        "expected_tp2_r": round((futures_entry - futures_tp2) / risk_distance, 8),
    }


def calculate_cost_r(
    *,
    futures_entry: float,
    risk_distance: float,
    fee_rate: float,
    slippage_rate: float,
) -> float:
    if risk_distance <= 0:
        raise ValueError("risk_distance must be positive")
    if fee_rate < 0 or slippage_rate < 0:
        raise ValueError("cost rates must be non-negative")
    round_trip_fraction = 2.0 * (fee_rate + slippage_rate)
    return round((futures_entry * round_trip_fraction) / risk_distance, 8)


def _price_r_short(entry: float, risk_distance: float, price: float) -> float:
    return round((entry - price) / risk_distance, 8)


def evaluate_short_path(
    *,
    setup: Mapping[str, Any],
    frame: pd.DataFrame,
    fee_rate: float,
    slippage_rate: float,
) -> dict[str, Any]:
    prepared = prepare_frame(frame)
    source_time = parse_datetime_utc(setup["source_candle_time_utc"], field="source_candle_time_utc")
    expires_at = parse_datetime_utc(setup["expires_at_utc"], field="expires_at_utc")
    entry_candle = select_entry_candle(prepared, source_time, str(setup["primary_timeframe"]))
    futures_entry = float(entry_candle["close"])
    levels = map_short_levels(setup, futures_entry)
    entry_close_time = entry_candle["close_time"]
    alignment_seconds = round((entry_close_time - pd.Timestamp(source_time)).total_seconds(), 3)
    cost_r = calculate_cost_r(
        futures_entry=futures_entry,
        risk_distance=levels["risk_distance"],
        fee_rate=fee_rate,
        slippage_rate=slippage_rate,
    )

    later = prepared[prepared["close_time"] > entry_close_time].copy()
    status = "OPEN"
    first_hit = ""
    outcome_reason = ""
    resolved_at = ""
    gross_r: float | None = None
    net_r: float | None = None
    mfe_r = 0.0
    mae_r = 0.0
    processed = 0
    last_close = futures_entry
    last_evaluated = ""

    for _, candle in later.iterrows():
        open_time = candle["open_time"]
        close_time = candle["close_time"]
        if open_time >= pd.Timestamp(expires_at):
            gross_r = _price_r_short(futures_entry, levels["risk_distance"], last_close)
            net_r = round(gross_r - cost_r, 8)
            status = TERMINAL_STATUS
            outcome_reason = "TIMEOUT"
            resolved_at = expires_at.isoformat().replace("+00:00", "Z")
            break

        high = float(candle["high"])
        low = float(candle["low"])
        close = float(candle["close"])
        processed += 1
        last_close = close
        last_evaluated = close_time.isoformat().replace("+00:00", "Z")
        mfe_r = max(mfe_r, max(0.0, (futures_entry - low) / levels["risk_distance"]))
        mae_r = max(mae_r, max(0.0, (high - futures_entry) / levels["risk_distance"]))

        sl_hit = high >= levels["futures_sl"]
        tp1_hit = low <= levels["futures_tp1"]
        tp2_hit = low <= levels["futures_tp2"]

        if sl_hit and (tp1_hit or tp2_hit):
            first_hit = first_hit or "AMBIGUOUS_SL_AND_TP"
            gross_r = -1.0
            net_r = round(gross_r - cost_r, 8)
            status = TERMINAL_STATUS
            outcome_reason = "AMBIGUOUS_SL_AND_TP"
            resolved_at = close_time.isoformat().replace("+00:00", "Z")
            break
        if sl_hit:
            first_hit = first_hit or "SL"
            gross_r = -1.0
            net_r = round(gross_r - cost_r, 8)
            status = TERMINAL_STATUS
            outcome_reason = "SL"
            resolved_at = close_time.isoformat().replace("+00:00", "Z")
            break
        if tp2_hit:
            first_hit = first_hit or "TP1_TP2_SAME_CANDLE"
            gross_r = levels["expected_tp2_r"]
            net_r = round(gross_r - cost_r, 8)
            status = TERMINAL_STATUS
            outcome_reason = "TP2"
            resolved_at = close_time.isoformat().replace("+00:00", "Z")
            break
        if tp1_hit and status == "OPEN":
            first_hit = first_hit or "TP1"
            status = "TP1_HIT"

        if close_time >= pd.Timestamp(expires_at):
            gross_r = _price_r_short(futures_entry, levels["risk_distance"], close)
            net_r = round(gross_r - cost_r, 8)
            status = TERMINAL_STATUS
            outcome_reason = "TIMEOUT"
            resolved_at = expires_at.isoformat().replace("+00:00", "Z")
            break

    latest_close = prepared["close_time"].max() if not prepared.empty else pd.NaT
    if status != TERMINAL_STATUS and pd.notna(latest_close) and latest_close >= pd.Timestamp(expires_at):
        gross_r = _price_r_short(futures_entry, levels["risk_distance"], last_close)
        net_r = round(gross_r - cost_r, 8)
        status = TERMINAL_STATUS
        outcome_reason = "TIMEOUT"
        resolved_at = expires_at.isoformat().replace("+00:00", "Z")

    spot_outcome = setup.get("spot_shadow_outcome_r")
    delta = None
    if net_r is not None and spot_outcome is not None:
        delta = round(net_r - float(spot_outcome), 8)

    entry_utc = entry_close_time.isoformat().replace("+00:00", "Z")
    return {
        **dict(setup),
        **levels,
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "source_candle_time_hu": iso_hu(str(setup["source_candle_time_utc"])),
        "expires_at_hu": iso_hu(str(setup["expires_at_utc"])),
        "futures_entry_time_utc": entry_utc,
        "futures_entry_time_hu": iso_hu(entry_utc),
        "entry_basis_bps": round((futures_entry - float(setup["spot_entry"])) / float(setup["spot_entry"]) * 10000.0, 8),
        "cost_r": cost_r,
        "futures_status": status,
        "futures_first_hit": first_hit,
        "futures_outcome_reason": outcome_reason,
        "futures_resolved_at_utc": resolved_at,
        "futures_resolved_at_hu": iso_hu(resolved_at),
        "futures_gross_outcome_r": gross_r,
        "futures_net_outcome_r": net_r,
        "delta_net_r_vs_spot": delta,
        "futures_mfe_r": round(mfe_r, 8),
        "futures_mae_r": round(mae_r, 8),
        "candles_processed": processed,
        "source_alignment_seconds": alignment_seconds,
        "last_evaluated_close_time_utc": last_evaluated,
        "last_error": "",
    }


def mean_or_none(values: Sequence[float]) -> float | None:
    return round(statistics.fmean(values), 8) if values else None


def median_or_none(values: Sequence[float]) -> float | None:
    return round(statistics.median(values), 8) if values else None


def stdev_or_none(values: Sequence[float]) -> float | None:
    return round(statistics.pstdev(values), 8) if values else None


def profit_factor(values: Sequence[float]) -> tuple[float | None, str, float, float]:
    positive = round(sum(value for value in values if value > 0), 8)
    negative_abs = round(abs(sum(value for value in values if value < 0)), 8)
    if negative_abs == 0:
        if positive > 0:
            return None, "INFINITE", positive, negative_abs
        return None, "UNDEFINED", positive, negative_abs
    return round(positive / negative_abs, 8), "FINITE", positive, negative_abs


def metrics_for(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    resolved = [row for row in rows if row.get("futures_status") == TERMINAL_STATUS and row.get("futures_net_outcome_r") is not None]
    net = [float(row["futures_net_outcome_r"]) for row in resolved]
    gross = [float(row["futures_gross_outcome_r"]) for row in resolved if row.get("futures_gross_outcome_r") is not None]
    deltas = [float(row["delta_net_r_vs_spot"]) for row in resolved if row.get("delta_net_r_vs_spot") is not None]
    mfe = [float(row["futures_mfe_r"]) for row in rows]
    mae = [float(row["futures_mae_r"]) for row in rows]
    wins = sum(1 for value in net if value > 0)
    losses = sum(1 for value in net if value < 0)
    breakeven = sum(1 for value in net if value == 0)
    pf, pf_state, positive, negative_abs = profit_factor(net)
    return {
        "total_count": len(rows),
        "resolved_count": len(resolved),
        "open_count": sum(1 for row in rows if row.get("futures_status") == "OPEN"),
        "tp1_hit_open_count": sum(1 for row in rows if row.get("futures_status") == "TP1_HIT"),
        "wins_net": wins,
        "losses_net": losses,
        "breakeven_net": breakeven,
        "win_rate_net_resolved": round(wins / len(resolved), 8) if resolved else None,
        "average_gross_r": mean_or_none(gross),
        "average_net_r": mean_or_none(net),
        "median_net_r": median_or_none(net),
        "population_stdev_net_r": stdev_or_none(net),
        "profit_factor_net_r": pf,
        "profit_factor_state": pf_state,
        "positive_net_r_sum": positive,
        "negative_net_r_abs_sum": negative_abs,
        "average_delta_net_r_vs_spot": mean_or_none(deltas),
        "average_mfe_r": mean_or_none(mfe),
        "average_mae_r": mean_or_none(mae),
    }


def compute_groups(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for dimension in ("symbol", "market_regime", "strategy_name", "futures_outcome_reason"):
        buckets: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for row in rows:
            buckets[str(row.get(dimension) or "UNKNOWN")].append(row)
        for value in sorted(buckets):
            metrics = metrics_for(buckets[value])
            result.append(
                {
                    "report_schema_version": REPORT_SCHEMA_VERSION,
                    "group_dimension": dimension,
                    "group_value": value,
                    **{key: metrics.get(key) for key in GROUP_COLUMNS if key not in {"report_schema_version", "group_dimension", "group_value", "sample_warning"}},
                    "sample_warning": "LOW_SAMPLE" if metrics["resolved_count"] < MIN_SAMPLE_WARNING else "",
                }
            )
    return result


def assert_git_context(project_path: Path, expected_branch: str) -> tuple[str, str]:
    try:
        branch = subprocess.check_output(
            ["git", "branch", "--show-current"], cwd=project_path, text=True, encoding="utf-8"
        ).strip()
        head = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=project_path, text=True, encoding="utf-8"
        ).strip()
    except Exception as exc:
        raise CompareError(f"Cannot read git context: {exc}") from exc
    if branch != expected_branch:
        raise CompareError(f"Unexpected branch: {branch}; expected: {expected_branch}")
    return branch, head


def atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    temp.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8")
    os.replace(temp, path)


def write_csv_temp(path: Path, rows: Sequence[Mapping[str, Any]], columns: Sequence[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in columns})


def publish_reports_atomic(
    *,
    output_dir: Path,
    summary: Mapping[str, Any],
    details: Sequence[Mapping[str, Any]],
    groups: Sequence[Mapping[str, Any]],
    invalid: Sequence[Mapping[str, Any]],
) -> list[str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    token = str(os.getpid())
    targets = {
        output_dir / "futures_short_shadow_summary.json": output_dir / f".futures_short_shadow_summary.json.tmp.{token}",
        output_dir / "futures_short_shadow_setups.csv": output_dir / f".futures_short_shadow_setups.csv.tmp.{token}",
        output_dir / "futures_short_shadow_groups.csv": output_dir / f".futures_short_shadow_groups.csv.tmp.{token}",
        output_dir / "futures_short_shadow_invalid_records.csv": output_dir / f".futures_short_shadow_invalid_records.csv.tmp.{token}",
    }
    rollback: dict[Path, Path] = {}
    published: list[Path] = []
    try:
        targets_list = list(targets.items())
        atomic_write_json(targets_list[0][1], summary)
        write_csv_temp(targets_list[1][1], details, DETAIL_COLUMNS)
        write_csv_temp(targets_list[2][1], groups, GROUP_COLUMNS)
        write_csv_temp(targets_list[3][1], invalid, INVALID_COLUMNS)
        for target, staged in targets.items():
            if target.exists():
                backup = output_dir / f".{target.name}.rollback.{token}"
                shutil.copy2(target, backup)
                rollback[target] = backup
            os.replace(staged, target)
            published.append(target)
        return [str(path) for path in targets]
    except Exception:
        for target in reversed(published):
            backup = rollback.get(target)
            try:
                if backup is not None and backup.exists():
                    os.replace(backup, target)
                elif target.exists():
                    target.unlink()
            except OSError:
                pass
        raise
    finally:
        for staged in targets.values():
            if staged.exists():
                try:
                    staged.unlink()
                except OSError:
                    pass
        for backup in rollback.values():
            if backup.exists():
                try:
                    backup.unlink()
                except OSError:
                    pass


def run_compare(
    *,
    project_path: Path,
    data_dir: Path,
    expected_branch: str = EXPECTED_BRANCH_DEFAULT,
    output_dir: Path | None = None,
    client: Any | None = None,
    fee_rate: float | None = None,
    slippage_rate: float | None = None,
    kline_limit: int = DEFAULT_KLINE_LIMIT,
) -> dict[str, Any]:
    project_path = project_path.resolve()
    data_dir = data_dir.resolve()
    if not project_path.is_dir():
        raise CompareError(f"Project directory not found: {project_path}")
    if not data_dir.is_dir():
        raise CompareError(f"Data directory not found: {data_dir}")

    branch, head = assert_git_context(project_path, expected_branch)
    state_path, paper_paths = discover_paths(data_dir)
    protected_before = snapshot_files([state_path, *paper_paths])
    loaded = load_source_setups(state_path)

    if client is None or fee_rate is None or slippage_rate is None:
        sys.path.insert(0, str(project_path))
        try:
            from binance_public import BinancePublicClient
            from config import SETTINGS
        except Exception as exc:
            raise CompareError(f"Cannot import PowerSell runtime modules: {exc}") from exc
        if client is None:
            client = BinancePublicClient(
                SETTINGS.spot_base_url,
                SETTINGS.futures_base_url,
                timeout=SETTINGS.request_timeout_sec,
            )
        if fee_rate is None:
            fee_rate = float(SETTINGS.fee_rate)
        if slippage_rate is None:
            slippage_rate = float(SETTINGS.slippage_rate)

    assert client is not None and fee_rate is not None and slippage_rate is not None
    cache: dict[tuple[str, str], pd.DataFrame] = {}
    details: list[dict[str, Any]] = []
    invalid = list(loaded.invalid_records)

    for setup in loaded.setups:
        key = (str(setup["symbol"]), str(setup["primary_timeframe"]))
        try:
            if key not in cache:
                cache[key] = client.klines(
                    key[0], key[1], market="futures", limit=int(kline_limit)
                )
            details.append(
                evaluate_short_path(
                    setup=setup,
                    frame=cache[key],
                    fee_rate=fee_rate,
                    slippage_rate=slippage_rate,
                )
            )
        except Exception as exc:
            invalid.append(
                invalid_record(
                    source_file=state_path,
                    setup_id=str(setup.get("setup_id") or ""),
                    error_code="FUTURES_REPLAY_FAILED",
                    error_message=f"{type(exc).__name__}: {exc}",
                    raw=setup,
                )
            )

    groups = compute_groups(details)
    metrics = metrics_for(details)
    output_dir = (output_dir or data_dir / "reports" / "futures_short_shadow_compare").resolve()
    generated_at = datetime.now(tz=HU_TZ).isoformat()
    summary = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "report_generated_at_hu": generated_at,
        "project_path": str(project_path),
        "git_branch": branch,
        "git_head": head,
        "data_directory": str(data_dir),
        "output_directory": str(output_dir),
        "mode": "PAPER",
        "execution": False,
        "live_blocked": True,
        "analysis_only": True,
        "source_filter": {
            "market": SOURCE_MARKET,
            "side": SOURCE_SIDE,
            "reject_reason": SOURCE_REJECT_REASON,
        },
        "mapping_method": "Preserve source SHORT risk/target percentages; anchor to futures close aligned with source candle close.",
        "intrabar_policy": "AMBIGUOUS_SL_AND_TP resolves conservatively at -1R gross.",
        "cost_model": {
            "fee_rate_per_side": fee_rate,
            "slippage_rate_per_side": slippage_rate,
            "round_trip_cost_applied": True,
            "funding_applied": False,
            "funding_reason": "Quick-scalp maximum hold is below one hour; funding excluded from v1 comparison.",
        },
        "state_schema_version": loaded.state_schema_version,
        "state_created_at": loaded.state_created_at,
        "state_updated_at": loaded.state_updated_at,
        "source_file": str(state_path.resolve()),
        "protected_source_snapshots": [item.as_dict() for item in protected_before.values()],
        "eligible_source_setup_count": len(loaded.setups),
        "successful_replay_count": len(details),
        "invalid_record_count": len(invalid),
        "futures_request_count": len(cache),
        "metrics": metrics,
        "futures_outcome_reason_distribution": dict(
            sorted(Counter(str(row.get("futures_outcome_reason") or "OPEN") for row in details).items())
        ),
        "symbol_distribution": dict(sorted(Counter(str(row.get("symbol") or "") for row in details).items())),
    }

    verify_unchanged(protected_before)
    files = publish_reports_atomic(
        output_dir=output_dir,
        summary=summary,
        details=details,
        groups=groups,
        invalid=invalid,
    )
    verify_unchanged(protected_before)
    return {"summary": summary, "output_files": files, "details": details, "groups": groups}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only SPOT_SHORT_TILOS to Binance Futures SHORT shadow comparison."
    )
    parser.add_argument("--project-path", required=True, type=Path)
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--expected-branch", default=EXPECTED_BRANCH_DEFAULT)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--kline-limit", type=int, default=DEFAULT_KLINE_LIMIT)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = run_compare(
            project_path=args.project_path,
            data_dir=args.data_dir,
            expected_branch=args.expected_branch,
            output_dir=args.output_dir,
            kline_limit=args.kline_limit,
        )
    except CompareError as exc:
        print(f"FUTURES_SHORT_SHADOW_COMPARE_FAILED: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(
            f"FUTURES_SHORT_SHADOW_COMPARE_FAILED: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 3

    summary = result["summary"]
    metrics = summary["metrics"]
    print("FUTURES_SHORT_SHADOW_COMPARE_OK")
    print(f"BRANCH: {summary['git_branch']}")
    print(f"HEAD: {summary['git_head']}")
    print(f"DATA DIRECTORY: {summary['data_directory']}")
    print(f"OUTPUT DIRECTORY: {summary['output_directory']}")
    print(f"ELIGIBLE SOURCE SETUPS: {summary['eligible_source_setup_count']}")
    print(f"SUCCESSFUL REPLAYS: {summary['successful_replay_count']}")
    print(f"INVALID RECORDS: {summary['invalid_record_count']}")
    print(f"RESOLVED FUTURES: {metrics['resolved_count']}")
    print(f"AVERAGE NET FUTURES R: {metrics['average_net_r']}")
    print(f"PROFIT FACTOR NET R: {metrics['profit_factor_net_r']}")
    print("MODE=PAPER | EXECUTION=false | LIVE_BLOCKED=true | ANALYSIS_ONLY=true")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
