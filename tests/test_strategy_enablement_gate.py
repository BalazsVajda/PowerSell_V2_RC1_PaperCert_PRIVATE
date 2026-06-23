from __future__ import annotations

from types import SimpleNamespace

import pandas as pd

from candidate_ranker import rank_candidates
from config import SETTINGS
from market_regime_detector import FAST_PULLBACK, TREND_UP
from models import PositionSize, TradeSetup
from paper_broker import PaperBroker
from portfolio_manager import PortfolioManager
from risk_manager import RiskManager
from strategy_conflict_resolver import resolve_conflicts
from strategy_enablement import BREAKOUT_MOMENTUM, PULLBACK_EMA25, QUICK_SCALP, is_strategy_enabled, strategy_enablement
from strategy_protocol import StrategyCandidate
from strategy_registry import StrategyRegistry, build_default_registry


def args(**overrides):
    data = {"quick_scalp": False, "breakout_momentum": False}
    data.update(overrides)
    return SimpleNamespace(**data)


def settings(**overrides):
    data = {"quick_scalp_enabled": False, "breakout_momentum_enabled": False}
    data.update(overrides)
    return SimpleNamespace(**data)


def setup(strategy: str = QUICK_SCALP) -> TradeSetup:
    return TradeSetup(
        symbol="BTCUSDC",
        market="SPOT",
        direction="LONG",
        trend="test",
        entry_low=100,
        entry_high=100,
        tp1=101,
        tp2=105,
        sl=99,
        rr=5,
        reason="test",
        invalidation="test",
        strategy=strategy,
    )


def size() -> PositionSize:
    return PositionSize(qty=1, notional=100, margin_usdc=100, risk_usdc=1, entry_mid=100, risk_per_unit=1, leverage=1, risk_pct_total_equity=0.1429)


def candidate(strategy: str = QUICK_SCALP, confidence: float = 90.0) -> StrategyCandidate:
    s = setup(strategy)
    return StrategyCandidate(
        strategy_name=strategy,
        strategy_version="test",
        symbol=s.symbol,
        market=s.market,
        side=s.direction,
        entry=s.entry_mid(),
        sl=s.sl,
        tp1=s.tp1,
        tp2=s.tp2,
        rr_raw=s.rr,
        rr_after_fee_slippage=3.0,
        confidence=confidence,
        risk_usdc=1.0,
        invalidation=s.invalidation,
        max_duration_seconds=900,
        next_check_at="2026-06-19T00:00:00+02:00",
        next_check_condition="next candle",
        market_regime=FAST_PULLBACK,
        setup=s,
    )


class SpyStrategy:
    name = QUICK_SCALP
    version = "test"
    allowed_regimes = (FAST_PULLBACK,)
    markets = ("SPOT",)

    def __init__(self) -> None:
        self.scans = 0

    def scan(self, _context):
        self.scans += 1
        return [candidate(QUICK_SCALP)]


class StaticClient:
    def klines(self, _symbol, _interval, _market, _limit):
        closes = [100 + idx * 0.02 for idx in range(180)]
        return pd.DataFrame(
            {
                "open": closes,
                "high": [value * 1.001 for value in closes],
                "low": [value * 0.999 for value in closes],
                "close": closes,
                "volume": [1000] * len(closes),
            }
        )


def test_quick_scalp_flag_without_disabled_and_pullback_default_enabled():
    assert is_strategy_enabled(PULLBACK_EMA25, args(), settings()) is True
    assert is_strategy_enabled(QUICK_SCALP, args(), settings()) is False
    assert is_strategy_enabled(QUICK_SCALP, args(quick_scalp=True), settings()) is True
    assert is_strategy_enabled(QUICK_SCALP, args(), settings(quick_scalp_enabled=True)) is True


def test_breakout_flag_without_disabled_and_flag_enabled():
    assert is_strategy_enabled(BREAKOUT_MOMENTUM, args(), settings()) is False
    assert is_strategy_enabled(BREAKOUT_MOMENTUM, args(breakout_momentum=True), settings()) is True
    assert is_strategy_enabled(BREAKOUT_MOMENTUM, args(), settings(breakout_momentum_enabled=True)) is True


def test_enablement_lists_and_invariant():
    registry = build_default_registry()
    enablement = strategy_enablement(args(breakout_momentum=True), settings(), registry.names())

    assert QUICK_SCALP in enablement["disabled_strategies"]
    assert BREAKOUT_MOMENTUM in enablement["enabled_strategies"]
    assert PULLBACK_EMA25 in enablement["enabled_strategies"]
    assert str(enablement["enablement_snapshot_id"]).startswith("SE-")
    assert enablement == strategy_enablement(args(breakout_momentum=True), settings(), registry.names())
    changed = strategy_enablement(args(quick_scalp=True), settings(), registry.names())
    assert changed["enablement_snapshot_id"] != enablement["enablement_snapshot_id"]


def test_disabled_quick_scalp_scan_does_not_run_and_candidate_not_created():
    spy = SpyStrategy()
    registry = StrategyRegistry()
    registry.register(spy)
    manager = PortfolioManager(
        client=StaticClient(),
        risk=RiskManager(),
        registry=registry,
        enabled_strategy_names={PULLBACK_EMA25},
    )

    accepted, rejected, _df5, router_event = manager.scan_symbol("BTCUSDC", "SPOT")

    assert spy.scans == 0
    assert accepted == []
    assert router_event["activated_strategies"] == []
    assert router_event["enablement_invariant_ok"] is True
    assert any(item["reason"] == "STRATEGY_DISABLED" for item in router_event["disabled_strategies"])


def test_quick_scalp_flag_enabled_can_scan():
    spy = SpyStrategy()
    registry = StrategyRegistry()
    registry.register(spy)
    manager = PortfolioManager(
        client=StaticClient(),
        risk=RiskManager(),
        registry=registry,
        enabled_strategy_names={QUICK_SCALP},
    )

    accepted, _rejected, _df5, router_event = manager.scan_symbol("BTCUSDC", "SPOT")

    assert spy.scans == 1
    assert router_event["activated_strategies"] == [QUICK_SCALP]
    assert accepted
    assert accepted[0].candidate.metadata["enablement_snapshot_id"] == ""
    assert accepted[0].candidate.metadata["strategy_enabled_at_creation"] is True


def test_disabled_candidate_conflict_resolver_rejects_candidate():
    disabled = candidate(QUICK_SCALP, confidence=99)
    enabled = candidate(PULLBACK_EMA25, confidence=60)

    winners = resolve_conflicts(rank_candidates([disabled, enabled]), enabled_strategies={PULLBACK_EMA25})

    assert [item.strategy_name for item in winners] == [PULLBACK_EMA25]
    assert disabled.metadata["conflict_reject_reason"] == "STRATEGY_DISABLED_CONFLICT_REJECT"


def test_paper_broker_blocks_disabled_strategy_order(tmp_path):
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700, enabled_strategy_names={PULLBACK_EMA25})

    ok, reason, order = broker.place_order_from_setup(setup(QUICK_SCALP), size())

    assert ok is False
    assert reason == "STRATEGY_DISABLED_ORDER_BLOCKED"
    assert order is None
    assert broker.state["pending_orders"] == []


def test_paper_broker_blocks_snapshot_mismatch_without_state_change(tmp_path):
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700, enabled_strategy_names={QUICK_SCALP}, enablement_snapshot_id="SE-active")
    before_revision = broker.state["state_revision"]
    before_equity = broker.state["paper_equity_usdc"]
    stale_setup = setup(QUICK_SCALP)

    ok, reason, order = broker.place_order_from_setup(stale_setup, size())

    assert ok is False
    assert reason == "STRATEGY_DISABLED_ORDER_BLOCKED"
    assert order is None
    assert broker.state["state_revision"] == before_revision
    assert broker.state["paper_equity_usdc"] == before_equity
    assert broker.state["pending_orders"] == []


def test_disabled_pending_restart_is_cancelled_and_not_filled(tmp_path):
    state_path = tmp_path / "paper_state.json"
    enabled = PaperBroker(state_path, total_equity_usdc=700, enabled_strategy_names={QUICK_SCALP})
    ok, reason, order = enabled.place_order_from_setup(setup(QUICK_SCALP), size())
    assert ok, reason
    assert order is not None

    recovered = PaperBroker(state_path, total_equity_usdc=700, enabled_strategy_names={PULLBACK_EMA25})
    assert recovered.state["pending_orders"] == []
    assert recovered.state["open_positions"] == []
    assert recovered.state["last_processed_event_id"]

    candle = pd.DataFrame([{"high": 101, "low": 99, "close_time": "2026-06-19T00:01:00+00:00"}])
    events = recovered.process_market_candles("BTCUSDC", "SPOT", candle)
    assert events == []
