
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from binance_account_reader import BinanceAccountReader
from binance_account_schema import BLOCKED_PROFILES, KEY_TYPE_ED25519, READ_ONLY_PROFILES
from credential_store_windows import credential_audit, credential_store_reason, load_binance_read_credentials


@dataclass(frozen=True)
class BinanceReadOnlyCheck:
    key_type: str
    credentials_present: bool
    authentication_ok: bool
    account_read_ok: bool
    open_orders_read_ok: bool
    trade_permission_requested: bool
    trade_endpoint_available_in_code: bool
    execution_enabled: bool = False
    can_place_live_order: bool = False
    profile: str = "PUBLIC_ONLY"
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def validate_profile(profile: str) -> str:
    normalized = profile.upper()
    if normalized in BLOCKED_PROFILES:
        raise ValueError("BINANCE_PROFILE_BLOCKED")
    if normalized not in READ_ONLY_PROFILES:
        raise ValueError("BINANCE_PROFILE_UNKNOWN")
    return normalized


def trade_endpoint_available_in_code(client: object) -> bool:
    forbidden = ("order", "place_order", "cancel_order", "withdraw", "transfer")
    return any(hasattr(client, name) for name in forbidden)


def check_readonly_permissions(
    reader: BinanceAccountReader | None = None,
    *,
    profile: str = "ACCOUNT_READ_ONLY",
    required_key_type: str | None = None,
) -> BinanceReadOnlyCheck:
    profile = validate_profile(profile)
    creds = load_binance_read_credentials(required_key_type=required_key_type)
    key_type = creds.normalized_key_type if creds else KEY_TYPE_ED25519
    if creds is None and reader is None:
        reason = credential_store_reason() or "BINANCE_READONLY_CREDENTIALS_MISSING"
        return BinanceReadOnlyCheck(key_type, False, False, False, False, False, False, profile=profile, reason=reason)
    if reader is None:
        from binance_signed_client import BinanceSignedReadOnlyClient

        reader = BinanceAccountReader(BinanceSignedReadOnlyClient(creds))  # type: ignore[arg-type]
    elif hasattr(reader, "client") and hasattr(reader.client, "credentials"):
        key_type = reader.client.credentials.normalized_key_type
    auth_ok = False
    account_ok = False
    open_orders_ok = False
    reason = ""
    try:
        reader.account()
        auth_ok = True
        account_ok = True
        reader.open_orders()
        open_orders_ok = True
    except Exception as exc:
        reason = str(exc)
    return BinanceReadOnlyCheck(
        key_type=key_type,
        credentials_present=bool(creds is not None or reader is not None),
        authentication_ok=auth_ok,
        account_read_ok=account_ok,
        open_orders_read_ok=open_orders_ok,
        trade_permission_requested=False,
        trade_endpoint_available_in_code=trade_endpoint_available_in_code(reader.client),
        profile=profile,
        reason=reason,
    )


def print_readonly_check(check: BinanceReadOnlyCheck, audit: dict[str, object] | None = None) -> None:
    audit = audit or credential_audit(load_binance_read_credentials())
    print("BINANCE READ-ONLY CHECK:")
    print(f"- key_type: {check.key_type}")
    print(f"- credentials_present: {str(check.credentials_present).lower()}")
    print(f"- authentication_ok: {str(check.authentication_ok).lower()}")
    print(f"- account_read_ok: {str(check.account_read_ok).lower()}")
    print(f"- open_orders_read_ok: {str(check.open_orders_read_ok).lower()}")
    print(f"- trade_permission_requested: {str(check.trade_permission_requested).lower()}")
    print(f"- trade_endpoint_available_in_code: {str(check.trade_endpoint_available_in_code).lower()}")
    print("- execution_enabled: false")
    print("- can_place_live_order: false")
    print(f"- key_present: {str(audit.get('key_present', False)).lower()}")
    print(f"- api_key_present: {str(audit.get('api_key_present', False)).lower()}")
    print(f"- private_key_present: {str(audit.get('private_key_present', False)).lower()}")
    print(f"- key_fingerprint: {audit.get('key_fingerprint', '')}")
    if check.reason:
        print(f"- reason: {check.reason}")
