from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal, Optional

Direction = Literal["LONG", "SHORT"]
Market = Literal["SPOT", "FUTURES"]
OrderStatus = Literal["PENDING", "OPEN", "CLOSED", "CANCELLED"]


@dataclass(frozen=True)
class TradeSetup:
    symbol: str
    market: Market
    direction: Direction
    trend: str
    entry_low: float
    entry_high: float
    tp1: float
    tp2: float
    sl: float
    rr: float
    reason: str
    invalidation: str
    strategy: str = "pullback_ema25"
    timeframe_primary: str = "5m"
    timeframe_context: str = "15m"
    enablement_snapshot_id: str = ""
    strategy_enabled_at_creation: bool = True

    def entry_mid(self) -> float:
        return round((self.entry_low + self.entry_high) / 2.0, 10)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RejectedSetup:
    symbol: str
    market: Market
    reason: str
    direction: Optional[str] = None
    strategy: str = "pullback_ema25"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PositionSize:
    qty: float
    notional: float
    margin_usdc: float
    risk_usdc: float
    entry_mid: float
    risk_per_unit: float
    leverage: float
    risk_pct_total_equity: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RiskDecision:
    ok: bool
    reason: str
    position_size: Optional[PositionSize] = None

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        if self.position_size is not None:
            out["position_size"] = self.position_size.to_dict()
        return out


@dataclass
class PaperOrder:
    order_id: str
    symbol: str
    market: Market
    direction: Direction
    status: OrderStatus
    created_at: str
    updated_at: str
    entry: float
    entry_low: float
    entry_high: float
    tp1: float
    tp2: float
    sl: float
    qty: float
    notional: float
    margin_usdc: float
    risk_usdc: float
    leverage: float
    rr: float
    planned_risk_usdc: float
    estimated_fee_usdc: float
    estimated_slippage_usdc: float
    rr_raw: float
    rr_after_fee_slippage: float
    strategy: str
    reason: str
    invalidation: str
    quick_scalp_open_count_before: int = 0
    quick_scalp_pending_count_before: int = 0
    max_quick_scalp_positions: int = 0
    max_breakout_positions: int = 0
    max_notional_usdc: float = 0.0
    notional_cap_applied: bool = False
    max_loss_after_fee_slippage: float = 0.0
    equity_at_entry: float = 0.0
    calculated_notional_before_cap: float = 0.0
    final_notional_usdc: float = 0.0
    qty_after_cap: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PaperPosition:
    position_id: str
    source_order_id: str
    symbol: str
    market: Market
    direction: Direction
    status: OrderStatus
    opened_at: str
    updated_at: str
    entry: float
    tp1: float
    tp2: float
    sl: float
    current_sl: float
    qty_initial: float
    qty_remaining: float
    notional: float
    margin_usdc: float
    leverage: float
    entry_fee_usdc: float
    strategy: str = ""
    planned_risk_usdc: float = 0.0
    estimated_fee_usdc: float = 0.0
    estimated_slippage_usdc: float = 0.0
    rr_raw: float = 0.0
    rr_after_fee_slippage: float = 0.0
    quick_scalp_open_count_before: int = 0
    quick_scalp_pending_count_before: int = 0
    max_quick_scalp_positions: int = 0
    max_breakout_positions: int = 0
    max_notional_usdc: float = 0.0
    notional_cap_applied: bool = False
    max_loss_after_fee_slippage: float = 0.0
    equity_at_entry: float = 0.0
    calculated_notional_before_cap: float = 0.0
    final_notional_usdc: float = 0.0
    qty_after_cap: float = 0.0
    realized_pnl_usdc: float = 0.0
    tp1_hit: bool = False
    close_reason: Optional[str] = None
    closed_at: Optional[str] = None
    events: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
