
from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
import time
import urllib.parse
import urllib.request
from typing import Any, Callable

from binance_account_schema import KEY_TYPE_ED25519, KEY_TYPE_HMAC, BinanceReadCredentials
from binance_ed25519_signer import BinanceEd25519SignerError, sign_request as sign_ed25519_request
from credential_store_windows import redact_secret_text

BASE_URL = "https://api.binance.com"
ALLOWED_USER_DATA_ENDPOINTS = {
    "GET /api/v3/account",
    "GET /api/v3/openOrders",
    "GET /api/v3/allOrders",
    "GET /api/v3/myTrades",
    "GET /api/v3/account/commission",
}
BLOCKED_ENDPOINT_MARKERS = ("POST /api/v3/order", "DELETE /api/v3/order", "withdraw", "transfer", "cancelReplace")
HttpGet = Callable[[str, dict[str, Any], dict[str, str]], Any]


class BinanceSignedClientError(RuntimeError):
    pass


class BinanceSignedReadOnlyClient:
    def __init__(self, credentials: BinanceReadCredentials, *, base_url: str = BASE_URL, recv_window: int = 5000, http_get: HttpGet | None = None, time_ms: Callable[[], int] | None = None) -> None:
        self.credentials = credentials
        self.base_url = base_url.rstrip("/")
        self.recv_window = int(recv_window)
        self._http_get = http_get or self._urllib_get
        self._time_ms = time_ms or (lambda: int(time.time() * 1000))
        self.warnings: list[str] = []

    def sign_request(self, params: dict[str, Any]) -> dict[str, Any]:
        key_type = self.credentials.normalized_key_type
        if key_type == KEY_TYPE_ED25519:
            private_key_pem = self._ed25519_private_key_pem()
            try:
                return sign_ed25519_request(params, private_key_pem, self.credentials.private_key_passphrase)
            except BinanceEd25519SignerError as exc:
                raise BinanceSignedClientError("BINANCE_READONLY_AUTH_FAILED") from None
        if key_type == KEY_TYPE_HMAC:
            self._warn_hmac_deprecated()
            return self._sign_hmac(params)
        raise BinanceSignedClientError("BINANCE_READONLY_AUTH_FAILED")

    def sign_params(self, params: dict[str, Any]) -> dict[str, Any]:
        return self.sign_request(params)

    def _sign_hmac(self, params: dict[str, Any]) -> dict[str, Any]:
        if not self.credentials.secret:
            raise BinanceSignedClientError("BINANCE_READONLY_AUTH_FAILED")
        payload = dict(params)
        query = urllib.parse.urlencode(payload, doseq=True)
        signature = hmac.new(self.credentials.secret.encode("utf-8"), query.encode("utf-8"), hashlib.sha256).hexdigest()
        payload["signature"] = signature
        return payload

    def _ed25519_private_key_pem(self) -> str:
        if self.credentials.private_key_pem:
            return self.credentials.private_key_pem
        if self.credentials.encrypted_private_key_path:
            try:
                return Path(self.credentials.encrypted_private_key_path).read_text(encoding="utf-8")
            except Exception:
                raise BinanceSignedClientError("BINANCE_READONLY_AUTH_FAILED") from None
        raise BinanceSignedClientError("BINANCE_READONLY_AUTH_FAILED")

    def _warn_hmac_deprecated(self) -> None:
        if "HMAC_KEY_DEPRECATED" not in self.warnings:
            self.warnings.append("HMAC_KEY_DEPRECATED")

    def signed_get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        marker = f"GET {path}"
        if marker not in ALLOWED_USER_DATA_ENDPOINTS:
            raise BinanceSignedClientError(f"READ_ONLY_ENDPOINT_NOT_ALLOWED: {path}")
        payload = dict(params or {})
        payload.setdefault("timestamp", self._time_ms())
        payload.setdefault("recvWindow", self.recv_window)
        signed = self.sign_request(payload)
        headers = {"X-MBX-APIKEY": self.credentials.api_key}
        try:
            return self._http_get(f"{self.base_url}{path}", signed, headers)
        except Exception as exc:
            raise BinanceSignedClientError(redact_secret_text(f"BINANCE_READONLY_REQUEST_FAILED: {exc}", self.credentials)) from None

    def server_time(self) -> int:
        data = self._http_get(f"{self.base_url}/api/v3/time", {}, {})
        return int(data.get("serverTime", 0))

    def server_time_drift_ms(self) -> int:
        return int(self.server_time() - self._time_ms())

    def verify_time_drift(self, max_abs_drift_ms: int = 1000) -> dict[str, Any]:
        drift = self.server_time_drift_ms()
        return {"server_time_drift_ms": drift, "ok": abs(drift) <= int(max_abs_drift_ms)}

    @staticmethod
    def _urllib_get(url: str, params: dict[str, Any], headers: dict[str, str]) -> Any:
        query = urllib.parse.urlencode(params, doseq=True)
        request = urllib.request.Request(f"{url}?{query}", headers=headers)
        with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 signed read-only user data
            return json.loads(response.read().decode("utf-8"))
