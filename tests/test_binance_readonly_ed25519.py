import base64
import hashlib
import hmac
import os
import subprocess
import sys
from pathlib import Path

import pytest

from binance_account_reader import BinanceAccountReader
from binance_account_schema import BinanceReadCredentials
from binance_signed_client import BinanceSignedClientError, BinanceSignedReadOnlyClient
from credential_store_windows import remove_binance_readonly_credential, store_binance_readonly_credential


TEST_SEED = bytes.fromhex("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb")


def generated_pem() -> str:
    der = bytes.fromhex("302e020100300506032b657004220420") + TEST_SEED
    body = base64.b64encode(der).decode("ascii")
    return f"-----BEGIN PRIVATE KEY-----\n{body}\n-----END PRIVATE KEY-----\n"


def ed25519_creds(pem: str) -> BinanceReadCredentials:
    return BinanceReadCredentials(
        api_key="EDKEY1234",
        key_type="ED25519",
        private_key_pem=pem,
    )


def test_user_data_get_works_with_mocked_ed25519_signature():
    pem = generated_pem()
    seen = {}

    def http_get(url, params, headers):
        seen.update({"url": url, "params": params, "headers": headers})
        return {"accountType": "SPOT", "balances": []}

    client = BinanceSignedReadOnlyClient(ed25519_creds(pem), http_get=http_get, time_ms=lambda: 123)
    reader = BinanceAccountReader(client)

    assert reader.account()["accountType"] == "SPOT"
    assert len(base64.b64decode(seen["params"]["signature"])) == 64
    assert seen["headers"]["X-MBX-APIKEY"] == "EDKEY1234"
    assert seen["params"]["timestamp"] == 123
    assert seen["params"]["recvWindow"] == 5000


def test_open_orders_and_trade_history_work_with_mocked_ed25519():
    pem = generated_pem()
    paths = []

    def http_get(url, _params, _headers):
        paths.append(url)
        if url.endswith("/api/v3/openOrders"):
            return [{"orderId": 1}]
        if url.endswith("/api/v3/myTrades"):
            return [{"id": 2}]
        return {}

    reader = BinanceAccountReader(BinanceSignedReadOnlyClient(ed25519_creds(pem), http_get=http_get, time_ms=lambda: 123))

    assert reader.open_orders("BTCUSDC") == [{"orderId": 1}]
    assert reader.my_trades("BTCUSDC") == [{"id": 2}]
    assert any(path.endswith("/api/v3/openOrders") for path in paths)
    assert any(path.endswith("/api/v3/myTrades") for path in paths)


def test_order_placement_still_not_available_for_ed25519_client():
    pem = generated_pem()
    client = BinanceSignedReadOnlyClient(ed25519_creds(pem), http_get=lambda *_args: {})

    assert not hasattr(client, "place_order")
    assert not hasattr(client, "cancel_order")
    with pytest.raises(BinanceSignedClientError):
        client.signed_get("/api/v3/order", {"symbol": "BTCUSDC"})


def test_hmac_fallback_works_and_warns_deprecated():
    creds = BinanceReadCredentials("APIKEY1234", "SECRET5678", key_type="HMAC")
    client = BinanceSignedReadOnlyClient(creds)
    params = {"timestamp": 123, "recvWindow": 5000}

    signed = client.sign_request(params)
    expected = hmac.new(b"SECRET5678", "timestamp=123&recvWindow=5000".encode("utf-8"), hashlib.sha256).hexdigest()

    assert signed["signature"] == expected
    assert "HMAC_KEY_DEPRECATED" in client.warnings


def test_private_key_does_not_appear_in_exception():
    pem = "-----BEGIN PRIVATE KEY-----\nnot-valid\n-----END PRIVATE KEY-----\n"
    client = BinanceSignedReadOnlyClient(ed25519_creds(pem))

    with pytest.raises(BinanceSignedClientError) as exc:
        client.sign_request({"timestamp": 123})

    assert "BEGIN" not in str(exc.value)
    assert "BROKEN KEY" not in str(exc.value)
    assert str(exc.value) == "BINANCE_READONLY_AUTH_FAILED"


def test_wrong_passphrase_fails_closed_without_leak():
    pem = "-----BEGIN ENCRYPTED PRIVATE KEY-----\nbm90LXJlYWw=\n-----END ENCRYPTED PRIVATE KEY-----\n"
    creds = BinanceReadCredentials(
        api_key="EDKEY1234",
        key_type="ED25519",
        private_key_pem=pem,
        private_key_passphrase="bad-passphrase",
    )
    client = BinanceSignedReadOnlyClient(creds)

    with pytest.raises(BinanceSignedClientError) as exc:
        client.sign_request({"timestamp": 123})

    assert str(exc.value) == "BINANCE_READONLY_AUTH_FAILED"
    assert "bad-passphrase" not in str(exc.value)
    assert "PRIVATE KEY" not in str(exc.value)


def test_credential_store_protects_private_key_and_remove_works(tmp_path):
    pem = generated_pem()
    path = tmp_path / "binance_readonly.json"
    creds = ed25519_creds(pem)

    written = store_binance_readonly_credential(creds, confirm=True, path=path)
    raw = written.read_text(encoding="utf-8")

    assert "BEGIN PRIVATE KEY" not in raw
    assert "EDKEY1234" not in raw
    assert remove_binance_readonly_credential(confirm=True, path=path) is True
    assert not path.exists()


def test_store_and_remove_require_explicit_confirmation(tmp_path):
    pem = generated_pem()
    path = tmp_path / "binance_readonly.json"

    with pytest.raises(Exception):
        store_binance_readonly_credential(ed25519_creds(pem), path=path)
    with pytest.raises(Exception):
        remove_binance_readonly_credential(path=path)


def test_help_lists_ed25519_flags_and_does_not_start_loop():
    project = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env.pop("BINANCE_READ_API_KEY", None)
    env.pop("BINANCE_READ_SECRET", None)
    env.pop("BINANCE_READ_ED25519_PRIVATE_KEY", None)
    result = subprocess.run([sys.executable, "main.py", "--help"], cwd=project, capture_output=True, text=True, env=env, check=True)

    assert "--check-binance-ed25519" in result.stdout
    assert "--binance-key-type" in result.stdout
    assert "--store-binance-readonly-credential" in result.stdout
    assert "--remove-binance-readonly-credential" in result.stdout
    assert "RUNTIME_LOCK=ACTIVE" not in result.stdout
