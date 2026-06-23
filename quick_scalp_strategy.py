from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from fee_slippage import estimate_rr_after_fee_slippage
from indicators import add_indicators, atr, ema, rsi
from market_regime_detector import CHOPPY, FAST_PULLBACK, RANGE, RANGE_LOW_VOLATILITY, STRONG_TREND
from models import PositionSize, RejectedSetup, TradeSetup
from safe_log_writer import safe_append_csv
from strategy_protocol import StrategyCandidate, StrategyScanContext
from time_utils import today_budapest, ts_budapest

STRATEGY_NAME = "quick_scalp_pullback"
STRATEGY_VERSION = "2.0.0"
MAX_QUICK_SCALP_ACTIVE = 1
QUICK_SCALP_RISK_PCT = 0.25
QUICK_SCALP_MAX_NOTIONAL_PCT = 0.20


@dataclass(frozen=True)
class QuickScalpDecision:
    setup: TradeSetup | None
    reject: RejectedSetup | None
    rr_after_fee_slippage: float = 0.0
    score: float = 0.0
    warnings: list[str] | None = None
    gate: dict[str, Any] = field(default_factory=dict)


def quick_scalp_enabled(cli_enabled: bool, config_enabled: bool, mode: str) -> bool:
    return bool((cli_enabled or config_enabled) and mode == "PAPER")


def quick_scalp_mode_reject_reason(cli_enabled: bool, config_enabled: bool, mode: str) -> str | None:
    if (cli_enabled or config_enabled) and mode != "PAPER":
        return "QUICK_SCALP_ONLY_PAPER"
    return None


def quick_scalp_counts(state: dict[str, Any]) -> tuple[int, int]:
    pending = 0
    open_ = 0
    for item in state.get("pending_orders", []):
        if item.get("strategy") == STRATEGY_NAME:
            pending += 1
    for item in state.get("open_positions", []):
        if item.get("strategy") == STRATEGY_NAME:
            open_ += 1
    return open_, pending


def active_quick_scalp_count(state: dict[str, Any]) -> int:
    open_, pending = quick_scalp_counts(state)
    return open_ + pending


def quick_scalp_governor_snapshot(state: dict[str, Any], *, equity_usdc: float = 700.0) -> dict[str, Any]:
    open_, pending = quick_scalp_counts(state)
    return {
        "open_quick_scalp": open_,
        "pending_quick_scalp": pending,
        "max_allowed": MAX_QUICK_SCALP_ACTIVE,
        "notional_cap": round(equity_usdc * QUICK_SCALP_MAX_NOTIONAL_PCT, 6),
        "risk_after_cost_ok": True,
    }


def quick_scalp_position_size(
    setup: TradeSetup,
    *,
    equity_usdc: float = 700.0,
    max_risk_pct: float = QUICK_SCALP_RISK_PCT,
    max_notional_pct: float = QUICK_SCALP_MAX_NOTIONAL_PCT,
) -> PositionSize:
    entry = setup.entry_mid()
    risk_per_unit = entry - setup.sl if setup.direction == "LONG" else setup.sl - entry
    if risk_per_unit <= 0:
        raise ValueError("quick scalp risk_per_unit must be positive")
    risk_usdc = equity_usdc * max_risk_pct / 100.0
    qty_by_risk = risk_usdc / risk_per_unit
    max_notional = equity_usdc * max_notional_pct
    qty_by_notional = max_notional / entry if entry > 0 else 0.0
    qty = max(0.0, min(qty_by_risk, qty_by_notional))
    notional = qty * entry
    effective_risk = qty * risk_per_unit
    return PositionSize(
        qty=round(qty, 8),
        notional=round(notional, 4),
        margin_usdc=round(notional, 4),
        risk_usdc=round(effective_risk, 4),
        entry_mid=round(entry, 10),
        risk_per_unit=round(risk_per_unit, 10),
        leverage=1.0,
        risk_pct_total_equity=round((effective_risk / equity_usdc) * 100.0 if equity_usdc > 0 else 0.0, 4),
    )


def _old_active_quick_scalp_count_unused(state: dict[str, Any]) -> int:
    total = 0
    for collection in ("pending_orders", "open_positions"):
        for item in state.get(collection, []):
            if item.get("strategy") == STRATEGY_NAME:
                total += 1
    return total


def evaluate_quick_scalp(
    symbol: str,
    market: str,
    df5: pd.DataFrame,
    df1: pd.DataFrame,
    df3: pd.DataFrame | None = None,
    *,
    df15: pd.DataFrame | None = None,
    market_regime: str = FAST_PULLBACK,
) -> QuickScalpDecision:
    warnings: list[str] = []
    try:
        df5i = _quick_indicators(df5)
        df1i = _quick_indicators(df1)
        df15i = _quick_indicators(df15 if df15 is not None and not df15.empty else df5)
        df3i = _quick_indicators(df3) if df3 is not None and not df3.empty else None
    except Exception as exc:  # noqa: BLE001
        return _reject(symbol, market, "LONG", f"QUICK_SCALP_DATA_ERROR: {exc}", warnings=warnings)
    if df5i.empty or df1i.empty or df15i.empty:
        return _reject(symbol, market, "LONG", "QUICK_SCALP_DATA_ERROR: insufficient_indicator_history", warnings=warnings)
    if df3i is None:
        warnings.append("QUICK_SCALP_3M_DATA_MISSING")

    gate = _trend_only_gate(symbol, market, market_regime, df15i, df5i, df1i)
    if gate["reject_reason"]:
        return _reject(symbol, market, gate["side"], gate["reject_reason"], warnings=warnings, gate=gate)

    row5 = df5i.iloc[-1]
    row1 = df1i.iloc[-1]
    if gate["side"] == "LONG" and row5["ema_9"] > row5["ema_21"]:
        return _long_candidate(symbol, market, df1i, row1, warnings, gate)
    if gate["side"] == "SHORT" and row5["ema_9"] < row5["ema_21"]:
        return _short_candidate(symbol, market, df1i, row1, warnings, gate)
    return _reject(symbol, market, gate["side"], "QUICK_SCALP_TIMEFRAME_MISMATCH", warnings=warnings, gate=gate)


def stale_or_timeout_status(order: dict[str, Any], latest_price: float, *, candles_since_entry: int, minutes_since_entry: int) -> str | None:
    direction = order.get("direction")
    entry = float(order.get("entry", 0.0) or 0.0)
    if minutes_since_entry >= 15:
        return "QUICK_SCALP_TIMEOUT"
    if candles_since_entry >= 3:
        if direction == "LONG" and latest_price <= entry:
            return "QUICK_SCALP_STALE"
        if direction == "SHORT" and latest_price >= entry:
            return "QUICK_SCALP_STALE"
    return None


def log_quick_scalp(log_dir: str | Path, row: dict[str, Any]) -> Path:
    out_dir = Path(log_dir) / "quick_scalp"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{today_budapest()}_quick_scalp.csv"
    fields = [
        "timestamp_hu",
        "cycle",
        "symbol",
        "market",
        "side",
        "entry",
        "sl",
        "tp1",
        "tp2",
        "rr_raw",
        "rr_after_fee_slippage",
        "score",
        "reason",
        "status",
        "outcome",
        "notes",
    ]
    exists = path.exists() and path.stat().st_size > 0
    safe_row = {field: row.get(field, "") for field in fields}
    safe_row.setdefault("timestamp_hu", ts_budapest())
    safe_append_csv(path, fields, safe_row)
    return path


def _quick_indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = add_indicators(df)
    out["ema_9"] = ema(out["close"], 9)
    out["ema_21"] = ema(out["close"], 21)
    out["rsi_14"] = rsi(out["close"], 14)
    out["atr_14"] = atr(out, 14)
    out["momentum"] = out["close"].diff()
    return out.dropna().reset_index(drop=True)


def _long_candidate(symbol: str, market: str, df1: pd.DataFrame, row1: pd.Series, warnings: list[str], gate: dict[str, Any]) -> QuickScalpDecision:
    close = float(row1["close"])
    ema9 = float(row1["ema_9"])
    ema21 = float(row1["ema_21"])
    atr14 = float(row1["atr_14"])
    rsi14 = float(row1["rsi_14"])
    momentum = float(row1["momentum"])
    if not (45 <= rsi14 <= 68):
        return _reject(symbol, market, "LONG", "QUICK_SCALP_RSI_NOT_OK", warnings=warnings, gate=gate)
    if momentum < 0:
        return _reject(symbol, market, "LONG", "QUICK_SCALP_TREND_NOT_OK", warnings=warnings, gate=gate)
    if not _in_pullback_zone(close, ema9, ema21, atr14):
        return _reject(symbol, market, "LONG", "QUICK_SCALP_NO_PULLBACK", warnings=warnings, gate=gate)
    if _too_far(close, ema21):
        return _reject(symbol, market, "LONG", "QUICK_SCALP_TOO_FAR_FROM_EMA", warnings=warnings, gate=gate)
    swing_low = float(df1.tail(8)["low"].min())
    sl = min(swing_low, close - max(atr14 * 0.65, close * 0.0015))
    risk = close - sl
    return _build_setup(symbol, market, "LONG", close, sl, close + risk, close + 5.0 * risk, warnings, gate)


def _short_candidate(symbol: str, market: str, df1: pd.DataFrame, row1: pd.Series, warnings: list[str], gate: dict[str, Any]) -> QuickScalpDecision:
    close = float(row1["close"])
    ema9 = float(row1["ema_9"])
    ema21 = float(row1["ema_21"])
    atr14 = float(row1["atr_14"])
    rsi14 = float(row1["rsi_14"])
    momentum = float(row1["momentum"])
    if not (32 <= rsi14 <= 55):
        return _reject(symbol, market, "SHORT", "QUICK_SCALP_RSI_NOT_OK", warnings=warnings, gate=gate)
    if momentum > 0:
        return _reject(symbol, market, "SHORT", "QUICK_SCALP_TREND_NOT_OK", warnings=warnings, gate=gate)
    if not _in_pullback_zone(close, ema9, ema21, atr14):
        return _reject(symbol, market, "SHORT", "QUICK_SCALP_NO_PULLBACK", warnings=warnings, gate=gate)
    if _too_far(close, ema21):
        return _reject(symbol, market, "SHORT", "QUICK_SCALP_TOO_FAR_FROM_EMA", warnings=warnings, gate=gate)
    swing_high = float(df1.tail(8)["high"].max())
    sl = max(swing_high, close + max(atr14 * 0.65, close * 0.0015))
    risk = sl - close
    return _build_setup(symbol, market, "SHORT", close, sl, close - risk, close - 5.0 * risk, warnings, gate)


def _build_setup(symbol: str, market: str, side: str, entry: float, sl: float, tp1: float, tp2: float, warnings: list[str], gate: dict[str, Any]) -> QuickScalpDecision:
    rr = _rr(side, entry, sl, tp2)
    setup = TradeSetup(
        symbol=symbol,
        market=market,  # type: ignore[arg-type]
        direction=side,  # type: ignore[arg-type]
        trend=f"{STRATEGY_NAME} {side}",
        entry_low=round(entry, 6),
        entry_high=round(entry, 6),
        tp1=round(tp1, 6),
        tp2=round(tp2, 6),
        sl=round(sl, 6),
        rr=round(rr, 2),
        reason=f"{STRATEGY_NAME}: fast EMA pullback paper-only candidate",
        invalidation="3x 1m stale or 15m timeout",
        strategy=STRATEGY_NAME,
        timeframe_primary="1m",
        timeframe_context="5m",
    )
    rr_estimate = estimate_rr_after_fee_slippage(setup)
    if rr_estimate.rr_after_fee_slippage < 2.0:
        return _reject(symbol, market, side, "QUICK_SCALP_RR_AFTER_FEE_TOO_LOW", rr_estimate.rr_after_fee_slippage, warnings, gate)
    accepted_gate = dict(gate)
    accepted_gate["gate_result"] = "PASS"
    accepted_gate["reject_reason"] = ""
    accepted_gate["final_action"] = "CANDIDATE"
    return QuickScalpDecision(setup, None, rr_estimate.rr_after_fee_slippage, score=round(70 + min(20, rr * 4), 2), warnings=warnings, gate=accepted_gate)


def _reject(symbol: str, market: str, side: str, reason: str, rr_after: float = 0.0, warnings: list[str] | None = None, gate: dict[str, Any] | None = None) -> QuickScalpDecision:
    rejected_gate = dict(gate or {})
    rejected_gate.setdefault("gate_result", "FAIL")
    rejected_gate["reject_reason"] = reason
    rejected_gate["final_action"] = "REJECT"
    return QuickScalpDecision(None, RejectedSetup(symbol, market, reason, direction=side, strategy=STRATEGY_NAME), rr_after, 0.0, warnings or [], rejected_gate)


def _trend_only_gate(symbol: str, market: str, market_regime: str, df15: pd.DataFrame, df5: pd.DataFrame, df1: pd.DataFrame) -> dict[str, Any]:
    row15 = df15.iloc[-1]
    row5 = df5.iloc[-1]
    row1 = df1.iloc[-1]
    regimes = _active_regimes(market_regime)
    allowed = {FAST_PULLBACK, STRONG_TREND}
    blocked = {RANGE, CHOPPY, RANGE_LOW_VOLATILITY}
    trend_15m = _trend_direction(float(row15["ema_25"]), float(row15["ema_99"]))
    trend_5m = _trend_direction(float(row5["ema_9"]), float(row5["ema_21"]))
    atr_1m = float(row1["atr_14"])
    ema21_1m = float(row1["ema_21"])
    close_1m = float(row1["close"])
    distance = abs(close_1m - ema21_1m) / atr_1m if atr_1m > 0 else 999.0
    retest_confirmed = _retest_confirmed(df1, trend_5m)
    side = "LONG" if trend_15m != "DOWN" else "SHORT"
    gate = {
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
    }
    if regimes.intersection(blocked) and regimes.intersection(allowed):
        gate["reject_reason"] = "QUICK_SCALP_REGIME_CONFLICT"
        return gate
    if not regimes.intersection(allowed) or regimes.intersection(blocked):
        gate["reject_reason"] = "QUICK_SCALP_REGIME_NOT_OK"
        return gate
    if trend_15m == "FLAT":
        gate["reject_reason"] = "QUICK_SCALP_15M_TREND_NOT_OK"
        return gate
    if trend_5m == "FLAT":
        gate["reject_reason"] = "QUICK_SCALP_5M_TREND_NOT_OK"
        return gate
    if trend_15m != trend_5m:
        gate["reject_reason"] = "QUICK_SCALP_TIMEFRAME_MISMATCH"
        return gate
    if trend_15m == "DOWN" and market == "SPOT":
        gate["reject_reason"] = "SPOT_SHORT_TILOS"
        return gate
    if distance > 0.35:
        gate["reject_reason"] = "QUICK_SCALP_TOO_EXTENDED"
        return gate
    if not retest_confirmed:
        gate["reject_reason"] = "QUICK_SCALP_NO_CONFIRMED_RETEST"
        return gate
    gate["gate_result"] = "PASS"
    gate["reject_reason"] = ""
    gate["final_action"] = "CANDIDATE"
    return gate


def _active_regimes(market_regime: str) -> set[str]:
    normalized = str(market_regime or "").replace("+", ",").replace("|", ",").replace(";", ",")
    return {part.strip().upper() for part in normalized.split(",") if part.strip()} or {"UNKNOWN"}


def _trend_direction(fast: float, slow: float) -> str:
    if fast > slow:
        return "UP"
    if fast < slow:
        return "DOWN"
    return "FLAT"


def _retest_confirmed(df1: pd.DataFrame, trend: str) -> bool:
    if len(df1) < 3:
        return False
    last = df1.iloc[-1]
    recent = df1.tail(4)
    atr14 = float(last["atr_14"])
    if atr14 <= 0:
        return False
    if trend == "UP":
        retest = any(float(row["low"]) <= float(row["ema_21"]) + atr14 * 0.15 and float(row["close"]) >= min(float(row["ema_9"]), float(row["ema_21"])) - atr14 * 0.15 for _, row in recent.iloc[:-1].iterrows())
        previous_close = float(df1.iloc[-2]["close"])
        confirmation = float(last["close"]) > previous_close and float(last["close"]) > float(last["ema_9"]) and float(last["momentum"]) > 0
        return bool(retest and confirmation)
    if trend == "DOWN":
        retest = any(float(row["high"]) >= float(row["ema_21"]) - atr14 * 0.15 and float(row["close"]) <= max(float(row["ema_9"]), float(row["ema_21"])) + atr14 * 0.15 for _, row in recent.iloc[:-1].iterrows())
        previous_close = float(df1.iloc[-2]["close"])
        confirmation = float(last["close"]) < previous_close and float(last["close"]) < float(last["ema_9"]) and float(last["momentum"]) < 0
        return bool(retest and confirmation)
    return False


def _in_pullback_zone(close: float, ema9: float, ema21: float, atr14: float) -> bool:
    lower = min(ema9, ema21) - atr14 * 0.35
    upper = max(ema9, ema21) + atr14 * 0.35
    return lower <= close <= upper


def _too_far(close: float, ema21: float, max_pct: float = 0.006) -> bool:
    return abs(close - ema21) / ema21 > max_pct if ema21 > 0 else True


def _rr(side: str, entry: float, sl: float, tp2: float) -> float:
    risk = entry - sl if side == "LONG" else sl - entry
    reward = tp2 - entry if side == "LONG" else entry - tp2
    return reward / risk if risk > 0 else 0.0


class QuickScalpStrategyAdapter:
    name = STRATEGY_NAME
    version = STRATEGY_VERSION
    allowed_regimes = (FAST_PULLBACK, STRONG_TREND)
    markets = ("SPOT", "FUTURES")

    def scan(self, context: StrategyScanContext) -> list[StrategyCandidate]:
        self.last_decision: QuickScalpDecision | None = None
        df5 = context.data.get("5m")
        df1 = context.data.get("1m")
        df3 = context.data.get("3m")
        df15 = context.data.get("15m")
        if df5 is None or df1 is None:
            return []
        decision = evaluate_quick_scalp(context.symbol, context.market, df5, df1, df3, df15=df15, market_regime=context.market_regime)
        self.last_decision = decision
        if decision.setup is None:
            return []
        size = quick_scalp_position_size(decision.setup, equity_usdc=context.equity_usdc)
        return [
            StrategyCandidate(
                strategy_name=STRATEGY_NAME,
                strategy_version=STRATEGY_VERSION,
                symbol=decision.setup.symbol,
                market=decision.setup.market,
                side=decision.setup.direction,
                entry=decision.setup.entry_mid(),
                sl=decision.setup.sl,
                tp1=decision.setup.tp1,
                tp2=decision.setup.tp2,
                rr_raw=decision.setup.rr,
                rr_after_fee_slippage=decision.rr_after_fee_slippage,
                confidence=decision.score,
                risk_usdc=size.risk_usdc,
                invalidation=decision.setup.invalidation,
                max_duration_seconds=900,
                next_check_at=ts_budapest(),
                next_check_condition="Recheck every 1m candle; invalidate after 3 stale candles or 15m timeout.",
                market_regime=context.market_regime,
                setup=decision.setup,
                metadata={"warnings": decision.warnings or [], "timeframe_primary": "1m", "timeframe_context": "5m/15m", **decision.gate},
            )
        ]
