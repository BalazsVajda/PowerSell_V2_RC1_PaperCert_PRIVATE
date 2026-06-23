from __future__ import annotations

from strategy_protocol import StrategyCandidate


def resolve_conflicts(candidates: list[StrategyCandidate], *, enabled_strategies: set[str] | None = None) -> list[StrategyCandidate]:
    winners: dict[tuple[str, str, str], StrategyCandidate] = {}
    grouped: dict[tuple[str, str, str], list[StrategyCandidate]] = {}
    filtered: list[StrategyCandidate] = []
    for candidate in candidates:
        if enabled_strategies is not None and candidate.strategy_name not in enabled_strategies:
            candidate.metadata["conflict_reject_reason"] = "STRATEGY_DISABLED_CONFLICT_REJECT"
            continue
        filtered.append(candidate)
    for candidate in filtered:
        grouped.setdefault(candidate.conflict_key, []).append(candidate)
        current = winners.get(candidate.conflict_key)
        if current is None or _score(candidate) > _score(current):
            winners[candidate.conflict_key] = candidate
    for key, winner in winners.items():
        competitors = grouped.get(key, [])
        if len(competitors) > 1:
            winner.metadata["competing_strategies"] = [item.strategy_name for item in competitors]
            winner.metadata["winner_strategy"] = winner.strategy_name
            winner.metadata["conflict_rule"] = "rr_after_fee_slippage, confidence, rr_raw"
            winner.metadata["loser_reasons"] = [
                {"strategy": item.strategy_name, "reason": "BREAKOUT_CONFLICT_LOST" if item.strategy_name == "breakout_momentum" else "CONFLICT_LOST"}
                for item in competitors
                if item is not winner
            ]
    return sorted(winners.values(), key=_score, reverse=True)


def _score(candidate: StrategyCandidate) -> tuple[float, float, float]:
    return (candidate.confidence, candidate.rr_after_fee_slippage, candidate.rr_raw)
