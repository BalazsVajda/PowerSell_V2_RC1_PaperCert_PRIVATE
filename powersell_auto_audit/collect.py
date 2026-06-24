from __future__ import annotations

import csv
import json
import os
import shutil
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

LOG_GLOBS = (
    "audit/*.jsonl",
    "errors/*_errors.log",
    "market_data/*_market_data_health.jsonl",
    "scanner/*_accepted.csv",
    "scanner/*_rejected.csv",
    "paper/*_paper_events.csv",
)


def capture_log_offsets(log_dir: str | Path, patterns: Sequence[str] = LOG_GLOBS) -> dict[str, int]:
    root = Path(log_dir)
    offsets: dict[str, int] = {}
    if not root.exists():
        return offsets
    for pattern in patterns:
        for path in root.glob(pattern):
            if path.is_file():
                offsets[path.relative_to(root).as_posix()] = path.stat().st_size
    return offsets


def _read_appended_text(path: Path, *, root: Path, offsets: Mapping[str, int]) -> tuple[str, bool]:
    key = path.relative_to(root).as_posix()
    start = max(0, int(offsets.get(key, 0)))
    size = path.stat().st_size
    truncated = size < start
    if truncated:
        start = 0
    with path.open("rb") as handle:
        handle.seek(start)
        data = handle.read()
    return data.decode("utf-8-sig", errors="replace"), truncated


def iter_new_files(root: Path, pattern: str, offsets: Mapping[str, int]) -> Iterable[tuple[Path, str, bool]]:
    if not root.exists():
        return
    for path in sorted(root.glob(pattern)):
        if path.is_file():
            text, truncated = _read_appended_text(path, root=root, offsets=offsets)
            if text:
                yield path, text, truncated


def parse_jsonl_text(text: str) -> tuple[list[dict[str, Any]], int]:
    records: list[dict[str, Any]] = []
    invalid = 0
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            invalid += 1
            continue
        if isinstance(value, dict):
            records.append(value)
        else:
            invalid += 1
    return records, invalid


def load_new_jsonl(
    root: Path,
    pattern: str,
    offsets: Mapping[str, int],
) -> tuple[list[dict[str, Any]], list[str], int, list[str]]:
    records: list[dict[str, Any]] = []
    source_files: list[str] = []
    invalid_lines = 0
    truncated_files: list[str] = []
    for path, text, truncated in iter_new_files(root, pattern, offsets):
        parsed, invalid = parse_jsonl_text(text)
        records.extend(parsed)
        invalid_lines += invalid
        relative = path.relative_to(root).as_posix()
        source_files.append(relative)
        if truncated:
            truncated_files.append(relative)
    return records, source_files, invalid_lines, truncated_files


def read_new_error_lines(root: Path, offsets: Mapping[str, int]) -> tuple[list[str], list[str], int, list[str]]:
    lines: list[str] = []
    files: list[str] = []
    invalid_json = 0
    truncated_files: list[str] = []
    for path, text, truncated in iter_new_files(root, "errors/*_errors.log", offsets):
        files.append(path.relative_to(root).as_posix())
        if truncated:
            truncated_files.append(path.relative_to(root).as_posix())
        for raw in text.splitlines():
            line = raw.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                lines.append(line)
                invalid_json += 1
                continue
            if isinstance(payload, dict):
                lines.append(str(payload.get("line", payload)))
            else:
                lines.append(str(payload))
    return lines, files, invalid_json, truncated_files


def read_csv_rows(path: Path) -> list[dict[str, str]]:
    try:
        with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
            return [dict(row) for row in csv.DictReader(handle)]
    except (OSError, csv.Error):
        return []


def rows_for_run_ids(log_dir: Path, pattern: str, run_ids: set[str]) -> tuple[list[dict[str, str]], list[str]]:
    if not run_ids or not log_dir.exists():
        return [], []
    rows: list[dict[str, str]] = []
    files: list[str] = []
    for path in sorted(log_dir.glob(pattern)):
        if not path.is_file():
            continue
        matched = [row for row in read_csv_rows(path) if str(row.get("run_id", "")) in run_ids]
        if matched:
            rows.extend(matched)
            files.append(path.relative_to(log_dir).as_posix())
    return rows, files


def number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def int_number(value: Any, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def percentile(values: Sequence[float], fraction: float) -> float | None:
    cleaned = sorted(float(item) for item in values if item is not None)
    if not cleaned:
        return None
    if len(cleaned) == 1:
        return cleaned[0]
    index = (len(cleaned) - 1) * fraction
    lower = int(index)
    upper = min(lower + 1, len(cleaned) - 1)
    weight = index - lower
    return cleaned[lower] * (1.0 - weight) + cleaned[upper] * weight


def system_snapshot(path: Path) -> dict[str, Any]:
    target = path if path.exists() else path.parent
    usage = shutil.disk_usage(target)
    snapshot: dict[str, Any] = {
        "disk_total_bytes": usage.total,
        "disk_used_bytes": usage.used,
        "disk_free_bytes": usage.free,
        "disk_free_pct": round((usage.free / usage.total * 100.0) if usage.total else 0.0, 3),
    }
    try:
        one, five, fifteen = os.getloadavg()
        snapshot.update(load_1m=one, load_5m=five, load_15m=fifteen)
    except (AttributeError, OSError):
        pass
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        values: dict[str, int] = {}
        for line in meminfo.read_text(encoding="utf-8", errors="replace").splitlines():
            if ":" not in line:
                continue
            key, raw = line.split(":", 1)
            parts = raw.strip().split()
            if not parts:
                continue
            try:
                values[key] = int(parts[0]) * 1024
            except ValueError:
                continue
        total = values.get("MemTotal", 0)
        available = values.get("MemAvailable", values.get("MemFree", 0))
        snapshot.update(
            memory_total_bytes=total,
            memory_available_bytes=available,
            memory_available_pct=round((available / total * 100.0) if total else 0.0, 3),
        )
    return snapshot


def load_state_snapshot(state_path: Path) -> tuple[dict[str, Any], str | None]:
    if not state_path.exists():
        return {}, "PAPER_STATE_MISSING"
    try:
        payload = json.loads(state_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        return {}, f"PAPER_STATE_UNREADABLE: {type(exc).__name__}: {exc}"
    if not isinstance(payload, dict):
        return {}, "PAPER_STATE_NOT_OBJECT"
    return payload, None


def duplicate_ids(items: Any, keys: Sequence[str]) -> list[str]:
    if not isinstance(items, list):
        return []
    identifiers: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        value = next((str(item[key]) for key in keys if item.get(key)), "")
        if value:
            identifiers.append(value)
    counts = Counter(identifiers)
    return sorted(value for value, count in counts.items() if count > 1)


def state_metrics(state: Mapping[str, Any]) -> dict[str, Any]:
    open_positions = state.get("open_positions", [])
    pending_orders = state.get("pending_orders", [])
    closed_trades = state.get("closed_trades", [])
    return {
        "paper_equity_usdc": number(state.get("paper_equity_usdc"), 0.0),
        "realized_pnl_usdc": number(state.get("realized_pnl_usdc"), 0.0),
        "daily_pnl_usdc": number(state.get("daily_pnl_usdc"), 0.0),
        "state_revision": int_number(state.get("state_revision"), 0),
        "open_positions": len(open_positions) if isinstance(open_positions, list) else -1,
        "pending_orders": len(pending_orders) if isinstance(pending_orders, list) else -1,
        "closed_trades": len(closed_trades) if isinstance(closed_trades, list) else -1,
        "duplicate_position_ids": duplicate_ids(open_positions, ("position_id", "id")),
        "duplicate_order_ids": duplicate_ids(pending_orders, ("order_id", "id")),
    }
