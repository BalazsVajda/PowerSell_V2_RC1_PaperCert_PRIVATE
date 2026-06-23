import pandas as pd

from models import TradeSetup
from paper_broker import PaperBroker
from risk_manager import RiskManager


def make_setup():
    return TradeSetup(
        symbol="TESTUSDC",
        market="FUTURES",
        direction="LONG",
        trend="up",
        entry_low=100,
        entry_high=100,
        tp1=103,
        tp2=105,
        sl=98,
        rr=2.5,
        reason="test",
        invalidation="sl",
    )


def test_paper_order_fill_and_tp2_close(tmp_path):
    setup = make_setup()
    risk = RiskManager(paper_total_equity_usdc=700)
    size = risk.validate_setup(setup).position_size
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700, max_daily_loss_usdc=21)
    ok, reason, _ = broker.place_order_from_setup(setup, size)
    assert ok, reason

    fill_df = pd.DataFrame([{"high": 100.5, "low": 99.5, "close_time": "2026-01-01 00:05:00+00:00"}])
    broker.process_market_candles("TESTUSDC", "FUTURES", fill_df)
    assert broker.summary()["open_positions"] == 1

    tp1_df = pd.DataFrame([{"high": 103.5, "low": 100.2, "close_time": "2026-01-01 00:10:00+00:00"}])
    broker.process_market_candles("TESTUSDC", "FUTURES", tp1_df)
    assert broker.state["open_positions"][0]["tp1_hit"] is True

    tp2_df = pd.DataFrame([{"high": 105.5, "low": 101.0, "close_time": "2026-01-01 00:15:00+00:00"}])
    broker.process_market_candles("TESTUSDC", "FUTURES", tp2_df)
    assert broker.summary()["open_positions"] == 0
    assert broker.summary()["closed_trades"] == 1
    assert broker.summary()["realized_pnl_usdc"] > 0


def test_raw_rr_two_but_fee_slippage_rr_below_two_blocks_paper_order(tmp_path):
    setup = TradeSetup(
        symbol="TESTUSDC",
        market="FUTURES",
        direction="LONG",
        trend="up",
        entry_low=100,
        entry_high=100,
        tp1=102,
        tp2=104,
        sl=98,
        rr=2,
        reason="test",
        invalidation="sl",
    )
    size = RiskManager(paper_total_equity_usdc=700).validate_setup(setup).position_size
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700, max_daily_loss_usdc=21)
    ok, reason, order = broker.place_order_from_setup(setup, size)
    assert ok is False
    assert reason == "RR_AFTER_FEE_SLIPPAGE_TOO_LOW"
    assert order is None
    assert broker.summary()["pending_orders"] == 0


def test_fee_slippage_rr_above_two_allows_paper_order_and_payload(tmp_path):
    setup = make_setup()
    size = RiskManager(paper_total_equity_usdc=700).validate_setup(setup).position_size
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700, max_daily_loss_usdc=21)
    ok, reason, order = broker.place_order_from_setup(setup, size)
    assert ok, reason
    payload = order.to_dict()
    assert payload["planned_risk_usdc"] == size.risk_usdc
    assert payload["estimated_fee_usdc"] > 0
    assert payload["estimated_slippage_usdc"] > 0
    assert payload["rr_raw"] == setup.rr
    assert payload["rr_after_fee_slippage"] >= 2.0


def test_closed_sl_trade_includes_post_trade_risk_deviation(tmp_path):
    setup = make_setup()
    size = RiskManager(paper_total_equity_usdc=700).validate_setup(setup).position_size
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700, max_daily_loss_usdc=21)
    ok, reason, _ = broker.place_order_from_setup(setup, size)
    assert ok, reason

    fill_df = pd.DataFrame([{"high": 100.5, "low": 99.5, "close_time": "2026-01-01 00:05:00+00:00"}])
    broker.process_market_candles("TESTUSDC", "FUTURES", fill_df)
    sl_df = pd.DataFrame([{"high": 100.0, "low": 97.5, "close_time": "2026-01-01 00:10:00+00:00"}])
    events = broker.process_market_candles("TESTUSDC", "FUTURES", sl_df)

    close_event = [event for event in events if event["event_type"] == "PAPER_POSITION_CLOSED"][0]
    assert close_event["exit_reason"] == "SL_BEFORE_TP1"
    assert close_event["planned_risk_usdc"] == size.risk_usdc
    assert close_event["realized_pnl_usdc"] < 0
    assert "risk_deviation_usdc" in close_event
    assert "risk_deviation_pct" in close_event
    assert close_event["warning"] == "REALIZED_LOSS_EXCEEDED_PLANNED_RISK"
