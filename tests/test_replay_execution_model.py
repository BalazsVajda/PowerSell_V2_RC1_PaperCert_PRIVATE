import pandas as pd

from models import PositionSize, TradeSetup
from replay_execution_model import ReplayExecutionModel


def setup_long(**overrides):
    data = dict(symbol="BTCUSDC", market="SPOT", direction="LONG", trend="test", entry_low=100, entry_high=100, tp1=102, tp2=104, sl=98, rr=2, reason="test", invalidation="sl")
    data.update(overrides)
    return TradeSetup(**data)


def size():
    return PositionSize(qty=1.0, notional=100, margin_usdc=100, risk_usdc=2, entry_mid=100, risk_per_unit=2, leverage=1, risk_pct_total_equity=0.2)


def future(*rows):
    return pd.DataFrame(rows)


def test_fee_and_slippage_are_calculated():
    model = ReplayExecutionModel()
    result = model.execute(setup_long(), size(), future({"timestamp": "2025-01-01T00:05:00Z", "high": 101, "low": 99}, {"timestamp": "2025-01-01T00:10:00Z", "high": 105, "low": 100}))

    assert result.status == "CLOSED"
    assert result.fee_total_usdc > 0
    assert result.slippage_total_usdc > 0


def test_stop_slippage_makes_loss_more_conservative():
    model = ReplayExecutionModel(stop_slippage_rate=0.01)
    result = model.execute(setup_long(), size(), future({"timestamp": "2025-01-01T00:05:00Z", "high": 101, "low": 99}, {"timestamp": "2025-01-01T00:10:00Z", "high": 100, "low": 97}))

    assert result.status == "CLOSED"
    assert result.realized_pnl_usdc < -2


def test_pending_timeout_expires_order():
    model = ReplayExecutionModel(pending_timeout_candles=2)
    result = model.execute(setup_long(), size(), future({"timestamp": "2025-01-01T00:05:00Z", "high": 110, "low": 101}, {"timestamp": "2025-01-01T00:10:00Z", "high": 111, "low": 101}))

    assert result.status == "EXPIRED"
    assert result.reason == "PENDING_TIMEOUT"


def test_ambiguous_tp_sl_uses_conservative_rule():
    model = ReplayExecutionModel()
    result = model.execute(setup_long(), size(), future({"timestamp": "2025-01-01T00:05:00Z", "high": 101, "low": 99}, {"timestamp": "2025-01-01T00:10:00Z", "high": 105, "low": 97}))

    assert result.ambiguous_intrabar_exit is True
    assert result.reason == "AMBIGUOUS_INTRABAR_EXIT"
    assert result.realized_pnl_usdc < 0
