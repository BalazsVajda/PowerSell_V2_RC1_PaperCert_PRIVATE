from dataclasses import dataclass

from live_readiness_gate import REQUIRED_LIVE_ARM_PHRASE, check_live_readiness
from market_data_guard import MarketDataFreshness
from exchange_filter_validator import ExchangeFilterResult
from models import PositionSize, TradeSetup


@dataclass(frozen=True)
class DummySettings:
    enable_execution: bool = False
    trading_mode: str = "PAPER"
    live_trading_enabled: bool = False
    live_arm_phrase: str = ""


def setup(rr=4.0, sl=95.0, tp1=106.0, tp2=112.0):
    return TradeSetup(
        symbol="TESTUSDC",
        market="FUTURES",
        direction="LONG",
        trend="up",
        entry_low=100.0,
        entry_high=100.0,
        tp1=tp1,
        tp2=tp2,
        sl=sl,
        rr=rr,
        reason="test",
        invalidation="sl",
    )


def size():
    return PositionSize(qty=1, notional=100, margin_usdc=50, risk_usdc=5, entry_mid=100, risk_per_unit=5, leverage=2, risk_pct_total_equity=0.7)


def green_inputs(tmp_path):
    (tmp_path / "LIVE_ARMED.ok").write_text("ok", encoding="utf-8")
    return dict(
        config_dir=tmp_path,
        setup=setup(),
        position_size=size(),
        rule_based_decision="TRADE_CANDIDATE",
        llm_allows=True,
        data_freshness=MarketDataFreshness(True, "OK"),
        exchange_filter_result=ExchangeFilterResult(True),
    )


def test_default_can_place_live_order_false():
    result = check_live_readiness(config_dir="missing-config")
    assert result.can_place_live_order is False
    assert result.live_ready is False


def test_execution_true_alone_is_not_enough():
    result = check_live_readiness(settings=DummySettings(enable_execution=True))
    assert result.can_place_live_order is False
    assert "TRADING_MODE_NOT_LIVE" in result.reasons


def test_live_trading_enabled_true_alone_is_not_enough():
    result = check_live_readiness(settings=DummySettings(live_trading_enabled=True))
    assert result.can_place_live_order is False
    assert "EXECUTION_FALSE" in result.reasons


def test_live_armed_file_required(tmp_path):
    result = check_live_readiness(
        settings=DummySettings(True, "LIVE", True, REQUIRED_LIVE_ARM_PHRASE),
        config_dir=tmp_path,
        setup=setup(),
        position_size=size(),
        rule_based_decision="TRADE_CANDIDATE",
        data_freshness=MarketDataFreshness(True, "OK"),
        exchange_filter_result=ExchangeFilterResult(True),
    )
    assert "LIVE_ARMED_FILE_MISSING" in result.reasons
    assert result.can_place_live_order is False


def test_missing_sl_missing_tp_and_low_rr_block_live(tmp_path):
    inputs = green_inputs(tmp_path)
    result = check_live_readiness(settings=DummySettings(True, "LIVE", True, REQUIRED_LIVE_ARM_PHRASE), **{**inputs, "setup": setup(rr=1.5, sl=0, tp1=0, tp2=0)})
    assert "SL_MISSING" in result.reasons
    assert "TP1_MISSING" in result.reasons
    assert "RR_LOW" in result.reasons
    assert result.can_place_live_order is False


def test_stale_data_and_kill_switch_block_live(tmp_path):
    inputs = green_inputs(tmp_path)
    (tmp_path / "KILL_SWITCH_ON").write_text("stop", encoding="utf-8")
    result = check_live_readiness(
        settings=DummySettings(True, "LIVE", True, REQUIRED_LIVE_ARM_PHRASE),
        **{**inputs, "data_freshness": MarketDataFreshness(False, "NO_TRADE", ["LAST_5M_CANDLE_STALE"])},
    )
    assert "MARKET_DATA_NOT_FRESH" in result.reasons
    assert "EMERGENCY_STOP_ACTIVE" in result.reasons
    assert result.can_place_live_order is False
