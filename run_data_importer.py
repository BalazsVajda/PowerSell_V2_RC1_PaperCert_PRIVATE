from __future__ import annotations

import csv
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from strategy_performance_schema import STRATEGIES
from strategy_performance_tracker import EventStore, build_performance_payload
from time_utils import ts_budapest

LEGACY_FIELD_MISSING = "LEGACY_FIELD_MISSING"
DEFAULT_ANALYSIS_ROOT = Path(os.getenv("POWERSELL_ANALYSIS_DIR", "C:/PowerSellAnalysis"))


@dataclass(frozen=True)
class ImportResult:
    source_dir: Path
    target_dir: Path
    run_id: str
    source_manifest_before: dict[str, Any]
    source_manifest_after: dict[str, Any]
    source_changed_during_import: bool
    report_json: Path
    report_markdown: Path
    payload: dict[str, Any]


def import_run_data(
    source_dir: str | Path,
    *,
    analysis_root: str | Path = DEFAULT_ANALYSIS_ROOT,
    command: str = "import",
) -> ImportResult:
    source = Path(source_dir).resolve()
    if not source.exists() or not source.is_dir():
        raise FileNotFoundError(f"RUN_DATA_SOURCE_NOT_FOUND: {source}")
    manifest_before = build_source_manifest(source)
    run_id = _run_id(source, manifest_before)
    target = Path(analysis_root) / run_id
    events, import_summary = load_read_only_run_events(source)
    strategies = build_performance_payload(events)
    manifest_after = build_source_manifest(source)
    source_changed = manifest_before["manifest_hash"] != manifest_after["manifest_hash"]
    payload = {
        "schema": "powersell_imported_run_report_v1",
        "generated_at": ts_budapest(),
        "command": command,
        "paper_only": True,
        "execution_enabled": False,
        "can_live_execute": False,
        "source_dir": str(source),
        "target_dir": str(target),
        "run_id": run_id,
        "source_manifest_before": manifest_before,
        "source_manifest_after": manifest_after,
        "source_changed_during_import": source_changed,
        "warning": "SOURCE_DATA_CHANGED_DURING_IMPORT" if source_changed else "",
        "legacy_missing_marker": LEGACY_FIELD_MISSING,
        "import_summary": import_summary,
        "strategies": strategies,
    }
    report_json, report_md = write_import_reports(target, payload)
    return ImportResult(
        source_dir=source,
        target_dir=target,
        run_id=run_id,
        source_manifest_before=manifest_before,
        source_manifest_after=manifest_after,
        source_changed_during_import=source_changed,
        report_json=report_json,
        report_markdown=report_md,
        payload=payload,
    )


def build_source_manifest(source_dir: str | Path) -> dict[str, Any]:
    source = Path(source_dir).resolve()
    entries: list[dict[str, Any]] = []
    aggregate = hashlib.sha256()
    if not source.exists():
        return {"source_dir": str(source), "file_count": 0, "files": [], "manifest_hash": hashlib.sha256(b"").hexdigest()}
    for path in sorted(item for item in source.rglob("*") if item.is_file()):
        relative = path.relative_to(source).as_posix()
        digest = _file_sha256(path)
        stat = path.stat()
        entry = {
            "path": relative,
            "size_bytes": stat.st_size,
            "sha256": digest,
        }
        entries.append(entry)
        aggregate.update(relative.encode("utf-8", errors="replace"))
        aggregate.update(str(stat.st_size).encode("ascii"))
        aggregate.update(digest.encode("ascii"))
    return {
        "source_dir": str(source),
        "file_count": len(entries),
        "files": entries,
        "manifest_hash": aggregate.hexdigest(),
    }


def load_read_only_run_events(source_dir: str | Path) -> tuple[EventStore, dict[str, Any]]:
    source = Path(source_dir)
    log_root = source / "logs" if (source / "logs").exists() else source
    decisions, decision_missing = _load_decisions(log_root / "decision_journal")
    paper_events, paper_missing = _load_paper_events(log_root / "paper")
    summary = {
        "source_files": {
            "decision_journal": _count_files(log_root / "decision_journal", "*_decisions.jsonl"),
            "paper_events": _count_files(log_root / "paper", "*_paper_events.csv"),
            "audit_summary": _count_files(log_root / "audit", "*_run_summary.jsonl"),
            "market_data_health": _count_files(log_root / "market_data", "*_market_data_health.jsonl"),
            "scanner_accepted": _count_files(log_root / "scanner", "*_accepted.csv"),
            "scanner_rejected": _count_files(log_root / "scanner", "*_rejected.csv"),
        },
        "rows": {
            "decisions": len(decisions),
            "paper_events": len(paper_events),
            "audit_summary": _count_jsonl_rows(log_root / "audit", "*_run_summary.jsonl"),
            "market_data_health": _count_jsonl_rows(log_root / "market_data", "*_market_data_health.jsonl"),
            "scanner_accepted": _count_csv_rows(log_root / "scanner", "*_accepted.csv"),
            "scanner_rejected": _count_csv_rows(log_root / "scanner", "*_rejected.csv"),
        },
        "legacy_missing_fields": dict(sorted({**decision_missing, **paper_missing}.items())),
        "deduplication": {
            "decision_id": True,
            "event_id": True,
            "order_id": True,
            "position_id": True,
        },
    }
    return EventStore(decisions=decisions, paper_events=paper_events), summary


def write_import_reports(target_dir: str | Path, payload: dict[str, Any]) -> tuple[Path, Path]:
    target = Path(target_dir)
    reports = target / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    json_path = reports / "imported_run_report.json"
    md_path = reports / "imported_run_report.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md_path.write_text(_markdown_report(payload), encoding="utf-8")
    return json_path, md_path


def print_import_result(result: ImportResult) -> None:
    print("READ-ONLY RUN IMPORT:")
    print(f"- source: {result.source_dir}")
    print(f"- target: {result.target_dir}")
    print(f"- run_id: {result.run_id}")
    print(f"- source_manifest_before: {result.source_manifest_before['manifest_hash']}")
    print(f"- source_manifest_after: {result.source_manifest_after['manifest_hash']}")
    if result.source_changed_during_import:
        print("SOURCE_DATA_CHANGED_DURING_IMPORT")
    print("PAPER_ONLY=true")
    print("EXECUTION=False")
    print("can_live_execute=false")
    print(f"- report_json: {result.report_json}")
    print(f"- report_markdown: {result.report_markdown}")
    for name in STRATEGIES:
        metrics = result.payload.get("strategies", {}).get(name, {}).get("metrics", {})
        print(
            f"- {name}: decisions={metrics.get('decisions', 0)}, trades={metrics.get('trades_closed', 0)}, "
            f"expectancy_r={metrics.get('expectancy_r', 0)}, PF={metrics.get('profit_factor', 0)}"
        )


def _load_decisions(path: Path) -> tuple[list[dict[str, Any]], dict[str, int]]:
    rows: list[dict[str, Any]] = []
    missing: dict[str, int] = {}
    seen: set[str] = set()
    for file_path in sorted(path.glob("*_decisions.jsonl")) if path.exists() else []:
        for raw in _read_jsonl(file_path):
            decision_id = _string(raw.get("decision_id"))
            key = decision_id if decision_id != LEGACY_FIELD_MISSING else _fallback_key(raw, file_path)
            if key in seen:
                continue
            seen.add(key)
            row = dict(raw)
            for field in ("decision_id", "strategy_name", "strategy_version", "market_regime", "market_data_source"):
                if not _has_value(row.get(field)):
                    row[field] = LEGACY_FIELD_MISSING
                    missing[f"decision.{field}"] = missing.get(f"decision.{field}", 0) + 1
            rows.append(row)
    return rows, missing


def _load_paper_events(path: Path) -> tuple[list[dict[str, Any]], dict[str, int]]:
    rows: list[dict[str, Any]] = []
    missing: dict[str, int] = {}
    seen: set[str] = set()
    for file_path in sorted(path.glob("*_paper_events.csv")) if path.exists() else []:
        with file_path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
            for raw in csv.DictReader(handle):
                payload = _parse_json(raw.get("payload_json", "{}"))
                event_id = _string(payload.get("event_id") or raw.get("event_id"))
                order_id = _string(payload.get("order_id") or payload.get("source_order_id") or raw.get("order_id"))
                position_id = _string(payload.get("position_id") or raw.get("position_id"))
                event_type = _string(payload.get("event_type") or raw.get("event_type"))
                key = _paper_dedupe_key(event_type, event_id, order_id, position_id)
                if key in seen:
                    continue
                seen.add(key)
                if event_type == LEGACY_FIELD_MISSING:
                    missing["paper.event_type"] = missing.get("paper.event_type", 0) + 1
                for field in ("strategy", "symbol", "market", "direction"):
                    if not _has_value(payload.get(field)):
                        # Count missing legacy fields, but do not write LEGACY_FIELD_MISSING
                        # into payload. Close/partial-close events often omit strategy and
                        # must inherit it from the earlier filled position.
                        missing[f"paper.{field}"] = missing.get(f"paper.{field}", 0) + 1
                payload["event_type"] = event_type
                rows.append({**raw, "payload": payload})
    return rows, missing


def _markdown_report(payload: dict[str, Any]) -> str:
    lines = [
        "# Imported Run Report",
        "",
        f"Generated: {payload['generated_at']}",
        f"Source: {payload['source_dir']}",
        f"Run ID: {payload['run_id']}",
        "",
        f"source_manifest_before: {payload['source_manifest_before']['manifest_hash']}",
        f"source_manifest_after: {payload['source_manifest_after']['manifest_hash']}",
        f"source_changed_during_import: {str(payload['source_changed_during_import']).lower()}",
        "",
        "PAPER_ONLY=true",
        "EXECUTION=False",
        "can_live_execute=false",
        "",
        "## Source Summary",
        "",
        "```json",
        json.dumps(payload.get("import_summary", {}), ensure_ascii=False, indent=2, sort_keys=True),
        "```",
        "",
        "## Strategies",
        "",
    ]
    for name in STRATEGIES:
        item = payload.get("strategies", {}).get(name, {})
        metrics = item.get("metrics", {})
        lines.extend(
            [
                f"### {name}",
                "",
                f"- decisions: {metrics.get('decisions', 0)}",
                f"- candidates: {metrics.get('candidates', 0)}",
                f"- orders placed: {metrics.get('orders_placed', 0)}",
                f"- orders filled: {metrics.get('orders_filled', 0)}",
                f"- trades closed: {metrics.get('trades_closed', 0)}",
                f"- wins/losses: {metrics.get('wins', 0)}/{metrics.get('losses', 0)}",
                f"- net PnL: {metrics.get('net_pnl_usdc', 0)} USDC",
                f"- expectancy R: {metrics.get('expectancy_r', 0)}",
                f"- profit factor: {metrics.get('profit_factor', 0)}",
                f"- drawdown: {metrics.get('max_drawdown_usdc', 0)} USDC / {metrics.get('max_drawdown_pct', 0)}%",
                f"- risk deviation: {metrics.get('average_risk_deviation_pct', 0)}%",
                f"- reject reasons: {json.dumps(metrics.get('reject_reasons', {}), ensure_ascii=False, sort_keys=True)}",
                f"- market regime breakdown: {json.dumps(metrics.get('breakdowns', {}).get('market_regime', {}), ensure_ascii=False, sort_keys=True)}",
                "",
            ]
        )
    return "\n".join(lines)


def _run_id(source: Path, manifest: dict[str, Any]) -> str:
    safe_name = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in source.name) or "run"
    return f"{safe_name}_{manifest['manifest_hash'][:12]}"


def _paper_dedupe_key(event_type: str, event_id: str, order_id: str, position_id: str) -> str:
    if event_type == "PAPER_ORDER_PLACED" and order_id != LEGACY_FIELD_MISSING:
        return f"{event_type}|order|{order_id}"
    if event_type == "PAPER_ORDER_FILLED":
        if position_id != LEGACY_FIELD_MISSING:
            return f"{event_type}|position|{position_id}"
        if order_id != LEGACY_FIELD_MISSING:
            return f"{event_type}|order|{order_id}"
    if event_type in {"PAPER_POSITION_CLOSED", "PAPER_PARTIAL_CLOSE"} and position_id != LEGACY_FIELD_MISSING:
        return f"{event_type}|position|{position_id}"
    if event_id != LEGACY_FIELD_MISSING:
        return f"{event_type}|event|{event_id}"
    return "|".join((event_type, event_id, order_id, position_id))


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _count_files(path: Path, pattern: str) -> int:
    return len(list(path.glob(pattern))) if path.exists() else 0


def _count_jsonl_rows(path: Path, pattern: str) -> int:
    return sum(len(_read_jsonl(file_path)) for file_path in sorted(path.glob(pattern))) if path.exists() else 0


def _count_csv_rows(path: Path, pattern: str) -> int:
    if not path.exists():
        return 0
    count = 0
    for file_path in sorted(path.glob(pattern)):
        with file_path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
            count += sum(1 for _row in csv.DictReader(handle))
    return count


def _parse_json(raw: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _fallback_key(row: dict[str, Any], path: Path) -> str:
    return json.dumps(row, ensure_ascii=False, sort_keys=True) + "|" + path.name


def _has_value(value: Any) -> bool:
    return value is not None and str(value).strip() != ""


def _string(value: Any) -> str:
    return str(value).strip() if _has_value(value) else LEGACY_FIELD_MISSING
