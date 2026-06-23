
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from binance_account_schema import BinanceAccountSnapshot, SOURCE
from binance_signed_client import BinanceSignedReadOnlyClient
from time_utils import today_budapest, ts_budapest


class BinanceAccountReader:
    def __init__(self, client: BinanceSignedReadOnlyClient) -> None:
        self.client = client

    def account(self) -> dict[str, Any]:
        return self.client.signed_get("/api/v3/account")

    def open_orders(self, symbol: str | None = None) -> list[dict[str, Any]]:
        params = {"symbol": symbol} if symbol else {}
        return list(self.client.signed_get("/api/v3/openOrders", params))

    def all_orders(self, symbol: str) -> list[dict[str, Any]]:
        return list(self.client.signed_get("/api/v3/allOrders", {"symbol": symbol}))

    def my_trades(self, symbol: str) -> list[dict[str, Any]]:
        return list(self.client.signed_get("/api/v3/myTrades", {"symbol": symbol}))

    def commission(self, symbol: str | None = None) -> dict[str, Any]:
        params = {"symbol": symbol} if symbol else {}
        return dict(self.client.signed_get("/api/v3/account/commission", params))

    def snapshot(self, *, symbol: str | None = None) -> BinanceAccountSnapshot:
        account = self.account()
        balances = account.get("balances", []) if isinstance(account, dict) else []
        nonzero = [item for item in balances if _num(item.get("free")) > 0 or _num(item.get("locked")) > 0]
        locked = [item for item in balances if _num(item.get("locked")) > 0]
        open_orders = self.open_orders(symbol)
        trades = self.my_trades(symbol) if symbol else []
        commission = self.commission(symbol)
        drift = self.client.server_time_drift_ms()
        return BinanceAccountSnapshot(
            timestamp_hu=ts_budapest(),
            account_type=str(account.get("accountType", "UNKNOWN")),
            nonzero_balances=nonzero,
            locked_balances=locked,
            open_order_count=len(open_orders),
            recent_trade_count=len(trades),
            commission_rates=commission,
            server_time_drift_ms=drift,
            source=SOURCE,
        )


def write_snapshot(log_dir: str | Path, snapshot: BinanceAccountSnapshot) -> Path:
    path = Path(log_dir) / "binance_readonly" / f"{today_budapest()}_account_snapshot.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(snapshot.to_dict(), ensure_ascii=False, sort_keys=True) + "\n")
    return path


def _num(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
