from __future__ import annotations

from strategy_performance_schema import (
    AUTO_STRATEGY_WEIGHTING,
    PERFORMANCE_MAX_CONSECUTIVE_LOSSES,
    PERFORMANCE_MAX_DRAWDOWN_PCT,
    PERFORMANCE_MAX_RISK_DEVIATION_PCT,
    PERFORMANCE_MIN_CLOSED_TRADES,
    PERFORMANCE_MIN_EXPECTANCY_R,
    PERFORMANCE_MIN_FILL_RATE,
    PERFORMANCE_MIN_PROFIT_FACTOR,
    PromotionDecision,
    StrategyMetrics,
)
from strategy_scorecard import score_strategy


def evaluate_promotion(metrics: StrategyMetrics) -> PromotionDecision:
    violations = hard_rule_violations(metrics)
    if violations:
        return PromotionDecision(
            strategy_name=metrics.strategy_name,
            strategy_version=metrics.strategy_version,
            promotion_status="QUARANTINE_REVIEW",
            recommended_action="DEMOTE_OR_PAUSE_REVIEW",
            recommended_router_weight=0.0,
            reason=";".join(violations),
            hard_rule_violations=violations,
        )
    if metrics.trades_closed < PERFORMANCE_MIN_CLOSED_TRADES:
        return PromotionDecision(
            strategy_name=metrics.strategy_name,
            strategy_version=metrics.strategy_version,
            promotion_status="PAPER_PROBATION",
            recommended_action="COLLECT_MORE_PAPER_TRADES",
            recommended_router_weight=0.0,
            reason="INSUFFICIENT_SAMPLE",
        )
    if metrics.expectancy_r < 0:
        return PromotionDecision(
            strategy_name=metrics.strategy_name,
            strategy_version=metrics.strategy_version,
            promotion_status="PAPER_PROBATION",
            recommended_action="KEEP_PAPER_PROBATION",
            recommended_router_weight=0.0,
            reason="NEGATIVE_EXPECTANCY_R",
        )
    if metrics.expectancy_r >= PERFORMANCE_MIN_EXPECTANCY_R and metrics.profit_factor >= PERFORMANCE_MIN_PROFIT_FACTOR and metrics.fill_rate >= PERFORMANCE_MIN_FILL_RATE:
        score = score_strategy(metrics).score
        return PromotionDecision(
            strategy_name=metrics.strategy_name,
            strategy_version=metrics.strategy_version,
            promotion_status="PAPER_APPROVED",
            recommended_action="HUMAN_REVIEW_FOR_PAPER_APPROVAL",
            recommended_router_weight=_recommended_weight(score),
            reason="PAPER_METRICS_OK_HUMAN_APPROVAL_REQUIRED",
        )
    return PromotionDecision(
        strategy_name=metrics.strategy_name,
        strategy_version=metrics.strategy_version,
        promotion_status="PAPER_PROBATION",
        recommended_action="KEEP_PAPER_PROBATION",
        recommended_router_weight=0.0,
        reason="THRESHOLDS_NOT_MET",
    )


def hard_rule_violations(metrics: StrategyMetrics) -> list[str]:
    violations: list[str] = []
    if metrics.max_drawdown_pct > PERFORMANCE_MAX_DRAWDOWN_PCT:
        violations.append("MAX_DRAWDOWN_PCT")
    if metrics.max_consecutive_losses > PERFORMANCE_MAX_CONSECUTIVE_LOSSES:
        violations.append("MAX_CONSECUTIVE_LOSSES")
    if metrics.average_risk_deviation_pct > PERFORMANCE_MAX_RISK_DEVIATION_PCT:
        violations.append("MAX_RISK_DEVIATION_PCT")
    return violations


def _recommended_weight(score: float) -> float:
    if not AUTO_STRATEGY_WEIGHTING:
        return 0.0
    return round(max(0.0, min(1.0, score / 100.0)), 4)
