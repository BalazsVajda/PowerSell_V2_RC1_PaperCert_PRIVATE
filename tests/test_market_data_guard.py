from datetime import datetime, timezone

import pandas as pd

from market_data_guard import check_market_data_freshness


def test_stale_market_data_is_no_trade():
    now = datetime(2026, 1, 1, 1, 0, tzinfo=timezone.utc)
    df = pd.DataFrame([{"open": 100, "high": 101, "low": 99, "close": 100, "volume": 10, "close_time": "2026-01-01T00:00:00Z"}])
    result = check_market_data_freshness(df, now=now, max_age_seconds=60)
    assert result.fresh is False
    assert result.decision == "NO_TRADE"


def test_zero_volume_and_unrealistic_jump_are_rejected():
    now = datetime(2026, 1, 1, 0, 10, tzinfo=timezone.utc)
    df = pd.DataFrame(
        [
            {"open": 100, "high": 101, "low": 99, "close": 100, "volume": 10, "close_time": "2026-01-01T00:05:00Z"},
            {"open": 100, "high": 200, "low": 99, "close": 200, "volume": 0, "close_time": "2026-01-01T00:10:00Z"},
        ]
    )
    result = check_market_data_freshness(df, now=now)
    assert "5M_ZERO_VOLUME" in result.reasons
    assert "5M_UNREALISTIC_PRICE_JUMP" in result.reasons
