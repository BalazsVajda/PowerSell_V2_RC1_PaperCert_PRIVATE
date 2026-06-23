from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import pandas as pd


@dataclass(frozen=True)
class MarketDataFreshness:
    fresh: bool
    decision: str
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"fresh": self.fresh, "decision": self.decision, "reasons": list(self.reasons), "warnings": list(self.warnings)}


def check_market_data_freshness(
    df5: pd.DataFrame | None,
    df15: pd.DataFrame | None = None,
    *,
    now: datetime | None = None,
    max_age_seconds: int = 600,
    max_timeframe_skew_seconds: int = 900,
    max_jump_pct: float = 15.0,
) -> MarketDataFreshness:
    reasons: list[str] = []
    warnings: list[str] = []
    now = now or datetime.now(timezone.utc)
    if df5 is None or df5.empty:
        reasons.append("SYMBOL_HAS_NO_5M_DATA")
        return MarketDataFreshness(False, "NO_TRADE", reasons, warnings)

    _check_frame(df5, "5M", reasons, warnings, max_jump_pct)
    last5 = _last_time(df5)
    if last5 is not None and (now - last5).total_seconds() > max_age_seconds:
        reasons.append("LAST_5M_CANDLE_STALE")
    elif last5 is None:
        warnings.append("5M_CANDLE_TIME_MISSING")

    if df15 is not None:
        if df15.empty:
            reasons.append("SYMBOL_HAS_NO_15M_DATA")
        else:
            _check_frame(df15, "15M", reasons, warnings, max_jump_pct)
            last15 = _last_time(df15)
            if last5 is not None and last15 is not None and abs((last5 - last15).total_seconds()) > max_timeframe_skew_seconds:
                reasons.append("5M_15M_TIME_SKEW")

    return MarketDataFreshness(not reasons, "OK" if not reasons else "NO_TRADE", reasons, warnings)


def _check_frame(df: pd.DataFrame, label: str, reasons: list[str], warnings: list[str], max_jump_pct: float) -> None:
    for column in ("open", "high", "low", "close"):
        if column not in df.columns:
            reasons.append(f"{label}_{column.upper()}_MISSING")
    if "volume" in df.columns and (df["volume"].tail(3).astype(float) <= 0).any():
        reasons.append(f"{label}_ZERO_VOLUME")
    if len(df) >= 2 and "close" in df.columns:
        pct = df["close"].astype(float).pct_change().abs().iloc[-1] * 100.0
        if pct > max_jump_pct:
            reasons.append(f"{label}_UNREALISTIC_PRICE_JUMP")
    if "close_time" not in df.columns:
        warnings.append(f"{label}_CLOSE_TIME_MISSING")


def _last_time(df: pd.DataFrame) -> datetime | None:
    if "close_time" not in df.columns:
        return None
    value = pd.to_datetime(df["close_time"].iloc[-1], utc=True, errors="coerce")
    if pd.isna(value):
        return None
    return value.to_pydatetime()
