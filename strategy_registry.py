from __future__ import annotations

from dataclasses import dataclass, field

from strategy_protocol import StrategyModule


@dataclass
class StrategyRegistry:
    _strategies: dict[str, StrategyModule] = field(default_factory=dict)

    def register(self, strategy: StrategyModule) -> None:
        if strategy.name in self._strategies:
            raise ValueError(f"Strategy already registered: {strategy.name}")
        self._strategies[strategy.name] = strategy

    def get(self, name: str) -> StrategyModule:
        return self._strategies[name]

    def all(self) -> list[StrategyModule]:
        return list(self._strategies.values())

    def names(self) -> list[str]:
        return sorted(self._strategies)


def build_default_registry(*, enable_breakout_momentum: bool = True) -> StrategyRegistry:
    from breakout_momentum_strategy import BreakoutMomentumStrategy
    from quick_scalp_strategy import QuickScalpStrategyAdapter
    from strategy_pullback import PullbackEma25Strategy

    registry = StrategyRegistry()
    registry.register(PullbackEma25Strategy())
    registry.register(QuickScalpStrategyAdapter())
    registry.register(BreakoutMomentumStrategy())
    return registry
