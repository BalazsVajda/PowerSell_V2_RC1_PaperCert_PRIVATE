from __future__ import annotations

import statistics
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .collect import (
    int_number,
    load_new_jsonl,
    load_state_snapshot,
    number,
    percentile,
    read_new_error_lines,
    rows_for_run_ids,
    state_metrics,
    system_snapshot,
)


@dataclass
class AuditContext:
    log_dir: Path
    expected_cycles: int
    process_exit_code: int
    summaries: list[dict[str, Any]]
    starts: list[dict[str, Any]]
    ends: list[dict[str, Any]]
    cycle_rows: dict[int, list[dict[str, Any]]]
    missing_cycles: list[int]
    duplicate_cycles: dict[str, int]
    accepted_rows: list[dict[str, str]]
    rejected_rows: list[dict[str, str]]
    paper_rows: list[dict[str, str]]
    market_rows: list[dict[str, Any]]
    error_lines: list[str]
    settings: dict[str, Any]
    state_error: str | None
    state_info: dict[str, Any]
    system: dict[str, Any]
    invalid_lines: int
    truncated_files: list[str]
    source_files: list[str]

    @property
    def observed_cycles(self) -> int:
        return len(self.cycle_rows)


def _settings_from_starts(starts: list[dict[str, Any]]) -> dict[str, Any]:
    for row in starts:
        value = row.get("settings")
        if isinstance(value, dict):
            return value
    return {}


def _cycle_map(rows: list[dict[str, Any]]) -> dict[int, list[dict[str, Any]]]:
    result: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        cycle = int_number(row.get("cycle"), 0)
        if cycle > 0:
            result.setdefault(cycle, []).append(row)
    return result


def build_context(
    *,
    log_dir: str | Path,
    state_path: str | Path,
    offsets: Mapping[str, int],
    expected_cycles: int,
    process_exit_code: int,
) -> AuditContext:
    root = Path(log_dir)
    summaries, summary_files, invalid_summary, truncated_summary = load_new_jsonl(root, "audit/*.jsonl", offsets)
    market_rows, market_files, invalid_market, truncated_market = load_new_jsonl(
        root, "market_data/*_market_data_health.jsonl", offsets
    )
    error_lines, error_files, invalid_errors, truncated_errors = read_new_error_lines(root, offsets)
    starts = [row for row in summaries if str(row.get("phase", "")).upper() == "START"]
    ends = [row for row in summaries if str(row.get("phase", "")).upper() == "END"]
    cycle_rows = _cycle_map(ends)
    missing = [value for value in range(1, expected_cycles + 1) if value not in cycle_rows]
    duplicates = {str(cycle): len(rows) for cycle, rows in cycle_rows.items() if len(rows) > 1}
    run_ids = {str(row.get("run_id", "")) for row in summaries if row.get("run_id")}
    accepted, accepted_files = rows_for_run_ids(root, "scanner/*_accepted.csv", run_ids)
    rejected, rejected_files = rows_for_run_ids(root, "scanner/*_rejected.csv", run_ids)
    paper, paper_files = rows_for_run_ids(root, "paper/*_paper_events.csv", run_ids)
    state, state_error = load_state_snapshot(Path(state_path))
    files = summary_files + market_files + error_files + accepted_files + rejected_files + paper_files
    return AuditContext(
        log_dir=root,
        expected_cycles=expected_cycles,
        process_exit_code=process_exit_code,
        summaries=summaries,
        starts=starts,
        ends=ends,
        cycle_rows=cycle_rows,
        missing_cycles=missing,
        duplicate_cycles=duplicates,
        accepted_rows=accepted,
        rejected_rows=rejected,
        paper_rows=paper,
        market_rows=market_rows,
        error_lines=error_lines,
        settings=_settings_from_starts(starts),
        state_error=state_error,
        state_info=state_metrics(state) if state else {},
        system=system_snapshot(root),
        invalid_lines=invalid_summary + invalid_market + invalid_errors,
        truncated_files=sorted(set(truncated_summary + truncated_market + truncated_errors)),
        source_files=sorted(set(files)),
    )


def market_reason_counts(rows: list[dict[str, Any]]) -> Counter[str]:
    reasons: Counter[str] = Counter()
    for row in rows:
        raw = row.get("reasons", [])
        if isinstance(raw, list):
            reasons.update(str(value) for value in raw if value)
        elif raw:
            reasons[str(raw)] += 1
    return reasons


def metrics(context: AuditContext) -> dict[str, Any]:
    ends = context.ends
    market_status = Counter(str(row.get("status", "UNKNOWN")).upper() for row in context.market_rows)
    market_reasons = market_reason_counts(context.market_rows)
    non_ok = sum(count for key, count in market_status.items() if key != "OK")
    market_ratio = non_ok / len(context.market_rows) if context.market_rows else 0.0
    accepted_total = sum(int_number(row.get("accepted"), 0) for row in ends)
    rejected_total = sum(int_number(row.get("rejected"), 0) for row in ends)
    no_candidate = sum(int_number(row.get("accepted"), 0) == 0 for row in ends)
    no_candidate_ratio = no_candidate / context.observed_cycles if context.observed_cycles else 0.0
    reject_reasons = Counter(str(row.get("reason", "")) for row in context.rejected_rows if row.get("reason"))
    end_reasons = Counter(str(row.get("reason", "")) for row in ends if row.get("reason"))
    durations = [number(row.get("cycle_duration_seconds"), -1.0) for row in ends]
    durations = [value for value in durations if value >= 0]
    gaps = [number(row.get("actual_cycle_start_gap_seconds"), -1.0) for row in ends]
    gaps = [value for value in gaps if value >= 0]
    intervals = [number(row.get("configured_interval_seconds"), 0.0) for row in ends]
    ages = [
        number(row.get(key), -1.0)
        for row in context.market_rows
        for key in ("data_age_seconds_1m", "data_age_seconds_5m", "data_age_seconds_15m")
    ]
    ages = [value for value in ages if value >= 0]
    configured_interval = max(intervals, default=0.0)
    return {
        "run_summary_records": len(context.summaries),
        "start_records": len(context.starts),
        "end_records": len(ends),
        "unique_cycles": context.observed_cycles,
        "missing_cycles_count": len(context.missing_cycles),
        "duplicate_cycles": context.duplicate_cycles,
        "accepted_total": accepted_total,
        "accepted_csv_rows": len(context.accepted_rows),
        "rejected_total": rejected_total,
        "rejected_csv_rows": len(context.rejected_rows),
        "paper_event_rows": len(context.paper_rows),
        "paper_orders_placed": sum(int_number(row.get("paper_orders_placed"), 0) for row in ends),
        "paper_orders_skipped": sum(int_number(row.get("paper_orders_skipped"), 0) for row in ends),
        "shadow_trades": sum(int_number(row.get("shadow_trades"), 0) for row in ends),
        "no_candidate_cycles": no_candidate,
        "no_candidate_ratio": round(no_candidate_ratio, 6),
        "top_end_reasons": end_reasons.most_common(20),
        "top_reject_reasons": reject_reasons.most_common(20),
        "market_data_records": len(context.market_rows),
        "market_data_non_ok_ratio": round(market_ratio, 6),
        "market_data_status_counts": dict(market_status),
        "market_data_reason_counts": dict(market_reasons),
        "max_data_age_seconds": max(ages) if ages else None,
        "cycle_duration_median_seconds": statistics.median(durations) if durations else None,
        "cycle_duration_p95_seconds": percentile(durations, 0.95),
        "cycle_start_gap_p95_seconds": percentile(gaps, 0.95),
        "configured_interval_seconds": configured_interval or None,
        "state": context.state_info,
        "system": context.system,
        "settings_safety": {
            "dry_run": context.settings.get("dry_run"),
            "enable_execution": context.settings.get("enable_execution"),
            "trading_mode": context.settings.get("trading_mode"),
            "can_live_execute": context.settings.get("can_live_execute"),
        },
    }
