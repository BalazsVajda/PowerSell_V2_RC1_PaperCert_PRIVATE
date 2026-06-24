import math

import pandas as pd

import aggressive_paper_profile as profile
import quick_scalp_strategy as quick_scalp
from market_regime_detector import FAST_PULLBACK, RANGE, STRONG_TREND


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


def short_frames():
    closes5 = [110 - i * 0.03 for i in range(180)]
    closes15 = [112 - i * 0.04 for i in range(180)]
    closes1 = [108 - i * 0.004 for i in range(180)]
    base = closes1[-10]
    closes1[-6:] = [base - 0.06, base - 0.02, base + 0.01, base + 0.03, base + 0.01, base - 0.04]
    return frame(closes5), frame(closes1), frame(closes15)


def mismatched_spot_short_frames():
    up5 = frame([100 + i * 0.03 for i in range(180)])
    down15 = frame([112 - i * 0.04 for i in range(180)])
    down1 = frame([108 - i * 0.004 for i in range(180)])
    return up5, down1, down15


def test_aggressive_profile_increases_quick_scalp_risk_by_30_percent():
    assert math.isclose(profile.AGGRESSIVE_QUICK_SCALP_RISK_PCT, 0.325)


def test_aggressive_profile_maps_spot_short_signal_to_futures_paper():
    df5, df1, df15 = short_frames()
    gate = profile.aggressive_trend_only_gate(
        "BTCUSDC",
        "SPOT",
        FAST_PULLBACK,
        quick_scalp._quick_indicators(df15),
        quick_scalp._quick_indicators(df5),
        quick_scalp._quick_indicators(df1),
    )
    assert gate["side"] == "SHORT"
    assert gate["target_market"] == "FUTURES"
    assert gate["spot_short_converted_to_futures_paper"] is True
    assert gate["reject_reason"] == ""


def test_aggressive_profile_allows_mixed_fast_pullback_range_regime():
    df5, df1, df15 = short_frames()
    gate = profile.aggressive_trend_only_gate(
        "BTCUSDC",
        "SPOT",
        f"{FAST_PULLBACK},{RANGE}",
        quick_scalp._quick_indicators(df15),
        quick_scalp._quick_indicators(df5),
        quick_scalp._quick_indicators(df1),
    )
    assert gate.get("aggressive_regime_conflict_allowed") is True
    assert gate["reject_reason"] == ""


def test_active_aggressive_profile_maps_rejected_spot_short_to_futures_market():
    profile.activate_aggressive_paper_profile()
    df5, df1, df15 = mismatched_spot_short_frames()

    decision = quick_scalp.evaluate_quick_scalp(
        "BTCUSDC",
        "SPOT",
        df5,
        df1,
        df5,
        df15=df15,
        market_regime=STRONG_TREND,
    )

    assert decision.setup is None
    assert decision.reject is not None
    assert decision.reject.direction == "SHORT"
    assert decision.reject.market == "FUTURES"
    assert decision.gate["source_market"] == "SPOT"
    assert decision.gate["target_market"] == "FUTURES"
    assert decision.gate["spot_short_converted_to_futures_paper"] is True
