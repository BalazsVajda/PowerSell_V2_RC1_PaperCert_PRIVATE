from __future__ import annotations

import base64
import hashlib
import urllib.parse
from typing import Any

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ModuleNotFoundError:  # pragma: no cover - covered through pure-Python fallback tests
    serialization = None
    Ed25519PrivateKey = None


class BinanceEd25519SignerError(RuntimeError):
    pass


def canonical_query(params: dict[str, Any]) -> str:
    ordered = sorted(params.items(), key=lambda item: str(item[0]))
    return urllib.parse.urlencode(ordered, doseq=True)


Q = 2**255 - 19
L = 2**252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, Q - 2, Q) % Q
I = pow(2, (Q - 1) // 4, Q)


def _xrecover(y: int) -> int:
    xx = (y * y - 1) * pow(D * y * y + 1, Q - 2, Q)
    x = pow(xx, (Q + 3) // 8, Q)
    if (x * x - xx) % Q != 0:
        x = (x * I) % Q
    if x % 2 != 0:
        x = Q - x
    return x


B = (_xrecover(4 * pow(5, Q - 2, Q) % Q), 4 * pow(5, Q - 2, Q) % Q)


def _edwards_add(left: tuple[int, int], right: tuple[int, int]) -> tuple[int, int]:
    x1, y1 = left
    x2, y2 = right
    denominator = pow(1 + D * x1 * x2 * y1 * y2, Q - 2, Q)
    x3 = (x1 * y2 + x2 * y1) * denominator % Q
    denominator = pow(1 - D * x1 * x2 * y1 * y2, Q - 2, Q)
    y3 = (y1 * y2 + x1 * x2) * denominator % Q
    return x3, y3


def _scalarmult(point: tuple[int, int], scalar: int) -> tuple[int, int]:
    result = (0, 1)
    addend = point
    while scalar:
        if scalar & 1:
            result = _edwards_add(result, addend)
        addend = _edwards_add(addend, addend)
        scalar >>= 1
    return result


def _encode_point(point: tuple[int, int]) -> bytes:
    x, y = point
    encoded = bytearray(y.to_bytes(32, "little"))
    encoded[31] |= (x & 1) << 7
    return bytes(encoded)


def _clamp(hash_prefix: bytes) -> int:
    value = int.from_bytes(hash_prefix, "little")
    value &= (1 << 254) - 8
    value |= 1 << 254
    return value


def _hint(message: bytes) -> int:
    return int.from_bytes(hashlib.sha512(message).digest(), "little")


def _sign_with_seed(seed: bytes, message: bytes) -> str:
    digest = hashlib.sha512(seed).digest()
    scalar = _clamp(digest[:32])
    prefix = digest[32:]
    public_key = _encode_point(_scalarmult(B, scalar))
    r = _hint(prefix + message) % L
    encoded_r = _encode_point(_scalarmult(B, r))
    s = (r + _hint(encoded_r + public_key + message) * scalar) % L
    return base64.b64encode(encoded_r + s.to_bytes(32, "little")).decode("ascii")


def _pem_body(private_key_pem: str) -> tuple[str, bytes]:
    header = ""
    lines = []
    for line in private_key_pem.strip().splitlines():
        clean = line.strip()
        if clean.startswith("-----BEGIN "):
            header = clean
            continue
        if clean.startswith("-----END "):
            continue
        if clean:
            lines.append(clean)
    try:
        return header, base64.b64decode("".join(lines), validate=True)
    except Exception:
        raise BinanceEd25519SignerError("BINANCE_READONLY_AUTH_FAILED") from None


def _seed_from_unencrypted_pkcs8(private_key_pem: str) -> bytes:
    header, der = _pem_body(private_key_pem)
    if "ENCRYPTED" in header:
        raise BinanceEd25519SignerError("BINANCE_READONLY_AUTH_FAILED")
    oid = b"\x06\x03\x2b\x65\x70"
    if oid not in der:
        raise BinanceEd25519SignerError("BINANCE_READONLY_AUTH_FAILED")
    marker = b"\x04\x20"
    index = der.rfind(marker)
    if index < 0 or index + 34 > len(der):
        raise BinanceEd25519SignerError("BINANCE_READONLY_AUTH_FAILED")
    return der[index + 2 : index + 34]


def load_ed25519_private_key(private_key_pem: str, passphrase: str | bytes | None = None) -> Any:
    try:
        if serialization is None or Ed25519PrivateKey is None:
            if passphrase:
                raise BinanceEd25519SignerError("BINANCE_READONLY_AUTH_FAILED")
            return _seed_from_unencrypted_pkcs8(private_key_pem)
        password: bytes | None
        if isinstance(passphrase, str):
            password = passphrase.encode("utf-8") if passphrase else None
        else:
            password = passphrase
        key = serialization.load_pem_private_key(private_key_pem.encode("utf-8"), password=password)
        if not isinstance(key, Ed25519PrivateKey):
            raise TypeError("PRIVATE_KEY_TYPE_NOT_ED25519")
        return key
    except Exception as exc:
        raise BinanceEd25519SignerError("BINANCE_READONLY_AUTH_FAILED") from None


def sign_payload(params: dict[str, Any], private_key_pem: str, passphrase: str | bytes | None = None) -> str:
    if not private_key_pem:
        raise BinanceEd25519SignerError("BINANCE_READONLY_AUTH_FAILED")
    query = canonical_query(params)
    key = load_ed25519_private_key(private_key_pem, passphrase)
    if isinstance(key, bytes):
        return _sign_with_seed(key, query.encode("utf-8"))
    signature = key.sign(query.encode("utf-8"))
    return base64.b64encode(signature).decode("ascii")


def sign_request(params: dict[str, Any], private_key_pem: str, passphrase: str | bytes | None = None) -> dict[str, Any]:
    payload = dict(params)
    payload["signature"] = sign_payload(payload, private_key_pem, passphrase)
    return payload
