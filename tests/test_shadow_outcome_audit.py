import csv
import json
import subprocess
from pathlib import Path

import pytest

import shadow_outcome_audit as audit


def init_git_repo(path: Path, branch: str = audit.EXPECTED_BRANCH_DEFAULT) -> None:
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "Test"], check=True)
    (path / "README.txt").write_text("test\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "README.txt"], check=True)
    subprocess.run(["git", "-C", str(path), "commit", "-qm", "initial"], check=True)
    subprocess.run(["git", "-C", str(path), "branch", "-M", branch], check=True)


def setup_row(
    setup_id: str,
    *,
    status: str = "RESOLVED",
    outcome_r: float | None = 2.0,
    outcome_reason: str = "TP2",
    resolved_at: str = "2026-06-26T04:10:00Z",
    strategy: str = "quick_scalp_pullback",
    symbol: str = "BTCUSDC",
    regime: str = "FAST_PULLBACK",
    reject_reason: str = "TEST_REJECT",
    mfe_r: float = 2.1,
    mae_r: float = 0.4,
) -> dict:
    return {
        "setup_id": setup_id,
        "decision_id": f"DR-{setup_id}",
        "source_status": "REJECTED",
        "symbol": symbol,
        "market": "SPOT",
        "side": "LONG",
        "strategy_name": strategy,
        "strategy_version": "2.0",
        "market_regime": regime,
        "market_data_source": "LIVE_BINANCE_PUBLIC",
        "reject_reason": reject_reason,
        "hypothesis_source": "GENERIC_ATR_OBSERVER",
        "primary_timeframe": "1m",
        "source_candle_time": "2026-06-26T04:00:00Z",
        "registered_at": "2026-06-26T06:00:01+02:00",
        "expires_at": "2026-06-26T04:15:00Z",
        "timeout_seconds": 900,
        "entry": 100.0,
        "sl": 98.0,
        "tp1": 102.0,
        "tp2": 104.0,
        "risk_distance": 2.0,
        "expected_tp1_r": 1.0,
        "expected_tp2_r": 2.0,
        "status": status,
        "first_hit": "TP1" if status == "RESOLVED" else "",
        "first_hit_at": "2026-06-26T04:05:00Z" if status == "RESOLVED" else "",
        "tp1_hit": status == "RESOLVED" and outcome_r is not None and outcome_r > 0,
        "tp2_hit": status == "RESOLVED" and outcome_r is not None and outcome_r >= 2,
        "sl_hit": status == "RESOLVED" and outcome_r == -1,
        "mfe_r": mfe_r,
        "mae_r": mae_r,
        "shadow_outcome_r": outcome_r,
        "outcome_reason": outcome_reason if status == "RESOLVED" else "",
        "resolved_at": resolved_at if status == "RESOLVED" else "",
        "duration_seconds": 600.0 if status == "RESOLVED" else None,
        "candles_processed": 10,
        "last_evaluated_close_time": "2026-06-26T04:10:00Z",
        "last_price": 104.0,
        "last_error": "",
    }


def build_data_tree(tmp_path: Path, setups: dict[str, dict]) -> tuple[Path, Path, Path]:
    project = tmp_path / "project"
    data_dir = tmp_path / "data"
    project.mkdir()
    init_git_repo(project)

    shadow_dir = data_dir / "logs" / "shadow_outcome"
    quality_dir = data_dir / "logs" / "decision_quality"
    shadow_dir.mkdir(parents=True)
    quality_dir.mkdir(parents=True)
    state_path = shadow_dir / "shadow_outcome_state.json"
    state_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "created_at": "2026-06-26T06:00:00+02:00",
                "updated_at": "2026-06-26T06:10:00+02:00",
                "setups": setups,
            }
        ),
        encoding="utf-8",
    )
    return project, data_dir, state_path


def test_metric_block_and_max_loss_streak():
    rows = []
    for index, value in enumerate((2.0, -1.0, -0.5, 0.0, 0.5), start=1):
        raw = setup_row(
            f"SU-{index}",
            outcome_r=value,
            outcome_reason="TP2" if value > 0 else "SL" if value < 0 else "TIMEOUT",
            resolved_at=f"2026-06-26T04:{index:02d}:00Z",
            mfe_r=max(0.0, value),
        )
        rows.append(audit.validate_setup(f"SU-{index}", raw))

    metrics = audit.metric_block(rows)
    assert metrics["resolved_count"] == 5
    assert metrics["wins"] == 2
    assert metrics["losses"] == 2
    assert metrics["breakeven"] == 1
    assert metrics["win_rate_resolved"] == 0.4
    assert metrics["positive_r_sum"] == 2.5
    assert metrics["negative_r_abs_sum"] == 1.5
    assert metrics["profit_factor_r"] == pytest.approx(1.66666667)
    assert audit.max_consecutive_losses(rows) == 2


def test_timezone_conversion_uses_budapest_dst():
    assert audit.iso_hu_from_utc("2026-06-26T04:00:00Z") == "2026-06-26T06:00:00+02:00"
    assert audit.iso_hu_from_utc("2026-01-26T04:00:00Z") == "2026-01-26T05:00:00+01:00"


def test_full_audit_is_read_only_and_writes_expected_reports(tmp_path):
    setups = {
        "SU-win": setup_row("SU-win", outcome_r=2.0, outcome_reason="TP2"),
        "SU-loss": setup_row(
            "SU-loss",
            outcome_r=-1.0,
            outcome_reason="SL",
            resolved_at="2026-06-26T04:11:00Z",
            symbol="ETHUSDC",
            regime="RANGE",
            mfe_r=0.3,
            mae_r=1.1,
        ),
        "SU-open": setup_row(
            "SU-open",
            status="OPEN",
            outcome_r=None,
            outcome_reason="",
            resolved_at="",
            mfe_r=1.6,
            mae_r=0.2,
        ),
    }
    project, data_dir, state_path = build_data_tree(tmp_path, setups)

    event_path = data_dir / "logs" / "shadow_outcome" / "2026-06-26_shadow_outcomes.jsonl"
    event_path.write_text(
        json.dumps({"event_type": "REGISTERED", "setup_id": "SU-win"}) + "\n"
        + json.dumps({"event_type": "EVALUATION_ERROR", "setup_id": "SU-open"}) + "\n",
        encoding="utf-8",
    )
    quality_path = data_dir / "logs" / "decision_quality" / "2026-06-26_decision_quality.jsonl"
    quality_path.write_text(
        json.dumps(
            {
                "timestamp_hu": "2026-06-26T06:00:00+02:00",
                "setup_id": "SU-win",
                "unique_setup": True,
                "symbol": "BTCUSDC",
                "market": "SPOT",
                "side": "LONG",
                "strategy_name": "quick_scalp_pullback",
                "market_regime": "FAST_PULLBACK",
                "primary_timeframe": "1m",
                "source_candle_time": "2026-06-26T04:00:00Z",
                "rsi_1m": 48.2,
                "ema25_1m": 99.8,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    paper_state = data_dir / "state" / "paper_state.json"
    paper_state.parent.mkdir(parents=True)
    paper_state.write_text('{"open_positions": [], "pending_orders": []}\n', encoding="utf-8")

    protected_before = {
        path: audit.snapshot_file(path).sha256
        for path in (state_path, event_path, quality_path, paper_state)
    }
    result = audit.run_audit(project_path=project, data_dir=data_dir)
    protected_after = {
        path: audit.snapshot_file(path).sha256
        for path in (state_path, event_path, quality_path, paper_state)
    }
    assert protected_before == protected_after

    output = data_dir / "reports" / "shadow_outcome_audit"
    expected = {
        "shadow_outcome_summary.json",
        "shadow_outcome_setups.csv",
        "shadow_outcome_groups.csv",
        "shadow_outcome_invalid_records.csv",
    }
    assert {Path(path).name for path in result["output_files"]} == expected
    assert expected.issubset({path.name for path in output.iterdir()})

    summary = json.loads((output / "shadow_outcome_summary.json").read_text(encoding="utf-8"))
    assert summary["setup_counts"] == {
        "total_valid": 3,
        "unique_setup_ids": 3,
        "open": 1,
        "tp1_hit_open": 0,
        "resolved": 2,
    }
    assert summary["resolved_outcome_metrics"]["profit_factor_r"] == 2.0
    assert summary["tracker_errors"]["evaluation_error_event_count"] == 1
    assert summary["mode"] == "PAPER"
    assert summary["execution"] is False
    assert summary["live_blocked"] is True

    with (output / "shadow_outcome_setups.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    win = next(row for row in rows if row["setup_id"] == "SU-win")
    assert win["rsi_1m"] == "48.2"
    assert win["ema25_1m"] == "99.8"
    assert win["decision_quality_match_count"] == "1"


def test_invalid_jsonl_and_invalid_setup_are_exported(tmp_path):
    setups = {
        "SU-good": setup_row("SU-good"),
        "SU-bad": {"setup_id": "SU-bad", "status": "BROKEN"},
    }
    project, data_dir, _ = build_data_tree(tmp_path, setups)
    quality_path = data_dir / "logs" / "decision_quality" / "2026-06-26_decision_quality.jsonl"
    quality_path.write_text("{bad json}\n" + json.dumps({"unique_setup": True}) + "\n", encoding="utf-8")

    result = audit.run_audit(project_path=project, data_dir=data_dir)
    summary = result["summary"]
    assert summary["setup_counts"]["total_valid"] == 1
    assert summary["invalid_record_count"] == 3

    invalid_path = data_dir / "reports" / "shadow_outcome_audit" / "shadow_outcome_invalid_records.csv"
    with invalid_path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    codes = {row["error_code"] for row in rows}
    assert codes == {"INVALID_SETUP", "INVALID_JSON", "MISSING_SETUP_ID"}


def test_wrong_branch_is_rejected_before_report_write(tmp_path):
    project, data_dir, _ = build_data_tree(tmp_path, {"SU-one": setup_row("SU-one")})
    subprocess.run(["git", "-C", str(project), "branch", "-M", "wrong-branch"], check=True)

    with pytest.raises(audit.AuditError, match="Wrong branch"):
        audit.run_audit(project_path=project, data_dir=data_dir)

    assert not (data_dir / "reports" / "shadow_outcome_audit").exists()


def test_verify_unchanged_detects_source_mutation(tmp_path):
    path = tmp_path / "source.json"
    path.write_text("one", encoding="utf-8")
    before = audit.snapshot_files([path])
    path.write_text("two", encoding="utf-8")

    with pytest.raises(audit.SourceChangedError, match="changed="):
        audit.verify_unchanged(before)


def test_group_rows_include_low_sample_warning():
    row = audit.validate_setup("SU-one", setup_row("SU-one"))
    groups = audit.compute_groups([row])
    strategy_group = next(
        item
        for item in groups
        if item["group_dimension"] == "strategy_name"
        and item["group_value"] == "quick_scalp_pullback"
    )
    assert strategy_group["resolved_count"] == 1
    assert strategy_group["sample_warning"] == "LOW_SAMPLE_LT_30_RESOLVED"
    assert strategy_group["attained_2r_count"] == 1
