from datetime import datetime, timezone

import pandas as pd

from live_executor import LiveExecutor
from market_data_health import LIVE_SOURCE, evaluate_market_data_health


def candles(close_time: str):
    return pd.DataFrame(
        [
            {
                "open": 100,
                "high": 101,
                "low": 99,
                "close": 100,
                "volume": 1000,
                "quote_asset_volume": 100000,
                "close_time": close_time,
            }
        ]
    )


class HealthClient:
    def __init__(self, *, missing=None, ticker=None, status="TRADING", close_time="2026-01-01T00:00:30Z"):
        self.missing = set(missing or [])
        self.ticker = ticker or {"bidPrice": "99.99", "askPrice": "100.01"}
        self.status = status
        self.close_time = close_time

    def klines(self, symbol, interval, market="spot", limit=120):
        if interval in self.missing:
            raise RuntimeError("missing")
        return candles(self.close_time)

    def book_ticker(self, symbol, market="spot"):
        return self.ticker

    def symbol_info(self, symbol, market="spot"):
        return {"symbol": symbol, "status": self.status}


def test_missing_1m_data_is_no_trade_for_quick_scalp():
    health = evaluate_market_data_health(
        HealthClient(missing={"1m"}),
        "BTCUSDC",
        offline=False,
        context="QUICK_SCALP",
        require_1m=True,
        require_5m=True,
        now=datetime(2026, 1, 1, 0, 1, tzinfo=timezone.utc),
    )
    assert health.status == "MISSING"
    assert "QUICK_SCALP_LIVE_DATA_MISSING" in health.reasons


def test_missing_5m_data_is_no_trade():
    health = evaluate_market_data_health(
        HealthClient(missing={"5m"}),
        "BTCUSDC",
        offline=False,
        require_5m=True,
        now=datetime(2026, 1, 1, 0, 1, tzinfo=timezone.utc),
    )
    assert health.status == "MISSING"
    assert "LIVE_MARKET_DATA_REQUIRED" in health.reasons


def test_stale_1m_data_is_no_trade():
    health = evaluate_market_data_health(
        HealthClient(close_time="2026-01-01T00:00:00Z"),
        "BTCUSDC",
        offline=False,
        require_1m=True,
        require_5m=False,
        now=datetime(2026, 1, 1, 0, 2, tzinfo=timezone.utc),
    )
    assert health.status == "STALE"
    assert "MARKET_DATA_STALE" in health.reasons


def test_too_wide_spread_rejects_quick_scalp():
    health = evaluate_market_data_health(
        HealthClient(ticker={"bidPrice": "90", "askPrice": "110"}),
        "BTCUSDC",
        offline=False,
        require_1m=True,
        require_5m=True,
        now=datetime(2026, 1, 1, 0, 1, tzinfo=timezone.utc),
        max_spread_pct=0.25,
    )
    assert "QUICK_SCALP_SPREAD_TOO_WIDE" in health.reasons
    assert health.spread_pct > 0.25


def test_symbol_not_trading_is_reported():
    health = evaluate_market_data_health(
        HealthClient(status="BREAK"),
        "BTCUSDC",
        offline=False,
        require_5m=True,
        now=datetime(2026, 1, 1, 0, 1, tzinfo=timezone.utc),
    )
    assert health.status == "SYMBOL_NOT_TRADING"
    assert "SYMBOL_NOT_TRADING" in health.reasons


def test_main_uses_market_data_guard_for_live_paper():
    with open("main.py", encoding="utf-8") as f:
        source = f.read()
    assert "evaluate_market_data_health" in source
    assert "LIVE_MARKET_DATA_REQUIRED" in source


def test_live_executor_still_disabled():
    try:
        LiveExecutor().place_order({"symbol": "BTCUSDC"})
    except RuntimeError as exc:
        assert "Live execution disabled by default" in str(exc)
    else:
        raise AssertionError("live executor must remain disabled")
