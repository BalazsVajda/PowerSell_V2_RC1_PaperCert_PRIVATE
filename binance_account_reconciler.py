
from __future__ import annotations

from typing import Any

from binance_account_schema import BinanceAccountSnapshot, ReconciliationReport


def reconcile_account(snapshot: BinanceAccountSnapshot, internal_state: dict[str, Any] | None = None) -> ReconciliationReport:
    internal_state = internal_state or {}
    reasons: list[str] = []
    internal_open = int(internal_state.get("open_order_count", internal_state.get("open_orders", 0)) or 0)
    if snapshot.open_order_count != internal_open:
        reasons.append("ACCOUNT_RECONCILIATION_MISMATCH: open_order_count")
    internal_assets = set(internal_state.get("assets", []))
    binance_assets = {str(item.get("asset")) for item in snapshot.nonzero_balances}
    if internal_assets and internal_assets != binance_assets:
        reasons.append("ACCOUNT_RECONCILIATION_MISMATCH: balances")
    status = "MISMATCH" if reasons else "OK"
    return ReconciliationReport(status=status, reasons=reasons, recommended_action="NO_TRADE" if reasons else "NO_ACTION")
