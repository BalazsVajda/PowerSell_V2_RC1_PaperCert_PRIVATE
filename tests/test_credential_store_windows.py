
import os

from binance_account_schema import BinanceReadCredentials
from credential_store_windows import credential_audit, key_fingerprint, load_binance_read_credentials, redact_secret_text


def test_env_credentials_fallback(monkeypatch):
    monkeypatch.setenv("BINANCE_READ_API_KEY", "READKEY1234")
    monkeypatch.setenv("BINANCE_READ_SECRET", "SECRET5678")
    monkeypatch.setattr("credential_store_windows._read_dpapi_credential", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("credential_store_windows._read_windows_credential", lambda _target: None)

    creds = load_binance_read_credentials()

    assert creds.api_key == "READKEY1234"
    assert creds.secret == "SECRET5678"
    assert creds.source == "ENV"


def test_key_and_secret_are_redacted_from_text():
    creds = BinanceReadCredentials("READKEY1234", "SECRET5678")

    redacted = redact_secret_text("bad READKEY1234 SECRET5678", creds)

    assert "READKEY1234" not in redacted
    assert "SECRET5678" not in redacted
    assert "<redacted>" in redacted


def test_audit_contains_only_fingerprint(monkeypatch):
    creds = BinanceReadCredentials("READKEY1234", "SECRET5678")

    audit = credential_audit(creds)

    assert audit["key_present"] is True
    assert audit["key_fingerprint"] == key_fingerprint("READKEY1234")
    assert "READKEY1234" not in str(audit)
    assert "SECRET5678" not in str(audit)


def test_missing_credentials_is_safe(monkeypatch):
    monkeypatch.delenv("BINANCE_READ_API_KEY", raising=False)
    monkeypatch.delenv("BINANCE_READ_SECRET", raising=False)
    monkeypatch.setattr("credential_store_windows._read_dpapi_credential", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("credential_store_windows._read_windows_credential", lambda _target: None)

    assert load_binance_read_credentials() is None
