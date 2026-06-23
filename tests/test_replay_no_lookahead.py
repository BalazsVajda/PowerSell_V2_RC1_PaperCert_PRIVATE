import pandas as pd
import pytest

from historical_data_schema import REPLAY_LOOKAHEAD_VIOLATION
from replay_clock import assert_no_lookahead, closed_slice, future_slice


def frame():
    ts = pd.date_range("2025-01-01T00:00:00Z", periods=5, freq="5min", tz="UTC")
    return pd.DataFrame({"timestamp": ts, "open": 100, "high": 101, "low": 99, "close": 100, "volume": 1})


def test_closed_slice_contains_only_closed_candles():
    df = frame()
    decision_ts = df.iloc[2]["timestamp"]

    sliced = closed_slice(df, decision_ts)

    assert len(sliced) == 3
    assert sliced["timestamp"].max() <= decision_ts


def test_future_slice_starts_after_decision():
    df = frame()
    decision_ts = df.iloc[2]["timestamp"]

    future = future_slice(df, decision_ts)

    assert future["timestamp"].min() > decision_ts


def test_no_lookahead_violation_is_detected():
    df = frame()

    with pytest.raises(ValueError) as exc:
        assert_no_lookahead(df, df.iloc[2]["timestamp"])

    assert REPLAY_LOOKAHEAD_VIOLATION in str(exc.value)
