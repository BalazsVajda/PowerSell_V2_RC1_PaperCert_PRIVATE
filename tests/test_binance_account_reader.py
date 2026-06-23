
import json

from binance_account_reader import BinanceAccountReader, write_snapshot
from binance_account_schema import BinanceReadCredentials, SOURCE
from binance_signed_client import BinanceSignedReadOnlyClient


def reader():
    calls = []

    def http_get(url, params, headers):
        calls.append(url)
        if url.endswith("/api/v3/account"):
            return {"accountType": "SPOT", "balances": [{"asset": "USDC", "free": "10", "locked": "1"}, {"asset": "BTC", "free": "0", "locked": "0"}]}
        if url.endswith("/api/v3/openOrders"):
            return [{"symbol": "BTCUSDC"}]
        if url.endswith("/api/v3/allOrders"):
            return [{"orderId": 1}]
        if url.endswith("/api/v3/myTrades"):
            return [{"id": 1}]
        if url.endswith("/api/v3/account/commission"):
            return {"maker": "0.001", "taker": "0.001"}
        if url.endswith("/api/v3/time"):
            return {"serverTime": 1000}
        return {}

    client = BinanceSignedReadOnlyClient(BinanceReadCredentials("KEY1234", "SECRET"), http_get=http_get, time_ms=lambda: 1000)
    return BinanceAccountReader(client), calls


def test_account_open_orders_and_trades_read_mock():
    r, _calls = reader()

    assert r.account()["accountType"] == "SPOT"
    assert len(r.open_orders("BTCUSDC")) == 1
    assert len(r.all_orders("BTCUSDC")) == 1
    assert len(r.my_trades("BTCUSDC")) == 1


def test_snapshot_contains_no_keys_and_source(tmp_path):
    r, _calls = reader()

    snapshot = r.snapshot(symbol="BTCUSDC")
    path = write_snapshot(tmp_path / "logs", snapshot)
    text = path.read_text(encoding="utf-8")

    assert snapshot.source == SOURCE
    assert snapshot.open_order_count == 1
    assert snapshot.recent_trade_count == 1
    assert "KEY1234" not in text
    assert "SECRET" not in text
    assert json.loads(text.splitlines()[0])["source"] == SOURCE
