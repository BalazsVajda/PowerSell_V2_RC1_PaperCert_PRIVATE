import json
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd

from candidate_ranker import rank_candidates
from decision_journal import DecisionJournal, REQUIRED_DECISION_FIELDS
from main import enforce_python_baseline, python_baseline_ok
from market_regime_detector import FAST_PULLBACK, TREND_UP
from models import TradeSetup
from paper_broker import PaperBroker
from quick_scalp_strategy import STRATEGY_NAME as QUICK_SCALP_STRATEGY, quick_scalp_position_size
from risk_manager import RiskManager
from strategy_conflict_resolver import resolve_conflicts
from strategy_protocol import StrategyCandidate
from strategy_registry import build_default_registry
from strategy_router import route_strategies


ISOLATED_SUBPROCESS_ENV_KEYS = (
    "POWERSELL_DATA_DIR",
    "PAPER_STATE_PATH",
    "LOG_DIR",
    "POWERSELL_RUNTIME_DIR",
)


def isolated_subprocess_env(data_root: Path) -> dict[str, str]:
    env = os.environ.copy()
    env["POWERSELL_DATA_DIR"] = str(data_root)
    env["PAPER_STATE_PATH"] = str(data_root / "data" / "paper_state.json")
    env["LOG_DIR"] = str(data_root / "logs")
    env["POWERSELL_RUNTIME_DIR"] = str(data_root / "runtime")
    return env


def test_isolated_subprocess_env_overrides_live_runtime_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("POWERSELL_DATA_DIR", "C:/PowerSellDataV2_LIVE_PUBLIC")
    monkeypatch.setenv("PAPER_STATE_PATH", "C:/PowerSellDataV2_LIVE_PUBLIC/data/paper_state.json")
    monkeypatch.setenv("LOG_DIR", "C:/PowerSellDataV2_LIVE_PUBLIC/logs")
    monkeypatch.setenv("POWERSELL_RUNTIME_DIR", "C:/PowerSellDataV2_LIVE_PUBLIC/runtime")

    data_root = tmp_path / "isolated-data"
    env = isolated_subprocess_env(data_root)

    assert env["POWERSELL_DATA_DIR"] == str(data_root)
    assert env["PAPER_STATE_PATH"] == str(data_root / "data" / "paper_state.json")
    assert env["LOG_DIR"] == str(data_root / "logs")
    assert env["POWERSELL_RUNTIME_DIR"] == str(data_root / "runtime")


def candidate(**overrides):
    data = dict(
        strategy_name="pullback_ema25",
        strategy_version="2.0.0",
        symbol="BTCUSDC",
        market="SPOT",
        side="LONG",
        entry=100.0,
        sl=99.0,
        tp1=101.0,
        tp2=103.0,
        rr_raw=3.0,
        rr_after_fee_slippage=2.7,
        confidence=75.0,
        risk_usdc=7.0,
        invalidation="close below invalidation",
        max_duration_seconds=3600,
        next_check_at="2026-06-18T12:00:00+02:00",
        next_check_condition="next closed candle",
        market_regime=TREND_UP,
        setup=TradeSetup(
            symbol="BTCUSDC",
            market="SPOT",
            direction="LONG",
            trend="trend",
            entry_low=100,
            entry_high=100,
            tp1=101,
            tp2=103,
            sl=99,
            rr=3,
            reason="candidate",
            invalidation="close below invalidation",
            strategy="pullback_ema25",
        ),
    )
    data.update(overrides)
    return StrategyCandidate(**data)


def test_default_registry_loads_existing_strategies():
    registry = build_default_registry()
    assert registry.names() == ["breakout_momentum", "pullback_ema25", "quick_scalp_pullback"]


def test_market_regime_routes_only_matching_strategy():
    registry = build_default_registry()
    trend_names = [strategy.name for strategy in route_strategies(registry.all(), TREND_UP, "SPOT")]
    fast_names = [strategy.name for strategy in route_strategies(registry.all(), FAST_PULLBACK, "SPOT")]
    assert trend_names == ["pullback_ema25"]
    assert fast_names == ["quick_scalp_pullback"]


def test_conflict_resolver_keeps_one_candidate_per_symbol_market_side():
    weaker = candidate(confidence=70, rr_after_fee_slippage=2.1)
    stronger = candidate(strategy_name="quick_scalp_pullback", confidence=90, rr_after_fee_slippage=3.2)
    winners = resolve_conflicts(rank_candidates([weaker, stronger]))
    assert len(winners) == 1
    assert winners[0].strategy_name == "quick_scalp_pullback"


def test_ranker_requires_rr_after_fee_and_next_check_condition():
    low_rr = candidate(rr_after_fee_slippage=1.99)
    missing_next_check = candidate(symbol="ETHUSDC", next_check_condition="")
    good = candidate(symbol="SOLUSDC")
    assert rank_candidates([low_rr, missing_next_check, good]) == [good]


def test_hard_risk_reject_is_not_overridden():
    risk = RiskManager()
    rejected_setup = TradeSetup(
        symbol="BTCUSDC",
        market="SPOT",
        direction="SHORT",
        trend="invalid spot short",
        entry_low=100,
        entry_high=100,
        tp1=99,
        tp2=98,
        sl=101,
        rr=2,
        reason="should fail hard risk",
        invalidation="n/a",
        strategy="quick_scalp_pullback",
    )
    decision = risk.validate_setup(rejected_setup)
    assert decision.ok is False
    assert "SPOT_SHORT_TILOS" in decision.reason


def test_decision_journal_writes_jsonl(tmp_path):
    journal = DecisionJournal(tmp_path)
    path = journal.log("candidate_rejected", {"reason": "RISK_REJECT"})
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert rows[-1]["event_type"] == "candidate_rejected"
    assert rows[-1]["notes"] == "RISK_REJECT"
    assert path.parent.name == "decision_journal"


def test_decision_record_is_complete_and_parseable(tmp_path):
    journal = DecisionJournal(tmp_path)
    path = journal.log(
        "candidate_risk_accepted",
        {
            "decision_id": "DR-test",
            "cycle": 3,
            "market_data_source": "OFFLINE_FIXTURE",
            "candidate": candidate().to_dict(),
            "final_action": "SHADOW",
            "execution_status": "NOT_EXECUTED",
            "next_check_condition": "next candle",
        },
    )
    row = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
    assert all(field in row for field in REQUIRED_DECISION_FIELDS)
    assert row["decision_id"] == "DR-test"
    assert row["market_data_source"] == "OFFLINE_FIXTURE"
    assert row["next_check_condition"]


def test_hard_fail_record_cannot_be_paper_action(tmp_path):
    journal = DecisionJournal(tmp_path)
    path = journal.log(
        "paper_order_skipped",
        {
            "decision_id": "DR-fail",
            "hard_rule_result": "FAIL",
            "final_action": "PAPER_PENDING",
            "risk_reasons": ["SPOT_SHORT_TILOS"],
            "next_check_condition": "blocked",
        },
    )
    row = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
    assert row["hard_rule_result"] == "FAIL"
    assert row["final_action"] == "REJECT"


def test_quick_scalp_broker_payload_caps_notional_at_140(tmp_path):
    setup = TradeSetup(
        symbol="BTCUSDC",
        market="SPOT",
        direction="LONG",
        trend="quick",
        entry_low=100,
        entry_high=100,
        tp1=101,
        tp2=105,
        sl=99,
        rr=5,
        reason="quick",
        invalidation="timeout",
        strategy=QUICK_SCALP_STRATEGY,
    )
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700, market_data_source="OFFLINE_FIXTURE")
    oversized = quick_scalp_position_size(setup, equity_usdc=5000)
    ok, reason, order = broker.place_order_from_setup(setup, oversized)
    assert ok, reason
    payload = order.to_dict()
    assert payload["notional"] <= 140.01
    assert payload["max_notional_usdc"] == 140
    assert payload["notional_cap_applied"] is True
    assert payload["equity_at_entry"] == 700
    assert payload["max_quick_scalp_positions"] == 1


def test_offline_state_is_not_loaded_by_live_public_run(tmp_path):
    offline = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700, market_data_source="OFFLINE_FIXTURE")
    assert offline.state["market_data_source"] == "OFFLINE_FIXTURE"
    live = PaperBroker(
        tmp_path / "paper_state.json",
        total_equity_usdc=700,
        market_data_source="LIVE_BINANCE_PUBLIC",
        enforce_market_data_source=True,
    )
    assert live.state_write_blocked is True
    assert live.state_write_block_reason == "PAPER_STATE_SOURCE_MISMATCH"


def test_subprocess_help_smoke_runs(tmp_path):
    data_root = tmp_path / "data-help-smoke"
    env = isolated_subprocess_env(data_root)
    result = subprocess.run(
        [sys.executable, "main.py", "--help"],
        capture_output=True,
        text=True,
        timeout=20,
        env=env,
    )
    assert result.returncode == 0
    assert "--offline" in result.stdout
    assert "PowerSell V2 MULTI-STRATEGY ENGINE" in result.stdout
    assert not data_root.exists()


def test_python_313_baseline_is_accepted():
    assert python_baseline_ok((3, 13, 14)) is True


def test_python_314_baseline_is_rejected(capsys):
    try:
        enforce_python_baseline((3, 14, 0))
    except SystemExit as exc:
        assert exc.code == 1
    else:
        raise AssertionError("Python 3.14 must be rejected")
    out = capsys.readouterr().out
    assert "UNSUPPORTED_PYTHON_VERSION" in out
    assert "Required: Python 3.13.x" in out


def test_help_ten_times_has_no_runtime_side_effects(tmp_path):
    data_root = tmp_path / "data-help"
    env = isolated_subprocess_env(data_root)
    script = """
import json
import subprocess
import sys

for idx in range(100):
    result = subprocess.run([sys.executable, "main.py", "--help"], capture_output=True, text=True, timeout=20)
    if result.returncode != 0 or "PowerSell V2 MULTI-STRATEGY ENGINE" not in result.stdout or "NIGHT_WATCH" in result.stdout or "PAPER_STATE_RECOVERY" in result.stdout or result.stderr:
        print(json.dumps({"idx": idx, "returncode": result.returncode, "stdout": result.stdout, "stderr": result.stderr}))
        raise SystemExit(1)
print(json.dumps({"runs": 100, "ok": True}))
"""
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["runs"] == 100
    assert not data_root.exists()


def test_help_bootstrap_does_not_import_heavy_runtime_modules(tmp_path):
    data_root = tmp_path / "data-help-imports"
    env = isolated_subprocess_env(data_root)
    result = subprocess.run([sys.executable, "main.py", "--diagnose-help-imports"], capture_output=True, text=True, timeout=20, env=env)
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["heavy_runtime_modules"] == {
        "binance_public": False,
        "paper_broker": False,
        "paper_state_store": False,
        "pandas": False,
        "numpy": False,
        "requests": False,
    }
    assert result.stderr == ""
    assert not data_root.exists()


def test_offline_cycle_summary_contains_strategy_router_proof(tmp_path):
    data_root = tmp_path / "data-runtime"
    env = isolated_subprocess_env(data_root)
    result = subprocess.run(
        [sys.executable, "main.py", "--offline", "--loop", "--max-cycles", "1"],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "MULTI-STRATEGY ROUTER:" in result.stdout
    assert "NIGHT_WATCH" not in result.stdout
    journal_dir = data_root / "logs" / "decision_journal"
    journal_files = sorted(journal_dir.glob("*_decisions.jsonl"))
    assert journal_files
    rows = [json.loads(line) for line in journal_files[-1].read_text(encoding="utf-8").splitlines()]
    summary = [row for row in rows if row.get("event_type") == "cycle_summary"][-1]
    assert "registered_strategies" in summary
    assert set(summary["registered_strategies"]) == {"pullback_ema25", "quick_scalp_pullback", "breakout_momentum"}
    assert "enabled_strategies" in summary
    assert "disabled_strategies" in summary
    assert set(summary["activated_strategies"]).issubset(set(summary["enabled_strategies"]))
    assert summary["enablement_invariant_ok"] is True
    assert "activated_strategies" in summary
    assert "rejected_strategies" in summary
    assert "router_log" in summary
    assert summary["next_check_condition"]
    assert summary["final_action"] in {"NO_TRADE", "PAPER_PENDING"}
    assert "cycle_duration_seconds" in summary
    assert "configured_interval_seconds" in summary
    assert "actual_cycle_start_gap_seconds" in summary
