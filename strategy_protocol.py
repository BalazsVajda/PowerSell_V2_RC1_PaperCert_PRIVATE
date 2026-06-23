from __future__ import annotations

from dataclasses import asdict, dataclass, field
from dataclasses import replace
from typing import Any, Protocol

import pandas as pd

from models import TradeSetup


@dataclass(frozen=True)
class StrategyCandidate:
    strategy_name: str
    strategy_version: str
    symbol: str
    market: str
    side: str
    entry: float
    sl: float
    tp1: float
    tp2: float
    rr_raw: float
    rr_after_fee_slippage: float
    confidence: float
    risk_usdc: float
    invalidation: str
    max_duration_seconds: int
    next_check_at: str
    next_check_condition: str
    market_regime: str
    setup: TradeSetup | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def conflict_key(self) -> tuple[str, str, str]:
        return (self.symbol, self.market, self.side)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if self.setup is not None:
            data["setup"] = self.setup.to_dict()
        return data


@dataclass(frozen=True)
class StrategyScanContext:
    symbol: str
    market: str
    market_regime: str
    data: dict[str, pd.DataFrame]
    equity_usdc: float = 700.0


class StrategyModule(Protocol):
    name: str
    version: str
    allowed_regimes: tuple[str, ...]
    markets: tuple[str, ...]

    def scan(self, context: StrategyScanContext) -> list[StrategyCandidate]:
        ...


def candidate_to_setup(candidate: StrategyCandidate) -> TradeSetup:
    if candidate.setup is not None:
        metadata = candidate.metadata if isinstance(candidate.metadata, dict) else {}
        return replace(
            candidate.setup,
            enablement_snapshot_id=str(metadata.get("enablement_snapshot_id") or candidate.setup.enablement_snapshot_id),
            strategy_enabled_at_creation=bool(metadata.get("strategy_enabled_at_creation", candidate.setup.strategy_enabled_at_creation)),
        )
    metadata = candidate.metadata if isinstance(candidate.metadata, dict) else {}
    return TradeSetup(
        symbol=candidate.symbol,
        market=candidate.market,  # type: ignore[arg-type]
        direction=candidate.side,  # type: ignore[arg-type]
        trend=f"{candidate.strategy_name} {candidate.market_regime}",
        entry_low=candidate.entry,
        entry_high=candidate.entry,
        tp1=candidate.tp1,
        tp2=candidate.tp2,
        sl=candidate.sl,
        rr=candidate.rr_raw,
        reason=f"{candidate.strategy_name} candidate",
        invalidation=candidate.invalidation,
        strategy=candidate.strategy_name,
        enablement_snapshot_id=str(metadata.get("enablement_snapshot_id") or ""),
        strategy_enabled_at_creation=bool(metadata.get("strategy_enabled_at_creation", True)),
    )
