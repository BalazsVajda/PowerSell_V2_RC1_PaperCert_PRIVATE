from __future__ import annotations

from dataclasses import dataclass, replace
import os
from pathlib import Path
import sys
from typing import Sequence

BOT_SYMBOLS = ("BTCUSDC", "ETHUSDC", "SOLUSDC", "BNBUSDC")
ALLOWED_STRATEGIES = {"pullback_ema25", "quick_scalp_pullback", "breakout_momentum"}
ALLOWED_MARKETS = {"SPOT", "FUTURES"}
ALLOWED_SIDES = {"LONG", "SHORT"}
BLOCKED_ARGUMENTS = {
    "--reset-paper",
    "--confirm-reset-paper",
    "--store-binance-readonly-credential",
    "--remove-binance-readonly-credential",
    "--confirm-binance-credential-change",
}


@dataclass(frozen=True)
class BotSpec:
    bot_id: str
    strategy: str
    market: str
    side: str
    symbols: tuple[str, ...] = BOT_SYMBOLS
    paper_equity_usdc: float = 500.0
    risk_per_trade_usdc: float = 7.0
    daily_stop_usdc: float = 21.0
    max_leverage: int = 5

    @property
    def data_dir(self) -> str:
        return f"C:/PowerSellDataV2_BOTS/{self.bot_id}"

    @property
    def allow_paper_spot_short(self) -> bool:
        return self.market == "SPOT" and self.side == "SHORT"

    def validate(self) -> None:
        if not self.bot_id or any(ch not in "abcdefghijklmnopqrstuvwxyz0123456789_-" for ch in self.bot_id):
            raise ValueError(f"BOT_ID_INVALID: {self.bot_id!r}")
        if self.strategy not in ALLOWED_STRATEGIES:
            raise ValueError(f"BOT_STRATEGY_INVALID: {self.strategy}")
        if self.market not in ALLOWED_MARKETS:
            raise ValueError(f"BOT_MARKET_INVALID: {self.market}")
        if self.side not in ALLOWED_SIDES:
            raise ValueError(f"BOT_SIDE_INVALID: {self.side}")
        if tuple(self.symbols) != BOT_SYMBOLS:
            raise ValueError(f"BOT_SYMBOLS_INVALID: required={BOT_SYMBOLS}")
        if self.paper_equity_usdc != 500.0:
            raise ValueError("BOT_EQUITY_INVALID: every dedicated bot must use 500 USDC paper equity")
        if self.risk_per_trade_usdc != 7.0:
            raise ValueError("BOT_RISK_INVALID: required 7 USDC/trade")
        if self.daily_stop_usdc != 21.0:
            raise ValueError("BOT_DAILY_STOP_INVALID: required -21 USDC")
        if not 1 <= self.max_leverage <= 5:
            raise ValueError("BOT_LEVERAGE_INVALID: max 5x")


def _set_environment(spec: BotSpec) -> None:
    risk_pct = spec.risk_per_trade_usdc / spec.paper_equity_usdc * 100.0
    daily_pct = spec.daily_stop_usdc / spec.paper_equity_usdc * 100.0
    is_quick = spec.strategy == "quick_scalp_pullback"
    is_breakout = spec.strategy == "breakout_momentum"

    values = {
        "POWERSELL_BOT_ID": spec.bot_id,
        "POWERSELL_BOT_STRATEGY": spec.strategy,
        "POWERSELL_BOT_MARKET": spec.market,
        "POWERSELL_BOT_SIDE": spec.side,
        "POWERSELL_DATA_DIR": spec.data_dir,
        "LOG_DIR": "logs",
        "PAPER_STATE_PATH": "state/paper_state.json",
        "POWERSELL_RUNTIME_DIR": "runtime",
        "SYMBOLS": ",".join(spec.symbols),
        "QUICK_SCALP_SYMBOLS": ",".join(spec.symbols),
        "MAX_SYMBOLS": "4",
        "PAPER_TOTAL_EQUITY_USDC": f"{spec.paper_equity_usdc:.1f}",
        "PAPER_SPOT_EQUITY_USDC": f"{spec.paper_equity_usdc:.1f}",
        "PAPER_FUTURES_EQUITY_USDC": f"{spec.paper_equity_usdc:.1f}",
        "MAX_RISK_PER_TRADE_PCT": f"{risk_pct:.8f}",
        "MAX_DAILY_LOSS_PCT": f"{daily_pct:.8f}",
        "MAX_LEVERAGE": str(spec.max_leverage),
        "SIMULATED_FUTURES_LEVERAGE": "2",
        "ENABLE_SPOT": "true" if spec.market == "SPOT" else "false",
        "ENABLE_FUTURES": "true" if spec.market == "FUTURES" else "false",
        "QUICK_SCALP_ENABLED": "true" if is_quick else "false",
        "BREAKOUT_MOMENTUM_ENABLED": "true" if is_breakout else "false",
        "ALLOW_PAPER_SPOT_SHORT": "true" if spec.allow_paper_spot_short else "false",
        "DRY_RUN": "true",
        "ENABLE_EXECUTION": "false",
        "LIVE_BLOCKED": "true",
        "OFFLINE_MODE": "false",
    }
    os.environ.update(values)


def _validate_arguments(argv: Sequence[str]) -> None:
    lowered = [str(item).strip().lower() for item in argv]
    blocked = sorted(BLOCKED_ARGUMENTS.intersection(lowered))
    if blocked:
        raise SystemExit(f"DEDICATED_BOT_DESTRUCTIVE_COMMAND_BLOCKED: {','.join(blocked)}")
    if "--mode" in lowered:
        index = lowered.index("--mode")
        if index + 1 >= len(lowered) or lowered[index + 1] != "paper":
            raise SystemExit("DEDICATED_BOT_PAPER_ONLY: only --mode paper is allowed")


def _patch_risk_for_paper_spot_short(spec: BotSpec) -> None:
    if not spec.allow_paper_spot_short:
        return
    import risk_manager

    original = risk_manager.RiskManager._validate_structure
    if getattr(original, "_powersell_paper_spot_short_patch", False):
        return

    def patched(self, setup):
        if setup.market == "SPOT" and setup.direction == "SHORT":
            synthetic = replace(setup, market="FUTURES")
            return original(self, synthetic)
        return original(self, setup)

    patched._powersell_paper_spot_short_patch = True
    risk_manager.RiskManager._validate_structure = patched


def _patch_futures_intraday_data() -> None:
    import portfolio_manager

    original = portfolio_manager.PortfolioManager._optional_data
    if getattr(original, "_powersell_futures_intraday_patch", False):
        return

    def patched(self, symbol: str, market: str, interval: str):
        api_market = "futures" if market == "FUTURES" else "spot"
        try:
            return self.client.klines(symbol, interval, api_market, min(self.kline_limit, 160))
        except Exception:
            return None

    patched._powersell_futures_intraday_patch = True
    portfolio_manager.PortfolioManager._optional_data = patched


def _patch_strategy_registry(spec: BotSpec) -> None:
    import strategy_registry
    from bots._shared.dedicated_strategy import DedicatedBotStrategy

    def build_dedicated_registry(*, enable_breakout_momentum: bool = True):
        registry = strategy_registry.StrategyRegistry()
        registry.register(DedicatedBotStrategy(spec))
        return registry

    strategy_registry.build_default_registry = build_dedicated_registry


def _patch_paper_broker(spec: BotSpec) -> None:
    import paper_broker

    # Dedicated bots retain the established 7 USDC/trade ceiling on 500 USDC.
    paper_broker.QUICK_SCALP_MAX_RISK_PCT = 1.4
    paper_broker.BREAKOUT_MAX_RISK_PCT = 1.4

    if spec.allow_paper_spot_short:
        from bots._shared.paper_short import PaperShortEnabledBroker

        paper_broker.PaperBroker = PaperShortEnabledBroker



def _patch_runtime_market(spec: BotSpec) -> None:
    import runtime_app

    original_health = runtime_app.evaluate_market_data_health
    if not getattr(original_health, "_powersell_dedicated_market_patch", False):
        def dedicated_health(client, symbol: str, market: str, *args, **kwargs):
            return original_health(client, symbol, spec.market.lower(), *args, **kwargs)

        dedicated_health._powersell_dedicated_market_patch = True
        runtime_app.evaluate_market_data_health = dedicated_health

    original_universe = runtime_app.build_symbol_universe
    if not getattr(original_universe, "_powersell_dedicated_market_patch", False):
        def dedicated_universe(client, *, config_symbols, max_symbols, market="spot"):
            return original_universe(
                client,
                config_symbols=config_symbols,
                max_symbols=max_symbols,
                market=spec.market.lower(),
            )

        dedicated_universe._powersell_dedicated_market_patch = True
        runtime_app.build_symbol_universe = dedicated_universe

def _apply_runtime_patches(spec: BotSpec) -> None:
    _patch_risk_for_paper_spot_short(spec)
    _patch_futures_intraday_data()
    _patch_strategy_registry(spec)
    _patch_paper_broker(spec)
    _patch_runtime_market(spec)


def run_bot(spec: BotSpec, argv: Sequence[str] | None = None) -> int:
    spec.validate()
    effective_argv = list(sys.argv[1:] if argv is None else argv)
    _validate_arguments(effective_argv)
    _set_environment(spec)
    _apply_runtime_patches(spec)

    print("=" * 78)
    print(f"PowerSell DEDICATED PAPER BOT | {spec.bot_id}")
    print(f"STRATEGY={spec.strategy} | MARKET={spec.market} | SIDE={spec.side}")
    print(f"SYMBOLS={','.join(spec.symbols)}")
    print(f"PAPER_EQUITY={spec.paper_equity_usdc:.2f} USDC | RISK={spec.risk_per_trade_usdc:.2f} USDC | DAILY_STOP=-{spec.daily_stop_usdc:.2f} USDC")
    print(f"DATA_DIR={spec.data_dir}")
    print("MODE=PAPER | EXECUTION=false | LIVE_BLOCKED=true")
    if spec.allow_paper_spot_short:
        print("PAPER_SPOT_SHORT=SIMULATED | REAL_BORROW=false | REAL_ORDER=false")
    print("=" * 78)

    from main import main as powersell_main

    return int(powersell_main(effective_argv))
