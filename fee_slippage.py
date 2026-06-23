from __future__ import annotations

from dataclasses import dataclass

from models import TradeSetup


@dataclass(frozen=True)
class FeeSlippageEstimate:
    rr_after_fee_slippage: float
    raw_rr: float
    estimated_fee_rate: float
    spread_rate: float
    slippage_buffer_rate: float
    warnings: list[str]
    estimated_fee_usdc: float = 0.0
    estimated_slippage_usdc: float = 0.0


def estimate_rr_after_fee_slippage(
    setup: TradeSetup,
    *,
    fee_rate: float = 0.0004,
    spread_rate: float = 0.0002,
    slippage_buffer_rate: float = 0.0004,
    quantity: float = 0.0,
    futures_funding_relevant: bool | None = None,
) -> FeeSlippageEstimate:
    entry = setup.entry_mid()
    if setup.direction == "LONG":
        gross_reward = setup.tp2 - entry
        gross_risk = entry - setup.sl
    else:
        gross_reward = entry - setup.tp2
        gross_risk = setup.sl - entry

    total_cost_rate = (fee_rate * 2.0) + spread_rate + slippage_buffer_rate
    cost_per_unit = entry * total_cost_rate
    adjusted_reward = gross_reward - cost_per_unit
    adjusted_risk = gross_risk + cost_per_unit
    rr = adjusted_reward / adjusted_risk if adjusted_risk > 0 else 0.0
    estimated_fee_usdc = abs(entry * quantity * fee_rate) + abs(setup.tp2 * quantity * fee_rate)
    estimated_slippage_usdc = abs(entry * quantity * (spread_rate + slippage_buffer_rate))
    warnings: list[str] = []
    if futures_funding_relevant or setup.market == "FUTURES":
        warnings.append("FUTURES_FUNDING_CHECK_REQUIRED")
    return FeeSlippageEstimate(
        rr_after_fee_slippage=round(max(0.0, rr), 4),
        raw_rr=round(setup.rr, 4),
        estimated_fee_rate=fee_rate,
        spread_rate=spread_rate,
        slippage_buffer_rate=slippage_buffer_rate,
        warnings=warnings,
        estimated_fee_usdc=round(estimated_fee_usdc, 6),
        estimated_slippage_usdc=round(estimated_slippage_usdc, 6),
    )
