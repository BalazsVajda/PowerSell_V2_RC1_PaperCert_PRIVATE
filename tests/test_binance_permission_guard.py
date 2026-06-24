
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from binance_account_reader import BinanceAccountReader
from binance_account_schema import BinanceReadCredentials
from binance_permission_guard import check_readonly_permissions, trade_endpoint_available_in_code, validate_profile
from binance_signed_client import BinanceSignedReadOnlyClient


def mock_reader():
    def http_get(url, params, headers):
        if url.endswith("/api/v3/account"):
            return {"accountType": "SPOT", "balances": []}
        if url.endswith("/api/v3/openOrders"):
            return []
        return {"serverTime": 1000}

    return BinanceAccountReader(BinanceSignedReadOnlyClient(BinanceReadCredentials("KEY1234", "SECRET"), http_get=http_get, time_ms=lambda: 1000))


def test_permission_guard_readonly_check_mock():
    check = check_readonly_permissions(mock_reader())

    assert check.authentication_ok is True
    assert check.account_read_ok is True
    assert check.open_orders_read_ok is True
    assert check.trade_endpoint_available_in_code is False
    assert check.execution_enabled is False
    assert check.can_place_live_order is False


def test_live_trade_profile_blocked():
    with pytest.raises(ValueError):
        validate_profile("LIVE_TRADE")


def test_trade_endpoint_not_available_in_readonly_client():
    reader = mock_reader()

    assert trade_endpoint_available_in_code(reader.client) is False


def test_missing_credentials_fail_closed(monkeypatch):
    monkeypatch.delenv("BINANCE_READ_API_KEY", raising=False)
    monkeypatch.delenv("BINANCE_READ_SECRET", raising=False)
    monkeypatch.setattr("credential_store_windows._read_dpapi_credential", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("credential_store_windows._read_windows_credential", lambda _target: None)

    check = check_readonly_permissions(None)

    assert check.reason == "BINANCE_READONLY_CREDENTIALS_MISSING"
    assert check.can_place_live_order is False


def test_report_cli_does_not_start_loop_without_credentials(tmp_path):
    project = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env.pop("BINANCE_READ_API_KEY", None)
    env.pop("BINANCE_READ_SECRET", None)
    bootstrap = """
import sys
import credential_store_windows as store

store._read_dpapi_credential = lambda *_args, **_kwargs: None
store._read_windows_credential = lambda _target: None

import main

sys.argv = ["main.py", "--check-binance-readonly"]
raise SystemExit(main.main())
"""
    result = subprocess.run(
        [sys.executable, "-c", bootstrap],
        cwd=project,
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )

    assert "BINANCE READ-ONLY CHECK:" in result.stdout
    assert "BINANCE_READONLY_CREDENTIALS_MISSING" in result.stdout
    assert "RUNTIME_LOCK=ACTIVE" not in result.stdout
    assert "can_place_live_order: false" in result.stdout


def test_help_lists_binance_flags():
    project = Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, "main.py", "--help"], cwd=project, capture_output=True, text=True, check=True)

    assert "--check-binance-readonly" in result.stdout
    assert "--binance-account-snapshot" in result.stdout
    assert "--reconcile-binance-account" in result.stdout
