import json

import pandas as pd

from shadow_outcome_tracker import ShadowOutcomeTracker


class FakeClient:
    def __init__(self, frame: pd.DataFrame):
        self.frame = frame
        self.calls = []

    def klines(self, symbol, interval, market="spot", limit=300):
        self.calls.append((symbol, interval, market, limit))
        return self.frame.copy()


def frame(rows):
    return pd.DataFrame(rows)


def row(
    *,
    setup_id="SU-test",
    unique=True,
    side="LONG",
    strategy="pullback_ema25",
    source="2026-01-01T00:00:00Z",
    entry=100.0,
    sl=98.0,
    tp1=102.0,
    tp2=104.0,
):
    return {
        "setup_id": setup_id,
        "decision_id": "DR-test",
        "unique_setup": unique,
        "status": "REJECTED",
        "symbol": "BTCUSDC",
        "market": "SPOT",
        "side": side,
        "strategy_name": strategy,
        "strategy_version": "2.0",
        "market_regime": "FAST_PULLBACK",
        "market_data_source": "LIVE_BINANCE_PUBLIC",
        "reject_reason": "TEST_REJECT",
        "hypothesis_source": "GENERIC_ATR_OBSERVER",
        "primary_timeframe": "1m",
        "source_candle_time": source,
        "hypothetical_entry": entry,
        "hypothetical_sl": sl,
        "hypothetical_tp1": tp1,
        "hypothetical_tp2": tp2,
    }


def candle(close_time, high, low, close, open_time=None):
    close_ts = pd.Timestamp(close_time)
    open_ts = (
        pd.Timestamp(open_time)
        if open_time is not None
        else close_ts - pd.Timedelta(minutes=1)
    )
    return {
        "open_time": open_ts,
        "close_time": close_ts,
        "open": close,
        "high": high,
        "low": low,
        "close": close,
        "volume": 1000,
    }


def test_only_unique_setup_is_registered(tmp_path):
    tracker = ShadowOutcomeTracker(tmp_path, FakeClient(frame([])))

    assert tracker.register(row(unique=False)) is False
    assert tracker.state["setups"] == {}
    assert "paper_state" not in str(tracker.state_path).lower()


def test_registration_is_persistent_and_deduplicated(tmp_path):
    tracker = ShadowOutcomeTracker(tmp_path, FakeClient(frame([])))
    assert tracker.register(row()) is True
    assert tracker.register(row()) is False

    restarted = ShadowOutcomeTracker(tmp_path, FakeClient(frame([])))
    assert list(restarted.state["setups"]) == ["SU-test"]


def test_source_candle_is_never_replayed(tmp_path):
    candles = frame(
        [
            candle(
                "2026-01-01T00:00:00Z",
                high=110,
                low=90,
                close=100,
            ),
            candle(
                "2026-01-01T00:01:00Z",
                high=101,
                low=99,
                close=100.5,
            ),
        ]
    )
    tracker = ShadowOutcomeTracker(tmp_path, FakeClient(candles))
    tracker.register(row())
    summary = tracker.evaluate_all()

    setup = tracker.state["setups"]["SU-test"]
    assert summary["resolved_now"] == 0
    assert setup["status"] == "OPEN"
    assert setup["candles_processed"] == 1


def test_long_tp1_then_tp2_resolves_with_positive_r(tmp_path):
    candles = frame(
        [
            candle(
                "2026-01-01T00:01:00Z",
                high=102.2,
                low=99.5,
                close=101.5,
            ),
            candle(
                "2026-01-01T00:02:00Z",
                high=104.2,
                low=101.0,
                close=104.0,
            ),
        ]
    )
    tracker = ShadowOutcomeTracker(tmp_path, FakeClient(candles))
    tracker.register(row())
    summary = tracker.evaluate_all()

    setup = tracker.state["setups"]["SU-test"]
    assert summary["resolved_now"] == 1
    assert setup["status"] == "RESOLVED"
    assert setup["first_hit"] == "TP1"
    assert setup["tp1_hit"] is True
    assert setup["tp2_hit"] is True
    assert setup["outcome_reason"] == "TP2"
    assert setup["shadow_outcome_r"] == 2.0
    assert setup["mfe_r"] >= 2.0
    assert setup["mae_r"] >= 0.0


def test_short_sl_resolves_minus_one_r(tmp_path):
    candles = frame(
        [
            candle(
                "2026-01-01T00:01:00Z",
                high=102.5,
                low=99.0,
                close=102.0,
            )
        ]
    )
    tracker = ShadowOutcomeTracker(tmp_path, FakeClient(candles))
    tracker.register(
        row(
            side="SHORT",
            entry=100,
            sl=102,
            tp1=98,
            tp2=96,
        )
    )
    tracker.evaluate_all()

    setup = tracker.state["setups"]["SU-test"]
    assert setup["first_hit"] == "SL"
    assert setup["outcome_reason"] == "SL"
    assert setup["shadow_outcome_r"] == -1.0


def test_same_candle_sl_and_tp_is_conservative(tmp_path):
    candles = frame(
        [
            candle(
                "2026-01-01T00:01:00Z",
                high=103.0,
                low=97.0,
                close=101.0,
            )
        ]
    )
    tracker = ShadowOutcomeTracker(tmp_path, FakeClient(candles))
    tracker.register(row())
    tracker.evaluate_all()

    setup = tracker.state["setups"]["SU-test"]
    assert setup["first_hit"] == "AMBIGUOUS_SL_AND_TP"
    assert setup["outcome_reason"] == "AMBIGUOUS_SL_AND_TP"
    assert setup["shadow_outcome_r"] == -1.0


def test_timeout_uses_mark_to_market_r(tmp_path):
    candles = frame(
        [
            candle(
                "2026-01-01T01:00:00Z",
                open_time="2026-01-01T00:59:00Z",
                high=101.2,
                low=99.5,
                close=101.0,
            )
        ]
    )
    tracker = ShadowOutcomeTracker(tmp_path, FakeClient(candles))
    tracker.register(row(strategy="pullback_ema25"))
    tracker.evaluate_all()

    setup = tracker.state["setups"]["SU-test"]
    assert setup["outcome_reason"] == "TIMEOUT"
    assert setup["shadow_outcome_r"] == 0.5
    assert setup["duration_seconds"] == 3600.0


def test_bootstrap_imports_existing_unique_quality_rows(tmp_path):
    quality_dir = tmp_path / "decision_quality"
    quality_dir.mkdir(parents=True)
    path = quality_dir / "2026-01-01_decision_quality.jsonl"
    path.write_text(
        json.dumps(row(setup_id="SU-bootstrap")) + "\n",
        encoding="utf-8",
    )

    tracker = ShadowOutcomeTracker(tmp_path, FakeClient(frame([])))
    added = tracker.bootstrap_from_quality_logs()

    assert added == 1
    assert "SU-bootstrap" in tracker.state["setups"]
