from __future__ import annotations

from pathlib import Path
from typing import Iterable

import pandas as pd

from historical_data_schema import (
    DEFAULT_MARKETS,
    HISTORICAL_DATA_MISSING,
    SUPPORTED_TIMEFRAMES,
    HistoricalDataBundle,
    HistoricalDataKey,
    HistoricalDataManifestEntry,
)
from replay_data_integrity import file_sha256, normalize_candles, validate_candles


class HistoricalDataMissing(FileNotFoundError):
    pass


def load_historical_bundle(
    root: str | Path,
    *,
    symbols: Iterable[str],
    markets: Iterable[str] = DEFAULT_MARKETS,
    timeframes: Iterable[str] = SUPPORTED_TIMEFRAMES,
    start_date: str | None = None,
    end_date: str | None = None,
    require_all: bool = False,
) -> HistoricalDataBundle:
    base = Path(root)
    frames: dict[str, pd.DataFrame] = {}
    manifest: list[HistoricalDataManifestEntry] = []
    issues: list[str] = []
    for symbol in tuple(symbols):
        if "USDT" in symbol.upper():
            issues.append("USDT_PAIR_NOT_ALLOWED")
            continue
        for market in tuple(markets):
            for timeframe in tuple(timeframes):
                key = HistoricalDataKey(symbol.upper(), market.upper(), timeframe)
                path = find_candle_file(base, key)
                if path is None:
                    if require_all:
                        raise HistoricalDataMissing(f"{HISTORICAL_DATA_MISSING}: {key.label()}")
                    issues.append(f"{HISTORICAL_DATA_MISSING}: {key.label()}")
                    continue
                raw = pd.read_csv(path)
                normalized = normalize_candles(raw)
                normalized = _filter_dates(normalized, start_date=start_date, end_date=end_date)
                validation = validate_candles(normalized, timeframe)
                frames[key.label()] = normalized
                manifest.append(
                    HistoricalDataManifestEntry(
                        path=str(path),
                        symbol=key.symbol,
                        market=key.market,
                        timeframe=key.timeframe,
                        rows=int(validation["rows"]),
                        start=str(validation["start"]),
                        end=str(validation["end"]),
                        missing_candles=int(validation["missing_candles"]),
                        sha256=file_sha256(path),
                        issues=list(validation["issues"]),
                    )
                )
                issues.extend(f"{key.label()}:{issue}" for issue in validation["issues"])
    return HistoricalDataBundle(root=base, frames=frames, manifest=manifest, valid=not issues, issues=issues)


def find_candle_file(root: Path, key: HistoricalDataKey) -> Path | None:
    candidates = [
        root / key.market.lower() / key.symbol / key.timeframe / "candles.csv",
        root / key.market.lower() / key.symbol / f"{key.timeframe}.csv",
        root / key.market / key.symbol / f"{key.timeframe}.csv",
        root / key.symbol / key.market / f"{key.timeframe}.csv",
        root / key.market / f"{key.symbol}_{key.timeframe}.csv",
        root / key.symbol / f"{key.market}_{key.timeframe}.csv",
        root / f"{key.symbol}_{key.market}_{key.timeframe}.csv",
        root / f"{key.symbol}_{key.timeframe}_{key.market}.csv",
    ]
    for path in candidates:
        if path.exists():
            return path
    return None


def _filter_dates(df: pd.DataFrame, *, start_date: str | None, end_date: str | None) -> pd.DataFrame:
    out = df
    if start_date:
        out = out[out["timestamp"] >= pd.Timestamp(start_date, tz="UTC")]
    if end_date:
        out = out[out["timestamp"] <= pd.Timestamp(end_date, tz="UTC") + pd.Timedelta(days=1)]
    return out.reset_index(drop=True)
