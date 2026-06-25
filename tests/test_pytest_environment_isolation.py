from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


RUNTIME_ENV_KEYS = (
    "POWERSELL_DATA_DIR",
    "PAPER_STATE_PATH",
    "LOG_DIR",
    "POWERSELL_RUNTIME_DIR",
)


def _is_inside(child: Path, parent: Path) -> bool:
    child_resolved = child.resolve()
    parent_resolved = parent.resolve()

    try:
        child_resolved.relative_to(parent_resolved)
        return True
    except ValueError:
        return False


def test_pytest_runtime_environment_is_isolated():
    root = Path(os.environ["POWERSELL_PYTEST_ISOLATED_ROOT"])

    assert os.environ["POWERSELL_TEST_ISOLATION"] == "1"
    assert root.exists()

    for env_name in RUNTIME_ENV_KEYS:
        value = os.environ[env_name]

        assert "LIVE_PUBLIC" not in value.replace("\\", "/").upper()
        assert _is_inside(Path(value), root)


def test_subprocess_without_explicit_env_inherits_isolation():
    script = """
import json
import os

keys = (
    "POWERSELL_DATA_DIR",
    "PAPER_STATE_PATH",
    "LOG_DIR",
    "POWERSELL_RUNTIME_DIR",
    "POWERSELL_PYTEST_ISOLATED_ROOT",
    "POWERSELL_TEST_ISOLATION",
)

print(json.dumps({key: os.environ.get(key) for key in keys}))
"""

    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=True,
    )

    inherited = json.loads(result.stdout)
    root = Path(inherited["POWERSELL_PYTEST_ISOLATED_ROOT"])

    assert inherited["POWERSELL_TEST_ISOLATION"] == "1"

    for env_name in RUNTIME_ENV_KEYS:
        value = inherited[env_name]

        assert value
        assert "LIVE_PUBLIC" not in value.replace("\\", "/").upper()
        assert _is_inside(Path(value), root)