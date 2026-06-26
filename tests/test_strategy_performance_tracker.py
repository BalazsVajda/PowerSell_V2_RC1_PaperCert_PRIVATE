import csv
import json
import os
import subprocess
import sys
from pathlib import Path

from strategy_performance_tracker import (
    build_performance_payload,
    load_events,
    rebuild_strategy_performance,
    strategy_performance_is_stale,
)


def write_decision(path: Path, **overrides):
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


def write_paper(path: Path, payload: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    exists = path.exists()
    with path.open("a", encoding="utf-8", newline="") as handle:
        fields = ["timestamp_budapest", "run_id", "status", "event_type", "event_id", "symbol", "market", "direction", "order_id", "position_id", "payload_json"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        if not exists:
            writer.writeheader()
        writer.writerow(
            {
                "timestamp_budapest": "2026-06-18 10:00:00",
                "run_id": "test",
                "status": payload["event_type"],
                "event_type": payload["event_type"],
                "event_id": payload["event_id"],
                "symbol": payload.get("symbol", "BTCUSDC"),
                "market": payload.get("market", "SPOT"),
                "direction": payload.get("direction", "LONG"),
                "order_id": payload.get("order_id", payload.get("source_order_id", "")),
                "position_id": payload.get("position_id", ""),
                "payload_json": json.dumps(payload),
            }
        )


def seed_closed_trade(root: Path, *, strategy="pullback_ema25", decision_id="DR-1", order_id="PO-1", position_id="PP-1", pnl=2.0, planned=1.0, source="OFFLINE_FIXTURE"):
    decision_path = root / "logs" / "decision_journal" / "2026-06-18_decisions.jsonl"
    paper_path = root / "logs" / "paper" / "2026-06-18_paper_events.csv"
    write_decision(decision_path, decision_id=decision_id, strategy_name=strategy, market_data_source=source, paper_order={"order_id": order_id})
    write_paper(paper_path, {"event_id": f"E-{order_id}-1", "event_type": "PAPER_ORDER_PLACED", "order_id": order_id, "strategy": strategy, "planned_risk_usdc": planned})
    write_paper(paper_path, {"event_id": f"E-{order_id}-2", "event_type": "PAPER_ORDER_FILLED", "order_id": order_id, "position_id": position_id, "strategy": strategy, "planned_risk_usdc": planned, "position": {"position_id": position_id, "source_order_id": order_id, "strategy": strategy, "opened_at": "2026-06-18T08:00:00+00:00", "planned_risk_usdc": planned, "entry_fee_usdc": 0.1, "estimated_slippage_usdc": 0.2}})
    write_paper(paper_path, {"event_id": f"E-{order_id}-3", "event_type": "PAPER_POSITION_CLOSED", "source_order_id": order_id, "position_id": position_id, "strategy": strategy, "realized_pnl_usdc": pnl, "planned_risk_usdc": planned, "risk_deviation_pct": 0.0, "exit_reason": "TP2_FINAL", "closed_at": "2026-06-18T08:30:00+00:00"})


def test_event_deduplication_and_decision_id_attribution(tmp_path):
    seed_closed_trade(tmp_path)
    write_decision(tmp_path / "logs" / "decision_journal" / "2026-06-18_decisions.jsonl")

    state = rebuild_strategy_performance(tmp_path, source_log_roots=[])
    metrics = state.strategies["pullback_ema25"]["metrics"]

    assert metrics["decisions"] == 1
    assert metrics["trades_closed"] == 1
    assert metrics["expectancy_r"] == 2.0


def test_offline_and_live_statistics_are_separate(tmp_path):
    seed_closed_trade(tmp_path, source="OFFLINE_FIXTURE", order_id="PO-O", position_id="PP-O")
    seed_closed_trade(tmp_path, source="LIVE_BINANCE_PUBLIC", decision_id="DR-L", order_id="PO-L", position_id="PP-L")

    state = rebuild_strategy_performance(tmp_path, source_log_roots=[])
    breakdown = state.strategies["pullback_ema25"]["metrics"]["breakdowns"]["market_data_source"]

    assert breakdown["OFFLINE_FIXTURE"]["trades_closed"] == 1
    assert breakdown["LIVE_BINANCE_PUBLIC"]["trades_closed"] == 1


def test_win_rate_profit_factor_drawdown_consecutive_loss_and_zero_planned_risk(tmp_path):
    seed_closed_trade(tmp_path, order_id="PO-W", position_id="PP-W", pnl=3.0, planned=1.5)
    seed_closed_trade(tmp_path, decision_id="DR-L1", order_id="PO-L1", position_id="PP-L1", pnl=-1.0, planned=1.0)
    seed_closed_trade(tmp_path, decision_id="DR-L2", order_id="PO-L2", position_id="PP-L2", pnl=-2.0, planned=0.0)

    state = rebuild_strategy_performance(tmp_path, source_log_roots=[])
    metrics = state.strategies["pullback_ema25"]["metrics"]

    assert metrics["win_rate"] == 0.333333
    assert metrics["profit_factor"] == 1.0
    assert metrics["max_drawdown_usdc"] == 3.0
    assert metrics["max_consecutive_losses"] == 2
    assert metrics["expectancy_r"] == 0.5


def test_rebuild_idempotent_and_writes_report(tmp_path):
    seed_closed_trade(tmp_path)

    first = rebuild_strategy_performance(tmp_path, source_log_roots=[])
    second = rebuild_strategy_performance(tmp_path, source_log_roots=[])

    assert first.strategies == second.strategies
    assert (tmp_path / "state" / "strategy_performance.json").exists()
    assert (tmp_path / "reports" / "strategy_performance_report.md").exists()


def test_all_three_strategies_have_separate_statistics(tmp_path):
    seed_closed_trade(tmp_path, strategy="pullback_ema25", order_id="PO-1", position_id="PP-1")
    seed_closed_trade(tmp_path, strategy="quick_scalp_pullback", decision_id="DR-2", order_id="PO-2", position_id="PP-2")
    seed_closed_trade(tmp_path, strategy="breakout_momentum", decision_id="DR-3", order_id="PO-3", position_id="PP-3")

    payload = build_performance_payload(load_events(tmp_path, source_log_roots=[]))

    assert payload["pullback_ema25"]["metrics"]["trades_closed"] == 1
    assert payload["quick_scalp_pullback"]["metrics"]["trades_closed"] == 1
    assert payload["breakout_momentum"]["metrics"]["trades_closed"] == 1


def test_fill_rate_uses_filled_over_placed_orders(tmp_path):
    seed_closed_trade(tmp_path, order_id="PO-F", position_id="PP-F")
    write_paper(
        tmp_path / "logs" / "paper" / "2026-06-18_paper_events.csv",
        {"event_id": "E-UNFILLED", "event_type": "PAPER_ORDER_PLACED", "order_id": "PO-U", "strategy": "pullback_ema25", "planned_risk_usdc": 1.0},
    )

    state = rebuild_strategy_performance(tmp_path, source_log_roots=[])
    metrics = state.strategies["pullback_ema25"]["metrics"]

    assert metrics["orders_placed"] == 2
    assert metrics["orders_filled"] == 1
    assert metrics["fill_rate"] == 0.5


def test_average_risk_deviation_is_calculated(tmp_path):
    seed_closed_trade(tmp_path, order_id="PO-R1", position_id="PP-R1")
    seed_closed_trade(tmp_path, decision_id="DR-R2", order_id="PO-R2", position_id="PP-R2")
    paper_path = tmp_path / "logs" / "paper" / "2026-06-18_paper_events.csv"
    rows = list(csv.DictReader(paper_path.open("r", encoding="utf-8")))
    for row in rows:
        payload = json.loads(row["payload_json"])
        if payload.get("event_type") == "PAPER_POSITION_CLOSED" and payload.get("position_id") == "PP-R1":
            payload["risk_deviation_pct"] = 4.0
        if payload.get("event_type") == "PAPER_POSITION_CLOSED" and payload.get("position_id") == "PP-R2":
            payload["risk_deviation_pct"] = 8.0
        row["payload_json"] = json.dumps(payload)
    with paper_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

    state = rebuild_strategy_performance(tmp_path, source_log_roots=[])

    assert state.strategies["pullback_ema25"]["metrics"]["average_risk_deviation_pct"] == 6.0


def test_insufficient_sample_status_is_reported(tmp_path):
    seed_closed_trade(tmp_path)

    state = rebuild_strategy_performance(tmp_path, source_log_roots=[])

    assert state.strategies["pullback_ema25"]["metrics"]["sample_status"] == "INSUFFICIENT_SAMPLE"
    assert state.strategies["pullback_ema25"]["promotion"]["promotion_status"] == "PAPER_PROBATION"


def test_report_cli_does_not_import_runtime_loop():
    result = subprocess.run(
        [sys.executable, "main.py", "--diagnose-help-imports"],
        cwd=Path(__file__).resolve().parents[1],
        text=True,
        capture_output=True,
        check=True,
    )

    loaded = json.loads(result.stdout)
    assert loaded["heavy_runtime_modules"]["paper_broker"] is False

def test_runtime_data_directory_environment_is_used(tmp_path, monkeypatch):
    project_root = tmp_path / "project"
    runtime_root = tmp_path / "runtime_data"
    seed_closed_trade(
        runtime_root,
        strategy="quick_scalp_pullback",
        decision_id="DR-LIVE",
        order_id="PO-LIVE",
        position_id="PP-LIVE",
        source="LIVE_BINANCE_PUBLIC",
    )
    monkeypatch.setenv("POWERSELL_DATA_DIR", str(runtime_root))

    events = load_events(project_root)
    payload = build_performance_payload(events)

    metrics = payload["quick_scalp_pullback"]["metrics"]
    assert metrics["trades_closed"] == 1
    assert metrics["breakdowns"]["market_data_source"]["LIVE_BINANCE_PUBLIC"]["trades_closed"] == 1


def test_strategy_performance_cache_is_stale_when_runtime_log_is_newer(tmp_path, monkeypatch):
    project_root = tmp_path / "project"
    runtime_root = tmp_path / "runtime_data"
    state_path = project_root / "state" / "strategy_performance.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps({"generated_at": "old", "strategies": {}, "auto_weighting": False}),
        encoding="utf-8",
    )
    os.utime(state_path, (1, 1))

    seed_closed_trade(
        runtime_root,
        strategy="quick_scalp_pullback",
        decision_id="DR-NEW",
        order_id="PO-NEW",
        position_id="PP-NEW",
        source="LIVE_BINANCE_PUBLIC",
    )
    monkeypatch.setenv("POWERSELL_DATA_DIR", str(runtime_root))

    assert strategy_performance_is_stale(project_root) is True

    state = rebuild_strategy_performance(project_root)
    assert state.strategies["quick_scalp_pullback"]["metrics"]["trades_closed"] == 1
    assert strategy_performance_is_stale(project_root) is False

