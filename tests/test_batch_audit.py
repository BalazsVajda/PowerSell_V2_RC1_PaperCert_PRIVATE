from __future__ import annotations

import json
from pathlib import Path

from powersell_auto_audit.audit import audit_batch, write_audit_report
from powersell_auto_audit.collect import capture_log_offsets


def _append_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row) + "\n")


def _state(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "paper_equity_usdc": 700,
                "realized_pnl_usdc": 0,
                "daily_pnl_usdc": 0,
                "state_revision": 2,
                "open_positions": [],
                "pending_orders": [],
                "closed_trades": [],
            }
        ),
        encoding="utf-8",
    )


def test_clean_two_cycle_batch(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    state_path = tmp_path / "state" / "paper_state.json"
    offsets = capture_log_offsets(logs)
    audit_path = logs / "audit" / "2026_run_summary.jsonl"
    market_path = logs / "market_data" / "2026_market_data_health.jsonl"
    starts_and_ends: list[dict] = []
    for cycle in (1, 2):
        starts_and_ends.extend(
            [
                {
                    "phase": "START",
                    "cycle": cycle,
                    "run_id": f"r{cycle}",
                    "settings": {
                        "dry_run": True,
                        "enable_execution": False,
                        "trading_mode": "PAPER",
                        "can_live_execute": False,
                        "daily_loss_limit_usdc": 21,
                        "max_active_positions": 2,
                    },
                },
                {
                    "phase": "END",
                    "cycle": cycle,
                    "run_id": f"r{cycle}",
                    "accepted": 1,
                    "rejected": 2,
                    "paper_summary": {"open_positions": 0},
                    "state_continuity_ok": True,
                    "enablement_invariant_ok": True,
                    "cycle_duration_seconds": 1,
                    "configured_interval_seconds": 60,
                },
            ]
        )
    _append_jsonl(audit_path, starts_and_ends)
    _append_jsonl(market_path, [{"status": "OK", "data_age_seconds_1m": 5} for _ in range(2)])
    _state(state_path)

    report = audit_batch(
        batch_id="b1",
        log_dir=logs,
        state_path=state_path,
        offsets=offsets,
        expected_cycles=2,
        process_exit_code=0,
        started_at="2026-01-01T00:00:00+00:00",
    )

    assert report.critical_count == 0
    assert report.warning_count == 0
    assert report.observed_cycles == 2
    paths = write_audit_report(report, tmp_path / "report")
    assert Path(paths["json"]).exists()
    assert "Automatikus kódmódosítás" in Path(paths["markdown"]).read_text(encoding="utf-8")


def test_missing_cycle_is_critical(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    state_path = tmp_path / "state" / "paper_state.json"
    offsets = capture_log_offsets(logs)
    _append_jsonl(
        logs / "audit" / "run.jsonl",
        [
            {
                "phase": "START",
                "cycle": 1,
                "run_id": "r1",
                "settings": {
                    "dry_run": True,
                    "enable_execution": False,
                    "trading_mode": "PAPER",
                    "can_live_execute": False,
                },
            },
            {
                "phase": "END",
                "cycle": 1,
                "run_id": "r1",
                "accepted": 0,
                "state_continuity_ok": True,
                "enablement_invariant_ok": True,
            },
        ],
    )
    _append_jsonl(logs / "market_data" / "health.jsonl", [{"status": "OK"}])
    _state(state_path)

    report = audit_batch(
        batch_id="b2",
        log_dir=logs,
        state_path=state_path,
        offsets=offsets,
        expected_cycles=2,
        process_exit_code=0,
        started_at="2026-01-01T00:00:00+00:00",
    )

    assert report.critical_count >= 1
    assert any(item.code == "CYCLE_COUNT_MISMATCH" for item in report.findings)


def test_live_execution_flag_is_critical(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    state_path = tmp_path / "state" / "paper_state.json"
    offsets = capture_log_offsets(logs)
    _append_jsonl(
        logs / "audit" / "run.jsonl",
        [
            {
                "phase": "START",
                "cycle": 1,
                "run_id": "r1",
                "settings": {
                    "dry_run": False,
                    "enable_execution": True,
                    "trading_mode": "LIVE",
                    "can_live_execute": True,
                },
            },
            {
                "phase": "END",
                "cycle": 1,
                "run_id": "r1",
                "accepted": 1,
                "state_continuity_ok": True,
                "enablement_invariant_ok": True,
            },
        ],
    )
    _append_jsonl(logs / "market_data" / "health.jsonl", [{"status": "OK"}])
    _state(state_path)

    report = audit_batch(
        batch_id="b3",
        log_dir=logs,
        state_path=state_path,
        offsets=offsets,
        expected_cycles=1,
        process_exit_code=0,
        started_at="2026-01-01T00:00:00+00:00",
    )

    assert any(item.code == "PAPER_ONLY_INVARIANT_BROKEN" for item in report.findings)
