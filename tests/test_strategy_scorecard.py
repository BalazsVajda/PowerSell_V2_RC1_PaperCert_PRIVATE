from strategy_performance_schema import StrategyMetrics
from strategy_scorecard import score_strategy


def test_score_is_between_zero_and_one_hundred():
    metrics = StrategyMetrics(
        strategy_name="pullback_ema25",
        trades_closed=35,
        expectancy_r=0.2,
        profit_factor=1.8,
        fill_rate=0.5,
        max_drawdown_pct=2.0,
        max_consecutive_losses=2,
    )

    score = score_strategy(metrics)

    assert 0 <= score.score <= 100
    assert "expectancy" in score.components


def test_small_sample_score_cap():
    metrics = StrategyMetrics(
        strategy_name="pullback_ema25",
        trades_closed=3,
        expectancy_r=2.0,
        profit_factor=8.0,
        fill_rate=1.0,
    )

    score = score_strategy(metrics)

    assert score.capped is True
    assert score.cap_reason == "INSUFFICIENT_SAMPLE"
    assert score.score <= 59.0
