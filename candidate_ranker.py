from __future__ import annotations

from strategy_protocol import StrategyCandidate


def rank_candidates(candidates: list[StrategyCandidate], *, min_rr_after_fee_slippage: float = 2.0) -> list[StrategyCandidate]:
    eligible = [
        candidate
        for candidate in candidates
        if candidate.rr_after_fee_slippage >= min_rr_after_fee_slippage
        and candidate.next_check_condition.strip()
    ]
    return sorted(
        eligible,
        key=lambda candidate: (
            candidate.confidence,
            candidate.rr_after_fee_slippage,
            candidate.rr_raw,
            -candidate.risk_usdc,
        ),
        reverse=True,
    )
