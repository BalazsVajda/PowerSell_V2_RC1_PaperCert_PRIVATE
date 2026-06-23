import json
import os
import subprocess
import sys

import pandas as pd

from breakout_momentum_strategy import (
    STRATEGY_NAME,
    STRATEGY_VERSION,
    breakout_market_data_reject_reason,
    breakout_mode_reject_reason,
    breakout_momentum_enabled,
    breakout_position_size,
    evaluate_breakout_momentum,
)
from decision_journal import DecisionJournal, REQUIRED_DECISION_FIELDS
from live_executor import LiveExecutor
from market_regime_detector import BREAKOUT_READY, VOLATILITY_EXPANSION
from models import TradeSetup
from paper_broker import PaperBroker
from risk_manager import RiskManager
from strategy_conflict_resolver import resolve_conflicts
from strategy_protocol import StrategyCandidate
from strategy_registry import build_default_registry


def trend15(direction="long"):
    row = dict(open=100, high=101, low=99, close=100, volume=1000, atr_14=1.0)
    if direction == "long":
        row.update(ema_7=105, ema_25=100, ema_99=95)
    else:
        row.update(ema_7=95, ema_25=100, ema_99=105)
    return pd.DataFrame([row] * 30)


def breakout5(side="long", volume=2000, close_break=True, extended=False, rr_tight=False):
    rows = []
    for i in range(20):
        rows.append(dict(open=100, high=101, low=99, close=100, volume=1000, atr_14=1.0))
    if side == "long":
        close = 102.0 if close_break else 100.5
        if extended:
            close = 104.0
        rows.append(dict(open=100.8, high=102.7, low=100.2 if not rr_tight else 101.95, close=close, volume=volume, atr_14=1.0))
    else:
        close = 98.0 if close_break else 99.5
        if extended:
            close = 96.0
        rows.append(dict(open=99.2, high=99.8 if not rr_tight else 98.05, low=97.3, close=close, volume=volume, atr_14=1.0))
    return pd.DataFrame(rows)


def trigger(side="long", near=True):
    if side == "long":
        close = 101.1 if near else 104.0
        return pd.DataFrame([dict(open=101.0, high=101.3, low=100.9, close=close, volume=1000)])
    close = 98.9 if near else 96.0
    return pd.DataFrame([dict(open=99.0, high=99.1, low=98.7, close=close, volume=1000)])


def candidate(name, rr=3.0, confidence=70.0, risk=1.0):
    setup = TradeSetup(
        symbol="BTCUSDC",
        market="SPOT",
        direction="LONG",
        trend=name,
        entry_low=100,
        entry_high=100,
        tp1=101,
        tp2=103,
        sl=99,
        rr=rr,
        reason=name,
        invalidation="n/a",
        strategy=name,
    )
    return StrategyCandidate(
        strategy_name=name,
        strategy_version="x",
        symbol="BTCUSDC",
        market="SPOT",
        side="LONG",
        entry=100,
        sl=99,
        tp1=101,
        tp2=103,
        rr_raw=rr,
        rr_after_fee_slippage=rr,
        confidence=confidence,
        risk_usdc=risk,
        invalidation="n/a",
        max_duration_seconds=60,
        next_check_at="now",
        next_check_condition="next",
        market_regime=BREAKOUT_READY,
        setup=setup,
    )


def test_breakout_default_disabled_and_registry_opt_in():
    assert breakout_momentum_enabled(False, False, "PAPER") is False
    assert "breakout_momentum" in build_default_registry().names()
    assert "breakout_momentum" in build_default_registry(enable_breakout_momentum=True).names()


def test_breakout_cli_enabled_only_in_paper():
    assert breakout_momentum_enabled(True, False, "PAPER") is True
    assert breakout_momentum_enabled(True, False, "LIVE") is False
    assert breakout_mode_reject_reason(True, False, "TESTNET") == "BREAKOUT_ONLY_PAPER"


def test_bullish_breakout_with_volume_and_retest_creates_long_candidate():
    decision = evaluate_breakout_momentum("BTCUSDC", "SPOT", "LONG", trend15("long"), breakout5("long"), trigger("long"))
    assert decision.candidate is not None
    assert decision.candidate.strategy_name == STRATEGY_NAME
    assert decision.candidate.strategy_version == STRATEGY_VERSION
    assert decision.candidate.side == "LONG"
    assert decision.candidate.metadata["volume_ratio"] >= 1.5
    assert decision.candidate.rr_after_fee_slippage >= 2.0


def test_bearish_futures_breakout_creates_short_candidate():
    decision = evaluate_breakout_momentum("BTCUSDC", "FUTURES", "SHORT", trend15("short"), breakout5("short"), trigger("short"))
    assert decision.candidate is not None
    assert decision.candidate.side == "SHORT"


def test_spot_short_rejected():
    decision = evaluate_breakout_momentum("BTCUSDC", "SPOT", "SHORT", trend15("short"), breakout5("short"), trigger("short"))
    assert decision.reject is not None
    assert decision.reject.reason == "SPOT_SHORT_TILOS"


def test_weak_volume_rejected():
    decision = evaluate_breakout_momentum("BTCUSDC", "SPOT", "LONG", trend15("long"), breakout5("long", volume=1200), trigger("long"))
    assert decision.reject.reason == "BREAKOUT_VOLUME_TOO_LOW"


def test_no_closed_breakout_close_rejected():
    decision = evaluate_breakout_momentum("BTCUSDC", "SPOT", "LONG", trend15("long"), breakout5("long", close_break=False), trigger("long"))
    assert decision.reject.reason == "BREAKOUT_LEVEL_NOT_BROKEN"


def test_fomo_entry_rejected():
    decision = evaluate_breakout_momentum("BTCUSDC", "SPOT", "LONG", trend15("long"), breakout5("long"), trigger("long", near=False))
    assert decision.reject.reason == "BREAKOUT_FOMO_TOO_EXTENDED"


def test_retest_timeout_rejected():
    decision = evaluate_breakout_momentum("BTCUSDC", "SPOT", "LONG", trend15("long"), breakout5("long"), trigger("long"), retest_elapsed_seconds=301)
    assert decision.reject.reason == "BREAKOUT_RETEST_TIMEOUT"


def test_stale_and_spread_reject_mapping():
    assert breakout_market_data_reject_reason(["MARKET_DATA_STALE"]) == "BREAKOUT_DATA_STALE"
    assert breakout_market_data_reject_reason(["SPREAD_TOO_WIDE"]) == "BREAKOUT_SPREAD_TOO_WIDE"


def test_rr_after_fee_rejects_when_reward_too_small():
    df = breakout5("long", rr_tight=True)
    decision = evaluate_breakout_momentum("BTCUSDC", "SPOT", "LONG", trend15("long"), df, trigger("long"))
    assert decision.reject is not None


def test_breakout_risk_and_spot_notional_cap():
    decision = evaluate_breakout_momentum("BTCUSDC", "SPOT", "LONG", trend15("long"), breakout5("long"), trigger("long"))
    size = breakout_position_size(decision.candidate.setup, equity_usdc=700)
    assert size.risk_usdc <= 700 * 0.0025 + 0.01
    assert size.notional <= 140.01


def test_broker_max_one_breakout_pending_open(tmp_path):
    decision = evaluate_breakout_momentum("BTCUSDC", "SPOT", "LONG", trend15("long"), breakout5("long"), trigger("long"))
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700, market_data_source="OFFLINE_FIXTURE")
    ok, reason, _ = broker.place_order_from_setup(decision.candidate.setup, breakout_position_size(decision.candidate.setup, equity_usdc=700))
    assert ok, reason
    ok, reason, _ = broker.place_order_from_setup(decision.candidate.setup, breakout_position_size(decision.candidate.setup, equity_usdc=700))
    assert ok is False
    assert reason in {"BREAKOUT_MAX_OPEN_REACHED", "DUPLICATE: ugyanarra a symbol/market/direction setupra már van pending/open paper pozíció"}


def test_conflict_resolver_keeps_single_winner_and_metadata():
    pullback = candidate("pullback_ema25", rr=2.5, confidence=70)
    breakout = candidate("breakout_momentum", rr=3.2, confidence=80)
    winners = resolve_conflicts([pullback, breakout])
    assert len(winners) == 1
    assert winners[0].strategy_name == "breakout_momentum"
    assert winners[0].metadata["winner_strategy"] == "breakout_momentum"


def test_decision_journal_full_breakout_record(tmp_path):
    decision = evaluate_breakout_momentum("BTCUSDC", "SPOT", "LONG", trend15("long"), breakout5("long"), trigger("long"))
    journal = DecisionJournal(tmp_path)
    path = journal.log("candidate_risk_accepted", {"decision_id": "DR-breakout", "candidate": decision.candidate.to_dict(), "market_data_source": "OFFLINE_FIXTURE"})
    row = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
    assert all(field in row for field in REQUIRED_DECISION_FIELDS)
    assert row["decision_id"] == "DR-breakout"
    assert row["strategy_name"] == STRATEGY_NAME
    assert row["breakout_level"] is not None
    assert row["volume_ratio"] >= 1.5


def test_hard_fail_does_not_place_paper_order(tmp_path):
    risk = RiskManager()
    setup = TradeSetup("BTCUSDC", "SPOT", "SHORT", "bad", 100, 100, 99, 98, 101, 2, "bad", "bad", strategy=STRATEGY_NAME)
    decision = risk.validate_setup(setup)
    assert decision.ok is False
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700, market_data_source="OFFLINE_FIXTURE")
    ok, _reason, _ = broker.place_order_from_setup(setup, breakout_position_size(TradeSetup("BTCUSDC", "FUTURES", "SHORT", "s", 100, 100, 99, 98, 101, 2, "s", "s", strategy=STRATEGY_NAME), equity_usdc=700))
    assert ok is False


def test_outcome_audit_can_reference_decision_id(tmp_path):
    journal = DecisionJournal(tmp_path)
    path = journal.log("outcome_audit", {"decision_id": "DR-outcome", "outcome": "BREAKOUT_TP2", "next_check_condition": "closed"})
    row = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
    assert row["decision_id"] == "DR-outcome"
    assert row["outcome"] == "BREAKOUT_TP2"


def test_python_baseline_and_live_executor_unchanged():
    assert sys.version_info[:2] == (3, 13)
    try:
        LiveExecutor().place_order({"symbol": "BTCUSDC"})
    except RuntimeError as exc:
        assert "Live execution disabled by default" in str(exc)
    else:
        raise AssertionError("live executor must remain disabled")


def test_help_and_offline_breakout_subprocess_smoke(tmp_path):
    env = {**os.environ, "POWERSELL_DATA_DIR": str(tmp_path / "data")}
    help_result = subprocess.run([sys.executable, "main.py", "--help"], capture_output=True, text=True, timeout=20, env=env)
    assert help_result.returncode == 0
    assert "PowerSell V2 MULTI-STRATEGY ENGINE" in help_result.stdout
    run_result = subprocess.run(
        [sys.executable, "main.py", "--offline", "--loop", "--max-cycles", "1", "--breakout-momentum"],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert run_result.returncode == 0, run_result.stdout + run_result.stderr
    assert "BREAKOUT MOMENTUM:" in run_result.stdout
