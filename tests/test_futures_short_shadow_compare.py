import json
from pathlib import Path

import pandas as pd
import pytest

import futures_short_shadow_compare as mod


def source_setup(**overrides):
    base = {
        "setup_id": "SU-1",
        "symbol": "BTCUSDC",
        "market": "SPOT",
        "side": "SHORT",
        "strategy_name": "quick_scalp_pullback",
        "market_regime": "STRONG_TREND",
        "reject_reason": "SPOT_SHORT_TILOS",
        "primary_timeframe": "1m",
        "source_candle_time_utc": "2026-01-01T00:00:59Z",
        "expires_at_utc": "2026-01-01T00:15:59Z",
        "spot_status": "RESOLVED",
        "spot_outcome_reason": "SL",
        "spot_shadow_outcome_r": -1.0,
        "spot_entry": 100.0,
        "spot_sl": 102.0,
        "spot_tp1": 98.0,
        "spot_tp2": 96.0,
    }
    base.update(overrides)
    return base


def candle(close_time, *, open_=100.0, high=100.5, low=99.5, close=100.0):
    close_ts = pd.Timestamp(close_time)
    return {
        "open_time": close_ts - pd.Timedelta(seconds=59),
        "close_time": close_ts,
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
    }


def frame(*rows):
    return pd.DataFrame(list(rows))


def write_state(path: Path, setups):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "created_at": "2026-01-01T01:00:00+01:00",
        "updated_at": "2026-01-01T01:30:00+01:00",
        "setups": setups,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def raw_state_setup(setup_id="SU-1", **overrides):
    base = {
        "setup_id": setup_id,
        "symbol": "BTCUSDC",
        "market": "SPOT",
        "side": "SHORT",
        "strategy_name": "quick_scalp_pullback",
        "market_regime": "STRONG_TREND",
        "reject_reason": "SPOT_SHORT_TILOS",
        "primary_timeframe": "1m",
        "source_candle_time": "2026-01-01T00:00:59Z",
        "expires_at": "2026-01-01T00:15:59Z",
        "status": "RESOLVED",
        "outcome_reason": "SL",
        "shadow_outcome_r": -1.0,
        "entry": 100.0,
        "sl": 102.0,
        "tp1": 98.0,
        "tp2": 96.0,
    }
    base.update(overrides)
    return base


def test_load_filters_only_spot_short_tilos(tmp_path):
    state = tmp_path / "shadow_outcome_state.json"
    write_state(
        state,
        {
            "SU-1": raw_state_setup("SU-1"),
            "SU-2": raw_state_setup("SU-2", reject_reason="QUICK_SCALP_TIMEFRAME_MISMATCH"),
            "SU-3": raw_state_setup("SU-3", side="LONG", sl=98, tp1=102, tp2=104),
        },
    )
    loaded = mod.load_source_setups(state)
    assert [row["setup_id"] for row in loaded.setups] == ["SU-1"]
    assert loaded.invalid_records == []


def test_map_short_levels_preserves_r_ratios():
    mapped = mod.map_short_levels(source_setup(), futures_entry=101.0)
    assert mapped["futures_sl"] == pytest.approx(103.02)
    assert mapped["futures_tp1"] == pytest.approx(98.98)
    assert mapped["futures_tp2"] == pytest.approx(96.96)
    assert mapped["expected_tp1_r"] == pytest.approx(1.0)
    assert mapped["expected_tp2_r"] == pytest.approx(2.0)


def test_source_candle_is_entry_anchor_and_not_replayed():
    candles = frame(
        candle("2026-01-01T00:00:59Z", high=105, low=95, close=101),
        candle("2026-01-01T00:01:59Z", high=101.5, low=100.0, close=100.5),
    )
    result = mod.evaluate_short_path(
        setup=source_setup(), frame=candles, fee_rate=0.0, slippage_rate=0.0
    )
    assert result["futures_entry"] == 101.0
    assert result["futures_status"] == "OPEN"
    assert result["candles_processed"] == 1


def test_same_candle_sl_and_tp_is_conservative():
    candles = frame(
        candle("2026-01-01T00:00:59Z", close=100),
        candle("2026-01-01T00:01:59Z", high=103, low=97, close=100),
    )
    result = mod.evaluate_short_path(
        setup=source_setup(), frame=candles, fee_rate=0.0, slippage_rate=0.0
    )
    assert result["futures_outcome_reason"] == "AMBIGUOUS_SL_AND_TP"
    assert result["futures_gross_outcome_r"] == -1.0
    assert result["futures_net_outcome_r"] == -1.0


def test_tp2_applies_round_trip_cost():
    candles = frame(
        candle("2026-01-01T00:00:59Z", close=100),
        candle("2026-01-01T00:01:59Z", high=100.2, low=95.8, close=96),
    )
    result = mod.evaluate_short_path(
        setup=source_setup(), frame=candles, fee_rate=0.0004, slippage_rate=0.0002
    )
    assert result["futures_outcome_reason"] == "TP2"
    assert result["futures_gross_outcome_r"] == 2.0
    assert result["cost_r"] == pytest.approx(0.06)
    assert result["futures_net_outcome_r"] == pytest.approx(1.94)
    assert result["delta_net_r_vs_spot"] == pytest.approx(2.94)


def test_timeout_uses_last_close_before_expiry():
    setup = source_setup(expires_at_utc="2026-01-01T00:02:59Z")
    candles = frame(
        candle("2026-01-01T00:00:59Z", close=100),
        candle("2026-01-01T00:01:59Z", high=100.5, low=99.0, close=99.0),
        candle("2026-01-01T00:03:59Z", high=100, low=98, close=98.5),
    )
    result = mod.evaluate_short_path(
        setup=setup, frame=candles, fee_rate=0.0, slippage_rate=0.0
    )
    assert result["futures_outcome_reason"] == "TIMEOUT"
    assert result["futures_gross_outcome_r"] == pytest.approx(0.5)
    assert result["futures_resolved_at_utc"] == "2026-01-01T00:02:59Z"


def test_metrics_and_groups_are_r_based():
    rows = [
        {"futures_status": "RESOLVED", "futures_net_outcome_r": 2.0, "futures_gross_outcome_r": 2.0, "delta_net_r_vs_spot": 3.0, "futures_mfe_r": 2.2, "futures_mae_r": 0.2, "symbol": "BTCUSDC", "market_regime": "STRONG_TREND", "strategy_name": "quick", "futures_outcome_reason": "TP2"},
        {"futures_status": "RESOLVED", "futures_net_outcome_r": -1.0, "futures_gross_outcome_r": -1.0, "delta_net_r_vs_spot": 0.0, "futures_mfe_r": 0.5, "futures_mae_r": 1.1, "symbol": "BTCUSDC", "market_regime": "STRONG_TREND", "strategy_name": "quick", "futures_outcome_reason": "SL"},
    ]
    metrics = mod.metrics_for(rows)
    assert metrics["win_rate_net_resolved"] == 0.5
    assert metrics["profit_factor_net_r"] == 2.0
    assert metrics["average_net_r"] == 0.5
    groups = mod.compute_groups(rows)
    assert any(row["group_dimension"] == "symbol" and row["group_value"] == "BTCUSDC" for row in groups)


def test_protected_hash_detects_change(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("one", encoding="utf-8")
    snapshot = mod.snapshot_files([path])
    path.write_text("two", encoding="utf-8")
    with pytest.raises(mod.SourceChangedError):
        mod.verify_unchanged(snapshot)


def test_publish_reports_creates_all_four_outputs(tmp_path):
    files = mod.publish_reports_atomic(
        output_dir=tmp_path,
        summary={"ok": True},
        details=[],
        groups=[],
        invalid=[],
    )
    assert len(files) == 4
    assert (tmp_path / "futures_short_shadow_summary.json").is_file()
    assert (tmp_path / "futures_short_shadow_setups.csv").is_file()
    assert (tmp_path / "futures_short_shadow_groups.csv").is_file()
    assert (tmp_path / "futures_short_shadow_invalid_records.csv").is_file()


def test_run_compare_is_read_only_with_fake_client(tmp_path, monkeypatch):
    project = tmp_path / "project"
    data_dir = tmp_path / "data"
    project.mkdir()
    state = data_dir / "logs" / "shadow_outcome" / "shadow_outcome_state.json"
    paper = data_dir / "state" / "paper_state.json"
    write_state(state, {"SU-1": raw_state_setup("SU-1")})
    paper.parent.mkdir(parents=True)
    paper.write_text(json.dumps({"open_positions": [], "pending_orders": []}), encoding="utf-8")
    before_state = mod.snapshot_file(state).sha256
    before_paper = mod.snapshot_file(paper).sha256

    class FakeClient:
        def __init__(self):
            self.calls = []

        def klines(self, symbol, interval, market="spot", limit=300):
            self.calls.append((symbol, interval, market, limit))
            return frame(
                candle("2026-01-01T00:00:59Z", close=100),
                candle("2026-01-01T00:01:59Z", high=100.1, low=95.8, close=96),
            )

    monkeypatch.setattr(mod, "assert_git_context", lambda *_args, **_kwargs: (mod.EXPECTED_BRANCH_DEFAULT, "abc123"))
    client = FakeClient()
    result = mod.run_compare(
        project_path=project,
        data_dir=data_dir,
        client=client,
        fee_rate=0.0,
        slippage_rate=0.0,
    )

    assert result["summary"]["successful_replay_count"] == 1
    assert result["summary"]["metrics"]["average_net_r"] == 2.0
    assert client.calls == [("BTCUSDC", "1m", "futures", 1500)]
    assert mod.snapshot_file(state).sha256 == before_state
    assert mod.snapshot_file(paper).sha256 == before_paper
    assert len(result["output_files"]) == 4
