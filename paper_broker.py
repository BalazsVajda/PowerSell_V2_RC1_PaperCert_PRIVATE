from __future__ import annotations

import os
from copy import deepcopy
from pathlib import Path
from typing import Any
from uuid import uuid4

import pandas as pd

from fee_slippage import estimate_rr_after_fee_slippage
from models import PaperOrder, PaperPosition, PositionSize, TradeSetup
from portfolio_symbol_governor import PortfolioSymbolGovernor
from paper_state_store import PaperStateSourceMismatch, PaperStateStore, PaperStateWriteFailed, default_paper_state
from time_utils import iso_utc, today_budapest, ts_budapest
from trade_logger import TradeLogger

QUICK_SCALP_STRATEGY = "quick_scalp_pullback"
BREAKOUT_STRATEGY = "breakout_momentum"
MAX_QUICK_SCALP_POSITIONS = 1
QUICK_SCALP_MAX_NOTIONAL_PCT = 0.20
QUICK_SCALP_MAX_RISK_PCT = 0.25
MAX_BREAKOUT_POSITIONS = 1
BREAKOUT_MAX_NOTIONAL_PCT = 0.20
BREAKOUT_MAX_RISK_PCT = 0.25


class PaperBroker:
    """Egyszerű, konzervatív paper trade motor.

    Nincs Binance API kulcs, nincs éles order. Limit zónás setupból PENDING paper order készül.
    Egy gyertyán belüli bizonytalan sorrendnél a rendszer mindig konzervatívabb eredményt választ.
    """

    def __init__(
        self,
        state_path: str | Path,
        total_equity_usdc: float = 700.0,
        max_daily_loss_usdc: float = 21.0,
        max_active_positions: int = 2,
        fee_rate: float = 0.0004,
        slippage_rate: float = 0.0002,
        logger: TradeLogger | None = None,
        log_dir: str | Path | None = None,
        project_root: str | Path | None = None,
        runtime_lock_required: bool = False,
        lock_owner_pid: int | None = None,
        quick_scalp_pending_ttl_seconds: int = 900,
        normal_pending_ttl_seconds: int = 86400,
        market_data_source: str = "UNKNOWN",
        enforce_market_data_source: bool = False,
        enabled_strategy_names: set[str] | None = None,
        enablement_snapshot_id: str = "",
    ):
        self.state_path = Path(state_path)
        self.total_equity_usdc = float(total_equity_usdc)
        self.max_daily_loss_usdc = float(max_daily_loss_usdc)
        self.max_active_positions = int(max_active_positions)
        self.fee_rate = float(fee_rate)
        self.slippage_rate = float(slippage_rate)
        self.logger = logger
        self.lock_owner_pid = lock_owner_pid
        self.state_write_blocked = False
        self.state_write_block_reason = ""
        self.enabled_strategy_names = set(enabled_strategy_names) if enabled_strategy_names is not None else None
        self.enablement_snapshot_id = str(enablement_snapshot_id or "")
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.store = PaperStateStore(
            self.state_path,
            total_equity_usdc=self.total_equity_usdc,
            log_dir=log_dir,
            project_root=project_root,
            runtime_lock_required=runtime_lock_required,
            run_id=logger.run_id if logger else "",
            max_daily_loss_usdc=self.max_daily_loss_usdc,
            quick_scalp_pending_ttl_seconds=quick_scalp_pending_ttl_seconds,
            normal_pending_ttl_seconds=normal_pending_ttl_seconds,
            market_data_source=market_data_source,
            enforce_market_data_source=enforce_market_data_source,
        )
        try:
            self.state, self.recovery = self.store.load_recover()
        except PaperStateSourceMismatch as exc:
            self.state = self.store.new_state()
            self.recovery = self.store._recovery("SOURCE_MISMATCH", self.state)
            self.state_write_blocked = True
            self.state_write_block_reason = "PAPER_STATE_SOURCE_MISMATCH"
            print(f"PAPER_STATE_SOURCE_MISMATCH: {exc}")
            return
        print(self.recovery.to_console())
        if self.enabled_strategy_names is not None:
            self._recover_disabled_strategy_state()
        if self.recovery.source == "EMPTY":
            self._save(changed=False)

    def reset(self, *, archive: bool = True) -> None:
        if archive:
            self.store.archive_current()
        previous_state = self.state
        next_state = self._default_state()
        next_state["state_stream_id"] = previous_state.get("state_stream_id", next_state.get("state_stream_id"))
        next_state["daily_pnl_usdc"] = previous_state.get("daily_pnl_usdc", 0.0)
        next_state["daily_pnl_date"] = previous_state.get("daily_pnl_date", today_budapest())
        event_payload = self._event_to_state(next_state, "PAPER_RESET", {"paper_equity_usdc": self.total_equity_usdc})
        try:
            self._commit_state(next_state)
        except PaperStateWriteFailed:
            self.state = previous_state
            self.state_write_blocked = True
            self.state_write_block_reason = "PAPER_STATE_WRITE_FAILED"
            print("STATE_WRITE_BLOCKED reason=PAPER_STATE_WRITE_FAILED")
            return
        if self.logger:
            self.logger.log_paper_event("PAPER_RESET", event_payload)

    def summary(self) -> dict[str, Any]:
        realized = float(self.state.get("realized_pnl_usdc", 0.0))
        return {
            "initial_equity_usdc": self.state.get("initial_equity_usdc", self.total_equity_usdc),
            "equity_usdc": round(float(self.state.get("paper_equity_usdc", self.total_equity_usdc + realized)), 4),
            "realized_pnl_usdc": round(realized, 4),
            "realized_today_usdc": round(self.realized_today(), 4),
            "daily_pnl_usdc": round(float(self.state.get("daily_pnl_usdc", self.realized_today())), 4),
            "daily_pnl_date": self.state.get("daily_pnl_date", today_budapest()),
            "pending_orders": len(self.state.get("pending_orders", [])),
            "open_positions": len(self.state.get("open_positions", [])),
            "closed_trades": len(self.state.get("closed_trades", [])),
        }

    def realized_today(self) -> float:
        if str(self.state.get("daily_pnl_date", "")) == today_budapest():
            return float(self.state.get("daily_pnl_usdc", 0.0) or 0.0)
        return 0.0

    def can_open_new(self) -> tuple[bool, str]:
        if self.state_write_blocked:
            return False, self.state_write_block_reason or "PAPER_STATE_WRITE_FAILED"
        daily_pnl = self.realized_today()
        if daily_pnl <= -self.max_daily_loss_usdc:
            return False, f"PAPER_NAPI_STOP: mai realizalt PnL {daily_pnl:.2f} <= -{self.max_daily_loss_usdc:.2f} USDC"
        active = len(self.state.get("pending_orders", [])) + len(self.state.get("open_positions", []))
        if active >= self.max_active_positions:
            return False, f"MAX_ACTIVE_LIMIT: pending+open={active}, limit={self.max_active_positions}"
        return True, "OK"

    def place_order_from_setup(self, setup: TradeSetup, size: PositionSize) -> tuple[bool, str, PaperOrder | None]:
        if not self._strategy_enabled(setup.strategy):
            return False, "STRATEGY_DISABLED_ORDER_BLOCKED", None
        if self.enablement_snapshot_id and setup.enablement_snapshot_id != self.enablement_snapshot_id:
            return False, "STRATEGY_DISABLED_ORDER_BLOCKED", None
        if self.enablement_snapshot_id and not setup.strategy_enabled_at_creation:
            return False, "STRATEGY_DISABLED_ORDER_BLOCKED", None
        if os.getenv("POWERSELL_PORTFOLIO_SYMBOL_GOVERNOR", "").strip().lower() in {"1", "true", "yes", "on"}:
            allowed, governor_reason, governor_meta = PortfolioSymbolGovernor().check_order(
                self.state,
                setup,
            )
            if not allowed:
                if self.logger:
                    self.logger.log_paper_event(
                        "PORTFOLIO_SYMBOL_GOVERNOR_BLOCK",
                        {
                            "event_type": "PORTFOLIO_SYMBOL_GOVERNOR_BLOCK",
                            "symbol": setup.symbol,
                            "market": setup.market,
                            "direction": setup.direction,
                            "strategy": setup.strategy,
                            "reason": governor_reason,
                            "metadata": governor_meta,
                        },
                    )
                return False, governor_reason, None
        if setup.market == "SPOT" and setup.direction == "SHORT":
            return False, "SPOT_SHORT_TILOS", None
        ok, reason = self.can_open_new()
        if not ok:
            return False, reason, None
        if self._has_duplicate(setup):
            return False, "DUPLICATE: ugyanarra a symbol/market/direction setupra már van pending/open paper pozíció", None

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
            quick_scalp_meta["max_loss_after_fee_slippage"] = round(size.risk_usdc + rr_estimate.estimated_fee_usdc + rr_estimate.estimated_slippage_usdc, 6)
            if quick_scalp_meta["max_loss_after_fee_slippage"] > self.total_equity_usdc * QUICK_SCALP_MAX_RISK_PCT / 100.0:
                return False, "QUICK_SCALP_RISK_AFTER_COST_TOO_HIGH", None
            if rr_estimate.rr_after_fee_slippage < 2.0:
                return False, "QUICK_SCALP_RR_AFTER_FEE_TOO_LOW", None
        if breakout_meta["is_breakout"]:
            breakout_meta["max_loss_after_fee_slippage"] = round(size.risk_usdc + rr_estimate.estimated_fee_usdc + rr_estimate.estimated_slippage_usdc, 6)
            if breakout_meta["max_loss_after_fee_slippage"] > self.total_equity_usdc * BREAKOUT_MAX_RISK_PCT / 100.0:
                return False, "BREAKOUT_RISK_TOO_HIGH", None
        if rr_estimate.rr_after_fee_slippage < 2.0:
            return False, "RR_AFTER_FEE_SLIPPAGE_TOO_LOW", None

        now = iso_utc()
        order = PaperOrder(
            order_id=f"PO-{uuid4().hex[:10]}",
            symbol=setup.symbol,
            market=setup.market,
            direction=setup.direction,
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
            leverage=size.leverage,
            rr=setup.rr,
            planned_risk_usdc=size.risk_usdc,
            estimated_fee_usdc=rr_estimate.estimated_fee_usdc,
            estimated_slippage_usdc=rr_estimate.estimated_slippage_usdc,
            rr_raw=setup.rr,
            rr_after_fee_slippage=rr_estimate.rr_after_fee_slippage,
            strategy=setup.strategy,
            reason=setup.reason,
            invalidation=setup.invalidation,
            quick_scalp_open_count_before=quick_scalp_meta["quick_scalp_open_count_before"],
            quick_scalp_pending_count_before=quick_scalp_meta["quick_scalp_pending_count_before"],
            max_quick_scalp_positions=quick_scalp_meta["max_quick_scalp_positions"],
            max_breakout_positions=breakout_meta["max_breakout_positions"],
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
            order.max_breakout_positions = breakout_meta["max_breakout_positions"]
            order.calculated_notional_before_cap = breakout_meta["calculated_notional_before_cap"]
            order.final_notional_usdc = round(float(size.notional), 6)
            order.qty_after_cap = round(float(size.qty), 8)
        previous_state = self.state
        next_state = deepcopy(previous_state)
        payload = order.to_dict()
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

    def process_market_candles(self, symbol: str, market: str, df: pd.DataFrame) -> list[dict[str, Any]]:
        if df is None or df.empty:
            return []
        previous_state = deepcopy(self.state)
        events: list[dict[str, Any]] = []
        key = f"{symbol}:{market}"
        last_ts = self.state.setdefault("last_processed_close_time", {}).get(key)
        work = df.copy()
        if "close_time" in work.columns:
            work["_close_time_str"] = work["close_time"].astype(str)
            if last_ts:
                work = work[work["_close_time_str"] > str(last_ts)]
        else:
            work = work.tail(1)

        if work.empty:
            return []

        # Első futásnál nem akarunk 300 gyertyát visszatesztként feldolgozni. Csak az utolsó 3-at nézzük.
        if last_ts is None:
            work = work.tail(3)

        for _, candle in work.iterrows():
            events.extend(self._process_one_candle(symbol, market, candle))
            if "_close_time_str" in candle:
                self.state["last_processed_close_time"][key] = str(candle["_close_time_str"])
        try:
            self._save()
        except PaperStateWriteFailed:
            self.state = previous_state
            self.state_write_blocked = True
            self.state_write_block_reason = "PAPER_STATE_WRITE_FAILED"
            print("STATE_WRITE_BLOCKED reason=PAPER_STATE_WRITE_FAILED")
            return []
        return events

    def _process_one_candle(self, symbol: str, market: str, candle: pd.Series) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        high = float(candle["high"])
        low = float(candle["low"])

        # Pending order fill / cancel
        remaining_orders: list[dict[str, Any]] = []
        for order in self.state.get("pending_orders", []):
            if order["symbol"] != symbol or order["market"] != market:
                remaining_orders.append(order)
                continue
            if not self._strategy_enabled(str(order.get("strategy", ""))):
                event = self._disabled_pending_event(order)
                events.append(event)
                self._event(event["event_type"], event)
                continue
            result = self._evaluate_pending_order(order, high, low)
            if result["action"] == "KEEP":
                remaining_orders.append(order)
            else:
                events.append(result)
                self._event(result["event_type"], result)
        self.state["pending_orders"] = remaining_orders

        # Open position TP/SL
        remaining_positions: list[dict[str, Any]] = []
        for position in self.state.get("open_positions", []):
            if position["symbol"] != symbol or position["market"] != market:
                remaining_positions.append(position)
                continue
            action_events, still_open = self._evaluate_position(position, high, low)
            events.extend(action_events)
            for ev in action_events:
                self._event(ev["event_type"], ev)
            if still_open:
                remaining_positions.append(position)
        self.state["open_positions"] = remaining_positions
        return events

    def _strategy_enabled(self, strategy_name: str) -> bool:
        return self.enabled_strategy_names is None or strategy_name in self.enabled_strategy_names

    def _disabled_pending_event(self, order: dict[str, Any]) -> dict[str, Any]:
        order = dict(order)
        order["status"] = "CANCELLED"
        order["updated_at"] = iso_utc()
        return {
            "event_type": "PAPER_ORDER_CANCELLED",
            "action": "CANCEL",
            "reason": "STRATEGY_DISABLED_AFTER_RESTART",
            "recovery_reason": "DISABLED_STRATEGY_PENDING_RECOVERY",
            **order,
        }

    def _recover_disabled_strategy_state(self) -> None:
        disabled_pending = [order for order in self.state.get("pending_orders", []) if not self._strategy_enabled(str(order.get("strategy", "")))]
        disabled_open = [position for position in self.state.get("open_positions", []) if not self._strategy_enabled(str(position.get("strategy", "")))]
        if disabled_open:
            print("DISABLED_STRATEGY_OPEN_POSITION_REVIEW")
            for position in disabled_open:
                if self.logger:
                    self.logger.log_paper_event(
                        "DISABLED_STRATEGY_OPEN_POSITION_REVIEW",
                        {
                            "event_type": "DISABLED_STRATEGY_OPEN_POSITION_REVIEW",
                            "reason": "DISABLED_STRATEGY_OPEN_POSITION_REVIEW",
                            "strategy": position.get("strategy", ""),
                            "symbol": position.get("symbol", ""),
                            "position_id": position.get("position_id", ""),
                        },
                    )
        if not disabled_pending:
            return
        previous_state = deepcopy(self.state)
        disabled_ids = {order.get("order_id") for order in disabled_pending}
        self.state["pending_orders"] = [order for order in self.state.get("pending_orders", []) if order.get("order_id") not in disabled_ids]
        for order in disabled_pending:
            event = self._disabled_pending_event(order)
            self._event(event["event_type"], event)
        try:
            self._save()
        except PaperStateWriteFailed:
            self.state = previous_state
            self.state_write_blocked = True
            self.state_write_block_reason = "PAPER_STATE_WRITE_FAILED"
            print("STATE_WRITE_BLOCKED reason=PAPER_STATE_WRITE_FAILED")

    def _evaluate_pending_order(self, order: dict[str, Any], high: float, low: float) -> dict[str, Any]:
        entry = float(order["entry"])
        sl = float(order["sl"])
        direction = order["direction"]

        # Konzervatív: ha az invalidációs SL is a gyertyában van az entry előtt, nincs fill.
        if direction == "LONG":
            if low <= sl:
                order["status"] = "CANCELLED"
                order["updated_at"] = iso_utc()
                return {"event_type": "PAPER_ORDER_CANCELLED", "action": "CANCEL", "reason": "SL/invalidáció érintve fill előtt", **order}
            if low <= entry <= high:
                return self._fill_order(order)
        else:
            if high >= sl:
                order["status"] = "CANCELLED"
                order["updated_at"] = iso_utc()
                return {"event_type": "PAPER_ORDER_CANCELLED", "action": "CANCEL", "reason": "SL/invalidáció érintve fill előtt", **order}
            if low <= entry <= high:
                return self._fill_order(order)
        return {"event_type": "PAPER_ORDER_KEEP", "action": "KEEP", "reason": "entry nem érintve", **order}

    def _fill_order(self, order: dict[str, Any]) -> dict[str, Any]:
        now = iso_utc()
        adjusted_entry = self._apply_entry_slippage(order["direction"], float(order["entry"]))
        entry_fee = abs(adjusted_entry * float(order["qty"])) * self.fee_rate
        position = PaperPosition(
            position_id=f"PP-{uuid4().hex[:10]}",
            source_order_id=order["order_id"],
            symbol=order["symbol"],
            market=order["market"],
            direction=order["direction"],
            status="OPEN",
            opened_at=now,
            updated_at=now,
            entry=round(adjusted_entry, 10),
            tp1=float(order["tp1"]),
            tp2=float(order["tp2"]),
            sl=float(order["sl"]),
            current_sl=float(order["sl"]),
            qty_initial=float(order["qty"]),
            qty_remaining=float(order["qty"]),
            notional=float(order["notional"]),
            margin_usdc=float(order["margin_usdc"]),
            leverage=float(order["leverage"]),
            entry_fee_usdc=round(entry_fee, 6),
            strategy=str(order.get("strategy", "")),
            planned_risk_usdc=float(order.get("planned_risk_usdc", order.get("risk_usdc", 0.0))),
            estimated_fee_usdc=float(order.get("estimated_fee_usdc", 0.0)),
            estimated_slippage_usdc=float(order.get("estimated_slippage_usdc", 0.0)),
            rr_raw=float(order.get("rr_raw", order.get("rr", 0.0))),
            rr_after_fee_slippage=float(order.get("rr_after_fee_slippage", 0.0)),
            quick_scalp_open_count_before=int(order.get("quick_scalp_open_count_before", 0)),
            quick_scalp_pending_count_before=int(order.get("quick_scalp_pending_count_before", 0)),
            max_quick_scalp_positions=int(order.get("max_quick_scalp_positions", 0)),
            max_breakout_positions=int(order.get("max_breakout_positions", 0)),
            max_notional_usdc=float(order.get("max_notional_usdc", 0.0)),
            notional_cap_applied=bool(order.get("notional_cap_applied", False)),
            max_loss_after_fee_slippage=float(order.get("max_loss_after_fee_slippage", 0.0)),
            equity_at_entry=float(order.get("equity_at_entry", 0.0)),
            calculated_notional_before_cap=float(order.get("calculated_notional_before_cap", 0.0)),
            final_notional_usdc=float(order.get("final_notional_usdc", order.get("notional", 0.0))),
            qty_after_cap=float(order.get("qty_after_cap", order.get("qty", 0.0))),
        )
        self.state["open_positions"].append(position.to_dict())
        order["status"] = "OPEN"
        order["updated_at"] = now
        return {"event_type": "PAPER_ORDER_FILLED", "action": "FILL", "position_id": position.position_id, "position": position.to_dict(), **order}

    def _evaluate_position(self, position: dict[str, Any], high: float, low: float) -> tuple[list[dict[str, Any]], bool]:
        direction = position["direction"]
        events: list[dict[str, Any]] = []

        def hit_sl() -> bool:
            return low <= float(position["current_sl"]) if direction == "LONG" else high >= float(position["current_sl"])

        def hit_tp1() -> bool:
            return high >= float(position["tp1"]) if direction == "LONG" else low <= float(position["tp1"])

        def hit_tp2() -> bool:
            return high >= float(position["tp2"]) if direction == "LONG" else low <= float(position["tp2"])

        # Konzervatív: ha SL és TP ugyanabban a gyertyában van TP1 előtt, SL számít előbb.
        if not position.get("tp1_hit") and hit_sl():
            events.append(self._close_position(position, float(position["current_sl"]), "SL_BEFORE_TP1"))
            return events, False

        if not position.get("tp1_hit") and hit_tp1():
            qty_close = float(position["qty_remaining"]) * 0.5
            event = self._partial_close(position, float(position["tp1"]), qty_close, "TP1_PARTIAL")
            events.append(event)
            position["tp1_hit"] = True
            position["current_sl"] = float(position["entry"])
            position["updated_at"] = iso_utc()
            # Ha ugyanabban a gyertyában TP2 és BE is érintve lehetett, konzervatív: BE a maradékra.
            if (direction == "LONG" and low <= float(position["entry"])) or (direction == "SHORT" and high >= float(position["entry"])):
                events.append(self._close_position(position, float(position["entry"]), "BE_AFTER_TP1_SAME_CANDLE"))
                return events, False

        if position.get("tp1_hit") and hit_sl():
            events.append(self._close_position(position, float(position["current_sl"]), "SL_AFTER_TP1"))
            return events, False

        if position.get("tp1_hit") and hit_tp2():
            events.append(self._close_position(position, float(position["tp2"]), "TP2_FINAL"))
            return events, False

        return events, True

    def _partial_close(self, position: dict[str, Any], exit_price: float, qty_close: float, reason: str) -> dict[str, Any]:
        adjusted_exit = self._apply_exit_slippage(position["direction"], exit_price)
        pnl = self._pnl(position["direction"], float(position["entry"]), adjusted_exit, qty_close)
        entry_fee_part = float(position["entry_fee_usdc"]) * (qty_close / float(position["qty_initial"]))
        exit_fee = abs(adjusted_exit * qty_close) * self.fee_rate
        net = pnl - entry_fee_part - exit_fee
        position["qty_remaining"] = max(0.0, float(position["qty_remaining"]) - qty_close)
        position["realized_pnl_usdc"] = float(position.get("realized_pnl_usdc", 0.0)) + net
        position.setdefault("events", []).append({"type": reason, "exit_price": round(adjusted_exit, 10), "raw_exit_price": exit_price, "qty": qty_close, "net_pnl": round(net, 6)})
        self.state["realized_pnl_usdc"] = float(self.state.get("realized_pnl_usdc", 0.0)) + net
        self.state["paper_equity_usdc"] = self.total_equity_usdc + float(self.state.get("realized_pnl_usdc", 0.0))
        return {
            "event_type": "PAPER_PARTIAL_CLOSE",
            "reason": reason,
            "symbol": position["symbol"],
            "market": position["market"],
            "direction": position["direction"],
            "position_id": position["position_id"],
            "exit_price": round(adjusted_exit, 10),
            "raw_exit_price": exit_price,
            "qty_closed": round(qty_close, 8),
            "net_pnl_usdc": round(net, 6),
        }

    def _close_position(self, position: dict[str, Any], exit_price: float, reason: str) -> dict[str, Any]:
        qty_close = float(position["qty_remaining"])
        adjusted_exit = self._apply_exit_slippage(position["direction"], exit_price)
        pnl = self._pnl(position["direction"], float(position["entry"]), adjusted_exit, qty_close)
        entry_fee_part = float(position["entry_fee_usdc"]) * (qty_close / float(position["qty_initial"])) if position["qty_initial"] else 0.0
        exit_fee = abs(adjusted_exit * qty_close) * self.fee_rate
        net = pnl - entry_fee_part - exit_fee
        total_net = float(position.get("realized_pnl_usdc", 0.0)) + net
        now_hu = ts_budapest()
        position["qty_remaining"] = 0.0
        position["status"] = "CLOSED"
        position["close_reason"] = reason
        position["closed_at"] = iso_utc()
        position["closed_at_budapest"] = now_hu
        position["realized_pnl_usdc"] = round(total_net, 6)
        audit = self._post_trade_risk_audit(position, total_net, reason)
        position["post_trade_audit"] = audit
        position.setdefault("events", []).append({"type": reason, "exit_price": round(adjusted_exit, 10), "raw_exit_price": exit_price, "qty": qty_close, "net_pnl": round(net, 6)})
        self.state["realized_pnl_usdc"] = float(self.state.get("realized_pnl_usdc", 0.0)) + net
        self.state["paper_equity_usdc"] = self.total_equity_usdc + float(self.state.get("realized_pnl_usdc", 0.0))
        self.state["daily_pnl_date"] = today_budapest()
        self.state["daily_pnl_usdc"] = float(self.state.get("daily_pnl_usdc", 0.0) or 0.0) + round(total_net, 6)
        self.state.setdefault("closed_trades", []).append(position.copy())
        return {
            "event_type": "PAPER_POSITION_CLOSED",
            "reason": reason,
            "symbol": position["symbol"],
            "market": position["market"],
            "direction": position["direction"],
            "position_id": position["position_id"],
            "exit_price": round(adjusted_exit, 10),
            "raw_exit_price": exit_price,
            "qty_closed": round(qty_close, 8),
            "realized_pnl_usdc": round(total_net, 6),
            **audit,
        }

    @staticmethod
    def _post_trade_risk_audit(position: dict[str, Any], realized_pnl_usdc: float, exit_reason: str) -> dict[str, Any]:
        planned = float(position.get("planned_risk_usdc", position.get("risk_usdc", 0.0)) or 0.0)
        expected_max_loss = float(position.get("max_loss_after_fee_slippage", planned) or planned)
        realized_loss = abs(realized_pnl_usdc) if realized_pnl_usdc < 0 else 0.0

        raw_deviation = realized_loss - planned if realized_loss else 0.0
        raw_deviation_pct = (raw_deviation / planned * 100.0) if planned > 0 else 0.0

        cost_deviation = realized_loss - expected_max_loss if realized_loss else 0.0
        cost_deviation_pct = (cost_deviation / expected_max_loss * 100.0) if expected_max_loss > 0 else 0.0

        audit = {
            "planned_risk_usdc": round(planned, 6),
            "max_loss_after_fee_slippage": round(expected_max_loss, 6),
            "realized_pnl_usdc": round(realized_pnl_usdc, 6),
            "risk_deviation_usdc": round(raw_deviation, 6),
            "risk_deviation_pct": round(raw_deviation_pct, 4),
            "cost_adjusted_risk_deviation_usdc": round(cost_deviation, 6),
            "cost_adjusted_risk_deviation_pct": round(cost_deviation_pct, 4),
            "exit_reason": exit_reason,
        }

        if expected_max_loss > 0 and realized_loss > expected_max_loss * 1.05:
            audit["warning"] = "REALIZED_LOSS_EXCEEDED_PLANNED_RISK"
        return audit


    def _apply_entry_slippage(self, direction: str, entry_price: float) -> float:
        if direction == "LONG":
            return entry_price * (1 + self.slippage_rate)
        return entry_price * (1 - self.slippage_rate)

    def _apply_exit_slippage(self, direction: str, exit_price: float) -> float:
        if direction == "LONG":
            return exit_price * (1 - self.slippage_rate)
        return exit_price * (1 + self.slippage_rate)

    @staticmethod
    def _pnl(direction: str, entry: float, exit_price: float, qty: float) -> float:
        if direction == "LONG":
            return (exit_price - entry) * qty
        return (entry - exit_price) * qty

    def _has_duplicate(self, setup: TradeSetup) -> bool:
        for collection in ("pending_orders", "open_positions"):
            for item in self.state.get(collection, []):
                if item.get("symbol") == setup.symbol and item.get("market") == setup.market and item.get("direction") == setup.direction:
                    return True
        return False

    def _quick_scalp_counts(self) -> tuple[int, int]:
        pending = sum(1 for item in self.state.get("pending_orders", []) if item.get("strategy") == QUICK_SCALP_STRATEGY)
        open_ = sum(1 for item in self.state.get("open_positions", []) if item.get("strategy") == QUICK_SCALP_STRATEGY)
        return open_, pending

    def _breakout_counts(self) -> tuple[int, int]:
        pending = sum(1 for item in self.state.get("pending_orders", []) if item.get("strategy") == BREAKOUT_STRATEGY)
        open_ = sum(1 for item in self.state.get("open_positions", []) if item.get("strategy") == BREAKOUT_STRATEGY)
        return open_, pending

    def _quick_scalp_governor_meta(self, setup: TradeSetup, size: PositionSize) -> dict[str, Any]:
        is_quick_scalp = setup.strategy == QUICK_SCALP_STRATEGY
        open_count, pending_count = self._quick_scalp_counts() if is_quick_scalp else (0, 0)
        equity_at_entry = self._current_paper_equity()
        max_notional = round(equity_at_entry * QUICK_SCALP_MAX_NOTIONAL_PCT, 6) if is_quick_scalp and setup.market == "SPOT" else 0.0
        final_notional = min(float(size.notional), max_notional) if max_notional > 0 else float(size.notional)
        return {
            "is_quick_scalp": is_quick_scalp,
            "quick_scalp_open_count_before": open_count,
            "quick_scalp_pending_count_before": pending_count,
            "max_quick_scalp_positions": MAX_QUICK_SCALP_POSITIONS if is_quick_scalp else 0,
            "max_notional_usdc": max_notional,
            "notional_cap_applied": bool(is_quick_scalp and max_notional > 0 and float(size.notional) > max_notional),
            "max_loss_after_fee_slippage": 0.0,
            "equity_at_entry": equity_at_entry if is_quick_scalp else 0.0,
            "calculated_notional_before_cap": round(float(size.notional), 6) if is_quick_scalp else 0.0,
            "final_notional_usdc": round(final_notional, 6) if is_quick_scalp else 0.0,
            "qty_after_cap": round(float(size.qty), 8) if is_quick_scalp else 0.0,
        }

    def _breakout_governor_meta(self, setup: TradeSetup, size: PositionSize) -> dict[str, Any]:
        is_breakout = setup.strategy == BREAKOUT_STRATEGY
        open_count, pending_count = self._breakout_counts() if is_breakout else (0, 0)
        max_notional = round(self.total_equity_usdc * BREAKOUT_MAX_NOTIONAL_PCT, 6) if is_breakout and setup.market == "SPOT" else 0.0
        return {
            "is_breakout": is_breakout,
            "breakout_open_count_before": open_count,
            "breakout_pending_count_before": pending_count,
            "max_breakout_positions": MAX_BREAKOUT_POSITIONS if is_breakout else 0,
            "max_notional_usdc": max_notional,
            "notional_cap_applied": bool(is_breakout and max_notional > 0 and size.notional > max_notional),
            "max_loss_after_fee_slippage": 0.0,
            "equity_at_entry": round(self.total_equity_usdc + float(self.state.get("realized_pnl_usdc", 0.0)), 6) if is_breakout else 0.0,
            "calculated_notional_before_cap": round(float(size.notional), 6) if is_breakout else 0.0,
        }

    @staticmethod
    def _apply_notional_cap(size: PositionSize, max_notional_usdc: float) -> PositionSize:
        if max_notional_usdc <= 0 or size.entry_mid <= 0 or size.notional <= max_notional_usdc:
            return size
        qty = max_notional_usdc / size.entry_mid
        risk_usdc = qty * size.risk_per_unit
        return PositionSize(
            qty=round(qty, 8),
            notional=round(max_notional_usdc, 4),
            margin_usdc=round(max_notional_usdc, 4),
            risk_usdc=round(risk_usdc, 4),
            entry_mid=size.entry_mid,
            risk_per_unit=size.risk_per_unit,
            leverage=1.0,
            risk_pct_total_equity=size.risk_pct_total_equity,
        )

    def _enforce_quick_scalp_commit_cap(self, setup: TradeSetup, size: PositionSize, meta: dict[str, Any]) -> tuple[PositionSize, dict[str, Any]]:
        if setup.strategy != QUICK_SCALP_STRATEGY or setup.market != "SPOT":
            return size, meta
        equity_at_entry = self._current_paper_equity()
        max_notional = round(equity_at_entry * QUICK_SCALP_MAX_NOTIONAL_PCT, 6)
        calculated_notional = float(size.notional)
        # Floor to 4 decimals instead of normal rounding, because PositionSize.notional
        # is stored with 4 decimals and normal round() can round above the cap.
        raw_final_notional = min(calculated_notional, max_notional)
        final_notional = int(raw_final_notional * 10000) / 10000
        capped = calculated_notional > final_notional
        final_size = self._resize_position_to_notional(size, final_notional, equity_at_entry)
        meta = dict(meta)
        meta.update(
            {
                "equity_at_entry": round(equity_at_entry, 6),
                "calculated_notional_before_cap": round(calculated_notional, 6),
                "max_notional_usdc": round(max_notional, 6),
                "final_notional_usdc": round(float(final_size.notional), 6),
                "notional_cap_applied": bool(capped),
                "qty_after_cap": round(float(final_size.qty), 8),
            }
        )
        if float(final_size.notional) > round(equity_at_entry * QUICK_SCALP_MAX_NOTIONAL_PCT, 6) + 0.000001:
            raise ValueError("quick scalp notional cap invariant failed")
        return final_size, meta

    @staticmethod
    def _resize_position_to_notional(size: PositionSize, final_notional_usdc: float, equity_usdc: float) -> PositionSize:
        if final_notional_usdc <= 0 or size.entry_mid <= 0:
            qty = 0.0
        else:
            qty = final_notional_usdc / size.entry_mid
        risk_usdc = qty * size.risk_per_unit
        return PositionSize(
            qty=round(qty, 8),
            notional=round(final_notional_usdc, 4),
            margin_usdc=round(final_notional_usdc, 4),
            risk_usdc=round(risk_usdc, 4),
            entry_mid=size.entry_mid,
            risk_per_unit=size.risk_per_unit,
            leverage=size.leverage,
            risk_pct_total_equity=round((risk_usdc / equity_usdc) * 100.0 if equity_usdc > 0 else 0.0, 4),
        )

    def _current_paper_equity(self) -> float:
        realized = float(self.state.get("realized_pnl_usdc", 0.0) or 0.0)
        return round(float(self.state.get("paper_equity_usdc", self.total_equity_usdc + realized)), 6)

    def _load_or_create(self) -> dict[str, Any]:
        state, _recovery = self.store.load_recover()
        return state

    def _default_state(self) -> dict[str, Any]:
        return default_paper_state(self.total_equity_usdc, run_id=self.logger.run_id if self.logger else "", market_data_source=self.store.market_data_source)

    def _save(self, *, changed: bool = True) -> None:
        self._commit_state(self.state, changed=changed)

    def _commit_state(self, state: dict[str, Any], *, changed: bool = True) -> None:
        try:
            self.state = self.store.save(state, changed=changed, lock_owner_pid=self.lock_owner_pid)
            self.state_write_blocked = False
            self.state_write_block_reason = ""
        except PaperStateWriteFailed:
            self.state_write_blocked = True
            self.state_write_block_reason = "PAPER_STATE_WRITE_FAILED"
            raise

    def _write_state(self, state: dict[str, Any]) -> None:
        self.state = self.store.save(state, lock_owner_pid=self.lock_owner_pid)

    def _event(self, event_type: str, payload: dict[str, Any]) -> None:
        payload = self._event_to_state(self.state, event_type, payload)
        if self.logger:
            self.logger.log_paper_event(event_type, payload)

    def _event_to_state(self, state: dict[str, Any], event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        event_id = str(payload.get("event_id") or f"PE-{uuid4().hex}")
        payload["event_id"] = event_id
        payload["event_type"] = event_type
        processed = state.setdefault("processed_event_ids", [])
        if event_id not in processed:
            processed.append(event_id)
        state["last_processed_event_id"] = event_id
        return payload
