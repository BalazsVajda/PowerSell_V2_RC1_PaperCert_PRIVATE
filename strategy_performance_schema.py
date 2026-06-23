from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

STRATEGIES = ("pullback_ema25", "quick_scalp_pullback", "breakout_momentum")
DEFAULT_STRATEGY_VERSION = "unknown"
OFFLINE_SOURCE = "OFFLINE_FIXTURE"
LIVE_SOURCE = "LIVE_BINANCE_PUBLIC"
AUTO_STRATEGY_WEIGHTING = False

PERFORMANCE_MIN_CLOSED_TRADES = 30
PERFORMANCE_MIN_PROFIT_FACTOR = 1.20
PERFORMANCE_MIN_EXPECTANCY_R = 0.05
PERFORMANCE_MAX_DRAWDOWN_PCT = 5.0
PERFORMANCE_MAX_CONSECUTIVE_LOSSES = 6
PERFORMANCE_MAX_RISK_DEVIATION_PCT = 10.0
PERFORMANCE_MIN_FILL_RATE = 0.20

PROMOTION_STATUSES = (
    "DISABLED",
    "SHADOW_ONLY",
    "PAPER_PROBATION",
    "PAPER_APPROVED",
    "TESTNET_REVIEW",
    "LIVE_BLOCKED",
    "QUARANTINE_REVIEW",
)


@dataclass
class StrategyMetrics:
    strategy_name: str
    strategy_version: str = DEFAULT_STRATEGY_VERSION
    scope: str = "lifetime"
    market_data_source: str = "ALL"
    decisions: int = 0
    candidates: int = 0
    risk_accepted: int = 0
    risk_rejected: int = 0
    orders_placed: int = 0
    orders_filled: int = 0
    orders_expired: int = 0
    trades_closed: int = 0
    wins: int = 0
    losses: int = 0
    breakeven: int = 0
    win_rate: float = 0.0
    fill_rate: float = 0.0
    net_pnl_usdc: float = 0.0
    gross_profit_usdc: float = 0.0
    gross_loss_usdc: float = 0.0
    profit_factor: float = 0.0
    expectancy_usdc: float = 0.0
    expectancy_r: float = 0.0
    average_r: float = 0.0
    average_win_r: float = 0.0
    average_loss_r: float = 0.0
    max_drawdown_usdc: float = 0.0
    max_drawdown_pct: float = 0.0
    max_consecutive_losses: int = 0
    average_trade_duration_seconds: float = 0.0
    average_fee_usdc: float = 0.0
    average_slippage_usdc: float = 0.0
    average_risk_deviation_pct: float = 0.0
    timeout_events: int = 0
    false_breakout_events: int = 0
    reject_reasons: dict[str, int] = field(default_factory=dict)
    exit_reasons: dict[str, int] = field(default_factory=dict)
    breakdowns: dict[str, dict[str, Any]] = field(default_factory=dict)
    sample_status: str = "INSUFFICIENT_SAMPLE"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PromotionDecision:
    strategy_name: str
    strategy_version: str
    promotion_status: str = "PAPER_PROBATION"
    recommended_action: str = "KEEP_PAPER_PROBATION"
    recommended_router_weight: float = 0.0
    reason: str = "INSUFFICIENT_SAMPLE"
    human_approval_required: bool = True
    live_blocked: bool = True
    auto_strategy_weighting: bool = AUTO_STRATEGY_WEIGHTING
    hard_rule_violations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Scorecard:
    strategy_name: str
    strategy_version: str
    score: float
    components: dict[str, float]
    capped: bool = False
    cap_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
