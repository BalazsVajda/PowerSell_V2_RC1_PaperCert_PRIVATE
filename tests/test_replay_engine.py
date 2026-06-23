import json
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd

from historical_data_schema import HISTORICAL_DATA_SOURCE, ReplayRequest
from models import TradeSetup
from replay_engine import run_replay
from strategy_protocol import StrategyCandidate
from strategy_registry import StrategyRegistry


REGIMES = ("RANGE", "STRONG_TREND", "FAST_PULLBACK", "BREAKOUT_READY", "VOLATILITY_EXPANSION")


class FixedStrategy:
    def __init__(self, name="pullback_ema25", confidence=80, side="LONG"):
        self.name = name
        self.version = "test"
        self.allowed_regimes = REGIMES
        self.markets = ("SPOT",)
        self.confidence = confidence
        self.side = side

    def scan(self, context):
        setup = TradeSetup(context.symbol, context.market, self.side, "replay", 100, 100, 102, 108 if self.side == "LONG" else 92, 98 if self.side == "LONG" else 102, 4, "fixed", "sl", strategy=self.name)
        return [
            StrategyCandidate(
                strategy_name=self.name,
                strategy_version=self.version,
                symbol=context.symbol,
                market=context.market,
                side=self.side,
                entry=100,
                sl=setup.sl,
                tp1=setup.tp1,
                tp2=setup.tp2,
                rr_raw=4,
                rr_after_fee_slippage=3.5,
                confidence=self.confidence,
                risk_usdc=1,
                invalidation="sl",
                max_duration_seconds=900,
                next_check_at="next",
                next_check_condition="next",
                market_regime=context.market_regime,
                setup=setup,
            )
        ]


def write_fixture(root: Path, symbol="BTCUSDC", rows=150):
    for timeframe, freq in {"1m": "1min", "3m": "3min", "5m": "5min", "15m": "15min"}.items():
        ts = pd.date_range("2025-01-01T00:00:00Z", periods=rows, freq=freq, tz="UTC")
        df = pd.DataFrame({"timestamp": ts, "open": 100, "high": 109, "low": 99, "close": 100, "volume": 1000})
        path = root / "SPOT" / symbol / f"{timeframe}.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(path, index=False)


def registry(*strategies):
    reg = StrategyRegistry()
    for strategy in strategies:
        reg.register(strategy)
    return reg


def request(tmp_path):
    return ReplayRequest(data_root=tmp_path / "data", output_root=tmp_path / "out", symbols=("BTCUSDC",), start_date="2025-01-01", end_date="2025-01-02")


def test_replay_uses_strategy_registry_and_historical_source(tmp_path):
    write_fixture(tmp_path / "data")

    result = run_replay(request(tmp_path), registry=registry(FixedStrategy("pullback_ema25")))

    assert result.payload["registered_strategies"] == ["pullback_ema25"]
    assert result.payload["market_data_source"] == HISTORICAL_DATA_SOURCE
    assert result.payload["performance"]["pullback_ema25"]["metrics"]["trades_closed"] > 0
    assert result.payload["performance"]["pullback_ema25"]["metrics"]["breakdowns"]["market_data_source"][HISTORICAL_DATA_SOURCE]["trades_closed"] > 0


def test_replay_is_deterministic_for_same_fixture(tmp_path):
    write_fixture(tmp_path / "data")
    reg = registry(FixedStrategy("pullback_ema25"))

    first = run_replay(request(tmp_path), registry=reg).payload["performance"]
    second = run_replay(request(tmp_path), registry=reg).payload["performance"]

    assert first == second


def test_conflict_resolver_selects_higher_confidence_strategy(tmp_path):
    write_fixture(tmp_path / "data")

    result = run_replay(request(tmp_path), registry=registry(FixedStrategy("pullback_ema25", confidence=70), FixedStrategy("quick_scalp_pullback", confidence=90)))

    assert result.payload["performance"]["quick_scalp_pullback"]["metrics"]["decisions"] > 0
    assert result.payload["performance"]["pullback_ema25"]["metrics"]["decisions"] == 0


def test_hard_rule_spot_short_is_not_bypassed(tmp_path):
    write_fixture(tmp_path / "data")

    result = run_replay(request(tmp_path), registry=registry(FixedStrategy("pullback_ema25", side="SHORT")))

    metrics = result.payload["performance"]["pullback_ema25"]["metrics"]
    assert metrics["risk_rejected"] > 0
    assert metrics["orders_placed"] == 0


def test_replay_writes_required_reports(tmp_path):
    write_fixture(tmp_path / "data")

    result = run_replay(request(tmp_path), registry=registry(FixedStrategy("pullback_ema25")))

    assert result.reports["summary_md"].exists()
    assert result.reports["summary_json"].exists()
    assert result.reports["matrix_csv"].exists()
    assert result.reports["compare_md"].exists()
    assert "does not guarantee profit" in result.reports["summary_md"].read_text(encoding="utf-8")


def test_replay_cli_does_not_start_loop_and_help_lists_flags(tmp_path):
    write_fixture(tmp_path / "hist")
    env = os.environ.copy()
    env["POWERSELL_HISTORICAL_DATA_DIR"] = str(tmp_path / "hist")
    env["POWERSELL_BACKTEST_DIR"] = str(tmp_path / "bt")
    project = Path(__file__).resolve().parents[1]

    help_result = subprocess.run([sys.executable, "main.py", "--help"], cwd=project, capture_output=True, text=True, check=True)
    replay_result = subprocess.run([sys.executable, "main.py", "--replay", "--symbols", "BTCUSDC", "--start-date", "2025-01-01", "--end-date", "2025-01-02"], cwd=project, capture_output=True, text=True, check=True, env=env)

    assert "--replay" in help_result.stdout
    assert "--walk-forward" in help_result.stdout
    assert "REPLAY:" in replay_result.stdout
    assert "RUNTIME_LOCK=ACTIVE" not in replay_result.stdout
    assert "EXECUTION=False" in replay_result.stdout


def test_replay_summary_json_keeps_live_blocked(tmp_path):
    write_fixture(tmp_path / "data")

    result = run_replay(request(tmp_path), registry=registry(FixedStrategy("pullback_ema25")))
    payload = json.loads(result.reports["summary_json"].read_text(encoding="utf-8"))

    assert payload["auto_parameter_optimization"] is False
    assert payload["live_blocked"] is True
    assert payload["execution_enabled"] is False
    assert payload["can_live_execute"] is False
