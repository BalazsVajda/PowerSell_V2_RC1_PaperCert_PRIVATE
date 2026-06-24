from models import PositionSize, TradeSetup
from paper_broker import PaperBroker


def breakout_setup():
    return TradeSetup(
        symbol="ADAUSDC",
        market="FUTURES",
        direction="SHORT",
        trend="breakout",
        entry_low=100.0,
        entry_high=100.0,
        tp1=99.5,
        tp2=98.5,
        sl=100.5,
        rr=3.0,
        reason="test breakout",
        invalidation="test",
        strategy="breakout_momentum",
    )


def breakout_size():
    return PositionSize(
        qty=2.0,
        notional=200.0,
        margin_usdc=100.0,
        risk_usdc=1.0,
        entry_mid=100.0,
        risk_per_unit=0.5,
        leverage=2.0,
        risk_pct_total_equity=0.1429,
    )


def test_breakout_order_persists_nonzero_audit_fields(tmp_path, monkeypatch):
    monkeypatch.delenv("POWERSELL_PORTFOLIO_SYMBOL_GOVERNOR", raising=False)
    broker = PaperBroker(
        tmp_path / "paper_state.json",
        total_equity_usdc=700.0,
    )

    ok, reason, order = broker.place_order_from_setup(
        breakout_setup(),
        breakout_size(),
    )

    assert ok, reason
    payload = order.to_dict()
    assert payload["calculated_notional_before_cap"] == 200.0
    assert payload["final_notional_usdc"] == 200.0
    assert payload["qty_after_cap"] == 2.0
    assert payload["max_breakout_positions"] == 1
    assert payload["max_quick_scalp_positions"] == 0

    persisted = broker.state["pending_orders"][0]
    assert persisted["calculated_notional_before_cap"] == 200.0
    assert persisted["final_notional_usdc"] == 200.0
    assert persisted["qty_after_cap"] == 2.0
    assert persisted["max_breakout_positions"] == 1
