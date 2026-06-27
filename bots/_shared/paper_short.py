from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

import paper_broker as pb
from fee_slippage import estimate_rr_after_fee_slippage
from models import PaperOrder, PositionSize, TradeSetup
from paper_state_store import PaperStateWriteFailed
from time_utils import iso_utc


class PaperShortEnabledBroker(pb.PaperBroker):
    """Paper-only SPOT SHORT broker.

    This never borrows assets and never sends a Binance order. It only stores a
    synthetic short in the dedicated paper state.
    """

    def place_order_from_setup(self, setup: TradeSetup, size: PositionSize) -> tuple[bool, str, PaperOrder | None]:
        if not self._strategy_enabled(setup.strategy):
            return False, "STRATEGY_DISABLED_ORDER_BLOCKED", None
        if self.enablement_snapshot_id and setup.enablement_snapshot_id != self.enablement_snapshot_id:
            return False, "STRATEGY_DISABLED_ORDER_BLOCKED", None
        if self.enablement_snapshot_id and not setup.strategy_enabled_at_creation:
            return False, "STRATEGY_DISABLED_ORDER_BLOCKED", None
        if not (setup.market == "SPOT" and setup.direction == "SHORT"):
            return super().place_order_from_setup(setup, size)

        ok, reason = self.can_open_new()
        if not ok:
            return False, reason, None
        if self._has_duplicate(setup):
            return False, "DUPLICATE: same symbol/market/direction already pending/open", None

        quick_scalp_meta = self._quick_scalp_governor_meta(setup, size)
        breakout_meta = self._breakout_governor_meta(setup, size)
        if quick_scalp_meta["is_quick_scalp"]:
            if quick_scalp_meta["quick_scalp_open_count_before"] > 0 or quick_scalp_meta["quick_scalp_pending_count_before"] > 0:
                return False, "QUICK_SCALP_MAX_OPEN_REACHED", None
        if breakout_meta["is_breakout"]:
            if breakout_meta["breakout_open_count_before"] > 0 or breakout_meta["breakout_pending_count_before"] > 0:
                return False, "BREAKOUT_MAX_OPEN_REACHED", None
            if breakout_meta["notional_cap_applied"]:
                size = self._apply_notional_cap(size, breakout_meta["max_notional_usdc"])

        if quick_scalp_meta["is_quick_scalp"]:
            size, quick_scalp_meta = self._enforce_quick_scalp_commit_cap(setup, size, quick_scalp_meta)

        rr_estimate = estimate_rr_after_fee_slippage(
            setup,
            fee_rate=self.fee_rate,
            spread_rate=0.0,
            slippage_buffer_rate=self.slippage_rate * 2.0,
            quantity=size.qty,
        )
        if quick_scalp_meta["is_quick_scalp"]:
            quick_scalp_meta["max_loss_after_fee_slippage"] = round(
                size.risk_usdc + rr_estimate.estimated_fee_usdc + rr_estimate.estimated_slippage_usdc,
                6,
            )
            if quick_scalp_meta["max_loss_after_fee_slippage"] > self.total_equity_usdc * pb.QUICK_SCALP_MAX_RISK_PCT / 100.0:
                return False, "QUICK_SCALP_RISK_AFTER_COST_TOO_HIGH", None
            if rr_estimate.rr_after_fee_slippage < 2.0:
                return False, "QUICK_SCALP_RR_AFTER_FEE_TOO_LOW", None
        if breakout_meta["is_breakout"]:
            breakout_meta["max_loss_after_fee_slippage"] = round(
                size.risk_usdc + rr_estimate.estimated_fee_usdc + rr_estimate.estimated_slippage_usdc,
                6,
            )
            if breakout_meta["max_loss_after_fee_slippage"] > self.total_equity_usdc * pb.BREAKOUT_MAX_RISK_PCT / 100.0:
                return False, "BREAKOUT_RISK_TOO_HIGH", None
        if rr_estimate.rr_after_fee_slippage < 2.0:
            return False, "RR_AFTER_FEE_SLIPPAGE_TOO_LOW", None

        now = iso_utc()
        order = PaperOrder(
            order_id=f"PO-{uuid4().hex[:10]}",
            symbol=setup.symbol,
            market="SPOT",
            direction="SHORT",
            status="PENDING",
            created_at=now,
            updated_at=now,
            entry=size.entry_mid,
            entry_low=setup.entry_low,
            entry_high=setup.entry_high,
            tp1=setup.tp1,
            tp2=setup.tp2,
            sl=setup.sl,
            qty=size.qty,
            notional=size.notional,
            margin_usdc=size.margin_usdc,
            risk_usdc=size.risk_usdc,
            leverage=1.0,
            rr=setup.rr,
            planned_risk_usdc=size.risk_usdc,
            estimated_fee_usdc=rr_estimate.estimated_fee_usdc,
            estimated_slippage_usdc=rr_estimate.estimated_slippage_usdc,
            rr_raw=setup.rr,
            rr_after_fee_slippage=rr_estimate.rr_after_fee_slippage,
            strategy=setup.strategy,
            reason=f"{setup.reason} | SYNTHETIC_PAPER_SPOT_SHORT",
            invalidation=setup.invalidation,
            quick_scalp_open_count_before=quick_scalp_meta["quick_scalp_open_count_before"],
            quick_scalp_pending_count_before=quick_scalp_meta["quick_scalp_pending_count_before"],
            max_quick_scalp_positions=quick_scalp_meta["max_quick_scalp_positions"],
            max_notional_usdc=quick_scalp_meta["max_notional_usdc"],
            notional_cap_applied=quick_scalp_meta["notional_cap_applied"],
            max_loss_after_fee_slippage=quick_scalp_meta["max_loss_after_fee_slippage"],
            equity_at_entry=quick_scalp_meta["equity_at_entry"],
            calculated_notional_before_cap=quick_scalp_meta["calculated_notional_before_cap"],
            final_notional_usdc=quick_scalp_meta["final_notional_usdc"],
            qty_after_cap=quick_scalp_meta["qty_after_cap"],
        )
        if breakout_meta["is_breakout"]:
            order.max_notional_usdc = breakout_meta["max_notional_usdc"]
            order.notional_cap_applied = breakout_meta["notional_cap_applied"]
            order.max_loss_after_fee_slippage = breakout_meta["max_loss_after_fee_slippage"]
            order.equity_at_entry = breakout_meta["equity_at_entry"]
            order.max_quick_scalp_positions = breakout_meta["max_breakout_positions"]

        previous_state = self.state
        next_state = deepcopy(previous_state)
        payload = order.to_dict()
        payload["synthetic_spot_short"] = True
        payload["real_borrow"] = False
        payload["real_order"] = False
        next_state["pending_orders"].append(payload)
        event_payload = self._event_to_state(next_state, "PAPER_ORDER_PLACED", payload.copy())
        try:
            self._commit_state(next_state)
        except PaperStateWriteFailed:
            self.state = previous_state
            self.state_write_blocked = True
            self.state_write_block_reason = "PAPER_STATE_WRITE_FAILED"
            print("STATE_WRITE_BLOCKED reason=PAPER_STATE_WRITE_FAILED")
            return False, "PAPER_STATE_WRITE_FAILED", None
        if self.logger:
            self.logger.log_paper_event("PAPER_ORDER_PLACED", event_payload)
        return True, "OK", order
