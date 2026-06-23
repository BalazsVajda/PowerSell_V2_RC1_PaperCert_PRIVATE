from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pandas as pd


TIMEFRAME_SECONDS = {"1m": 60, "3m": 180, "5m": 300, "15m": 900}


def file_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_candles(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if "timestamp" not in out.columns:
        if "close_time" in out.columns:
            out["timestamp"] = out["close_time"]
        elif "open_time" in out.columns:
            out["timestamp"] = out["open_time"]
    if "timestamp" not in out.columns:
        raise ValueError("HISTORICAL_DATA_MISSING: timestamp")
    out["timestamp"] = pd.to_datetime(out["timestamp"], utc=True, errors="coerce")
    for column in ("open", "high", "low", "close", "volume"):
        if column not in out.columns:
            raise ValueError(f"HISTORICAL_DATA_MISSING: {column}")
        out[column] = pd.to_numeric(out[column], errors="coerce")
    return out.sort_values("timestamp").reset_index(drop=True)


def validate_candles(df: pd.DataFrame, timeframe: str) -> dict[str, Any]:
    issues: list[str] = []
    missing_candles = 0
    if timeframe not in TIMEFRAME_SECONDS:
        issues.append("TIMEFRAME_UNSUPPORTED")
    try:
        work = normalize_candles(df)
    except ValueError as exc:
        return {"valid": False, "issues": [str(exc)], "missing_candles": 0, "start": "", "end": "", "rows": 0}
    if work["timestamp"].isna().any():
        issues.append("TIMEZONE_OR_TIMESTAMP_INVALID")
    if work["timestamp"].duplicated().any():
        issues.append("DUPLICATE_CANDLE")
    if not work["timestamp"].is_monotonic_increasing:
        issues.append("NON_INCREASING_TIMESTAMP")
    price_cols = ["open", "high", "low", "close"]
    if (work[price_cols] <= 0).any().any():
        issues.append("PRICE_NON_POSITIVE")
    if (work["volume"] < 0).any():
        issues.append("VOLUME_NEGATIVE")
    if ((work["high"] < work["low"]) | (work["high"] < work["close"]) | (work["low"] > work["close"])).any():
        issues.append("OHLC_INCONSISTENT")
    if len(work) >= 2 and timeframe in TIMEFRAME_SECONDS:
        expected = TIMEFRAME_SECONDS[timeframe]
        diffs = work["timestamp"].diff().dt.total_seconds().dropna()
        gap_count = int((diffs > expected).sum())
        missing_candles = int(sum(max(0, int(diff // expected) - 1) for diff in diffs if diff > expected))
        if gap_count:
            issues.append("MISSING_CANDLE")
        if (diffs <= 0).any():
            issues.append("NON_INCREASING_TIMESTAMP")
        if (diffs % expected != 0).any():
            issues.append("TIMEFRAME_ALIGNMENT")
        if (diffs > expected * 10).any():
            issues.append("UNREALISTIC_GAP")
    return {
        "valid": not issues,
        "issues": sorted(set(issues)),
        "missing_candles": missing_candles,
        "start": work["timestamp"].iloc[0].isoformat() if not work.empty else "",
        "end": work["timestamp"].iloc[-1].isoformat() if not work.empty else "",
        "rows": len(work),
    }
