from datetime import datetime, timezone

import pandas as pd

from sample_data import make_ohlcv
from symbol_universe import DEFAULT_ALLOWLIST, build_symbol_universe, load_symbol_allowlist, reject_reason, validate_symbol


class UniverseClient:
    def __init__(self, *, status="TRADING", ticker=None, df5=None, df15=None):
        self.status = status
        self.ticker = ticker or {"bidPrice": "99.95", "askPrice": "100.05"}
        self.df5 = df5 if df5 is not None else make_ohlcv("BTCUSDC", rows=120, minutes=5)
        self.df15 = df15 if df15 is not None else make_ohlcv("BTCUSDC", rows=120, minutes=15)

    def symbol_info(self, symbol, market):
        return {"symbol": symbol, "status": self.status}

    def book_ticker(self, symbol, market):
        return self.ticker

    def klines(self, symbol, interval, market="spot", limit=120):
        return self.df15.copy() if interval == "15m" else self.df5.copy()


def test_allowlist_loads_with_new_symbols():
    symbols = load_symbol_allowlist(max_symbols=8)
    assert symbols == list(DEFAULT_ALLOWLIST)
    assert symbols[-4:] == ["XRPUSDC", "ADAUSDC", "LINKUSDC", "AVAXUSDC"]


def test_symbol_universe_caps_at_max_8_symbols():
    config_symbols = list(DEFAULT_ALLOWLIST) + ["DOGEUSDC", "LTCUSDC"]
    symbols = load_symbol_allowlist(config_symbols, max_symbols=8)
    assert len(symbols) == 8
    assert "DOGEUSDC" not in symbols


def test_duplicate_symbol_is_removed():
    symbols = load_symbol_allowlist(["BTCUSDC", "BTCUSDC", "ETHUSDC"], max_symbols=8)
    assert symbols == ["BTCUSDC", "ETHUSDC"]


def test_invalid_symbol_is_filtered_out():
    result = validate_symbol(UniverseClient(), "DOGEUSDC")
    assert result.valid is False
    assert "SYMBOL_NOT_IN_ALLOWLIST" in result.reasons
    assert reject_reason(result).startswith("SYMBOL_UNIVERSE_FILTER_FAILED")


def test_stale_data_warns_but_does_not_drop_paper_symbol():
    old_time = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
    stale = pd.DataFrame(
        [
            {"open": 100, "high": 101, "low": 99, "close": 100, "volume": 10, "quote_asset_volume": 1000, "close_time": "2026-01-01T00:00:00Z"},
        ]
    )
    result = validate_symbol(UniverseClient(df5=stale, df15=stale), "BTCUSDC", now=old_time.replace(hour=1))
    assert result.valid is True
    assert "DATA_FRESHNESS_LAST_5M_CANDLE_STALE" in result.warnings
    assert result.data_freshness_check["fresh"] is False


def test_too_wide_spread_warns_and_keeps_check_field():
    result = validate_symbol(
        UniverseClient(ticker={"bidPrice": "90", "askPrice": "110"}),
        "BTCUSDC",
        max_spread_pct=1.0,
    )
    assert result.valid is True
    assert "SPREAD_TOO_WIDE" in result.warnings
    assert result.spread_check["ok"] is False


def test_missing_check_data_warns_without_crashing_paper_symbol():
    class NoDataClient:
        def klines(self, symbol, interval, market="spot", limit=120):
            raise RuntimeError("no data")

    result = validate_symbol(NoDataClient(), "BTCUSDC")
    assert result.valid is True
    assert "DATA_FRESHNESS_CHECK_NO_DATA" in result.warnings
    assert "SPREAD_CHECK_NO_DATA" in result.warnings
    assert "VOLUME_CHECK_NO_DATA" in result.warnings
    assert result.volume_check["warning"] == "NO_DATA"
    assert result.exchange_status_check["warning"] == "NO_DATA"


def test_build_symbol_universe_returns_only_valid_symbols():
    client = UniverseClient()
    result = build_symbol_universe(client, config_symbols=["BTCUSDC", "DOGEUSDC"], max_symbols=8)
    assert result.symbols == ["BTCUSDC"]
    assert result.rejected[0].symbol == "DOGEUSDC"


def test_main_uses_symbol_universe_module():
    with open("main.py", encoding="utf-8") as f:
        source = f.read()
    assert "from symbol_universe import build_symbol_universe" in source
    assert "build_symbol_universe(" in source
