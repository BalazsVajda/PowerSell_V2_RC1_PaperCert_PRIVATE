from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import statistics
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from zoneinfo import ZoneInfo

REPORT_SCHEMA_VERSION = 1
EXPECTED_BRANCH_DEFAULT = "codex/rsi-ema-shadow-sensitivity-v1"
SOURCE_STRATEGY = "quick_scalp_pullback"
HU_TZ = ZoneInfo("Europe/Budapest")
TRAIN_FRACTION_DEFAULT = 0.70
MIN_TRAIN_SAMPLE = 20
MIN_VALIDATION_SAMPLE = 10
GUARDRAIL_VALIDATION_SAMPLE = 20

REQUIRED_COLUMNS = (
    "setup_id",
    "source_candle_time_utc",
    "status",
    "strategy_name",
    "side",
    "market_regime",
    "symbol",
    "reject_reason",
    "shadow_outcome_r",
    "rsi_1m",
    "ema7_1m",
    "ema25_1m",
    "ema7_5m",
    "ema25_5m",
    "ema25_15m",
    "ema99_15m",
    "price_to_ema25_pct_1m",
)

PROFILE_COLUMNS = (
    "report_schema_version",
    "rank",
    "profile_id",
    "rsi_mode",
    "long_rsi_min",
    "long_rsi_max",
    "short_rsi_min",
    "short_rsi_max",
    "ema_mode",
    "max_abs_price_to_ema25_pct_1m",
    "matched_total",
    "matched_train",
    "matched_validation",
    "train_average_r",
    "train_median_r",
    "train_profit_factor_r",
    "train_win_rate",
    "train_max_consecutive_losses",
    "validation_average_r",
    "validation_median_r",
    "validation_profit_factor_r",
    "validation_win_rate",
    "validation_max_consecutive_losses",
    "validation_distinct_symbols",
    "validation_distinct_regimes",
    "guardrail_pass",
    "sample_warning",
)

SELECTED_COLUMNS = (
    "report_schema_version",
    "profile_id",
    "split",
    "setup_id",
    "source_candle_time_utc",
    "source_candle_time_hu",
    "symbol",
    "market_regime",
    "side",
    "reject_reason",
    "rsi_1m",
    "ema7_1m",
    "ema25_1m",
    "ema7_5m",
    "ema25_5m",
    "ema25_15m",
    "ema99_15m",
    "price_to_ema25_pct_1m",
    "shadow_outcome_r",
)

INVALID_COLUMNS = (
    "source_file",
    "line_number",
    "setup_id",
    "error_code",
    "error_message",
    "raw_excerpt",
)


class SensitivityError(RuntimeError):
    """Raised when the read-only sensitivity analysis cannot safely finish."""


class SourceChangedError(SensitivityError):
    """Raised when a protected source changes during analysis."""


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


@dataclass(frozen=True)
class Profile:
    profile_id: str
    rsi_mode: str
    long_rsi_min: float
    long_rsi_max: float
    short_rsi_min: float
    short_rsi_max: float
    ema_mode: str
    max_abs_price_to_ema25_pct_1m: float | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "rsi_mode": self.rsi_mode,
            "long_rsi_min": self.long_rsi_min,
            "long_rsi_max": self.long_rsi_max,
            "short_rsi_min": self.short_rsi_min,
            "short_rsi_max": self.short_rsi_max,
            "ema_mode": self.ema_mode,
            "max_abs_price_to_ema25_pct_1m": self.max_abs_price_to_ema25_pct_1m,
        }


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def snapshot_file(path: Path) -> FileSnapshot:
    try:
        data = path.read_bytes()
        stat = path.stat()
    except OSError as exc:
        raise SensitivityError(f"Cannot read protected source: {path}: {exc}") from exc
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
        details: list[str] = []
        if missing:
            details.append("missing=" + ", ".join(missing))
        if changed:
            details.append("changed=" + ", ".join(changed))
        raise SourceChangedError(
            "Protected source changed during sensitivity analysis; reports were not published: "
            + "; ".join(details)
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


def iso_utc(value: Any, *, field: str) -> str:
    return parse_datetime_utc(value, field=field).isoformat().replace("+00:00", "Z")


def iso_hu(utc_text: str) -> str:
    return parse_datetime_utc(utc_text, field="timestamp").astimezone(HU_TZ).isoformat()


def finite_number(value: Any, *, field: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} is not numeric") from exc
    if not math.isfinite(number):
        raise ValueError(f"{field} is not finite")
    return number


def invalid_record(
    *,
    source_file: Path,
    line_number: int | str,
    setup_id: str,
    error_code: str,
    error_message: str,
    raw: Any,
) -> dict[str, Any]:
    if isinstance(raw, str):
        excerpt = raw.replace("\r", " ").replace("\n", " ")[:500]
    else:
        try:
            excerpt = json.dumps(raw, ensure_ascii=False, sort_keys=True)[:500]
        except Exception:
            excerpt = repr(raw)[:500]
    return {
        "source_file": str(source_file.resolve()),
        "line_number": line_number,
        "setup_id": setup_id,
        "error_code": error_code,
        "error_message": error_message,
        "raw_excerpt": excerpt,
    }


def canonical_row(raw: Mapping[str, Any]) -> dict[str, Any]:
    missing = [column for column in REQUIRED_COLUMNS if column not in raw]
    if missing:
        raise ValueError("missing columns: " + ", ".join(missing))

    setup_id = str(raw.get("setup_id") or "").strip()
    if not setup_id:
        raise ValueError("setup_id is empty")
    if str(raw.get("status") or "").upper() != "RESOLVED":
        raise ValueError("status must be RESOLVED")
    if str(raw.get("strategy_name") or "") != SOURCE_STRATEGY:
        raise ValueError(f"strategy_name must be {SOURCE_STRATEGY}")

    side = str(raw.get("side") or "").upper()
    if side not in {"LONG", "SHORT"}:
        raise ValueError(f"unsupported side: {side}")

    source_time = iso_utc(raw.get("source_candle_time_utc"), field="source_candle_time_utc")
    row = {
        "setup_id": setup_id,
        "source_candle_time_utc": source_time,
        "source_sort": parse_datetime_utc(source_time, field="source_candle_time_utc"),
        "status": "RESOLVED",
        "strategy_name": SOURCE_STRATEGY,
        "side": side,
        "market_regime": str(raw.get("market_regime") or "UNKNOWN").upper(),
        "symbol": str(raw.get("symbol") or "").upper(),
        "reject_reason": str(raw.get("reject_reason") or ""),
        "shadow_outcome_r": finite_number(raw.get("shadow_outcome_r"), field="shadow_outcome_r"),
        "rsi_1m": finite_number(raw.get("rsi_1m"), field="rsi_1m"),
        "ema7_1m": finite_number(raw.get("ema7_1m"), field="ema7_1m"),
        "ema25_1m": finite_number(raw.get("ema25_1m"), field="ema25_1m"),
        "ema7_5m": finite_number(raw.get("ema7_5m"), field="ema7_5m"),
        "ema25_5m": finite_number(raw.get("ema25_5m"), field="ema25_5m"),
        "ema25_15m": finite_number(raw.get("ema25_15m"), field="ema25_15m"),
        "ema99_15m": finite_number(raw.get("ema99_15m"), field="ema99_15m"),
        "price_to_ema25_pct_1m": finite_number(
            raw.get("price_to_ema25_pct_1m"), field="price_to_ema25_pct_1m"
        ),
    }
    if not row["symbol"]:
        raise ValueError("symbol is empty")
    return row


def load_rows(source_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    valid: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    seen: set[str] = set()
    try:
        handle = source_path.open("r", encoding="utf-8-sig", newline="")
    except OSError as exc:
        raise SensitivityError(f"Cannot open source CSV: {source_path}: {exc}") from exc

    with handle:
        reader = csv.DictReader(handle)
        missing_headers = [column for column in REQUIRED_COLUMNS if column not in (reader.fieldnames or [])]
        if missing_headers:
            raise SensitivityError("Source CSV missing required headers: " + ", ".join(missing_headers))
        for line_number, raw in enumerate(reader, start=2):
            setup_id = str(raw.get("setup_id") or "")
            if str(raw.get("status") or "").upper() != "RESOLVED":
                continue
            if str(raw.get("strategy_name") or "") != SOURCE_STRATEGY:
                continue
            try:
                row = canonical_row(raw)
                if row["setup_id"] in seen:
                    raise ValueError("duplicate setup_id")
                seen.add(row["setup_id"])
                valid.append(row)
            except Exception as exc:
                invalid.append(
                    invalid_record(
                        source_file=source_path,
                        line_number=line_number,
                        setup_id=setup_id,
                        error_code="INVALID_SOURCE_ROW",
                        error_message=str(exc),
                        raw=raw,
                    )
                )
    valid.sort(key=lambda item: (item["source_sort"], item["setup_id"]))
    return valid, invalid


def generate_profiles() -> list[Profile]:
    rsi_modes = {
        "BASELINE": (45.0, 68.0, 32.0, 55.0),
        "STRICT": (48.0, 64.0, 36.0, 52.0),
        "WIDE": (42.0, 72.0, 28.0, 60.0),
    }
    ema_modes = (
        "NONE",
        "EMA_5M_DIRECTION",
        "EMA_15M_TREND",
        "EMA_5M_15M_ALIGNED",
        "EMA_ALL_TF_ALIGNED",
    )
    proximity_modes: tuple[float | None, ...] = (None, 0.35, 0.20)
    profiles: list[Profile] = []
    for rsi_name, (long_min, long_max, short_min, short_max) in rsi_modes.items():
        for ema_mode in ema_modes:
            for proximity in proximity_modes:
                proximity_name = "OFF" if proximity is None else f"{proximity:.2f}".replace(".", "P")
                profile_id = f"RSI_{rsi_name}__{ema_mode}__EMA25_{proximity_name}"
                profiles.append(
                    Profile(
                        profile_id=profile_id,
                        rsi_mode=rsi_name,
                        long_rsi_min=long_min,
                        long_rsi_max=long_max,
                        short_rsi_min=short_min,
                        short_rsi_max=short_max,
                        ema_mode=ema_mode,
                        max_abs_price_to_ema25_pct_1m=proximity,
                    )
                )
    return profiles


def _direction_ok(side: str, fast: float, slow: float) -> bool:
    return fast > slow if side == "LONG" else fast < slow


def profile_matches(profile: Profile, row: Mapping[str, Any]) -> bool:
    side = str(row["side"])
    rsi = float(row["rsi_1m"])
    if side == "LONG":
        if not (profile.long_rsi_min <= rsi <= profile.long_rsi_max):
            return False
    else:
        if not (profile.short_rsi_min <= rsi <= profile.short_rsi_max):
            return False

    if profile.max_abs_price_to_ema25_pct_1m is not None:
        if abs(float(row["price_to_ema25_pct_1m"])) > profile.max_abs_price_to_ema25_pct_1m:
            return False

    one_minute = _direction_ok(side, float(row["ema7_1m"]), float(row["ema25_1m"]))
    five_minute = _direction_ok(side, float(row["ema7_5m"]), float(row["ema25_5m"]))
    fifteen_minute = _direction_ok(side, float(row["ema25_15m"]), float(row["ema99_15m"]))

    if profile.ema_mode == "NONE":
        return True
    if profile.ema_mode == "EMA_5M_DIRECTION":
        return five_minute
    if profile.ema_mode == "EMA_15M_TREND":
        return fifteen_minute
    if profile.ema_mode == "EMA_5M_15M_ALIGNED":
        return five_minute and fifteen_minute
    if profile.ema_mode == "EMA_ALL_TF_ALIGNED":
        return one_minute and five_minute and fifteen_minute
    raise ValueError(f"Unsupported EMA mode: {profile.ema_mode}")


def chronological_split(
    rows: Sequence[dict[str, Any]], train_fraction: float = TRAIN_FRACTION_DEFAULT
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    if not 0.5 <= train_fraction <= 0.9:
        raise ValueError("train_fraction must be between 0.5 and 0.9")
    if len(rows) < 2:
        raise SensitivityError("At least two valid resolved rows are required")
    split_index = max(1, min(len(rows) - 1, int(math.floor(len(rows) * train_fraction))))
    train = list(rows[:split_index])
    validation = list(rows[split_index:])
    cutoff = validation[0]["source_candle_time_utc"]
    return train, validation, cutoff


def max_consecutive_losses(rows: Sequence[Mapping[str, Any]]) -> int:
    maximum = 0
    current = 0
    for row in sorted(rows, key=lambda item: (item["source_sort"], item["setup_id"])):
        value = float(row["shadow_outcome_r"])
        if value < 0:
            current += 1
            maximum = max(maximum, current)
        else:
            current = 0
    return maximum


def metric_block(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    values = [float(row["shadow_outcome_r"]) for row in rows]
    if not values:
        return {
            "count": 0,
            "wins": 0,
            "losses": 0,
            "breakeven": 0,
            "win_rate": None,
            "average_r": None,
            "median_r": None,
            "population_stdev_r": None,
            "positive_r_sum": 0.0,
            "negative_r_abs_sum": 0.0,
            "profit_factor_r": None,
            "profit_factor_state": "NO_SAMPLE",
            "max_consecutive_losses": 0,
        }
    positive = sum(value for value in values if value > 0)
    negative = abs(sum(value for value in values if value < 0))
    wins = sum(1 for value in values if value > 0)
    losses = sum(1 for value in values if value < 0)
    breakeven = len(values) - wins - losses
    if negative == 0:
        profit_factor: float | None = None
        state = "INFINITE" if positive > 0 else "UNDEFINED"
    else:
        profit_factor = positive / negative
        state = "FINITE"
    return {
        "count": len(values),
        "wins": wins,
        "losses": losses,
        "breakeven": breakeven,
        "win_rate": wins / len(values),
        "average_r": statistics.fmean(values),
        "median_r": statistics.median(values),
        "population_stdev_r": statistics.pstdev(values) if len(values) > 1 else 0.0,
        "positive_r_sum": positive,
        "negative_r_abs_sum": negative,
        "profit_factor_r": profit_factor,
        "profit_factor_state": state,
        "max_consecutive_losses": max_consecutive_losses(rows),
    }


def _guardrail_pass(metrics: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> bool:
    profit_factor = metrics.get("profit_factor_r")
    return bool(
        int(metrics.get("count") or 0) >= GUARDRAIL_VALIDATION_SAMPLE
        and float(metrics.get("average_r") or 0.0) > 0.0
        and metrics.get("median_r") is not None
        and float(metrics["median_r"]) >= 0.0
        and profit_factor is not None
        and float(profit_factor) > 1.0
        and int(metrics.get("max_consecutive_losses") or 999) <= 8
        and len({str(row["symbol"]) for row in rows}) >= 2
        and len({str(row["market_regime"]) for row in rows}) >= 2
    )


def evaluate_profile(
    profile: Profile,
    train_rows: Sequence[dict[str, Any]],
    validation_rows: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    matched_train = [row for row in train_rows if profile_matches(profile, row)]
    matched_validation = [row for row in validation_rows if profile_matches(profile, row)]
    train_metrics = metric_block(matched_train)
    validation_metrics = metric_block(matched_validation)
    warnings: list[str] = []
    if len(matched_train) < MIN_TRAIN_SAMPLE:
        warnings.append("LOW_TRAIN_SAMPLE")
    if len(matched_validation) < MIN_VALIDATION_SAMPLE:
        warnings.append("LOW_VALIDATION_SAMPLE")
    guardrail = _guardrail_pass(validation_metrics, matched_validation)
    return {
        "profile": profile,
        "matched_train_rows": matched_train,
        "matched_validation_rows": matched_validation,
        "train_metrics": train_metrics,
        "validation_metrics": validation_metrics,
        "guardrail_pass": guardrail,
        "sample_warning": ";".join(warnings),
        "validation_distinct_symbols": len({row["symbol"] for row in matched_validation}),
        "validation_distinct_regimes": len({row["market_regime"] for row in matched_validation}),
    }


def _rank_key(result: Mapping[str, Any]) -> tuple[Any, ...]:
    metrics = result["validation_metrics"]
    count = int(metrics["count"])
    eligible = count >= MIN_VALIDATION_SAMPLE
    average = float(metrics["average_r"]) if metrics["average_r"] is not None else -math.inf
    median = float(metrics["median_r"]) if metrics["median_r"] is not None else -math.inf
    pf = float(metrics["profit_factor_r"]) if metrics["profit_factor_r"] is not None else (-math.inf if count == 0 else math.inf)
    return (eligible, bool(result["guardrail_pass"]), average, median, pf, count)


def profile_csv_row(result: Mapping[str, Any], rank: int) -> dict[str, Any]:
    profile: Profile = result["profile"]
    train = result["train_metrics"]
    validation = result["validation_metrics"]
    return {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "rank": rank,
        **profile.as_dict(),
        "matched_total": int(train["count"]) + int(validation["count"]),
        "matched_train": train["count"],
        "matched_validation": validation["count"],
        "train_average_r": train["average_r"],
        "train_median_r": train["median_r"],
        "train_profit_factor_r": train["profit_factor_r"],
        "train_win_rate": train["win_rate"],
        "train_max_consecutive_losses": train["max_consecutive_losses"],
        "validation_average_r": validation["average_r"],
        "validation_median_r": validation["median_r"],
        "validation_profit_factor_r": validation["profit_factor_r"],
        "validation_win_rate": validation["win_rate"],
        "validation_max_consecutive_losses": validation["max_consecutive_losses"],
        "validation_distinct_symbols": result["validation_distinct_symbols"],
        "validation_distinct_regimes": result["validation_distinct_regimes"],
        "guardrail_pass": result["guardrail_pass"],
        "sample_warning": result["sample_warning"],
    }


def selected_csv_rows(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    profile: Profile = result["profile"]
    output: list[dict[str, Any]] = []
    for split, rows in (
        ("TRAIN", result["matched_train_rows"]),
        ("VALIDATION", result["matched_validation_rows"]),
    ):
        for row in rows:
            output.append(
                {
                    "report_schema_version": REPORT_SCHEMA_VERSION,
                    "profile_id": profile.profile_id,
                    "split": split,
                    "setup_id": row["setup_id"],
                    "source_candle_time_utc": row["source_candle_time_utc"],
                    "source_candle_time_hu": iso_hu(row["source_candle_time_utc"]),
                    "symbol": row["symbol"],
                    "market_regime": row["market_regime"],
                    "side": row["side"],
                    "reject_reason": row["reject_reason"],
                    "rsi_1m": row["rsi_1m"],
                    "ema7_1m": row["ema7_1m"],
                    "ema25_1m": row["ema25_1m"],
                    "ema7_5m": row["ema7_5m"],
                    "ema25_5m": row["ema25_5m"],
                    "ema25_15m": row["ema25_15m"],
                    "ema99_15m": row["ema99_15m"],
                    "price_to_ema25_pct_1m": row["price_to_ema25_pct_1m"],
                    "shadow_outcome_r": row["shadow_outcome_r"],
                }
            )
    return output


def _run_git(project_path: Path, *args: str) -> str:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=project_path,
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", "") or str(exc)
        raise SensitivityError(f"Git command failed: git {' '.join(args)}: {detail}") from exc
    return completed.stdout.strip()


def assert_git_context(project_path: Path, expected_branch: str) -> tuple[str, str]:
    branch = _run_git(project_path, "branch", "--show-current")
    head = _run_git(project_path, "rev-parse", "HEAD")
    if branch != expected_branch:
        raise SensitivityError(f"Wrong branch: expected={expected_branch}, actual={branch}")
    return branch, head


def discover_protected_paths(data_dir: Path, source_path: Path) -> list[Path]:
    candidates = [
        source_path,
        data_dir / "logs" / "shadow_outcome" / "shadow_outcome_state.json",
        data_dir / "state" / "paper_state.json",
        data_dir / "data" / "paper_state.json",
        data_dir / "paper_state.json",
    ]
    paths = [path for path in candidates if path.is_file()]
    if source_path not in paths:
        raise SensitivityError(f"Source audit CSV not found: {source_path}")
    return paths


def write_json_temp(path: Path, payload: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2),
        encoding="utf-8",
    )


def write_csv_temp(path: Path, rows: Sequence[Mapping[str, Any]], columns: Sequence[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in columns})


def publish_staged_files(targets: Mapping[Path, Path]) -> None:
    backups: dict[Path, Path] = {}
    token = str(os.getpid())
    try:
        for target in targets:
            if target.exists():
                backup = target.with_name(f".{target.name}.bak.{token}")
                os.replace(target, backup)
                backups[target] = backup
        for target, staged in targets.items():
            os.replace(staged, target)
        for backup in backups.values():
            if backup.exists():
                backup.unlink()
    except Exception:
        for target in targets:
            if target.exists() and target not in backups:
                try:
                    target.unlink()
                except OSError:
                    pass
        for target, backup in backups.items():
            if backup.exists():
                os.replace(backup, target)
        raise
    finally:
        for staged in targets.values():
            if staged.exists():
                try:
                    staged.unlink()
                except OSError:
                    pass
        for backup in backups.values():
            if backup.exists():
                try:
                    backup.unlink()
                except OSError:
                    pass


def run_sensitivity(
    *,
    project_path: Path,
    data_dir: Path,
    expected_branch: str = EXPECTED_BRANCH_DEFAULT,
    output_dir: Path | None = None,
    source_path: Path | None = None,
    train_fraction: float = TRAIN_FRACTION_DEFAULT,
    git_context: tuple[str, str] | None = None,
) -> dict[str, Any]:
    project_path = project_path.resolve()
    data_dir = data_dir.resolve()
    if not project_path.is_dir():
        raise SensitivityError(f"Project directory not found: {project_path}")
    if not data_dir.is_dir():
        raise SensitivityError(f"Data directory not found: {data_dir}")

    branch, head = git_context or assert_git_context(project_path, expected_branch)
    if branch != expected_branch:
        raise SensitivityError(f"Wrong branch: expected={expected_branch}, actual={branch}")

    source_path = (
        source_path
        or data_dir / "reports" / "shadow_outcome_audit" / "shadow_outcome_setups.csv"
    ).resolve()
    protected_paths = discover_protected_paths(data_dir, source_path)
    protected_before = snapshot_files(protected_paths)

    rows, invalid_rows = load_rows(source_path)
    if not rows:
        raise SensitivityError("No valid resolved quick-scalp rows were found")
    train_rows, validation_rows, cutoff = chronological_split(rows, train_fraction)

    results = [evaluate_profile(profile, train_rows, validation_rows) for profile in generate_profiles()]
    ranked = sorted(results, key=_rank_key, reverse=True)
    for index, result in enumerate(ranked, start=1):
        result["rank"] = index

    baseline_id = "RSI_BASELINE__NONE__EMA25_OFF"
    baseline = next(result for result in ranked if result["profile"].profile_id == baseline_id)
    eligible = [
        result
        for result in ranked
        if int(result["validation_metrics"]["count"]) >= MIN_VALIDATION_SAMPLE
    ]
    best = eligible[0] if eligible else ranked[0]
    guardrail_pass_count = sum(1 for result in ranked if result["guardrail_pass"])

    output_dir = (
        output_dir or data_dir / "reports" / "rsi_ema_shadow_sensitivity"
    ).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    profile_rows = [profile_csv_row(result, int(result["rank"])) for result in ranked]
    selected_rows = selected_csv_rows(best)
    regime_distribution = Counter(row["market_regime"] for row in rows)
    symbol_distribution = Counter(row["symbol"] for row in rows)

    generated_utc = datetime.now(timezone.utc)
    summary = {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "report_generated_at_utc": generated_utc.isoformat().replace("+00:00", "Z"),
        "report_generated_at_hu": generated_utc.astimezone(HU_TZ).isoformat(),
        "project_path": str(project_path),
        "git_branch": branch,
        "git_head": head,
        "data_directory": str(data_dir),
        "source_file": protected_before[str(source_path)].as_dict(),
        "output_directory": str(output_dir),
        "mode": "PAPER",
        "execution": False,
        "live_blocked": True,
        "analysis_only": True,
        "source_strategy": SOURCE_STRATEGY,
        "valid_resolved_rows": len(rows),
        "invalid_record_count": len(invalid_rows),
        "profile_count": len(ranked),
        "split": {
            "train_fraction": train_fraction,
            "train_count": len(train_rows),
            "validation_count": len(validation_rows),
            "validation_start_utc": cutoff,
        },
        "source_distributions": {
            "market_regime": dict(sorted(regime_distribution.items())),
            "symbol": dict(sorted(symbol_distribution.items())),
        },
        "baseline_profile": {
            **baseline["profile"].as_dict(),
            "rank": baseline["rank"],
            "train_metrics": baseline["train_metrics"],
            "validation_metrics": baseline["validation_metrics"],
            "guardrail_pass": baseline["guardrail_pass"],
            "sample_warning": baseline["sample_warning"],
        },
        "best_validation_profile": {
            **best["profile"].as_dict(),
            "rank": best["rank"],
            "train_metrics": best["train_metrics"],
            "validation_metrics": best["validation_metrics"],
            "validation_distinct_symbols": best["validation_distinct_symbols"],
            "validation_distinct_regimes": best["validation_distinct_regimes"],
            "guardrail_pass": best["guardrail_pass"],
            "sample_warning": best["sample_warning"],
        },
        "guardrail_pass_count": guardrail_pass_count,
        "recommendation": "HOLD_ANALYSIS_ONLY",
        "limitations": [
            "This is an exploratory sensitivity analysis, not a strategy backtest or promotion decision.",
            "The same historical cohort is used to compare multiple profiles; multiple-testing and selection bias remain.",
            "Only source-candle RSI/EMA fields are used; no future feature values are used.",
            "No paper state, shadow state, order logic, or live execution setting is modified.",
        ],
    }

    token = str(os.getpid())
    targets = {
        output_dir / "rsi_ema_sensitivity_summary.json": output_dir
        / f".rsi_ema_sensitivity_summary.json.tmp.{token}",
        output_dir / "rsi_ema_sensitivity_profiles.csv": output_dir
        / f".rsi_ema_sensitivity_profiles.csv.tmp.{token}",
        output_dir / "rsi_ema_sensitivity_selected_setups.csv": output_dir
        / f".rsi_ema_sensitivity_selected_setups.csv.tmp.{token}",
        output_dir / "rsi_ema_sensitivity_invalid_records.csv": output_dir
        / f".rsi_ema_sensitivity_invalid_records.csv.tmp.{token}",
    }

    try:
        write_json_temp(targets[output_dir / "rsi_ema_sensitivity_summary.json"], summary)
        write_csv_temp(
            targets[output_dir / "rsi_ema_sensitivity_profiles.csv"],
            profile_rows,
            PROFILE_COLUMNS,
        )
        write_csv_temp(
            targets[output_dir / "rsi_ema_sensitivity_selected_setups.csv"],
            selected_rows,
            SELECTED_COLUMNS,
        )
        write_csv_temp(
            targets[output_dir / "rsi_ema_sensitivity_invalid_records.csv"],
            invalid_rows,
            INVALID_COLUMNS,
        )
        verify_unchanged(protected_before)
        publish_staged_files(targets)
    except Exception:
        for staged in targets.values():
            if staged.exists():
                try:
                    staged.unlink()
                except OSError:
                    pass
        raise

    return {
        "summary": summary,
        "profile_rows": profile_rows,
        "selected_rows": selected_rows,
        "invalid_rows": invalid_rows,
        "output_files": [str(path) for path in targets],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only RSI/EMA shadow sensitivity analysis for PowerSell."
    )
    parser.add_argument("--project-path", required=True, type=Path)
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--expected-branch", default=EXPECTED_BRANCH_DEFAULT)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--source-path", type=Path, default=None)
    parser.add_argument("--train-fraction", type=float, default=TRAIN_FRACTION_DEFAULT)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = run_sensitivity(
            project_path=args.project_path,
            data_dir=args.data_dir,
            expected_branch=args.expected_branch,
            output_dir=args.output_dir,
            source_path=args.source_path,
            train_fraction=args.train_fraction,
        )
    except SensitivityError as exc:
        print(f"RSI_EMA_SHADOW_SENSITIVITY_FAILED: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(
            f"RSI_EMA_SHADOW_SENSITIVITY_FAILED: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 3

    summary = result["summary"]
    best = summary["best_validation_profile"]
    baseline = summary["baseline_profile"]
    print("RSI_EMA_SHADOW_SENSITIVITY_OK")
    print(f"BRANCH: {summary['git_branch']}")
    print(f"HEAD: {summary['git_head']}")
    print(f"DATA DIRECTORY: {summary['data_directory']}")
    print(f"VALID RESOLVED ROWS: {summary['valid_resolved_rows']}")
    print(f"INVALID RECORDS: {summary['invalid_record_count']}")
    print(f"PROFILES EVALUATED: {summary['profile_count']}")
    print(f"BASELINE VALIDATION COUNT: {baseline['validation_metrics']['count']}")
    print(f"BASELINE VALIDATION AVG R: {baseline['validation_metrics']['average_r']}")
    print(f"BEST PROFILE: {best['profile_id']}")
    print(f"BEST VALIDATION COUNT: {best['validation_metrics']['count']}")
    print(f"BEST VALIDATION AVG R: {best['validation_metrics']['average_r']}")
    print(f"BEST VALIDATION PF: {best['validation_metrics']['profit_factor_r']}")
    print(f"GUARDRAIL PASS COUNT: {summary['guardrail_pass_count']}")
    print("RECOMMENDATION: HOLD_ANALYSIS_ONLY")
    print("MODE=PAPER | EXECUTION=false | LIVE_BLOCKED=true | ANALYSIS_ONLY=true")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
