from models import TradeSetup
from risk_manager import RiskManager


def make_long_setup(**overrides):
    data = dict(
        symbol="TESTUSDC",
        market="FUTURES",
        direction="LONG",
        trend="up",
        entry_low=100.0,
        entry_high=101.0,
        tp1=103.0,
        tp2=105.5,
        sl=98.0,
        rr=2.0,
        reason="test",
        invalidation="sl",
    )
    data.update(overrides)
    return TradeSetup(**data)


def test_valid_setup_and_size_uses_700_usdc_risk():
    risk = RiskManager(paper_total_equity_usdc=700)
    setup = make_long_setup()
    decision = risk.validate_setup(setup)
    assert decision.ok, decision.reason
    assert decision.position_size is not None
    assert decision.position_size.risk_usdc <= 7.0001
    assert decision.position_size.leverage <= 5
    assert decision.position_size.notional >= 10


def test_rr_below_two_is_rejected():
    risk = RiskManager(paper_total_equity_usdc=700)
    setup = make_long_setup(rr=1.5)
    decision = risk.validate_setup(setup)
    assert not decision.ok
    assert "RR_LOW" in decision.reason


def test_spot_short_is_rejected():
    risk = RiskManager(paper_total_equity_usdc=700)
    setup = make_long_setup(market="SPOT", direction="SHORT", tp1=98, tp2=95, sl=103)
    decision = risk.validate_setup(setup)
    assert not decision.ok
    assert "SPOT_SHORT_TILOS" in decision.reason


def test_daily_loss_stop():
    risk = RiskManager(paper_total_equity_usdc=700)
    assert risk.daily_loss_limit_usdc == 21
    decision = risk.validate_daily_loss(-21.01)
    assert not decision.ok
    assert "NAPI_STOP" in decision.reason
