from __future__ import annotations

from datetime import datetime, timedelta, timezone

from models import TradeSetup
from portfolio_symbol_governor import (
    PortfolioSymbolGovernor,
    REASON_DAILY,
    REASON_LOSSES,
)

NOW = datetime(2026, 6, 24, 10, 0, tzinfo=timezone.utc)


def setup(
    strategy: str = "breakout_momentum",
    symbol: str = "ADAUSDC",
) -> TradeSetup:
    return TradeSetup(
        symbol=symbol,
        market="FUTURES",
        direction="SHORT",
        trend="test",
        entry_low=1.0,
        entry_high=1.0,
        tp1=0.99,
        tp2=0.97,
        sl=1.01,
        rr=3.0,
        reason="test",
        invalidation="test",
        strategy=strategy,
    )


def trade(identity: str, strategy: str, pnl: float):
    return {
        "position_id": f"PP-{identity}",
        "source_order_id": f"PO-{identity}",
        "symbol": "ADAUSDC",
        "market": "FUTURES",
        "direction": "SHORT",
        "strategy": strategy,
        "opened_at": (NOW - timedelta(hours=1)).isoformat(),
        "closed_at": (NOW - timedelta(minutes=20)).isoformat(),
        "realized_pnl_usdc": pnl,
    }


def state():
    return {
        "pending_orders": [],
        "open_positions": [],
        "closed_trades": [],
    }


def test_daily_limit_is_shared_across_strategies():
    paper = state()
    paper["closed_trades"] = [
        trade("1", "quick_scalp_pullback", 0.1),
        trade("2", "breakout_momentum", 0.2),
    ]

    allowed, reason, metadata = PortfolioSymbolGovernor(
        clock=lambda: NOW
    ).check_order(paper, setup("pullback_ema25"))

    assert allowed is False
    assert reason == REASON_DAILY
    assert metadata["daily_trade_count"] == 2


def test_loss_cooldown_is_shared_across_strategies():
    paper = state()
    paper["closed_trades"] = [
        trade("1", "quick_scalp_pullback", -0.2),
        trade("2", "breakout_momentum", -0.3),
    ]

    allowed, reason, metadata = PortfolioSymbolGovernor(
        clock=lambda: NOW
    ).check_order(paper, setup("pullback_ema25"))

    assert allowed is False
    assert reason == REASON_LOSSES
    assert metadata["consecutive_losses"] == 2


def test_other_symbol_is_not_blocked():
    paper = state()
    paper["closed_trades"] = [
        trade("1", "quick_scalp_pullback", 0.1),
        trade("2", "breakout_momentum", 0.2),
    ]
    other = setup(symbol="BTCUSDC")

    allowed, reason, _metadata = PortfolioSymbolGovernor(
        clock=lambda: NOW
    ).check_order(paper, other)

    assert allowed is True
    assert reason == "OK"
