
import hashlib
import hmac
import urllib.parse

import pytest

from binance_account_schema import BinanceReadCredentials
from binance_signed_client import ALLOWED_USER_DATA_ENDPOINTS, BinanceSignedClientError, BinanceSignedReadOnlyClient


def creds():
    return BinanceReadCredentials("APIKEY1234", "SECRET5678")


def test_signature_is_correct():
    client = BinanceSignedReadOnlyClient(creds())
    params = {"timestamp": 123, "recvWindow": 5000, "symbol": "BTCUSDC"}

    signed = client.sign_params(params)
    expected = hmac.new(b"SECRET5678", urllib.parse.urlencode(params).encode("utf-8"), hashlib.sha256).hexdigest()

    assert signed["signature"] == expected


def test_signed_get_adds_timestamp_recvwindow_and_api_key_header():
    seen = {}

    def http_get(url, params, headers):
        seen.update({"url": url, "params": params, "headers": headers})
        return {"ok": True}

    client = BinanceSignedReadOnlyClient(creds(), http_get=http_get, time_ms=lambda: 1000, recv_window=7000)

    assert client.signed_get("/api/v3/account") == {"ok": True}
    assert seen["params"]["timestamp"] == 1000
    assert seen["params"]["recvWindow"] == 7000
    assert "signature" in seen["params"]
    assert seen["headers"]["X-MBX-APIKEY"] == "APIKEY1234"


def test_time_drift_detection():
    def http_get(_url, _params, _headers):
        return {"serverTime": 2500}

    client = BinanceSignedReadOnlyClient(creds(), http_get=http_get, time_ms=lambda: 1000)

    assert client.verify_time_drift(max_abs_drift_ms=100)["ok"] is False
    assert client.verify_time_drift(max_abs_drift_ms=2000)["ok"] is True


def test_trade_endpoint_is_blocked():
    client = BinanceSignedReadOnlyClient(creds(), http_get=lambda *_args: {})

    with pytest.raises(BinanceSignedClientError):
        client.signed_get("/api/v3/order", {"symbol": "BTCUSDC"})


def test_order_placement_method_not_available():
    client = BinanceSignedReadOnlyClient(creds(), http_get=lambda *_args: {})

    assert not hasattr(client, "place_order")
    assert not hasattr(client, "cancel_order")


def test_secret_not_in_exception():
    def http_get(_url, _params, _headers):
        raise RuntimeError("bad SECRET5678 APIKEY1234")

    client = BinanceSignedReadOnlyClient(creds(), http_get=http_get)

    with pytest.raises(BinanceSignedClientError) as exc:
        client.signed_get("/api/v3/account")
    assert "SECRET5678" not in str(exc.value)
    assert "APIKEY1234" not in str(exc.value)


def test_allowed_endpoint_set_is_read_only():
    joined = "\n".join(sorted(ALLOWED_USER_DATA_ENDPOINTS))
    assert "POST" not in joined
    assert "DELETE" not in joined
