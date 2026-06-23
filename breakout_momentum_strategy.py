from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from fee_slippage import estimate_rr_after_fee_slippage
from market_regime_detector import BREAKOUT_READY, STRONG_TREND, VOLATILITY_EXPANSION
from models import PositionSize, RejectedSetup, TradeSetup
from strategy_protocol import StrategyCandidate, StrategyScanContext
from time_utils import ts_budapest

STRATEGY_NAME = "breakout_momentum"
STRATEGY_VERSION = "2.1.0"
ALLOWED_REGIMES = (BREAKOUT_READY, VOLATILITY_EXPANSION, STRONG_TREND)

LOOKBACK_CANDLES = 20
VOLUME_MULTIPLIER = 1.5
MAX_RISK_PCT = 0.25
MAX_NOTIONAL_PCT = 0.20
RETEST_TIMEOUT_SECONDS = 300
MAX_DURATION_SECONDS = 1800
COOLDOWN_SECONDS = 900
MAX_OPEN_POSITIONS = 1
MAX_ENTRY_ATR_FRACTION = 0.35


@dataclass(frozen=True)
class BreakoutDecision:
    candidate: StrategyCandidate | None
    reject: RejectedSetup | None
    reason: str = ""
    metadata: dict[str, Any] | None = None


def breakout_momentum_enabled(cli_enabled: bool, config_enabled: bool, mode: str) -> bool:
    return bool((cli_enabled or config_enabled) and mode == "PAPER")


def breakout_mode_reject_reason(cli_enabled: bool, config_enabled: bool, mode: str) -> str | None:
    if (cli_enabled or config_enabled) and mode != "PAPER":
        return "BREAKOUT_ONLY_PAPER"
    return None


def breakout_market_data_reject_reason(reasons: list[str]) -> str | None:
    normalized = {str(reason).upper() for reason in reasons}
    if "QUICK_SCALP_SPREAD_TOO_WIDE" in normalized or "SPREAD_TOO_WIDE" in normalized:
        return "BREAKOUT_SPREAD_TOO_WIDE"
    if "MARKET_DATA_STALE" in normalized or "LIVE_MARKET_DATA_REQUIRED" in normalized:
        return "BREAKOUT_DATA_STALE"
    return None


def breakout_position_size(
    setup: TradeSetup,
    *,
    equity_usdc: float = 700.0,
    max_risk_pct: float = MAX_RISK_PCT,
    max_notional_pct: float = MAX_NOTIONAL_PCT,
) -> PositionSize:
    entry = setup.entry_mid()
    risk_per_unit = entry - setup.sl if setup.direction == "LONG" else setup.sl - entry
    if risk_per_unit <= 0:
        raise ValueError("breakout risk_per_unit must be positive")
    risk_usdc = equity_usdc * max_risk_pct / 100.0
    qty_by_risk = risk_usdc / risk_per_unit
    max_notional = equity_usdc * max_notional_pct if setup.market == "SPOT" else equity_usdc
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


def evaluate_breakout_momentum(
    symbol: str,
    market: str,
    side: str,
    df15: pd.DataFrame,
    df5: pd.DataFrame,
    df_trigger: pd.DataFrame | None = None,
    *,
    market_regime: str = BREAKOUT_READY,
    equity_usdc: float = 700.0,
    lookback: int = LOOKBACK_CANDLES,
    volume_multiplier: float = VOLUME_MULTIPLIER,
    max_entry_atr_fraction: float = MAX_ENTRY_ATR_FRACTION,
    retest_elapsed_seconds: int = 0,
    market_data_source: str = "UNKNOWN",
) -> BreakoutDecision:
    side = side.upper()
    market = market.upper()
    if market_regime not in ALLOWED_REGIMES:
        return _reject(symbol, market, side, "BREAKOUT_REGIME_NOT_OK", {"market_regime": market_regime})
    if side == "SHORT" and market == "SPOT":
        return _reject(symbol, market, side, "SPOT_SHORT_TILOS")
    if retest_elapsed_seconds > RETEST_TIMEOUT_SECONDS:
        return _reject(symbol, market, side, "BREAKOUT_RETEST_TIMEOUT", {"timeout_elapsed_seconds": retest_elapsed_seconds})
    if df5 is None or len(df5) < lookback + 1 or df15 is None or df15.empty:
        return _reject(symbol, market, side, "BREAKOUT_DATA_STALE")

    row15 = df15.iloc[-1]
    if side == "LONG" and not _bullish(row15):
        return _reject(symbol, market, side, "BREAKOUT_TREND_NOT_OK")
    if side == "SHORT" and not _bearish(row15):
        return _reject(symbol, market, side, "BREAKOUT_TREND_NOT_OK")

    prior = df5.iloc[-lookback - 1 : -1]
    breakout = df5.iloc[-1]
    close = _num(breakout.get("close"))
    atr = _atr(df5)
    if atr <= 0:
        return _reject(symbol, market, side, "BREAKOUT_VOLATILITY_TOO_LOW")

    if side == "LONG":
        breakout_level = float(prior["high"].max())
        if close <= breakout_level:
            return _reject(symbol, market, side, "BREAKOUT_LEVEL_NOT_BROKEN", {"breakout_level": breakout_level})
    else:
        breakout_level = float(prior["low"].min())
        if close >= breakout_level:
            return _reject(symbol, market, side, "BREAKOUT_LEVEL_NOT_BROKEN", {"breakout_level": breakout_level})

    avg_volume = float(prior["volume"].mean()) if "volume" in prior.columns else 0.0
    volume_ratio = _num(breakout.get("volume")) / avg_volume if avg_volume > 0 else 0.0
    if volume_ratio < volume_multiplier:
        return _reject(symbol, market, side, "BREAKOUT_VOLUME_TOO_LOW", {"volume_ratio": round(volume_ratio, 4)})

    atr_ratio = _true_range(breakout) / max(_avg_true_range(prior), 1e-12)
    if atr_ratio < 1.05:
        return _reject(symbol, market, side, "BREAKOUT_VOLATILITY_TOO_LOW", {"atr_ratio": round(atr_ratio, 4)})

    trigger = df_trigger.iloc[-1] if df_trigger is not None and not df_trigger.empty else breakout
    trigger_close = _num(trigger.get("close"))
    distance = abs(trigger_close - breakout_level)
    retest_low = breakout_level - atr * max_entry_atr_fraction
    retest_high = breakout_level + atr * max_entry_atr_fraction
    if distance > atr * max_entry_atr_fraction:
        return _reject(
            symbol,
            market,
            side,
            "BREAKOUT_FOMO_TOO_EXTENDED",
            {"breakout_level": breakout_level, "current_distance": round(distance, 8), "atr": round(atr, 8)},
        )

    entry = trigger_close
    if side == "LONG":
        sl = min(_num(trigger.get("low")), breakout_level - atr * 0.55)
        risk = entry - sl
        tp1 = entry + risk
        tp2 = entry + 3.0 * risk
    else:
        sl = max(_num(trigger.get("high")), breakout_level + atr * 0.55)
        risk = sl - entry
        tp1 = entry - risk
        tp2 = entry - 3.0 * risk
    if risk <= 0:
        return _reject(symbol, market, side, "BREAKOUT_RISK_TOO_HIGH")

    setup = TradeSetup(
        symbol=symbol,
        market=market,  # type: ignore[arg-type]
        direction=side,  # type: ignore[arg-type]
        trend=f"{STRATEGY_NAME} {market_regime}",
        entry_low=round(entry, 6),
        entry_high=round(entry, 6),
        tp1=round(tp1, 6),
        tp2=round(tp2, 6),
        sl=round(sl, 6),
        rr=round(abs(tp2 - entry) / risk, 2),
        reason=f"{STRATEGY_NAME}: confirmed breakout retest candidate",
        invalidation="Breakout level lost, failed retest, timeout, or regime changed.",
        strategy=STRATEGY_NAME,
        timeframe_primary="5m",
        timeframe_context="15m",
    )
    rr_estimate = estimate_rr_after_fee_slippage(setup)
    if rr_estimate.rr_after_fee_slippage < 2.0:
        return _reject(symbol, market, side, "BREAKOUT_RR_AFTER_FEE_TOO_LOW", {"rr_after_fee_slippage": rr_estimate.rr_after_fee_slippage})

    size = breakout_position_size(setup, equity_usdc=equity_usdc)
    metadata = {
        "breakout_level": round(breakout_level, 8),
        "retest_zone_low": round(retest_low, 8),
        "retest_zone_high": round(retest_high, 8),
        "volume_ratio": round(volume_ratio, 4),
        "atr_ratio": round(atr_ratio, 4),
        "atr": round(atr, 8),
        "current_distance": round(distance, 8),
        "timeout_started_at": ts_budapest(),
        "timeout_ends_after_seconds": RETEST_TIMEOUT_SECONDS,
        "market_data_source": market_data_source,
    }
    candidate = StrategyCandidate(
        strategy_name=STRATEGY_NAME,
        strategy_version=STRATEGY_VERSION,
        symbol=symbol,
        market=market,
        side=side,
        entry=setup.entry_mid(),
        sl=setup.sl,
        tp1=setup.tp1,
        tp2=setup.tp2,
        rr_raw=setup.rr,
        rr_after_fee_slippage=rr_estimate.rr_after_fee_slippage,
        confidence=round(68 + min(16, volume_ratio * 4) + min(12, atr_ratio * 4), 2),
        risk_usdc=size.risk_usdc,
        invalidation=setup.invalidation,
        max_duration_seconds=MAX_DURATION_SECONDS,
        next_check_at=ts_budapest(),
        next_check_condition="Recheck next closed 1m/3m candle; invalidate on failed retest, timeout, or breakout level loss.",
        market_regime=market_regime,
        setup=setup,
        metadata=metadata,
    )
    return BreakoutDecision(candidate, None, metadata=metadata)


class BreakoutMomentumStrategy:
    name = STRATEGY_NAME
    version = STRATEGY_VERSION
    allowed_regimes = ALLOWED_REGIMES
    markets = ("SPOT", "FUTURES")

    def scan(self, context: StrategyScanContext) -> list[StrategyCandidate]:
        self.last_decisions: list[BreakoutDecision] = []
        df15 = context.data.get("15m")
        df5 = context.data.get("5m")
        trigger = context.data.get("1m")
        if trigger is None:
            trigger = context.data.get("3m")
        if df15 is None or df5 is None:
            return []
        out: list[StrategyCandidate] = []
        for side in ("LONG", "SHORT"):
            decision = evaluate_breakout_momentum(
                context.symbol,
                context.market,
                side,
                df15,
                df5,
                trigger,
                market_regime=context.market_regime,
                equity_usdc=context.equity_usdc,
            )
            self.last_decisions.append(decision)
            if decision.candidate is not None:
                out.append(decision.candidate)
        return out


def _reject(symbol: str, market: str, side: str, reason: str, metadata: dict[str, Any] | None = None) -> BreakoutDecision:
    return BreakoutDecision(None, RejectedSetup(symbol, market, reason, direction=side, strategy=STRATEGY_NAME), reason, metadata or {})


def _bullish(row: pd.Series) -> bool:
    return _num(row.get("ema_7")) > _num(row.get("ema_25")) > _num(row.get("ema_99"))


def _bearish(row: pd.Series) -> bool:
    return _num(row.get("ema_7")) < _num(row.get("ema_25")) < _num(row.get("ema_99"))


def _atr(df: pd.DataFrame, lookback: int = 14) -> float:
    if "atr_14" in df.columns:
        val = _num(df["atr_14"].iloc[-1])
        if val > 0:
            return val
    return _avg_true_range(df.tail(lookback))


def _avg_true_range(df: pd.DataFrame) -> float:
    if df is None or df.empty:
        return 0.0
    return float(df.apply(_true_range, axis=1).mean())


def _true_range(row: pd.Series) -> float:
    return max(0.0, _num(row.get("high")) - _num(row.get("low")))


def _num(value: object) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0

