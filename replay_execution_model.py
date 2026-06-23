from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import pandas as pd

from fee_slippage import estimate_rr_after_fee_slippage
from historical_data_schema import AMBIGUOUS_INTRABAR_EXIT
from models import PositionSize, TradeSetup


@dataclass(frozen=True)
class ReplayFillResult:
    status: str
    reason: str
    events: list[dict[str, Any]]
    realized_pnl_usdc: float = 0.0
    realized_r: float | None = None
    fee_total_usdc: float = 0.0
    slippage_total_usdc: float = 0.0
    duration_seconds: float = 0.0
    ambiguous_intrabar_exit: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ReplayExecutionModel:
    maker_fee_rate: float = 0.0004
    taker_fee_rate: float = 0.0004
    spread_rate: float = 0.0002
    slippage_rate: float = 0.0002
    stop_slippage_rate: float = 0.0005
    pending_timeout_candles: int = 3
    conservative_intrabar: bool = True

    def execute(self, setup: TradeSetup, size: PositionSize, future_candles: pd.DataFrame) -> ReplayFillResult:
        if future_candles.empty:
            return ReplayFillResult("EXPIRED", "HISTORICAL_DATA_MISSING", [])
        entry = float(size.entry_mid)
        fill_index = None
        fill_row = None
        for idx, row in future_candles.head(self.pending_timeout_candles).iterrows():
            if self._touches(row, entry):
                fill_index = idx
                fill_row = row
                break
        if fill_row is None:
            return ReplayFillResult("EXPIRED", "PENDING_TIMEOUT", [{"event_type": "PAPER_ORDER_EXPIRED", "reason": "PENDING_TIMEOUT", **self._base(setup, size)}])
        fee_estimate = estimate_rr_after_fee_slippage(
            setup,
            fee_rate=self.taker_fee_rate,
            spread_rate=self.spread_rate,
            slippage_buffer_rate=self.slippage_rate,
            quantity=size.qty,
        )
        events = [
            {"event_type": "PAPER_ORDER_PLACED", **self._base(setup, size), "estimated_fee_usdc": fee_estimate.estimated_fee_usdc, "estimated_slippage_usdc": fee_estimate.estimated_slippage_usdc},
            {"event_type": "PAPER_ORDER_FILLED", **self._base(setup, size), "position_id": f"REPLAY-{setup.symbol}-{fill_index}"},
        ]
        for _, row in future_candles.loc[fill_index:].iterrows():
            high = float(row["high"])
            low = float(row["low"])
            hit_sl = low <= setup.sl if setup.direction == "LONG" else high >= setup.sl
            hit_tp = high >= setup.tp2 if setup.direction == "LONG" else low <= setup.tp2
            ambiguous = bool(hit_sl and hit_tp)
            if ambiguous or hit_sl:
                exit_price = self._stop_price(setup)
                pnl = self._pnl(setup, entry, exit_price, size.qty)
                fee = fee_estimate.estimated_fee_usdc
                net = pnl - fee
                result = self._closed_result(setup, size, row, net, fee, fee_estimate.estimated_slippage_usdc, "SL_CONSERVATIVE" if ambiguous else "SL", ambiguous)
                events.append(result)
                return ReplayFillResult("CLOSED", AMBIGUOUS_INTRABAR_EXIT if ambiguous else "SL", events, net, net / size.risk_usdc if size.risk_usdc else None, fee, fee_estimate.estimated_slippage_usdc, ambiguous_intrabar_exit=ambiguous)
            if hit_tp:
                exit_price = setup.tp2
                pnl = self._pnl(setup, entry, exit_price, size.qty)
                fee = fee_estimate.estimated_fee_usdc
                net = pnl - fee
                result = self._closed_result(setup, size, row, net, fee, fee_estimate.estimated_slippage_usdc, "TP2_FINAL", False)
                events.append(result)
                return ReplayFillResult("CLOSED", "TP2_FINAL", events, net, net / size.risk_usdc if size.risk_usdc else None, fee, fee_estimate.estimated_slippage_usdc)
        return ReplayFillResult("OPEN", "END_OF_REPLAY", events)

    @staticmethod
    def _touches(row: pd.Series, price: float) -> bool:
        return float(row["low"]) <= price <= float(row["high"])

    def _stop_price(self, setup: TradeSetup) -> float:
        if setup.direction == "LONG":
            return setup.sl * (1 - self.stop_slippage_rate)
        return setup.sl * (1 + self.stop_slippage_rate)

    @staticmethod
    def _pnl(setup: TradeSetup, entry: float, exit_price: float, qty: float) -> float:
        if setup.direction == "LONG":
            return (exit_price - entry) * qty
        return (entry - exit_price) * qty

    @staticmethod
    def _base(setup: TradeSetup, size: PositionSize) -> dict[str, Any]:
        return {
            "symbol": setup.symbol,
            "market": setup.market,
            "direction": setup.direction,
            "strategy": setup.strategy,
            "order_id": f"REPLAY-ORDER-{setup.symbol}-{setup.strategy}",
            "entry": size.entry_mid,
            "qty": size.qty,
            "notional": size.notional,
            "planned_risk_usdc": size.risk_usdc,
        }

    def _closed_result(self, setup: TradeSetup, size: PositionSize, row: pd.Series, pnl: float, fee: float, slippage: float, reason: str, ambiguous: bool) -> dict[str, Any]:
        return {
            "event_type": "PAPER_POSITION_CLOSED",
            **self._base(setup, size),
            "position_id": f"REPLAY-POS-{setup.symbol}-{setup.strategy}",
            "source_order_id": f"REPLAY-ORDER-{setup.symbol}-{setup.strategy}",
            "realized_pnl_usdc": round(pnl, 6),
            "planned_risk_usdc": size.risk_usdc,
            "risk_deviation_pct": 0.0,
            "estimated_fee_usdc": round(fee, 6),
            "estimated_slippage_usdc": round(slippage, 6),
            "exit_reason": reason,
            "closed_at": str(row["timestamp"]),
            "ambiguous_intrabar_exit": ambiguous,
            "warning": AMBIGUOUS_INTRABAR_EXIT if ambiguous else "",
        }
