from __future__ import annotations

from strategy_performance_schema import PERFORMANCE_MIN_CLOSED_TRADES, PERFORMANCE_MIN_FILL_RATE, Scorecard, StrategyMetrics


def score_strategy(metrics: StrategyMetrics) -> Scorecard:
    components = {
        "expectancy": _clamp((metrics.expectancy_r + 0.2) / 0.7 * 100.0),
        "profit_factor": _clamp((metrics.profit_factor - 0.8) / 1.7 * 100.0) if metrics.profit_factor else 0.0,
        "drawdown": _clamp(100.0 - metrics.max_drawdown_pct * 10.0),
        "sample_size": _clamp(metrics.trades_closed / PERFORMANCE_MIN_CLOSED_TRADES * 100.0),
        "consistency": _clamp(100.0 - metrics.max_consecutive_losses * 12.0),
        "risk_discipline": _clamp(100.0 - metrics.average_risk_deviation_pct * 5.0),
        "fill_quality": _clamp(metrics.fill_rate / max(PERFORMANCE_MIN_FILL_RATE, 0.0001) * 100.0),
        "regime_robustness": _regime_robustness(metrics),
    }
    weights = {
        "expectancy": 0.22,
        "profit_factor": 0.16,
        "drawdown": 0.14,
        "sample_size": 0.12,
        "consistency": 0.12,
        "risk_discipline": 0.10,
        "fill_quality": 0.07,
        "regime_robustness": 0.07,
    }
    score = sum(components[name] * weight for name, weight in weights.items())
    capped = False
    cap_reason = ""
    if metrics.trades_closed < PERFORMANCE_MIN_CLOSED_TRADES:
        capped = True
        cap_reason = "INSUFFICIENT_SAMPLE"
        score = min(score, 59.0)
    return Scorecard(
        strategy_name=metrics.strategy_name,
        strategy_version=metrics.strategy_version,
        score=round(_clamp(score), 2),
        components={key: round(value, 2) for key, value in components.items()},
        capped=capped,
        cap_reason=cap_reason,
    )


def _regime_robustness(metrics: StrategyMetrics) -> float:
    regimes = metrics.breakdowns.get("market_regime", {})
    if not regimes:
        return 0.0 if metrics.trades_closed == 0 else 50.0
    profitable = 0
    tested = 0
    for item in regimes.values():
        trades = int(item.get("trades_closed", 0) or 0)
        if trades <= 0:
            continue
        tested += 1
        if float(item.get("expectancy_r", 0.0) or 0.0) >= 0:
            profitable += 1
    if tested == 0:
        return 0.0
    return _clamp(profitable / tested * 100.0)


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, float(value)))
