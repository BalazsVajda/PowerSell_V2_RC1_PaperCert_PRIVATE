from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

from fee_slippage import estimate_rr_after_fee_slippage
from market_regime_detector import (
    BREAKOUT_READY,
    CHOPPY,
    FAST_PULLBACK,
    RANGE,
    RANGE_LOW_VOLATILITY,
    STRONG_TREND,
    TREND_DOWN,
    TREND_UP,
    VOLATILITY_EXPANSION,
)
from models import RejectedSetup, TradeSetup
from strategy_protocol import StrategyCandidate, StrategyScanContext
from time_utils import ts_budapest


class DedicatedBotStrategy:
    """One strategy + one market + one direction.

    The opposite direction is never evaluated by this adapter.
    """

    def __init__(self, spec: Any):
        self.spec = spec
        self.name = spec.strategy
        self.version = "dedicated-paper-v1"
        self.markets = (spec.market,)
        if spec.strategy == "pullback_ema25":
            self.allowed_regimes = (TREND_UP,) if spec.side == "LONG" else (TREND_DOWN,)
        elif spec.strategy == "quick_scalp_pullback":
            self.allowed_regimes = (FAST_PULLBACK, STRONG_TREND)
        elif spec.strategy == "breakout_momentum":
            self.allowed_regimes = (BREAKOUT_READY, VOLATILITY_EXPANSION, STRONG_TREND)
        else:
            raise ValueError(f"UNKNOWN_DEDICATED_STRATEGY: {spec.strategy}")
        self.last_decision = None
        self.last_decisions = []

    def scan(self, context: StrategyScanContext) -> list[StrategyCandidate]:
        self.last_decision = None
        self.last_decisions = []
        if context.market != self.spec.market:
            return []
        if self.spec.strategy == "pullback_ema25":
            return self._scan_pullback(context)
        if self.spec.strategy == "quick_scalp_pullback":
            return self._scan_quick_scalp(context)
        if self.spec.strategy == "breakout_momentum":
            return self._scan_breakout(context)
        return []

    def _metadata(self, existing: dict[str, Any] | None = None) -> dict[str, Any]:
        return {
            **(existing or {}),
            "bot_id": self.spec.bot_id,
            "dedicated_strategy": self.spec.strategy,
            "dedicated_market": self.spec.market,
            "dedicated_side": self.spec.side,
            "opposite_side_evaluated": False,
            "paper_only": True,
            "live_blocked": True,
            "synthetic_spot_short": bool(self.spec.allow_paper_spot_short),
        }

    def _scan_pullback(self, context: StrategyScanContext) -> list[StrategyCandidate]:
        from strategy_pullback import _to_candidate, long_pullback_setup, short_pullback_setup

        df5 = context.data.get("5m")
        df15 = context.data.get("15m")
        if df5 is None or df15 is None:
            return []
        if self.spec.side == "LONG":
            outcome = long_pullback_setup(context.symbol, context.market, df5, df15)
        else:
            outcome = short_pullback_setup(context.symbol, context.market, df5, df15)

        if isinstance(outcome, RejectedSetup):
            self.last_decisions = [SimpleNamespace(rejected=outcome, metadata=self._metadata(outcome.metadata))]
            return []
        candidate = _to_candidate(outcome, context)
        return [replace(candidate, metadata=self._metadata(candidate.metadata))]

    def _scan_quick_scalp(self, context: StrategyScanContext) -> list[StrategyCandidate]:
        from quick_scalp_strategy import quick_scalp_position_size

        decision = self._forced_quick_decision(context)
        self.last_decision = decision
        if decision.setup is None:
            return []
        size = quick_scalp_position_size(
            decision.setup,
            equity_usdc=context.equity_usdc,
            max_risk_pct=1.4,
        )
        candidate = StrategyCandidate(
            strategy_name="quick_scalp_pullback",
            strategy_version="dedicated-paper-v1",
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
            next_check_condition="Recheck next closed 1m candle; invalidate on stale setup or timeout.",
            market_regime=context.market_regime,
            setup=decision.setup,
            metadata=self._metadata(decision.gate),
        )
        return [candidate]

    def _forced_quick_decision(self, context: StrategyScanContext):
        from quick_scalp_strategy import (
            QuickScalpDecision,
            _active_regimes,
            _long_candidate,
            _quick_indicators,
            _reject,
            _retest_confirmed,
            _short_candidate,
            _trend_direction,
        )

        warnings: list[str] = []
        df5 = context.data.get("5m")
        df1 = context.data.get("1m")
        df3 = context.data.get("3m")
        df15 = context.data.get("15m")
        if df5 is None or df1 is None:
            return _reject(context.symbol, context.market, self.spec.side, "QUICK_SCALP_DATA_ERROR: missing 1m/5m")
        try:
            df5i = _quick_indicators(df5)
            df1i = _quick_indicators(df1)
            df15i = _quick_indicators(df15 if df15 is not None and not df15.empty else df5)
            df3i = _quick_indicators(df3) if df3 is not None and not df3.empty else None
        except Exception as exc:
            return _reject(context.symbol, context.market, self.spec.side, f"QUICK_SCALP_DATA_ERROR: {exc}")
        if df5i.empty or df1i.empty or df15i.empty:
            return _reject(context.symbol, context.market, self.spec.side, "QUICK_SCALP_DATA_ERROR: insufficient_indicator_history")
        if df3i is None:
            warnings.append("QUICK_SCALP_3M_DATA_MISSING")

        row15 = df15i.iloc[-1]
        row5 = df5i.iloc[-1]
        row1 = df1i.iloc[-1]
        regimes = _active_regimes(context.market_regime)
        allowed = {FAST_PULLBACK, STRONG_TREND}
        blocked = {RANGE, CHOPPY, RANGE_LOW_VOLATILITY}
        trend_15m = _trend_direction(float(row15["ema_25"]), float(row15["ema_99"]))
        trend_5m = _trend_direction(float(row5["ema_9"]), float(row5["ema_21"]))
        expected_trend = "UP" if self.spec.side == "LONG" else "DOWN"
        atr_1m = float(row1["atr_14"])
        ema21_1m = float(row1["ema_21"])
        close_1m = float(row1["close"])
        distance = abs(close_1m - ema21_1m) / atr_1m if atr_1m > 0 else 999.0
        retest_confirmed = _retest_confirmed(df1i, expected_trend)
        gate = self._metadata(
            {
                "market_regime": context.market_regime,
                "active_market_regimes": sorted(regimes),
                "trend_15m": trend_15m,
                "trend_5m": trend_5m,
                "required_trend": expected_trend,
                "distance_from_ema21_atr": round(distance, 8),
                "retest_confirmed": bool(retest_confirmed),
                "gate_result": "FAIL",
                "reject_reason": "",
                "final_action": "REJECT",
                "side": self.spec.side,
            }
        )

        reason = ""
        if regimes.intersection(blocked) and regimes.intersection(allowed):
            reason = "QUICK_SCALP_REGIME_CONFLICT"
        elif not regimes.intersection(allowed) or regimes.intersection(blocked):
            reason = "QUICK_SCALP_REGIME_NOT_OK"
        elif trend_15m != expected_trend:
            reason = f"QUICK_SCALP_15M_{self.spec.side}_TREND_NOT_OK"
        elif trend_5m != expected_trend:
            reason = f"QUICK_SCALP_5M_{self.spec.side}_TREND_NOT_OK"
        elif distance > 0.35:
            reason = "QUICK_SCALP_TOO_EXTENDED"
        elif not retest_confirmed:
            reason = "QUICK_SCALP_NO_CONFIRMED_RETEST"

        if reason:
            gate["reject_reason"] = reason
            return _reject(context.symbol, context.market, self.spec.side, reason, warnings=warnings, gate=gate)

        gate["gate_result"] = "PASS"
        gate["final_action"] = "CANDIDATE"
        if self.spec.side == "LONG":
            return _long_candidate(context.symbol, context.market, df1i, row1, warnings, gate)
        return _short_candidate(context.symbol, context.market, df1i, row1, warnings, gate)

    def _scan_breakout(self, context: StrategyScanContext) -> list[StrategyCandidate]:
        from breakout_momentum_strategy import BreakoutDecision, evaluate_breakout_momentum

        df15 = context.data.get("15m")
        df5 = context.data.get("5m")
        trigger = context.data.get("1m")
        if trigger is None:
            trigger = context.data.get("3m")
        if df15 is None or df5 is None:
            return []

        evaluation_market = "FUTURES" if self.spec.allow_paper_spot_short else context.market
        decision = evaluate_breakout_momentum(
            context.symbol,
            evaluation_market,
            self.spec.side,
            df15,
            df5,
            trigger,
            market_regime=context.market_regime,
            equity_usdc=context.equity_usdc,
        )
        if decision.candidate is not None and self.spec.allow_paper_spot_short:
            setup = decision.candidate.setup
            if setup is not None:
                setup = replace(setup, market="SPOT")
            candidate = replace(
                decision.candidate,
                market="SPOT",
                setup=setup,
                metadata=self._metadata(decision.candidate.metadata),
            )
            decision = BreakoutDecision(candidate, decision.reject, decision.reason, decision.metadata)
        elif decision.candidate is not None:
            decision = BreakoutDecision(
                replace(decision.candidate, metadata=self._metadata(decision.candidate.metadata)),
                decision.reject,
                decision.reason,
                decision.metadata,
            )

        self.last_decisions = [
            SimpleNamespace(
                rejected=decision.reject,
                metadata=self._metadata(decision.metadata or {}),
            )
        ]
        if decision.candidate is None:
            return []
        return [decision.candidate]
