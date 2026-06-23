import csv
import json
import os
import subprocess
import sys
from pathlib import Path

from run_data_importer import LEGACY_FIELD_MISSING, build_source_manifest, import_run_data


def write_decision(source: Path, **overrides):
    path = source / "logs" / "decision_journal" / "2026-06-18_decisions.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "decision_id": "DR-1",
        "timestamp_hu": "2026-06-18 10:00:00",
        "event_type": "candidate_risk_accepted",
        "strategy_name": "pullback_ema25",
        "strategy_version": "v1",
        "market_data_source": "OFFLINE_FIXTURE",
        "market_regime": "TREND",
        "symbol": "BTCUSDC",
        "market": "SPOT",
        "side": "LONG",
        "hard_rule_result": "PASS",
        "paper_order": {"order_id": "PO-1"},
    }
    row.update(overrides)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row) + "\n")


def write_paper(source: Path, payload: dict):
    path = source / "logs" / "paper" / "2026-06-18_paper_events.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    exists = path.exists()
    fields = ["timestamp_budapest", "run_id", "status", "event_type", "event_id", "symbol", "market", "direction", "order_id", "position_id", "payload_json"]
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        if not exists:
            writer.writeheader()
        writer.writerow(
            {
                "timestamp_budapest": "2026-06-18 10:00:00",
                "run_id": "fixture",
                "status": payload.get("event_type", ""),
                "event_type": payload.get("event_type", ""),
                "event_id": payload.get("event_id", ""),
                "symbol": payload.get("symbol", "BTCUSDC"),
                "market": payload.get("market", "SPOT"),
                "direction": payload.get("direction", "LONG"),
                "order_id": payload.get("order_id", payload.get("source_order_id", "")),
                "position_id": payload.get("position_id", ""),
                "payload_json": json.dumps(payload),
            }
        )


def seed_closed_trade(source: Path, *, strategy="pullback_ema25", decision_id="DR-1", order_id="PO-1", position_id="PP-1", pnl=2.0, planned=1.0):
    write_decision(source, decision_id=decision_id, strategy_name=strategy, paper_order={"order_id": order_id})
    write_paper(source, {"event_id": f"E-{order_id}-placed", "event_type": "PAPER_ORDER_PLACED", "order_id": order_id, "strategy": strategy, "planned_risk_usdc": planned})
    write_paper(source, {"event_id": f"E-{order_id}-filled", "event_type": "PAPER_ORDER_FILLED", "order_id": order_id, "position_id": position_id, "strategy": strategy, "planned_risk_usdc": planned, "position": {"position_id": position_id, "source_order_id": order_id, "strategy": strategy, "opened_at": "2026-06-18T08:00:00+00:00", "planned_risk_usdc": planned}})
    write_paper(source, {"event_id": f"E-{order_id}-closed", "event_type": "PAPER_POSITION_CLOSED", "source_order_id": order_id, "position_id": position_id, "strategy": strategy, "realized_pnl_usdc": pnl, "planned_risk_usdc": planned, "risk_deviation_pct": 3.0, "exit_reason": "TP2_FINAL", "closed_at": "2026-06-18T08:30:00+00:00"})


def seed_auxiliary_logs(source: Path):
    audit = source / "logs" / "audit" / "2026-06-18_run_summary.jsonl"
    market = source / "logs" / "market_data" / "2026-06-18_market_data_health.jsonl"
    scanner = source / "logs" / "scanner"
    audit.parent.mkdir(parents=True, exist_ok=True)
    market.parent.mkdir(parents=True, exist_ok=True)
    scanner.mkdir(parents=True, exist_ok=True)
    audit.write_text(json.dumps({"phase": "END"}) + "\n", encoding="utf-8")
    market.write_text(json.dumps({"status": "OK"}) + "\n", encoding="utf-8")
    (scanner / "2026-06-18_accepted.csv").write_text("symbol,strategy\nBTCUSDC,pullback_ema25\n", encoding="utf-8")
    (scanner / "2026-06-18_rejected.csv").write_text("symbol,strategy,reason\nETHUSDC,pullback_ema25,NO_SETUP\n", encoding="utf-8")


def test_source_folder_remains_unchanged(tmp_path):
    source = tmp_path / "source"
    seed_closed_trade(source)
    seed_auxiliary_logs(source)
    before = build_source_manifest(source)

    result = import_run_data(source, analysis_root=tmp_path / "analysis")

    after = build_source_manifest(source)
    assert before == after
    assert str(result.target_dir).startswith(str(tmp_path / "analysis"))
    assert not (source / "reports").exists()
    assert not (source / "state").exists()
    assert not (source / "runtime").exists()


def test_import_is_idempotent(tmp_path):
    source = tmp_path / "source"
    seed_closed_trade(source)

    first = import_run_data(source, analysis_root=tmp_path / "analysis")
    second = import_run_data(source, analysis_root=tmp_path / "analysis")

    assert first.run_id == second.run_id
    assert first.target_dir == second.target_dir
    assert first.payload["strategies"] == second.payload["strategies"]


def test_duplicate_events_are_not_counted_twice(tmp_path):
    source = tmp_path / "source"
    seed_closed_trade(source)
    write_decision(source)
    write_paper(source, {"event_id": "E-duplicate-new-id", "event_type": "PAPER_ORDER_PLACED", "order_id": "PO-1", "strategy": "pullback_ema25"})

    result = import_run_data(source, analysis_root=tmp_path / "analysis")
    metrics = result.payload["strategies"]["pullback_ema25"]["metrics"]

    assert metrics["decisions"] == 1
    assert metrics["orders_placed"] == 1
    assert metrics["trades_closed"] == 1


def test_legacy_missing_fields_are_safe(tmp_path):
    source = tmp_path / "source"
    write_decision(source, strategy_name="", strategy_version="", market_regime="", market_data_source="")
    write_paper(source, {"event_id": "E-legacy", "event_type": "PAPER_ORDER_PLACED", "order_id": "PO-legacy"})

    result = import_run_data(source, analysis_root=tmp_path / "analysis")

    missing = result.payload["import_summary"]["legacy_missing_fields"]
    assert missing["decision.strategy_name"] == 1
    assert missing["paper.strategy"] == 1
    assert LEGACY_FIELD_MISSING in result.report_json.read_text(encoding="utf-8")


def test_all_three_strategies_are_measured_separately(tmp_path):
    source = tmp_path / "source"
    seed_closed_trade(source, strategy="pullback_ema25", order_id="PO-1", position_id="PP-1")
    seed_closed_trade(source, strategy="quick_scalp_pullback", decision_id="DR-2", order_id="PO-2", position_id="PP-2")
    seed_closed_trade(source, strategy="breakout_momentum", decision_id="DR-3", order_id="PO-3", position_id="PP-3")

    result = import_run_data(source, analysis_root=tmp_path / "analysis")

    assert result.payload["strategies"]["pullback_ema25"]["metrics"]["trades_closed"] == 1
    assert result.payload["strategies"]["quick_scalp_pullback"]["metrics"]["trades_closed"] == 1
    assert result.payload["strategies"]["breakout_momentum"]["metrics"]["trades_closed"] == 1


def test_report_cli_does_not_start_trading_loop(tmp_path):
    source = tmp_path / "source"
    seed_closed_trade(source)
    env = os.environ.copy()
    env["POWERSELL_ANALYSIS_DIR"] = str(tmp_path / "analysis")
    result = subprocess.run(
        [sys.executable, "main.py", "--run-performance-report", str(source)],
        cwd=Path(__file__).resolve().parents[1],
        text=True,
        capture_output=True,
        check=True,
        env=env,
    )

    assert "READ-ONLY RUN IMPORT:" in result.stdout
    assert "RUNTIME_LOCK=ACTIVE" not in result.stdout
    assert "LOOP:" not in result.stdout


def test_live_execution_remains_disabled_in_import_report(tmp_path):
    source = tmp_path / "source"
    seed_closed_trade(source)

    result = import_run_data(source, analysis_root=tmp_path / "analysis")

    assert result.payload["paper_only"] is True
    assert result.payload["execution_enabled"] is False
    assert result.payload["can_live_execute"] is False
