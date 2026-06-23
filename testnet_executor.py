from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from live_readiness_gate import LiveReadinessResult
from order_identity import OrderIdRegistry, canonical_setup_key, make_client_order_id
from position_reconciler import reconcile_positions
from safe_log_writer import safe_append_jsonl
from time_utils import today_budapest


class TestnetExecutor:
    __test__ = False

    def __init__(self, client: Any, *, log_dir: str | Path = "logs", registry: OrderIdRegistry | None = None) -> None:
        self.client = client
        self.log_dir = Path(log_dir)
        self.registry = registry or OrderIdRegistry()
        self.testnet_dir = self.log_dir / "testnet"
        self.testnet_dir.mkdir(parents=True, exist_ok=True)

    def place_order(self, payload: dict[str, Any], readiness: LiveReadinessResult) -> dict[str, Any]:
        if readiness.can_place_live_order:
            raise RuntimeError("Unexpected live order permission in testnet executor")
        setup_key = canonical_setup_key(payload)
        if not self.registry.reserve(setup_key):
            raise RuntimeError("Duplicate order setup blocked")
        symbol = str(payload.get("symbol", "UNKNOWN"))
        side = str(payload.get("side") or payload.get("direction", "UNKNOWN"))
        client_order_id = make_client_order_id("testnet", symbol, side, payload)
        order_payload = {**payload, "newClientOrderId": client_order_id}
        self._log("REQUEST", order_payload)
        response = self.client.place_testnet_order(order_payload)
        self._log("RESPONSE", response)
        reconciliation = reconcile_positions(internal_state={}, exchange_open_orders=[], exchange_positions=[])
        return {"client_order_id": client_order_id, "response": response, "reconciliation": reconciliation.to_dict()}

    def _log(self, event_type: str, payload: dict[str, Any]) -> None:
        path = self.testnet_dir / f"{today_budapest()}_testnet_orders.jsonl"
        safe_append_jsonl(path, {"event_type": event_type, "payload": payload})
