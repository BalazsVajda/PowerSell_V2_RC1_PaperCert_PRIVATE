from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from time_utils import today_budapest, ts_budapest
from safe_log_writer import LogWriteResult, safe_append_jsonl

LIVE_SOURCE = "LIVE_BINANCE_PUBLIC"
OFFLINE_SOURCE = "OFFLINE_FIXTURE"


@dataclass(frozen=True)
class MarketDataHealth:
    symbol: str
    market: str
    context: str
    source: str
    offline: bool
    status: str
    reasons: list[str]
    last_1m_candle_time: str = ""
    last_5m_candle_time: str = ""
    last_15m_candle_time: str = ""
    data_age_seconds_1m: float | None = None
    data_age_seconds_5m: float | None = None
    data_age_seconds_15m: float | None = None
    bid: float | None = None
    ask: float | None = None
    spread_pct: float | None = None

    def to_log_row(self, *, cycle: int | None = None) -> dict[str, Any]:
        row = asdict(self)
        row.update({"timestamp_hu": ts_budapest(), "cycle": cycle if cycle is not None else 0})
        return row


def evaluate_market_data_health(
    client: Any,
    symbol: str,
    market: str = "spot",
    *,
    offline: bool = False,
    context: str = "SCANNER",
    require_1m: bool = False,
    require_5m: bool = True,
    require_15m: bool = False,
    max_age_1m_seconds: int = 90,
    max_age_5m_seconds: int = 7 * 60,
    max_age_15m_seconds: int = 20 * 60,
    max_spread_pct: float = 0.25,
    now: datetime | None = None,
) -> MarketDataHealth:
    now = now or datetime.now(timezone.utc)
    reasons: list[str] = []
    status = "OK"
    source = OFFLINE_SOURCE if offline else LIVE_SOURCE

    exchange_status = _exchange_status(client, symbol, market)
    if exchange_status is not None and exchange_status != "TRADING":
        reasons.append("SYMBOL_NOT_TRADING")
        status = "SYMBOL_NOT_TRADING"

    df1 = _safe_klines(client, symbol, "1m", market) if require_1m else None
    df5 = _safe_klines(client, symbol, "5m", market) if require_5m else None
    df15 = _safe_klines(client, symbol, "15m", market) if require_15m else None

    last1, age1 = _last_time_and_age(df1, now)
    last5, age5 = _last_time_and_age(df5, now)
    last15, age15 = _last_time_and_age(df15, now)

    if context == "QUICK_SCALP" and df1 is None:
        reasons.extend(["LIVE_MARKET_DATA_REQUIRED", "QUICK_SCALP_LIVE_DATA_MISSING"])
        status = "MISSING"
    if require_5m and df5 is None:
        reasons.extend(["LIVE_MARKET_DATA_REQUIRED", "QUICK_SCALP_LIVE_DATA_MISSING"])
        status = "MISSING"
    if require_15m and df15 is None:
        reasons.append("LIVE_MARKET_DATA_REQUIRED")
        status = "MISSING"
    if age1 is not None and age1 > max_age_1m_seconds:
        reasons.append("MARKET_DATA_STALE")
        status = "STALE"
    if age5 is not None and age5 > max_age_5m_seconds:
        reasons.append("MARKET_DATA_STALE")
        status = "STALE"
    if age15 is not None and age15 > max_age_15m_seconds:
        reasons.append("MARKET_DATA_STALE")
        status = "STALE"

    bid, ask, spread_pct = _book_spread(client, symbol, market)
    if spread_pct is not None and spread_pct > max_spread_pct:
        reasons.append("QUICK_SCALP_SPREAD_TOO_WIDE")
        if status == "OK":
            status = "STALE"

    return MarketDataHealth(
        symbol=symbol,
        market=market.upper(),
        context=context,
        source=source,
        offline=offline,
        status=status,
        reasons=list(dict.fromkeys(reasons)),
        last_1m_candle_time=last1,
        last_5m_candle_time=last5,
        last_15m_candle_time=last15,
        data_age_seconds_1m=age1,
        data_age_seconds_5m=age5,
        data_age_seconds_15m=age15,
        bid=bid,
        ask=ask,
        spread_pct=spread_pct,
    )


def log_market_data_health(log_dir: str | Path, health: MarketDataHealth, *, cycle: int | None = None) -> LogWriteResult:
    out_dir = Path(log_dir) / "market_data"
    path = out_dir / f"{today_budapest()}_market_data_health.jsonl"
    return safe_append_jsonl(path, health.to_log_row(cycle=cycle))


def latest_header_health(health_items: list[MarketDataHealth]) -> dict[str, Any]:
    if not health_items:
        return {"last_1m_candle_time": "", "last_5m_candle_time": "", "data_age_seconds": ""}
    first = health_items[0]
    return {
        "last_1m_candle_time": first.last_1m_candle_time,
        "last_5m_candle_time": first.last_5m_candle_time,
        "data_age_seconds": first.data_age_seconds_1m if first.data_age_seconds_1m is not None else first.data_age_seconds_5m,
    }


def _safe_klines(client: Any, symbol: str, interval: str, market: str) -> pd.DataFrame | None:
    try:
        return client.klines(symbol, interval, market, 120)
    except Exception:
        return None


def _last_time_and_age(df: pd.DataFrame | None, now: datetime) -> tuple[str, float | None]:
    if df is None or df.empty or "close_time" not in df.columns:
        return "", None
    ts = pd.to_datetime(df["close_time"].iloc[-1], utc=True, errors="coerce")
    if pd.isna(ts):
        return "", None
    dt = ts.to_pydatetime()
    return dt.isoformat(), max(0.0, (now - dt).total_seconds())


def _book_spread(client: Any, symbol: str, market: str) -> tuple[float | None, float | None, float | None]:
    method = getattr(client, "book_ticker", None)
    if not callable(method):
        return None, None, None
    try:
        ticker = method(symbol, market)
    except Exception:
        return None, None, None
    bid = _float_or_none(ticker.get("bidPrice") or ticker.get("bid")) if isinstance(ticker, dict) else None
    ask = _float_or_none(ticker.get("askPrice") or ticker.get("ask")) if isinstance(ticker, dict) else None
    if bid is None or ask is None or bid <= 0 or ask < bid:
        return bid, ask, None
    mid = (bid + ask) / 2.0
    return bid, ask, ((ask - bid) / mid) * 100.0 if mid > 0 else None


def _exchange_status(client: Any, symbol: str, market: str) -> str | None:
    method = getattr(client, "symbol_info", None)
    if not callable(method):
        return None
    try:
        info = method(symbol, market)
    except Exception:
        return None
    if not isinstance(info, dict):
        return None
    return str(info.get("status", "")).upper() or None


def _float_or_none(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
