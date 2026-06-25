from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest


ISOLATED_RUNTIME_ENV_KEYS = (
    "POWERSELL_DATA_DIR",
    "PAPER_STATE_PATH",
    "LOG_DIR",
    "POWERSELL_RUNTIME_DIR",
)

_SESSION_ROOT = Path(
    tempfile.mkdtemp(prefix="powersell_pytest_isolated_")
).resolve()

_ISOLATED_ENV = {
    "POWERSELL_DATA_DIR": str(_SESSION_ROOT),
    "PAPER_STATE_PATH": str(_SESSION_ROOT / "data" / "paper_state.json"),
    "LOG_DIR": str(_SESSION_ROOT / "logs"),
    "POWERSELL_RUNTIME_DIR": str(_SESSION_ROOT / "runtime"),
    "POWERSELL_PYTEST_ISOLATED_ROOT": str(_SESSION_ROOT),
    "POWERSELL_TEST_ISOLATION": "1",
}


def _assert_not_live_path(name: str, value: str) -> None:
    normalized = value.replace("\\", "/").upper()

    if "LIVE_PUBLIC" in normalized:
        raise RuntimeError(
            f"Pytest isolation refused unsafe runtime path: "
            f"{name}={value}"
        )


for directory in (
    _SESSION_ROOT / "data",
    _SESSION_ROOT / "logs",
    _SESSION_ROOT / "runtime",
):
    directory.mkdir(parents=True, exist_ok=True)

for env_name, env_value in _ISOLATED_ENV.items():
    _assert_not_live_path(env_name, env_value)
    os.environ[env_name] = env_value


@pytest.fixture(autouse=True)
def enforce_isolated_runtime_environment(
    monkeypatch: pytest.MonkeyPatch,
):
    """
    Reassert isolated runtime paths before every test.

    Tests may still override these variables explicitly through monkeypatch,
    but no test or child subprocess starts with a live PowerSell path.
    """
    for env_name, env_value in _ISOLATED_ENV.items():
        _assert_not_live_path(env_name, env_value)
        monkeypatch.setenv(env_name, env_value)

    yield


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_SESSION_ROOT, ignore_errors=True)