import base64
import urllib.parse

import pytest

from binance_ed25519_signer import BinanceEd25519SignerError, canonical_query, sign_payload, sign_request


RFC8032_SEED = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
RFC8032_EMPTY_SIGNATURE = bytes.fromhex(
    "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
    "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"
)


def pkcs8_pem(seed: bytes = RFC8032_SEED) -> str:
    der = bytes.fromhex("302e020100300506032b657004220420") + seed
    body = base64.b64encode(der).decode("ascii")
    return f"-----BEGIN PRIVATE KEY-----\n{body}\n-----END PRIVATE KEY-----\n"


def test_ed25519_signature_is_valid_base64_and_verifiable():
    signature = sign_payload({}, pkcs8_pem())

    assert base64.b64decode(signature) == RFC8032_EMPTY_SIGNATURE


def test_parameter_order_is_deterministic():
    pem = pkcs8_pem()
    left = sign_request({"b": "2", "a": "1", "timestamp": 3}, pem)
    right = sign_request({"timestamp": 3, "a": "1", "b": "2"}, pem)

    assert left["signature"] == right["signature"]
    assert canonical_query({"b": "2", "a": "1"}) == "a=1&b=2"


def test_query_is_url_encoded_before_signing():
    query = canonical_query({"symbol": "BTC/USDC", "note": "two words"})

    assert "BTC%2FUSDC" in query
    assert "two+words" in query
    assert urllib.parse.parse_qs(query)["symbol"] == ["BTC/USDC"]


def test_private_key_and_passphrase_do_not_leak_on_bad_passphrase():
    pem = "-----BEGIN ENCRYPTED PRIVATE KEY-----\nbm90LXJlYWw=\n-----END ENCRYPTED PRIVATE KEY-----\n"

    with pytest.raises(BinanceEd25519SignerError) as exc:
        sign_request({"timestamp": 123}, pem, "bad-passphrase")

    message = str(exc.value)
    assert "BEGIN ENCRYPTED PRIVATE KEY" not in message
    assert "bad-passphrase" not in message
    assert message == "BINANCE_READONLY_AUTH_FAILED"


def test_missing_private_key_fails_closed():
    with pytest.raises(BinanceEd25519SignerError) as exc:
        sign_request({"timestamp": 123}, "")

    assert str(exc.value) == "BINANCE_READONLY_AUTH_FAILED"
