from __future__ import annotations

import pandas as pd

from fee_slippage import estimate_rr_after_fee_slippage
from market_regime_detector import TREND_DOWN, TREND_UP
from models import RejectedSetup, TradeSetup
from strategy_protocol import StrategyCandidate, StrategyScanContext
from time_utils import ts_budapest

REQUIRED_INDICATOR_COLUMNS = {
    "close",
    "high",
    "low",
    "volume",
    "ema_7",
    "ema_25",
    "ema_99",
    "rsi_14",
    "atr_14",
    "macd_hist",
    "volume_ma_20",
}

STRATEGY_NAME = "pullback_ema25"
STRATEGY_VERSION = "2.0.0"


def _round_price(value: float) -> float:
    value = float(value)
    if value >= 1000:
        return round(value, 2)
    if value >= 100:
        return round(value, 3)
    if value >= 1:
        return round(value, 4)
    return round(value, 6)


def _last(df: pd.DataFrame) -> pd.Series:
    if df is None or df.empty:
        raise ValueError("Üres adatkeret")
    missing = REQUIRED_INDICATOR_COLUMNS.difference(df.columns)
    if missing:
        raise ValueError(f"Hiányzó indikátor oszlopok: {', '.join(sorted(missing))}")
    return df.iloc[-1]


def _recent_swing_low(df: pd.DataFrame, lookback: int = 20) -> float:
    return float(df.tail(lookback)["low"].min())


def _recent_swing_high(df: pd.DataFrame, lookback: int = 20) -> float:
    return float(df.tail(lookback)["high"].max())


def _volume_ok(row: pd.Series, min_ratio: float = 0.75) -> bool:
    volume_ma = float(row.get("volume_ma_20", 0) or 0)
    volume = float(row.get("volume", 0) or 0)
    if volume_ma <= 0:
        return False
    return volume >= volume_ma * min_ratio


def _long_trend_ok(row5: pd.Series, row15: pd.Series) -> bool:
    return (
        row15["ema_7"] > row15["ema_25"] > row15["ema_99"]
        and row5["ema_7"] > row5["ema_25"] > row5["ema_99"]
        and row5["close"] > row5["ema_99"]
    )


def _short_trend_ok(row5: pd.Series, row15: pd.Series) -> bool:
    return (
        row15["ema_7"] < row15["ema_25"] < row15["ema_99"]
        and row5["ema_7"] < row5["ema_25"] < row5["ema_99"]
        and row5["close"] < row5["ema_99"]
    )


def _long_rr(entry_low: float, entry_high: float, sl: float, tp2: float) -> float:
    entry_mid = (entry_low + entry_high) / 2.0
    risk = entry_mid - sl
    if risk <= 0:
        return 0.0
    return (tp2 - entry_mid) / risk


def _short_rr(entry_low: float, entry_high: float, sl: float, tp2: float) -> float:
    entry_mid = (entry_low + entry_high) / 2.0
    risk = sl - entry_mid
    if risk <= 0:
        return 0.0
    return (entry_mid - tp2) / risk


def long_pullback_setup(symbol: str, market: str, df5: pd.DataFrame, df15: pd.DataFrame):
    """Biztonságosabb LONG pullback setup keresése.

    Nem FOMO belépő: a belépő zóna az EMA25 körüli visszahúzás.
    """
    try:
        row5 = _last(df5)
        row15 = _last(df15)
    except Exception as exc:  # noqa: BLE001
        return RejectedSetup(symbol, market, f"ADAT_HIBA: {exc}", direction="LONG")

    close = float(row5["close"])
    ema25 = float(row5["ema_25"])
    atr14 = float(row5["atr_14"])
    rsi14 = float(row5["rsi_14"])
    macd_hist = float(row5["macd_hist"])

    if atr14 <= 0:
        return RejectedSetup(symbol, market, "ATR_HIBA: ATR nem pozitív", direction="LONG")

    if not _long_trend_ok(row5, row15):
        return RejectedSetup(symbol, market, "LONG_TREND_NEM_OK: 5m és 15m EMA trend nem egyezik", direction="LONG")

    if not (42 <= rsi14 <= 66):
        return RejectedSetup(symbol, market, f"LONG_RSI_NEM_OK: RSI={rsi14:.2f}, elvárt 42-66", direction="LONG")

    if macd_hist < 0:
        return RejectedSetup(symbol, market, f"LONG_MACD_NEM_OK: MACD histogram negatív {macd_hist:.6f}", direction="LONG")

    if not _volume_ok(row5):
        return RejectedSetup(symbol, market, "LONG_VOLUME_GYENGE: volume < 0.75 * volume_ma_20", direction="LONG")

    entry_low_raw = ema25 - 0.35 * atr14
    entry_high_raw = ema25 + 0.20 * atr14

    if close > entry_high_raw + 0.80 * atr14:
        return RejectedSetup(symbol, market, "LONG_FOMO_VESZELY: ár túl messze van az EMA25 pullback zónától", direction="LONG")

    if close < entry_low_raw - 1.20 * atr14:
        return RejectedSetup(symbol, market, "LONG_GYENGE_AR: ár túl mélyen van a pullback zónához képest", direction="LONG")

    swing_low = _recent_swing_low(df5, 20)
    sl_raw = min(swing_low, entry_low_raw - 0.90 * atr14)

    entry_low = _round_price(entry_low_raw)
    entry_high = _round_price(entry_high_raw)
    sl = _round_price(sl_raw)
    entry_mid = (entry_low + entry_high) / 2.0
    risk = entry_mid - sl
    if risk <= 0:
        return RejectedSetup(symbol, market, "LONG_SL_HIBA: SL nem az entry alatt van", direction="LONG")

    tp1 = _round_price(entry_mid + risk)
    tp2 = _round_price(entry_mid + 2.0 * risk)
    rr = round(_long_rr(entry_low, entry_high, sl, tp2), 2)

    return TradeSetup(
        symbol=symbol,
        market=market,  # type: ignore[arg-type]
        direction="LONG",
        trend="Emelkedő trend: 5m és 15m EMA7 > EMA25 > EMA99",
        entry_low=entry_low,
        entry_high=entry_high,
        tp1=tp1,
        tp2=tp2,
        sl=sl,
        rr=rr,
        reason=(
            "Pullback LONG: trend egyezik, RSI kontrollált, MACD pozitív, "
            "belépő csak EMA25 körüli limit zónában."
        ),
        invalidation="5m zárás EMA99 alatt vagy 15m trend törése; SL érintése után setup érvénytelen.",
    )


def short_pullback_setup(symbol: str, market: str, df5: pd.DataFrame, df15: pd.DataFrame):
    """Biztonságosabb SHORT pullback setup futures piacon."""
    try:
        row5 = _last(df5)
        row15 = _last(df15)
    except Exception as exc:  # noqa: BLE001
        return RejectedSetup(symbol, market, f"ADAT_HIBA: {exc}", direction="SHORT")

    close = float(row5["close"])
    ema25 = float(row5["ema_25"])
    atr14 = float(row5["atr_14"])
    rsi14 = float(row5["rsi_14"])
    macd_hist = float(row5["macd_hist"])

    if atr14 <= 0:
        return RejectedSetup(symbol, market, "ATR_HIBA: ATR nem pozitív", direction="SHORT")

    if not _short_trend_ok(row5, row15):
        return RejectedSetup(symbol, market, "SHORT_TREND_NEM_OK: 5m és 15m EMA trend nem egyezik", direction="SHORT")

    if not (34 <= rsi14 <= 58):
        return RejectedSetup(symbol, market, f"SHORT_RSI_NEM_OK: RSI={rsi14:.2f}, elvárt 34-58", direction="SHORT")

    if macd_hist > 0:
        return RejectedSetup(symbol, market, f"SHORT_MACD_NEM_OK: MACD histogram pozitív {macd_hist:.6f}", direction="SHORT")

    if not _volume_ok(row5):
        return RejectedSetup(symbol, market, "SHORT_VOLUME_GYENGE: volume < 0.75 * volume_ma_20", direction="SHORT")

    entry_low_raw = ema25 - 0.20 * atr14
    entry_high_raw = ema25 + 0.35 * atr14

    if close < entry_low_raw - 0.80 * atr14:
        return RejectedSetup(symbol, market, "SHORT_FOMO_VESZELY: ár túl messze van az EMA25 pullback zónától", direction="SHORT")

    if close > entry_high_raw + 1.20 * atr14:
        return RejectedSetup(symbol, market, "SHORT_GYENGE_AR: ár túl magasan van a short pullback zónához képest", direction="SHORT")

    swing_high = _recent_swing_high(df5, 20)
    sl_raw = max(swing_high, entry_high_raw + 0.90 * atr14)

    entry_low = _round_price(entry_low_raw)
    entry_high = _round_price(entry_high_raw)
    sl = _round_price(sl_raw)
    entry_mid = (entry_low + entry_high) / 2.0
    risk = sl - entry_mid
    if risk <= 0:
        return RejectedSetup(symbol, market, "SHORT_SL_HIBA: SL nem az entry felett van", direction="SHORT")

    tp1 = _round_price(entry_mid - risk)
    tp2 = _round_price(entry_mid - 2.0 * risk)
    rr = round(_short_rr(entry_low, entry_high, sl, tp2), 2)

    return TradeSetup(
        symbol=symbol,
        market=market,  # type: ignore[arg-type]
        direction="SHORT",
        trend="Csökkenő trend: 5m és 15m EMA7 < EMA25 < EMA99",
        entry_low=entry_low,
        entry_high=entry_high,
        tp1=tp1,
        tp2=tp2,
        sl=sl,
        rr=rr,
        reason=(
            "Pullback SHORT: trend egyezik, RSI kontrollált, MACD negatív, "
            "belépő csak EMA25 körüli limit zónában."
        ),
        invalidation="5m zárás EMA99 felett vagy 15m trend törése; SL érintése után setup érvénytelen.",
    )


class PullbackEma25Strategy:
    name = STRATEGY_NAME
    version = STRATEGY_VERSION
    allowed_regimes = (TREND_UP, TREND_DOWN)
    markets = ("SPOT", "FUTURES")

    def scan(self, context: StrategyScanContext) -> list[StrategyCandidate]:
        df5 = context.data.get("5m")
        df15 = context.data.get("15m")
        if df5 is None or df15 is None:
            return []

        raw: list[TradeSetup | RejectedSetup] = []
        if context.market_regime == TREND_UP:
            raw.append(long_pullback_setup(context.symbol, context.market, df5, df15))
        if context.market == "FUTURES" and context.market_regime == TREND_DOWN:
            raw.append(short_pullback_setup(context.symbol, context.market, df5, df15))

        return [_to_candidate(setup, context) for setup in raw if isinstance(setup, TradeSetup)]


def _to_candidate(setup: TradeSetup, context: StrategyScanContext) -> StrategyCandidate:
    estimate = estimate_rr_after_fee_slippage(setup)
    entry = setup.entry_mid()
    risk_per_unit = entry - setup.sl if setup.direction == "LONG" else setup.sl - entry
    risk_usdc = max(0.0, context.equity_usdc * 0.01 if risk_per_unit > 0 else 0.0)
    return StrategyCandidate(
        strategy_name=STRATEGY_NAME,
        strategy_version=STRATEGY_VERSION,
        symbol=setup.symbol,
        market=setup.market,
        side=setup.direction,
        entry=entry,
        sl=setup.sl,
        tp1=setup.tp1,
        tp2=setup.tp2,
        rr_raw=setup.rr,
        rr_after_fee_slippage=estimate.rr_after_fee_slippage,
        confidence=72.0 + min(18.0, estimate.rr_after_fee_slippage * 4.0),
        risk_usdc=round(risk_usdc, 4),
        invalidation=setup.invalidation,
        max_duration_seconds=86400,
        next_check_at=ts_budapest(),
        next_check_condition="Recheck on next closed 5m candle or if price touches entry/SL/TP zone.",
        market_regime=context.market_regime,
        setup=setup,
        metadata={"timeframe_primary": setup.timeframe_primary, "timeframe_context": setup.timeframe_context},
    )
