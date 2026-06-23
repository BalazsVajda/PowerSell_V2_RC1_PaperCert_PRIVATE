from strategy_performance_schema import StrategyMetrics
from strategy_promotion_gate import evaluate_promotion


def test_under_thirty_trades_has_no_promotion():
    decision = evaluate_promotion(StrategyMetrics(strategy_name="pullback_ema25", trades_closed=29, expectancy_r=1.0, profit_factor=2.0, fill_rate=1.0))

    assert decision.promotion_status == "PAPER_PROBATION"
    assert decision.reason == "INSUFFICIENT_SAMPLE"


def test_negative_expectancy_has_no_approval():
    decision = evaluate_promotion(StrategyMetrics(strategy_name="pullback_ema25", trades_closed=30, expectancy_r=-0.01, profit_factor=2.0, fill_rate=1.0))

    assert decision.promotion_status == "PAPER_PROBATION"
    assert decision.reason == "NEGATIVE_EXPECTANCY_R"


def test_hard_rule_violation_goes_to_quarantine():
    decision = evaluate_promotion(StrategyMetrics(strategy_name="pullback_ema25", trades_closed=30, max_drawdown_pct=6.0, expectancy_r=0.2, profit_factor=2.0, fill_rate=1.0))

    assert decision.promotion_status == "QUARANTINE_REVIEW"
    assert "MAX_DRAWDOWN_PCT" in decision.hard_rule_violations


def test_auto_weighting_false_and_live_blocked():
    decision = evaluate_promotion(StrategyMetrics(strategy_name="pullback_ema25", trades_closed=30, expectancy_r=0.2, profit_factor=2.0, fill_rate=1.0))

    assert decision.promotion_status == "PAPER_APPROVED"
    assert decision.recommended_router_weight == 0.0
    assert decision.auto_strategy_weighting is False
    assert decision.live_blocked is True
    assert decision.human_approval_required is True
