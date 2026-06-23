import math
import csv
import json

import pandas as pd

from fee_slippage import estimate_rr_after_fee_slippage
from decision_journal import canonical_decision_record
from main import build_arg_parser
from market_regime_detector import CHOPPY, FAST_PULLBACK, RANGE, STRONG_TREND
from models import PositionSize, TradeSetup
from paper_broker import PaperBroker
from quick_scalp_strategy import (
    QUICK_SCALP_MAX_NOTIONAL_PCT,
    STRATEGY_NAME,
    active_quick_scalp_count,
    evaluate_quick_scalp,
    quick_scalp_enabled,
    quick_scalp_mode_reject_reason,
    quick_scalp_position_size,
    stale_or_timeout_status,
)
from trade_logger import TradeLogger


def frame(closes):
    return pd.DataFrame(
        {
            "open": closes,
            "high": [c * 1.001 for c in closes],
            "low": [c * 0.999 for c in closes],
            "close": closes,
            "volume": [1000] * len(closes),
        }
    )


def good_long_frames():
    closes5 = [100 + i * 0.03 for i in range(180)]
    closes15 = [100 + i * 0.04 for i in range(180)]
    closes1 = [102 + i * 0.004 for i in range(180)]
    base = closes1[-10]
    closes1[-6:] = [base + 0.06, base + 0.02, base - 0.01, base - 0.03, base - 0.01, base + 0.04]
    return frame(closes5), frame(closes1), frame(closes15)


def good_short_frames():
    closes5 = [110 - i * 0.03 for i in range(180)]
    closes15 = [112 - i * 0.04 for i in range(180)]
    closes1 = [108 - i * 0.004 for i in range(180)]
    base = closes1[-10]
    closes1[-6:] = [base - 0.06, base - 0.02, base + 0.01, base + 0.03, base + 0.01, base - 0.04]
    return frame(closes5), frame(closes1), frame(closes15)


def quick_setup(**overrides):
    data = dict(
        symbol="BTCUSDC",
        market="SPOT",
        direction="LONG",
        trend="quick",
        entry_low=100,
        entry_high=100,
        tp1=101,
        tp2=105,
        sl=99,
        rr=5,
        reason="quick",
        invalidation="timeout",
        strategy=STRATEGY_NAME,
    )
    data.update(overrides)
    return TradeSetup(**data)


def test_quick_scalp_disabled_by_default():
    assert quick_scalp_enabled(False, False, "PAPER") is False


def test_quick_scalp_cli_flag_enables_paper_mode():
    args = build_arg_parser().parse_args(["--quick-scalp"])
    assert args.quick_scalp is True
    assert quick_scalp_enabled(args.quick_scalp, False, "PAPER") is True


def test_quick_scalp_only_runs_in_paper_mode():
    assert quick_scalp_enabled(True, False, "TESTNET") is False
    assert quick_scalp_mode_reject_reason(True, False, "LIVE") == "QUICK_SCALP_ONLY_PAPER"


def test_max_one_quick_scalp_position(tmp_path):
    broker = PaperBroker(tmp_path / "paper_state.json")
    setup = quick_setup()
    size = quick_scalp_position_size(setup, equity_usdc=700)
    ok, reason, _ = broker.place_order_from_setup(setup, size)
    assert ok, reason
    assert active_quick_scalp_count(broker.state) == 1


def test_open_quick_scalp_blocks_new_global_quick_scalp_order(tmp_path):
    broker = PaperBroker(tmp_path / "paper_state.json")
    first = quick_setup(symbol="BTCUSDC")
    first_size = quick_scalp_position_size(first, equity_usdc=700)
    ok, reason, _ = broker.place_order_from_setup(first, first_size)
    assert ok, reason
    fill = pd.DataFrame([{"high": 100.5, "low": 99.5, "close_time": "2026-01-01 00:01:00+00:00"}])
    broker.process_market_candles("BTCUSDC", "SPOT", fill)
    second = quick_setup(symbol="SOLUSDC")
    second_size = quick_scalp_position_size(second, equity_usdc=700)
    ok, reason, _ = broker.place_order_from_setup(second, second_size)
    assert ok is False
    assert reason == "QUICK_SCALP_MAX_OPEN_REACHED"


def test_pending_quick_scalp_blocks_new_global_quick_scalp_order(tmp_path):
    broker = PaperBroker(tmp_path / "paper_state.json")
    first = quick_setup(symbol="BTCUSDC")
    first_size = quick_scalp_position_size(first, equity_usdc=700)
    ok, reason, _ = broker.place_order_from_setup(first, first_size)
    assert ok, reason
    second = quick_setup(symbol="XRPUSDC")
    second_size = quick_scalp_position_size(second, equity_usdc=700)
    ok, reason, _ = broker.place_order_from_setup(second, second_size)
    assert ok is False
    assert reason == "QUICK_SCALP_MAX_OPEN_REACHED"


def test_btc_open_makes_sol_candidate_reject_max_open(tmp_path):
    broker = PaperBroker(tmp_path / "paper_state.json")
    btc = quick_setup(symbol="BTCUSDC")
    ok, reason, _ = broker.place_order_from_setup(btc, quick_scalp_position_size(btc, equity_usdc=700))
    assert ok, reason
    fill = pd.DataFrame([{"high": 100.5, "low": 99.5, "close_time": "2026-01-01 00:01:00+00:00"}])
    broker.process_market_candles("BTCUSDC", "SPOT", fill)
    sol = quick_setup(symbol="SOLUSDC")
    ok, reason, _ = broker.place_order_from_setup(sol, quick_scalp_position_size(sol, equity_usdc=700))
    assert ok is False
    assert reason == "QUICK_SCALP_MAX_OPEN_REACHED"


def test_quick_scalp_spot_notional_is_capped_to_20_percent_equity(tmp_path):
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700)
    setup = quick_setup()
    size = quick_scalp_position_size(setup, equity_usdc=700)
    assert size.notional <= 700 * QUICK_SCALP_MAX_NOTIONAL_PCT + 0.01
    ok, reason, order = broker.place_order_from_setup(setup, size)
    assert ok, reason
    payload = order.to_dict()
    assert payload["notional"] <= 140.01
    assert payload["max_notional_usdc"] == 140
    assert payload["equity_at_entry"] == 700


def test_quick_scalp_order_payload_contains_governor_fields(tmp_path):
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700)
    setup = quick_setup()
    ok, reason, order = broker.place_order_from_setup(setup, quick_scalp_position_size(setup, equity_usdc=700))
    assert ok, reason
    payload = order.to_dict()
    assert payload["quick_scalp_open_count_before"] == 0
    assert payload["quick_scalp_pending_count_before"] == 0
    assert payload["max_quick_scalp_positions"] == 1
    assert "max_loss_after_fee_slippage" in payload
    assert payload["max_loss_after_fee_slippage"] <= 700 * 0.0025


def test_broker_applies_notional_cap_when_size_is_too_large(tmp_path):
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700)
    setup = quick_setup()
    too_large = quick_scalp_position_size(setup, equity_usdc=5000)
    assert too_large.notional > 140
    ok, reason, order = broker.place_order_from_setup(setup, too_large)
    assert ok, reason
    payload = order.to_dict()
    assert payload["notional"] <= 140.01
    assert payload["notional_cap_applied"] is True


def test_broker_caps_candidate_150_notional_to_140_before_commit(tmp_path):
    logger = TradeLogger(tmp_path / "logs")
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700, logger=logger, log_dir=tmp_path / "logs")
    setup = quick_setup()
    candidate_size = PositionSize(
        qty=1.5,
        notional=150.0,
        margin_usdc=150.0,
        risk_usdc=1.5,
        entry_mid=100.0,
        risk_per_unit=1.0,
        leverage=1.0,
        risk_pct_total_equity=0.2143,
    )
    before = estimate_rr_after_fee_slippage(setup, fee_rate=broker.fee_rate, spread_rate=0.0, slippage_buffer_rate=broker.slippage_rate * 2.0, quantity=candidate_size.qty)

    ok, reason, order = broker.place_order_from_setup(setup, candidate_size)

    assert ok, reason
    payload = order.to_dict()
    assert payload["calculated_notional_before_cap"] == 150.0
    assert payload["equity_at_entry"] == 700.0
    assert payload["max_notional_usdc"] == 140.0
    assert payload["final_notional_usdc"] == 140.0
    assert payload["notional"] == 140.0
    assert payload["notional_cap_applied"] is True
    assert payload["qty_after_cap"] == 1.4
    assert payload["qty"] == 1.4
    assert payload["planned_risk_usdc"] == 1.4
    assert payload["estimated_fee_usdc"] < before.estimated_fee_usdc
    assert payload["estimated_slippage_usdc"] < before.estimated_slippage_usdc
    assert payload["rr_after_fee_slippage"] == estimate_rr_after_fee_slippage(setup, fee_rate=broker.fee_rate, spread_rate=0.0, slippage_buffer_rate=broker.slippage_rate * 2.0, quantity=payload["qty_after_cap"]).rr_after_fee_slippage
    assert broker.state["pending_orders"][0]["final_notional_usdc"] == 140.0
    assert broker.state["pending_orders"][0]["notional"] <= payload["equity_at_entry"] * QUICK_SCALP_MAX_NOTIONAL_PCT

    with logger.paper_path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    event_payload = json.loads(rows[-1]["payload_json"])
    assert event_payload["event_type"] == "PAPER_ORDER_PLACED"
    assert event_payload["final_notional_usdc"] == payload["final_notional_usdc"]
    assert event_payload["notional"] == payload["final_notional_usdc"]


def test_quick_scalp_cap_after_rr_below_two_rejects_without_commit(tmp_path):
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700)
    setup = quick_setup(tp2=102, rr=2)
    candidate_size = PositionSize(
        qty=1.5,
        notional=150.0,
        margin_usdc=150.0,
        risk_usdc=1.5,
        entry_mid=100.0,
        risk_per_unit=1.0,
        leverage=1.0,
        risk_pct_total_equity=0.2143,
    )

    ok, reason, order = broker.place_order_from_setup(setup, candidate_size)

    assert ok is False
    assert reason == "QUICK_SCALP_RR_AFTER_FEE_TOO_LOW"
    assert order is None
    assert broker.state["pending_orders"] == []


def test_quick_scalp_risk_after_cost_too_high_rejects(tmp_path):
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700, fee_rate=0.01, slippage_rate=0.01)
    setup = quick_setup()
    size = quick_scalp_position_size(setup, equity_usdc=700)
    ok, reason, _ = broker.place_order_from_setup(setup, size)
    assert ok is False
    assert reason == "QUICK_SCALP_RISK_AFTER_COST_TOO_HIGH"


def test_rr_after_fee_below_two_blocks_paper_order(tmp_path):
    broker = PaperBroker(tmp_path / "paper_state.json")
    setup = quick_setup(tp2=102, rr=2)
    size = quick_scalp_position_size(setup, equity_usdc=700)
    ok, reason, _ = broker.place_order_from_setup(setup, size)
    assert ok is False
    assert reason == "QUICK_SCALP_RR_AFTER_FEE_TOO_LOW"


def test_good_long_setup_creates_candidate():
    df5, df1, df15 = good_long_frames()
    result = evaluate_quick_scalp("BTCUSDC", "SPOT", df5, df1, df5, df15=df15, market_regime=STRONG_TREND)
    assert result.setup is not None
    assert result.setup.strategy == STRATEGY_NAME
    assert result.setup.direction == "LONG"
    assert result.rr_after_fee_slippage >= 2.0
    assert result.gate["gate_result"] == "PASS"
    assert result.gate["trend_15m"] == "UP"
    assert result.gate["trend_5m"] == "UP"
    assert result.gate["distance_from_ema21_atr"] <= 0.35


def test_bad_trend_is_rejected():
    df5, df1, df3 = good_long_frames()
    down5 = frame(list(reversed([100 + i * 0.02 for i in range(160)])))
    result = evaluate_quick_scalp("BTCUSDC", "SPOT", down5, df1, df3)
    assert result.setup is None
    assert result.reject is not None
    assert result.reject.reason in {"SPOT_SHORT_TILOS", "QUICK_SCALP_TIMEFRAME_MISMATCH", "QUICK_SCALP_5M_TREND_NOT_OK"}


def test_range_regime_rejects_quick_scalp_candidate():
    df5, df1, df15 = good_long_frames()
    result = evaluate_quick_scalp("BTCUSDC", "SPOT", df5, df1, df5, df15=df15, market_regime=RANGE)

    assert result.setup is None
    assert result.reject.reason == "QUICK_SCALP_REGIME_NOT_OK"


def test_choppy_regime_rejects_quick_scalp_candidate():
    df5, df1, df15 = good_long_frames()
    result = evaluate_quick_scalp("BTCUSDC", "SPOT", df5, df1, df5, df15=df15, market_regime=CHOPPY)

    assert result.setup is None
    assert result.reject.reason == "QUICK_SCALP_REGIME_NOT_OK"


def test_conflicting_range_and_strong_trend_rejects_quick_scalp():
    df5, df1, df15 = good_long_frames()
    result = evaluate_quick_scalp("BTCUSDC", "SPOT", df5, df1, df5, df15=df15, market_regime=f"{RANGE}+{STRONG_TREND}")

    assert result.setup is None
    assert result.reject.reason == "QUICK_SCALP_REGIME_CONFLICT"


def test_15m_5m_timeframe_mismatch_rejects_quick_scalp():
    df5, df1, _df15 = good_long_frames()
    down15 = frame([112 - i * 0.04 for i in range(180)])
    result = evaluate_quick_scalp("BTCUSDC", "SPOT", df5, df1, df5, df15=down15, market_regime=STRONG_TREND)

    assert result.setup is None
    assert result.reject.reason == "QUICK_SCALP_TIMEFRAME_MISMATCH"


def test_matching_15m_5m_trend_and_retest_creates_candidate():
    df5, df1, df15 = good_long_frames()
    result = evaluate_quick_scalp("BTCUSDC", "SPOT", df5, df1, df5, df15=df15, market_regime=FAST_PULLBACK)

    assert result.setup is not None
    assert result.gate["retest_confirmed"] is True


def test_too_extended_entry_rejects_quick_scalp():
    df5, df1, df15 = good_long_frames()
    df1 = df1.copy()
    df1.loc[df1.index[-1], ["open", "high", "low", "close"]] = [104.0, 104.2, 103.9, 104.15]
    result = evaluate_quick_scalp("BTCUSDC", "SPOT", df5, df1, df5, df15=df15, market_regime=STRONG_TREND)

    assert result.setup is None
    assert result.reject.reason == "QUICK_SCALP_TOO_EXTENDED"


def test_spot_short_remains_blocked():
    df5, df1, df15 = good_short_frames()
    result = evaluate_quick_scalp("BTCUSDC", "SPOT", df5, df1, df5, df15=df15, market_regime=STRONG_TREND)

    assert result.setup is None
    assert result.reject.reason == "SPOT_SHORT_TILOS"


def test_quick_scalp_gate_fields_are_written_to_canonical_decision():
    df5, df1, df15 = good_long_frames()
    result = evaluate_quick_scalp("BTCUSDC", "SPOT", df5, df1, df5, df15=df15, market_regime=STRONG_TREND)
    record = canonical_decision_record(
        "candidate_accepted",
        {
            "candidate": {
                "strategy_name": STRATEGY_NAME,
                "symbol": "BTCUSDC",
                "market": "SPOT",
                "side": "LONG",
                "market_regime": STRONG_TREND,
                "metadata": result.gate,
            }
        },
    )

    assert record["trend_15m"] == "UP"
    assert record["trend_5m"] == "UP"
    assert record["retest_confirmed"] is True
    assert record["gate_result"] == "PASS"
    assert record["reject_reason"] == ""
    assert record["final_action"] == "SHADOW"


def test_stale_and_timeout_rules():
    order = {"direction": "LONG", "entry": 100}
    assert stale_or_timeout_status(order, 99.9, candles_since_entry=3, minutes_since_entry=3) == "QUICK_SCALP_STALE"
    assert stale_or_timeout_status(order, 100.5, candles_since_entry=2, minutes_since_entry=15) == "QUICK_SCALP_TIMEOUT"
