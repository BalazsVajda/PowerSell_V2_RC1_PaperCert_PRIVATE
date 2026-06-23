import pytest

from live_readiness_gate import LiveReadinessResult
from testnet_executor import TestnetExecutor


class DummyClient:
    def __init__(self):
        self.testnet_calls = []
        self.live_calls = []

    def place_testnet_order(self, payload):
        self.testnet_calls.append(payload)
        return {"status": "ACK", "clientOrderId": payload["newClientOrderId"]}

    def place_live_order(self, payload):
        self.live_calls.append(payload)
        raise AssertionError("live endpoint must not be called")


def test_testnet_executor_does_not_call_live_endpoint(tmp_path):
    client = DummyClient()
    executor = TestnetExecutor(client, log_dir=tmp_path)
    result = executor.place_order({"symbol": "BTCUSDC", "side": "BUY", "quantity": 0.01}, LiveReadinessResult())
    assert result["client_order_id"].startswith("powersell_testnet_BTCUSDC_BUY_")
    assert len(client.testnet_calls) == 1
    assert client.live_calls == []


def test_duplicate_order_id_setup_is_blocked(tmp_path):
    client = DummyClient()
    executor = TestnetExecutor(client, log_dir=tmp_path)
    payload = {"symbol": "BTCUSDC", "side": "BUY", "quantity": 0.01}
    executor.place_order(payload, LiveReadinessResult())
    with pytest.raises(RuntimeError, match="Duplicate"):
        executor.place_order(payload, LiveReadinessResult())
