from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from time_utils import today_budapest, ts_budapest


@dataclass(frozen=True)
class LogWriteResult:
    ok: bool
    path: Path
    error: str = ""
    fallback_path: Path | None = None


def safe_append_jsonl(path: str | Path, row: dict[str, Any]) -> LogWriteResult:
    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        return LogWriteResult(True, target)
    except PermissionError as exc:
        return _handle_log_write_failed(target, row, exc)


def safe_append_csv(path: str | Path, fields: list[str], row: dict[str, Any]) -> LogWriteResult:
    target = Path(path)
    safe_row = {field: row.get(field, "") for field in fields}
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        exists = target.exists() and target.stat().st_size > 0
        with target.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            if not exists:
                writer.writeheader()
            writer.writerow(safe_row)
        return LogWriteResult(True, target)
    except PermissionError as exc:
        return _handle_log_write_failed(target, {"fields": fields, "row": safe_row}, exc)


def critical_log_write_failed(mode: str, result: LogWriteResult) -> bool:
    return (not result.ok) and str(mode).upper().replace("-", "_") in {"LIVE", "TESTNET", "LIVE_DRY_RUN"}


def critical_no_trade_payload(mode: str, result: LogWriteResult) -> dict[str, Any]:
    return {
        "mode": str(mode).upper().replace("-", "_"),
        "can_place_live_order": False,
        "decision": "NO_TRADE",
        "reason": "CRITICAL_LOG_WRITE_FAILED",
        "path": str(result.path),
        "error": result.error,
    }


def _handle_log_write_failed(path: Path, payload: dict[str, Any], exc: PermissionError) -> LogWriteResult:
    print(f"LOG_WRITE_FAILED: {path}")
    fallback = path.parents[1] / "log_errors" / f"{today_budapest()}_log_errors.jsonl" if len(path.parents) > 1 else Path("logs") / "log_errors" / f"{today_budapest()}_log_errors.jsonl"
    row = {
        "timestamp_hu": ts_budapest(),
        "failed_path": str(path),
        "error": f"{type(exc).__name__}: {exc}",
        "payload": payload,
    }
    try:
        fallback.parent.mkdir(parents=True, exist_ok=True)
        with fallback.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        return LogWriteResult(False, path, str(exc), fallback)
    except Exception as fallback_exc:  # noqa: BLE001
        print(f"LOG_WRITE_FAILED fallback_failed={fallback}: {type(fallback_exc).__name__}: {fallback_exc}")
        return LogWriteResult(False, path, str(exc), None)
