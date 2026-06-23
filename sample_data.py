from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

import numpy as np
import pandas as pd

MarketType = Literal["spot", "futures"]

_INTERVAL_MINUTES = {
    "1m": 1,
    "3m": 3,
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "1h": 60,
    "4h": 240,
}

_BASE_BY_SYMBOL = {
    "BTCUSDC": 65000.0,
    "ETHUSDC": 3500.0,
    "SOLUSDC": 150.0,
    "BNBUSDC": 600.0,
    "XRPUSDC": 2.0,
    "ADAUSDC": 0.8,
    "LINKUSDC": 18.0,
    "AVAXUSDC": 30.0,
}


class OfflinePublicClient:
    """Deterministicus OHLCV provider hálózat nélküli smoke teszthez."""

    def klines(self, symbol: str, interval: str, market: MarketType = "spot", limit: int = 300) -> pd.DataFrame:
        symbol = symbol.replace("/", "").upper()
        base = _BASE_BY_SYMBOL.get(symbol, 100.0)
        direction = "up" if market == "spot" else ("down" if symbol in {"SOLUSDC", "BNBUSDC"} else "up")
        minutes = _INTERVAL_MINUTES.get(interval, 5)
        return make_ohlcv(symbol=symbol, base=base, rows=limit, minutes=minutes, direction=direction)

    def book_ticker(self, symbol: str, market: MarketType = "spot") -> dict:
        symbol = symbol.replace("/", "").upper()
        base = _BASE_BY_SYMBOL.get(symbol, 100.0)
        return {"symbol": symbol, "bidPrice": str(base * 0.9995), "askPrice": str(base * 1.0005)}

    def symbol_info(self, symbol: str, market: MarketType = "spot") -> dict:
        return {"symbol": symbol.replace("/", "").upper(), "status": "TRADING"}


def make_ohlcv(symbol: str, base: float = 100.0, rows: int = 300, minutes: int = 5, direction: str = "up") -> pd.DataFrame:
    rng = np.random.default_rng(abs(hash((symbol, base, rows, minutes, direction))) % (2**32))
    idx = np.arange(rows, dtype=float)
    drift = 0.00045 if direction == "up" else -0.00045
    wave = np.sin(idx / 7.0) * 0.006 + np.sin(idx / 19.0) * 0.003
    noise = rng.normal(0, 0.0018, rows)
    price = base * (1.0 + drift * idx + wave + noise)
    price = np.maximum(price, base * 0.2)

    open_ = np.r_[price[0], price[:-1]]
    close = price
    spread = np.maximum(base * 0.001, np.abs(close - open_) * 0.8 + base * 0.0025)
    high = np.maximum(open_, close) + spread * rng.uniform(0.45, 1.05, rows)
    low = np.minimum(open_, close) - spread * rng.uniform(0.45, 1.05, rows)
    volume = rng.uniform(800, 1600, rows) * (1 + np.sin(idx / 11) * 0.15)

    last_close = pd.Timestamp(datetime.now(timezone.utc)).floor(f"{minutes}min")
    last_open = last_close - pd.Timedelta(minutes=minutes)
    times = pd.date_range(end=last_open, periods=rows, freq=f"{minutes}min", tz="UTC")
    return pd.DataFrame(
        {
            "open_time": times,
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "close_time": times + pd.Timedelta(minutes=minutes),
            "quote_asset_volume": volume * close,
        }
    )
