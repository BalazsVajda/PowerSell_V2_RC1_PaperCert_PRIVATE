from __future__ import annotations

from typing import Any

import pandas as pd

import paper_broker as paper_broker_module
import quick_scalp_strategy as quick_scalp
from aggressive_symbol_governor import AggressiveSymbolGovernor
from market_regime_detector import CHOPPY, FAST_PULLBACK, RANGE, RANGE_LOW_VOLATILITY, STRONG_TREND
from models import PositionSize, TradeSetup

PROFILE_NAME = "AGGRESSIVE_PAPER_V1_SYMBOL_COOLDOWN"
RISK_MULTIPLIER = 1.30
AGGRESSIVE_GLOBAL_RISK_PCT = 1.30
AGGRESSIVE_QUICK_SCALP_RISK_PCT = round(quick_scalp.QUICK_SCALP_RISK_PCT * RISK_MULTIPLIER, 6)
AGGRESSIVE_LONG_RSI_MIN = 40.0
AGGRESSIVE_LONG_RSI_MAX = 72.0
AGGRESSIVE_SHORT_RSI_MIN = 28.0
AGGRESSIVE_SHORT_RSI_MAX = 60.0
AGGRESSIVE_PULLBACK_ZONE_ATR = 0.55
AGGRESSIVE_MAX_DISTANCE_FROM_EMA21_ATR = 0.55
AGGRESSIVE_SOFT_RETEST_DISTANCE_ATR = 0.30
AGGRESSIVE_MAX_TOO_FAR_PCT = 0.010

_ORIGINAL_EVALUATE = quick_scalp.evaluate_quick_scalp
_ORIGINAL_POSITION_SIZE = quick_scalp.quick_scalp_position_size
_PATCHED = False


def _aggressive_position_size(
    setup: TradeSetup,
    *,
    equity_usdc: float = 700.0,
    max_risk_pct: float = AGGRESSIVE_QUICK_SCALP_RISK_PCT,
    max_notional_pct: float = quick_scalp.QUICK_SCALP_MAX_NOTIONAL_PCT,
) -> PositionSize:
    return _ORIGINAL_POSITION_SIZE(
        setup,
        equity_usdc=equity_usdc,
        max_risk_pct=max_risk_pct,
        max_notional_pct=max_notional_pct,
    )


def _aggressive_in_pullback_zone(close: float, ema9: float, ema21: float, atr14: float) -> bool:
    lower = min(ema9, ema21) - atr14 * AGGRESSIVE_PULLBACK_ZONE_ATR
    upper = max(ema9, ema21) + atr14 * AGGRESSIVE_PULLBACK_ZONE_ATR
    return lower <= close <= upper


def _aggressive_too_far(close: float, ema21: float, max_pct: float = AGGRESSIVE_MAX_TOO_FAR_PCT) -> bool:
    return abs(close - ema21) / ema21 > max_pct if ema21 > 0 else True


def _aggressive_long_candidate(
    symbol: str,
    market: str,
    df1: pd.DataFrame,
    row1: pd.Series,
    warnings: list[str],
    gate: dict[str, Any],
):
    close = float(row1["close"])
    ema9 = float(row1["ema_9"])
    ema21 = float(row1["ema_21"])
    atr14 = float(row1["atr_14"])
    rsi14 = float(row1["rsi_14"])
    momentum = float(row1["momentum"])
    if not (AGGRESSIVE_LONG_RSI_MIN <= rsi14 <= AGGRESSIVE_LONG_RSI_MAX):
        return quick_scalp._reject(symbol, market, "LONG", "QUICK_SCALP_RSI_NOT_OK", warnings=warnings, gate=gate)
    if momentum < 0:
        return quick_scalp._reject(symbol, market, "LONG", "QUICK_SCALP_TREND_NOT_OK", warnings=warnings, gate=gate)
    if not _aggressive_in_pullback_zone(close, ema9, ema21, atr14):
        return quick_scalp._reject(symbol, market, "LONG", "QUICK_SCALP_NO_PULLBACK", warnings=warnings, gate=gate)
    if _aggressive_too_far(close, ema21):
        return quick_scalp._reject(symbol, market, "LONG", "QUICK_SCALP_TOO_FAR_FROM_EMA", warnings=warnings, gate=gate)
    swing_low = float(df1.tail(8)["low"].min())
    sl = min(swing_low, close - max(atr14 * 0.65, close * 0.0015))
    risk = close - sl
    return quick_scalp._build_setup(symbol, market, "LONG", close, sl, close + risk, close + 5.0 * risk, warnings, gate)


def _aggressive_short_candidate(
    symbol: str,
    market: str,
    df1: pd.DataFrame,
    row1: pd.Series,
    warnings: list[str],
    gate: dict[str, Any],
):
    target_market = "FUTURES" if str(market).upper() == "SPOT" else str(market).upper()
    close = float(row1["close"])
    ema9 = float(row1["ema_9"])
    ema21 = float(row1["ema_21"])
    atr14 = float(row1["atr_14"])
    rsi14 = float(row1["rsi_14"])
    momentum = float(row1["momentum"])
    if not (AGGRESSIVE_SHORT_RSI_MIN <= rsi14 <= AGGRESSIVE_SHORT_RSI_MAX):
        return quick_scalp._reject(symbol, target_market, "SHORT", "QUICK_SCALP_RSI_NOT_OK", warnings=warnings, gate=gate)
    if momentum > 0:
        return quick_scalp._reject(symbol, target_market, "SHORT", "QUICK_SCALP_TREND_NOT_OK", warnings=warnings, gate=gate)
    if not _aggressive_in_pullback_zone(close, ema9, ema21, atr14):
        return quick_scalp._reject(symbol, target_market, "SHORT", "QUICK_SCALP_NO_PULLBACK", warnings=warnings, gate=gate)
    if _aggressive_too_far(close, ema21):
        return quick_scalp._reject(symbol, target_market, "SHORT", "QUICK_SCALP_TOO_FAR_FROM_EMA", warnings=warnings, gate=gate)
    swing_high = float(df1.tail(8)["high"].max())
    sl = max(swing_high, close + max(atr14 * 0.65, close * 0.0015))
    risk = sl - close
    return quick_scalp._build_setup(symbol, target_market, "SHORT", close, sl, close - risk, close - 5.0 * risk, warnings, gate)


def aggressive_trend_only_gate(
    symbol: str,
    market: str,
    market_regime: str,
    df15: pd.DataFrame,
    df5: pd.DataFrame,
    df1: pd.DataFrame,
) -> dict[str, Any]:
    del symbol
    row15 = df15.iloc[-1]
    row5 = df5.iloc[-1]
    row1 = df1.iloc[-1]
    regimes = quick_scalp._active_regimes(market_regime)
    allowed = {FAST_PULLBACK, STRONG_TREND}
    blocked = {RANGE, CHOPPY, RANGE_LOW_VOLATILITY}
    trend_15m = quick_scalp._trend_direction(float(row15["ema_25"]), float(row15["ema_99"]))
    trend_5m = quick_scalp._trend_direction(float(row5["ema_9"]), float(row5["ema_21"]))
    atr_1m = float(row1["atr_14"])
    ema21_1m = float(row1["ema_21"])
    close_1m = float(row1["close"])
    distance = abs(close_1m - ema21_1m) / atr_1m if atr_1m > 0 else 999.0
    retest_confirmed = quick_scalp._retest_confirmed(df1, trend_5m)
    side = "LONG" if trend_15m != "DOWN" else "SHORT"
    target_market = "FUTURES" if side == "SHORT" and str(market).upper() == "SPOT" else str(market).upper()
    gate: dict[str, Any] = {
        "profile": PROFILE_NAME,
        "market_regime": market_regime,
        "active_market_regimes": sorted(regimes),
        "trend_15m": trend_15m,
        "trend_5m": trend_5m,
        "ema25_15m": round(float(row15["ema_25"]), 8),
        "ema99_15m": round(float(row15["ema_99"]), 8),
        "ema9_5m": round(float(row5["ema_9"]), 8),
        "ema21_5m": round(float(row5["ema_21"]), 8),
        "atr_1m": round(atr_1m, 8),
        "distance_from_ema21_atr": round(distance, 8),
        "retest_confirmed": bool(retest_confirmed),
        "gate_result": "FAIL",
        "reject_reason": "",
        "final_action": "REJECT",
        "side": side,
        "source_market": str(market).upper(),
        "target_market": target_market,
        "spot_short_converted_to_futures_paper": bool(side == "SHORT" and str(market).upper() == "SPOT"),
    }

    has_allowed = bool(regimes.intersection(allowed))
    has_blocked = bool(regimes.intersection(blocked))
    if not has_allowed:
        gate["reject_reason"] = "QUICK_SCALP_REGIME_NOT_OK"
        return gate
    if has_allowed and has_blocked:
        gate["aggressive_regime_conflict_allowed"] = True
    if trend_15m == "FLAT":
        gate["reject_reason"] = "QUICK_SCALP_15M_TREND_NOT_OK"
        return gate
    if trend_5m == "FLAT":
        gate["reject_reason"] = "QUICK_SCALP_5M_TREND_NOT_OK"
        return gate
    if trend_15m != trend_5m:
        gate["reject_reason"] = "QUICK_SCALP_TIMEFRAME_MISMATCH"
        return gate
    if distance > AGGRESSIVE_MAX_DISTANCE_FROM_EMA21_ATR:
        gate["reject_reason"] = "QUICK_SCALP_TOO_EXTENDED"
        return gate
    if not retest_confirmed and distance > AGGRESSIVE_SOFT_RETEST_DISTANCE_ATR:
        gate["reject_reason"] = "QUICK_SCALP_NO_CONFIRMED_RETEST"
        return gate
    if not retest_confirmed:
        gate["aggressive_soft_retest_allowed"] = True
    gate["gate_result"] = "PASS"
    gate["reject_reason"] = ""
    gate["final_action"] = "CANDIDATE"
    return gate


def aggressive_evaluate_quick_scalp(
    symbol: str,
    market: str,
    df5: pd.DataFrame,
    df1: pd.DataFrame,
    df3: pd.DataFrame | None = None,
    *,
    df15: pd.DataFrame | None = None,
    market_regime: str = FAST_PULLBACK,
):
    warnings: list[str] = []
    try:
        df5i = quick_scalp._quick_indicators(df5)
        df1i = quick_scalp._quick_indicators(df1)
        df15i = quick_scalp._quick_indicators(df15 if df15 is not None and not df15.empty else df5)
        df3i = quick_scalp._quick_indicators(df3) if df3 is not None and not df3.empty else None
    except Exception as exc:  # noqa: BLE001
        return quick_scalp._reject(symbol, market, "LONG", f"QUICK_SCALP_DATA_ERROR: {exc}", warnings=warnings)
    if df5i.empty or df1i.empty or df15i.empty:
        return quick_scalp._reject(symbol, market, "LONG", "QUICK_SCALP_DATA_ERROR: insufficient_indicator_history", warnings=warnings)
    if df3i is None:
        warnings.append("QUICK_SCALP_3M_DATA_MISSING")

    gate = aggressive_trend_only_gate(symbol, market, market_regime, df15i, df5i, df1i)
    target_market = str(gate.get("target_market", market)).upper()
    governor = AggressiveSymbolGovernor()
    governor_ok, governor_reason, governor_meta = governor.pre_scan(symbol)
    gate["symbol_governor"] = governor_meta
    if not governor_ok:
        gate["gate_result"] = "FAIL"
        gate["reject_reason"] = governor_reason
        gate["final_action"] = "REJECT"
        return quick_scalp._reject(
            symbol,
            target_market,
            gate["side"],
            governor_reason,
            warnings=warnings,
            gate=gate,
        )
    if gate["reject_reason"]:
        return quick_scalp._reject(
            symbol,
            target_market,
            gate["side"],
            gate["reject_reason"],
            warnings=warnings,
            gate=gate,
        )

    row5 = df5i.iloc[-1]
    row1 = df1i.iloc[-1]
    if gate["side"] == "LONG" and row5["ema_9"] > row5["ema_21"]:
        decision = _aggressive_long_candidate(
            symbol, target_market, df1i, row1, warnings, gate
        )
    elif gate["side"] == "SHORT" and row5["ema_9"] < row5["ema_21"]:
        decision = _aggressive_short_candidate(
            symbol, target_market, df1i, row1, warnings, gate
        )
    else:
        decision = quick_scalp._reject(
            symbol,
            target_market,
            gate["side"],
            "QUICK_SCALP_TIMEFRAME_MISMATCH",
            warnings=warnings,
            gate=gate,
        )

    if decision.setup is None:
        return decision

    order_ok, order_reason, order_meta = governor.check_setup(decision.setup)
    decision.gate["symbol_governor"] = order_meta
    if order_ok:
        return decision

    decision.gate["gate_result"] = "FAIL"
    decision.gate["reject_reason"] = order_reason
    decision.gate["final_action"] = "REJECT"
    return quick_scalp._reject(
        symbol,
        decision.setup.market,
        decision.setup.direction,
        order_reason,
        warnings=warnings,
        gate=decision.gate,
    )


def profile_snapshot() -> dict[str, Any]:
    return {
        "profile": PROFILE_NAME,
        "global_risk_pct": AGGRESSIVE_GLOBAL_RISK_PCT,
        "quick_scalp_risk_pct": AGGRESSIVE_QUICK_SCALP_RISK_PCT,
        "spot_short_target_market": "FUTURES",
        "max_quick_scalp_trades_per_symbol_per_day": 2,
        "loss_cooldown_after_consecutive_losses": 2,
        "loss_cooldown_minutes": 120,
        "too_extended_streak_limit": 3,
        "too_extended_cooldown_minutes": 30,
        "live_execution": False,
        "daily_stop_preserved": True,
        "minimum_rr_preserved": True,
    }


def activate_aggressive_paper_profile() -> dict[str, Any]:
    global _PATCHED
    if _PATCHED:
        return profile_snapshot()

    quick_scalp.STRATEGY_VERSION = "2.2.0-aggressive-symbol-cooldown-v1"
    quick_scalp.QUICK_SCALP_RISK_PCT = AGGRESSIVE_QUICK_SCALP_RISK_PCT
    quick_scalp.evaluate_quick_scalp = aggressive_evaluate_quick_scalp
    quick_scalp.quick_scalp_position_size = _aggressive_position_size
    quick_scalp._trend_only_gate = aggressive_trend_only_gate
    quick_scalp._long_candidate = _aggressive_long_candidate
    quick_scalp._short_candidate = _aggressive_short_candidate
    quick_scalp._in_pullback_zone = _aggressive_in_pullback_zone
    quick_scalp._too_far = _aggressive_too_far
    quick_scalp.QuickScalpStrategyAdapter.version = quick_scalp.STRATEGY_VERSION

    paper_broker_module.QUICK_SCALP_MAX_RISK_PCT = AGGRESSIVE_QUICK_SCALP_RISK_PCT
    _PATCHED = True
    return profile_snapshot()
