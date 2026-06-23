from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


TREND_UP = "TREND_UP"
TREND_DOWN = "TREND_DOWN"
STRONG_TREND = "STRONG_TREND"
BREAKOUT_READY = "BREAKOUT_READY"
VOLATILITY_EXPANSION = "VOLATILITY_EXPANSION"
RANGE_LOW_VOLATILITY = "RANGE_LOW_VOLATILITY"
CHOPPY = "CHOPPY"
STALE_DATA = "STALE_DATA"
NEWS_RISK = "NEWS_RISK"
SPREAD_TOO_WIDE = "SPREAD_TOO_WIDE"
RANGE = "RANGE"
FAST_PULLBACK = "FAST_PULLBACK"
UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class MarketRegime:
    regime: str
    confidence: float
    reason: str


def detect_market_regime(df5: pd.DataFrame | None, df15: pd.DataFrame | None = None, df1: pd.DataFrame | None = None) -> MarketRegime:
    if df5 is None or df5.empty:
        return MarketRegime(UNKNOWN, 0.0, "missing_5m_data")

    row5 = df5.iloc[-1]
    row15 = df15.iloc[-1] if df15 is not None and not df15.empty else row5

    ema7 = _num(row5.get("ema_7"))
    ema25 = _num(row5.get("ema_25"))
    ema99 = _num(row5.get("ema_99"))
    ema7_15 = _num(row15.get("ema_7"))
    ema25_15 = _num(row15.get("ema_25"))
    ema99_15 = _num(row15.get("ema_99"))
    atr = _num(row5.get("atr_14"))
    close = _num(row5.get("close"))
    if len(df5) >= 22 and {"high", "low", "close", "volume"}.issubset(df5.columns):
        prior = df5.iloc[-21:-1]
        last = df5.iloc[-1]
        avg_volume = float(prior["volume"].mean()) if float(prior["volume"].mean()) > 0 else 0.0
        volume_ratio = _num(last.get("volume")) / avg_volume if avg_volume > 0 else 0.0
        tr = max(0.0, _num(last.get("high")) - _num(last.get("low")))
        avg_tr = float((prior["high"] - prior["low"]).mean()) if not prior.empty else 0.0
        atr_ratio = tr / avg_tr if avg_tr > 0 else 0.0
        broke_up = _num(last.get("close")) > float(prior["high"].max())
        broke_down = _num(last.get("close")) < float(prior["low"].min())
        if (broke_up or broke_down) and volume_ratio >= 1.5 and atr_ratio >= 1.05:
            return MarketRegime(BREAKOUT_READY, 0.86, "closed_5m_breakout_volume_and_volatility")
        if volume_ratio >= 1.5 and atr_ratio >= 1.2:
            return MarketRegime(VOLATILITY_EXPANSION, 0.78, "volume_and_true_range_expansion")

    if df1 is not None and not df1.empty and {"close"}.issubset(df1.columns):
        recent = df1.tail(8)["close"]
        if len(recent) >= 4 and close > 0 and atr > 0:
            move = abs(float(recent.iloc[-1]) - float(recent.iloc[0]))
            if move >= atr * 0.35:
                return MarketRegime(FAST_PULLBACK, 0.72, "recent_1m_move_supports_fast_pullback")

    if ema7 > ema25 > ema99 and ema7_15 > ema25_15 > ema99_15:
        return MarketRegime(STRONG_TREND, 0.84, "5m_and_15m_ema_stack_up")
    if ema7 < ema25 < ema99 and ema7_15 < ema25_15 < ema99_15:
        return MarketRegime(STRONG_TREND, 0.84, "5m_and_15m_ema_stack_down")
    return MarketRegime(RANGE, 0.55, "ema_stack_mixed")


def _num(value: object) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
