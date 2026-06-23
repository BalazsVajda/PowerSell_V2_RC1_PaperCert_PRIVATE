from __future__ import annotations

from strategy_protocol import StrategyModule


def route_strategies(strategies: list[StrategyModule], market_regime: str, market: str, *, enabled_strategies: set[str] | None = None) -> list[StrategyModule]:
    routed: list[StrategyModule] = []
    for strategy in strategies:
        if enabled_strategies is not None and strategy.name not in enabled_strategies:
            continue
        if market not in strategy.markets:
            continue
        if market_regime not in strategy.allowed_regimes:
            continue
        routed.append(strategy)
    return routed


def router_decision(strategies: list[StrategyModule], market_regime: str, market: str, *, enabled_strategies: set[str] | None = None) -> dict:
    activated: list[str] = []
    disabled: list[dict[str, str]] = []
    registered = [strategy.name for strategy in strategies]
    enabled = sorted(enabled_strategies if enabled_strategies is not None else registered)
    for strategy in strategies:
        if enabled_strategies is not None and strategy.name not in enabled_strategies:
            disabled.append({"strategy": strategy.name, "reason": "STRATEGY_DISABLED"})
            continue
        if market not in strategy.markets:
            disabled.append({"strategy": strategy.name, "reason": "MARKET_NOT_SUPPORTED"})
            continue
        if market_regime not in strategy.allowed_regimes:
            disabled.append({"strategy": strategy.name, "reason": "MARKET_REGIME_NOT_COMPATIBLE"})
            continue
        activated.append(strategy.name)
    return {
        "market_regime": market_regime,
        "router_input": {"market": market, "registered_strategies": registered, "enabled_strategies": enabled},
        "router_rule": "strategy enabled and market in strategy.markets and market_regime in strategy.allowed_regimes",
        "registered_strategies": sorted(registered),
        "enabled_strategies": enabled,
        "disabled_strategy_names": sorted(name for name in registered if name not in enabled),
        "activated_strategies": activated,
        "disabled_strategies": disabled,
        "enablement_invariant_ok": set(activated).issubset(set(enabled)),
        "reason": "OK" if activated else "NO_STRATEGY_COMPATIBLE",
    }
