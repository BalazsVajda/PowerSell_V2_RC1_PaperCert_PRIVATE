import pandas as pd
import pytest

from historical_data_loader import HistoricalDataMissing, load_historical_bundle
from replay_data_integrity import validate_candles


def candles(rows=5, start="2025-01-01T00:00:00Z", freq="5min"):
    ts = pd.date_range(start, periods=rows, freq=freq, tz="UTC")
    return pd.DataFrame({"timestamp": ts, "open": 100, "high": 101, "low": 99, "close": 100, "volume": 10})


def write_csv(path, df):
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)


def test_loader_reads_usdc_without_usdt_substitution(tmp_path):
    write_csv(tmp_path / "SPOT" / "BTCUSDC" / "5m.csv", candles())

    bundle = load_historical_bundle(tmp_path, symbols=("BTCUSDC",), markets=("SPOT",), timeframes=("5m",))

    assert "BTCUSDC:SPOT:5m" in bundle.frames
    assert "USDT" not in bundle.manifest[0].symbol
    assert bundle.manifest[0].sha256


def test_missing_data_reject_when_required(tmp_path):
    with pytest.raises(HistoricalDataMissing) as exc:
        load_historical_bundle(tmp_path, symbols=("BTCUSDC",), markets=("SPOT",), timeframes=("5m",), require_all=True)

    assert "HISTORICAL_DATA_MISSING" in str(exc.value)


def test_duplicate_candle_reject():
    df = candles()
    df.loc[2, "timestamp"] = df.loc[1, "timestamp"]

    result = validate_candles(df, "5m")

    assert result["valid"] is False
    assert "DUPLICATE_CANDLE" in result["issues"]


def test_negative_price_and_volume_reject():
    df = candles()
    df.loc[0, "close"] = 0
    df.loc[1, "volume"] = -1

    result = validate_candles(df, "5m")

    assert "PRICE_NON_POSITIVE" in result["issues"]
    assert "VOLUME_NEGATIVE" in result["issues"]
