from __future__ import annotations

import time
from typing import Any, Literal, Mapping

import pandas as pd
import requests

from time_utils import now_utc

MarketType = Literal["spot", "futures"]


class BinancePublicClient:
    """Publikus Binance kline lekérések. API kulcs NEM kell hozzá."""

    def __init__(self, spot_base_url: str, futures_base_url: str, timeout: int = 12):
        self.spot_base_url = spot_base_url.rstrip("/")
        self.futures_base_url = futures_base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "PowerSell-V1.4-Paper-Scanner"})

    def _get(self, url: str, params: Mapping[str, Any]) -> list:
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                response = self.session.get(url, params=dict(params), timeout=self.timeout)
                response.raise_for_status()
                payload = response.json()
                if isinstance(payload, dict) and "code" in payload:
                    raise RuntimeError(f"Binance API válasz: {payload}")
                if not isinstance(payload, list):
                    raise RuntimeError(f"Váratlan Binance válasz típus: {type(payload).__name__}")
                return payload
            except Exception as exc:  # noqa: BLE001 - scannerben API hiba logolandó, nem éles order
                last_error = exc
                time.sleep(0.4 * (attempt + 1))
        raise RuntimeError(f"Binance lekérés sikertelen: {last_error}")

    def _get_public_json(self, url: str, params: Mapping[str, Any]) -> Any:
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                response = self.session.get(url, params=dict(params), timeout=self.timeout)
                response.raise_for_status()
                payload = response.json()
                if isinstance(payload, dict) and "code" in payload:
                    raise RuntimeError(f"Binance API response: {payload}")
                return payload
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                time.sleep(0.4 * (attempt + 1))
        raise RuntimeError(f"Binance public request failed: {last_error}")

    def book_ticker(self, symbol: str, market: MarketType = "spot") -> dict[str, Any]:
        symbol = symbol.replace("/", "").upper().strip()
        url = f"{self.spot_base_url}/api/v3/ticker/bookTicker" if market == "spot" else f"{self.futures_base_url}/fapi/v1/ticker/bookTicker"
        payload = self._get_public_json(url, {"symbol": symbol})
        if not isinstance(payload, dict):
            raise RuntimeError(f"Unexpected bookTicker response: {type(payload).__name__}")
        return payload

    def symbol_info(self, symbol: str, market: MarketType = "spot") -> dict[str, Any]:
        symbol = symbol.replace("/", "").upper().strip()
        url = f"{self.spot_base_url}/api/v3/exchangeInfo" if market == "spot" else f"{self.futures_base_url}/fapi/v1/exchangeInfo"
        payload = self._get_public_json(url, {"symbol": symbol})
        symbols = payload.get("symbols", []) if isinstance(payload, dict) else []
        return symbols[0] if symbols else {"symbol": symbol, "status": "UNKNOWN"}

    def klines(
        self,
        symbol: str,
        interval: str,
        market: MarketType = "spot",
        limit: int = 300,
    ) -> pd.DataFrame:
        symbol = symbol.replace("/", "").upper().strip()
        if market == "spot":
            url = f"{self.spot_base_url}/api/v3/klines"
        elif market == "futures":
            url = f"{self.futures_base_url}/fapi/v1/klines"
        else:
            raise ValueError("market csak 'spot' vagy 'futures' lehet")

        raw = self._get(url, {"symbol": symbol, "interval": interval, "limit": limit})
        if len(raw) < 50:
            raise RuntimeError(f"Kevés kline adat: {symbol} {market} {interval}, rows={len(raw)}")

        cols = [
            "open_time",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "close_time",
            "quote_asset_volume",
            "number_of_trades",
            "taker_buy_base_volume",
            "taker_buy_quote_volume",
            "ignore",
        ]
        df = pd.DataFrame(raw, columns=cols)

        numeric = ["open", "high", "low", "close", "volume", "quote_asset_volume"]
        for col in numeric:
            df[col] = pd.to_numeric(df[col], errors="coerce")

        df["open_time"] = pd.to_datetime(df["open_time"], unit="ms", utc=True)
        df["close_time"] = pd.to_datetime(df["close_time"], unit="ms", utc=True)
        df = df.dropna(subset=["open", "high", "low", "close", "volume"])
        # Biztonság: csak lezárt gyertyákkal dolgozunk, így a 30/60 mp loop nem dolgozza fel
        # egyszer a még alakuló Binance gyertyát, majd nem hagyja figyelmen kívül annak későbbi változásait.
        df = df[df["close_time"] <= pd.Timestamp(now_utc())]
        if len(df) < 50:
            raise RuntimeError(f"Kevés lezárt kline adat: {symbol} {market} {interval}, rows={len(df)}")
        return df.reset_index(drop=True)
