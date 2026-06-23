
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

SOURCE = "BINANCE_USER_DATA_READ_ONLY"
READ_ONLY_PROFILES = ("PUBLIC_ONLY", "ACCOUNT_READ_ONLY")
BLOCKED_PROFILES = ("SPOT_TESTNET", "FUTURES_TESTNET", "LIVE_TRADE")
KEY_TYPE_ED25519 = "ED25519"
KEY_TYPE_HMAC = "HMAC"
SUPPORTED_KEY_TYPES = (KEY_TYPE_ED25519, KEY_TYPE_HMAC)


@dataclass(frozen=True)
class BinanceReadCredentials:
    api_key: str
    secret: str = ""
    source: str = "UNKNOWN"
    key_type: str = KEY_TYPE_HMAC
    private_key_pem: str = ""
    private_key_passphrase: str = ""
    encrypted_private_key_path: str = ""

    @property
    def key_present(self) -> bool:
        if self.normalized_key_type == KEY_TYPE_ED25519:
            return bool(self.api_key and self.private_key_present)
        if self.normalized_key_type == KEY_TYPE_HMAC:
            return bool(self.api_key and self.secret)
        return False

    @property
    def private_key_present(self) -> bool:
        return bool(self.private_key_pem or self.encrypted_private_key_path)

    @property
    def normalized_key_type(self) -> str:
        return str(self.key_type or "").strip().upper()


@dataclass(frozen=True)
class BinanceAccountSnapshot:
    timestamp_hu: str
    account_type: str
    nonzero_balances: list[dict[str, Any]]
    locked_balances: list[dict[str, Any]]
    open_order_count: int
    recent_trade_count: int
    commission_rates: dict[str, Any]
    server_time_drift_ms: int
    source: str = SOURCE

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ReconciliationReport:
    status: str
    reasons: list[str]
    recommended_action: str = "NO_TRADE"
    can_place_live_order: bool = False
    execution_enabled: bool = False
    source: str = SOURCE

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
