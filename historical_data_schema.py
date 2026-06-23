from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

HISTORICAL_DATA_SOURCE = "HISTORICAL_REPLAY"
HISTORICAL_DATA_MISSING = "HISTORICAL_DATA_MISSING"
REPLAY_LOOKAHEAD_VIOLATION = "REPLAY_LOOKAHEAD_VIOLATION"
AMBIGUOUS_INTRABAR_EXIT = "AMBIGUOUS_INTRABAR_EXIT"
AUTO_PARAMETER_OPTIMIZATION = False
LIVE_BLOCKED = True

SUPPORTED_TIMEFRAMES = ("1m", "3m", "5m", "15m")
DEFAULT_SYMBOLS = ("BTCUSDC", "ETHUSDC", "SOLUSDC", "BNBUSDC", "XRPUSDC", "ADAUSDC", "LINKUSDC", "AVAXUSDC")
DEFAULT_MARKETS = ("SPOT", "FUTURES")


@dataclass(frozen=True)
class HistoricalDataKey:
    symbol: str
    market: str
    timeframe: str

    def label(self) -> str:
        return f"{self.symbol}:{self.market}:{self.timeframe}"


@dataclass
class HistoricalDataManifestEntry:
    path: str
    symbol: str
    market: str
    timeframe: str
    rows: int
    start: str
    end: str
    missing_candles: int
    sha256: str
    issues: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class HistoricalDataBundle:
    root: Path
    frames: dict[str, Any]
    manifest: list[HistoricalDataManifestEntry]
    valid: bool = True
    issues: list[str] = field(default_factory=list)

    def manifest_dicts(self) -> list[dict[str, Any]]:
        return [entry.to_dict() for entry in self.manifest]


@dataclass(frozen=True)
class ReplayRequest:
    data_root: Path
    output_root: Path
    symbols: tuple[str, ...]
    start_date: str
    end_date: str
    strategy_name: str = ""
    walk_forward: bool = False
