from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable

import pandas as pd

from market_data_guard import check_market_data_freshness

DEFAULT_ALLOWLIST: tuple[str, ...] = (
    "BTCUSDC",
    "ETHUSDC",
    "SOLUSDC",
    "BNBUSDC",
    "XRPUSDC",
    "ADAUSDC",
    "LINKUSDC",
    "AVAXUSDC",
)

SYMBOL_UNIVERSE_REJECT_REASON = "SYMBOL_UNIVERSE_FILTER_FAILED"


@dataclass(frozen=True)
class SymbolValidationResult:
    symbol: str
    valid: bool
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    volume_check: dict[str, Any] = field(default_factory=dict)
    spread_check: dict[str, Any] = field(default_factory=dict)
    data_freshness_check: dict[str, Any] = field(default_factory=dict)
    exchange_status_check: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SymbolUniverseResult:
    symbols: list[str]
    rejected: list[SymbolValidationResult]
    warnings: list[SymbolValidationResult] = field(default_factory=list)


def load_symbol_allowlist(config_symbols: Iterable[str] | None = None, *, max_symbols: int = 8) -> list[str]:
    source = tuple(config_symbols or DEFAULT_ALLOWLIST)
    cleaned: list[str] = []
    for symbol in source:
        normalized = str(symbol).replace("/", "").strip().upper()
        if normalized and normalized in DEFAULT_ALLOWLIST and normalized not in cleaned:
            cleaned.append(normalized)
    return cleaned[: max(0, int(max_symbols))]


def build_symbol_universe(
    client: Any,
    *,
    config_symbols: Iterable[str] | None = None,
    max_symbols: int = 8,
    market: str = "spot",
    now: datetime | None = None,
    max_spread_pct: float = 1.0,
    min_quote_volume: float = 1.0,
) -> SymbolUniverseResult:
    valid_symbols: list[str] = []
    rejected: list[SymbolValidationResult] = []
    warnings: list[SymbolValidationResult] = []
    for symbol in _requested_symbols(config_symbols, max_symbols=max_symbols):
        result = validate_symbol(
            client,
            symbol,
            market=market,
            now=now,
            max_spread_pct=max_spread_pct,
            min_quote_volume=min_quote_volume,
        )
        if result.valid:
            valid_symbols.append(symbol)
            if result.warnings:
                warnings.append(result)
        else:
            rejected.append(result)
    return SymbolUniverseResult(valid_symbols, rejected, warnings)


def _requested_symbols(config_symbols: Iterable[str] | None = None, *, max_symbols: int = 8) -> list[str]:
    source = tuple(config_symbols or DEFAULT_ALLOWLIST)
    cleaned: list[str] = []
    for symbol in source:
        normalized = str(symbol).replace("/", "").strip().upper()
        if normalized and normalized not in cleaned:
            cleaned.append(normalized)
    return cleaned[: max(0, int(max_symbols))]


def validate_symbol(
    client: Any,
    symbol: str,
    *,
    market: str = "spot",
    now: datetime | None = None,
    max_spread_pct: float = 1.0,
    min_quote_volume: float = 1.0,
) -> SymbolValidationResult:
    symbol = symbol.replace("/", "").strip().upper()
    reasons: list[str] = []
    warnings: list[str] = []
    volume_check: dict[str, Any] = {"checked": False, "ok": None, "warning": "NOT_CHECKED"}
    spread_check: dict[str, Any] = {"checked": False, "ok": None, "warning": "NOT_CHECKED"}
    data_freshness_check: dict[str, Any] = {"checked": False, "ok": None, "warning": "NOT_CHECKED"}
    exchange_status_check: dict[str, Any] = {"checked": False, "ok": None, "warning": "NOT_CHECKED"}
    if not symbol:
        reasons.append("SYMBOL_EMPTY")
        return SymbolValidationResult(symbol, False, reasons, warnings, volume_check, spread_check, data_freshness_check, exchange_status_check)
    now = now or datetime.now(timezone.utc)
    if symbol not in DEFAULT_ALLOWLIST:
        reasons.append("SYMBOL_NOT_IN_ALLOWLIST")
        return SymbolValidationResult(symbol, False, reasons, warnings, volume_check, spread_check, data_freshness_check, exchange_status_check)

    status = _symbol_status(client, symbol, market)
    if status is None:
        warnings.append("EXCHANGE_STATUS_CHECK_NO_DATA")
        exchange_status_check = {"checked": False, "ok": None, "warning": "NO_DATA"}
    else:
        exchange_status_check = {"checked": True, "ok": status == "TRADING", "status": status}
        if status != "TRADING":
            warnings.append("SYMBOL_STATUS_NOT_TRADING")

    df5 = _safe_klines(client, symbol, "5m", market)
    df15 = _safe_klines(client, symbol, "15m", market)
    if df5 is None or df15 is None:
        warnings.append("DATA_FRESHNESS_CHECK_NO_DATA")
        data_freshness_check = {"checked": False, "ok": None, "warning": "NO_DATA"}
    else:
        freshness = check_market_data_freshness(df5, df15, now=now, max_age_seconds=20 * 60, max_timeframe_skew_seconds=30 * 60)
        data_freshness_check = freshness.to_dict()
        if not freshness.fresh:
            warnings.extend(f"DATA_FRESHNESS_{reason}" for reason in freshness.reasons)
        warnings.extend(freshness.warnings)

    spread_pct = _spread_pct(client, symbol, market, df5)
    if spread_pct is None:
        warnings.append("SPREAD_CHECK_NO_DATA")
        spread_check = {"checked": False, "ok": None, "warning": "NO_DATA"}
    elif spread_pct > max_spread_pct:
        warnings.append("SPREAD_TOO_WIDE")
        spread_check = {"checked": True, "ok": False, "spread_pct": round(spread_pct, 6), "max_spread_pct": max_spread_pct}
    else:
        spread_check = {"checked": True, "ok": True, "spread_pct": round(spread_pct, 6), "max_spread_pct": max_spread_pct}

    quote_volume = _quote_volume(df5)
    if quote_volume is None:
        warnings.append("VOLUME_CHECK_NO_DATA")
        volume_check = {"checked": False, "ok": None, "warning": "NO_DATA"}
    elif quote_volume < min_quote_volume:
        warnings.append("VOLUME_TOO_LOW")
        volume_check = {"checked": True, "ok": False, "quote_volume": round(quote_volume, 6), "min_quote_volume": min_quote_volume}
    else:
        volume_check = {"checked": True, "ok": True, "quote_volume": round(quote_volume, 6), "min_quote_volume": min_quote_volume}

    return SymbolValidationResult(
        symbol,
        not reasons,
        reasons,
        warnings,
        volume_check,
        spread_check,
        data_freshness_check,
        exchange_status_check,
    )


def reject_reason(result: SymbolValidationResult) -> str:
    detail = ",".join(result.reasons) if result.reasons else "UNKNOWN"
    return f"{SYMBOL_UNIVERSE_REJECT_REASON}: {detail}"


def _safe_klines(client: Any, symbol: str, interval: str, market: str) -> pd.DataFrame | None:
    try:
        return client.klines(symbol, interval, market, 120)
    except Exception:
        return None


def _symbol_status(client: Any, symbol: str, market: str) -> str | None:
    for method_name in ("symbol_info", "get_symbol_info"):
        method = getattr(client, method_name, None)
        if callable(method):
            info = method(symbol, market) if method_name == "symbol_info" else method(symbol)
            if isinstance(info, dict):
                return str(info.get("status", "")).upper() or None
    return None


def _spread_pct(client: Any, symbol: str, market: str, df5: pd.DataFrame | None) -> float | None:
    ticker = None
    for method_name in ("book_ticker", "get_book_ticker"):
        method = getattr(client, method_name, None)
        if callable(method):
            ticker = method(symbol, market) if method_name == "book_ticker" else method(symbol)
            break
    if isinstance(ticker, dict):
        bid = _float_or_none(ticker.get("bidPrice") or ticker.get("bid"))
        ask = _float_or_none(ticker.get("askPrice") or ticker.get("ask"))
        if bid and ask and ask >= bid:
            mid = (bid + ask) / 2.0
            return ((ask - bid) / mid) * 100.0 if mid > 0 else None
    if df5 is None or df5.empty:
        return None
    last = df5.iloc[-1]
    high = _float_or_none(last.get("high"))
    low = _float_or_none(last.get("low"))
    close = _float_or_none(last.get("close"))
    if high is None or low is None or close is None or close <= 0:
        return None
    return ((high - low) / close) * 100.0


def _quote_volume(df5: pd.DataFrame | None) -> float | None:
    if df5 is None or df5.empty:
        return None
    last = df5.iloc[-1]
    quote = _float_or_none(last.get("quote_asset_volume"))
    if quote is not None:
        return quote
    volume = _float_or_none(last.get("volume"))
    close = _float_or_none(last.get("close"))
    if volume is None or close is None:
        return None
    return volume * close


def _float_or_none(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
