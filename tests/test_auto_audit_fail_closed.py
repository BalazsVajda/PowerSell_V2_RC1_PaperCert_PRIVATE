from __future__ import annotations

from pathlib import Path

import pytest

import powersell_auto_audit.gate as gate_module
from powersell_auto_audit.core import CommandResult, atomic_write_json
from powersell_auto_audit.gate import run_test_gate
from powersell_auto_audit.runner import AutoAuditSupervisor


def _supervisor(tmp_path: Path) -> AutoAuditSupervisor:
    return AutoAuditSupervisor(
        project_root=tmp_path / "project",
        data_dir=tmp_path / "data",
        python_executable="python",
    )


def _run_once(supervisor: AutoAuditSupervisor) -> int:
    return supervisor.run_forever(
        cycles=1,
        interval_seconds=30,
        offline=True,
        quick_scalp=False,
        breakout_momentum=False,
        scan_only=True,
        batch_timeout_seconds=60,
        test_timeout_seconds=60,
        wait_for_approval=False,
        approval_poll_seconds=1,
    )


def test_test_gate_isolates_pytest_and_smoke_from_live_paper_data(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = tmp_path / "project"
    project_root.mkdir()
    (project_root / "main.py").write_text("print('paper')\n", encoding="utf-8")
    live_data_dir = tmp_path / "live-data"
    calls: dict[str, dict[str, str]] = {}

    def fake_run_command(**kwargs: object) -> CommandResult:
        name = str(kwargs["name"])
        calls[name] = dict(kwargs["env"])  # type: ignore[arg-type]
        return CommandResult(
            name=name,
            command=list(kwargs["command"]),  # type: ignore[arg-type]
            returncode=0,
            started_at="2026-01-01T00:00:00+00:00",
            finished_at="2026-01-01T00:00:01+00:00",
            duration_seconds=1.0,
            stdout_path=str(kwargs["stdout_path"]),
            stderr_path=str(kwargs["stderr_path"]),
        )

    monkeypatch.setattr(gate_module, "run_command", fake_run_command)

    report = run_test_gate(
        batch_id="b1",
        project_root=project_root,
        data_dir=live_data_dir,
        python_executable="python",
        timeout_seconds=60,
    )

    live_path = str(live_data_dir.resolve())
    assert report["passed"] is True
    assert calls["validate-paper-state"]["POWERSELL_DATA_DIR"] == live_path
    assert calls["pytest"]["POWERSELL_DATA_DIR"] != live_path
    assert calls["offline-smoke"]["POWERSELL_DATA_DIR"] != live_path
    assert calls["pytest"]["POWERSELL_DATA_DIR"] != calls["offline-smoke"]["POWERSELL_DATA_DIR"]
    assert calls["pytest"]["OFFLINE_MODE"] == "true"
    assert calls["offline-smoke"]["OFFLINE_MODE"] == "true"


def test_interrupted_running_state_is_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    supervisor = _supervisor(tmp_path)
    atomic_write_json(
        supervisor.controller_state_path,
        {"status": "RUNNING", "batch_id": "batch-old"},
    )

    def unexpected_execute(**_kwargs: object) -> tuple[str, dict[str, object]]:
        raise AssertionError("interrupted state must not start a new batch")

    monkeypatch.setattr(supervisor, "execute_batch", unexpected_execute)

    assert _run_once(supervisor) == 0
    state = supervisor.state()
    assert state["status"] == "INTERRUPTED_REVIEW_REQUIRED"
    assert state["batch_id"] == "batch-old"
    assert state["blocked_reason"] == "PREVIOUS_BATCH_DID_NOT_COMPLETE"


@pytest.mark.parametrize(
    "status",
    ["TEST_FAILED", "RETEST_REQUIRED", "REJECTED", "INTERRUPTED_REVIEW_REQUIRED"],
)
def test_blocked_state_never_starts_a_new_batch(
    status: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    supervisor = _supervisor(tmp_path)
    atomic_write_json(
        supervisor.controller_state_path,
        {"status": status, "batch_id": "batch-blocked"},
    )

    def unexpected_execute(**_kwargs: object) -> tuple[str, dict[str, object]]:
        raise AssertionError(f"{status} must not start a new batch")

    monkeypatch.setattr(supervisor, "execute_batch", unexpected_execute)

    assert _run_once(supervisor) == 0
    assert supervisor.state()["status"] == status


def test_unknown_controller_state_is_blocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    supervisor = _supervisor(tmp_path)
    atomic_write_json(
        supervisor.controller_state_path,
        {"status": "SOMETHING_NEW", "batch_id": "batch-unknown"},
    )

    def unexpected_execute(**_kwargs: object) -> tuple[str, dict[str, object]]:
        raise AssertionError("unknown state must not start a new batch")

    monkeypatch.setattr(supervisor, "execute_batch", unexpected_execute)

    assert _run_once(supervisor) == 0
    state = supervisor.state()
    assert state["status"] == "UNKNOWN_STATE_BLOCKED"
    assert state["previous_status"] == "SOMETHING_NEW"


def test_approved_state_can_start_the_next_batch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    supervisor = _supervisor(tmp_path)
    atomic_write_json(
        supervisor.controller_state_path,
        {"status": "APPROVED", "batch_id": "batch-approved"},
    )
    called = 0

    def fake_execute(**_kwargs: object) -> tuple[str, dict[str, object]]:
        nonlocal called
        called += 1
        supervisor.set_state(status="AWAITING_APPROVAL", batch_id="batch-next")
        return "batch-next", {
            "critical_count": 0,
            "warning_count": 0,
            "tests_passed": True,
        }

    monkeypatch.setattr(supervisor, "execute_batch", fake_execute)

    assert _run_once(supervisor) == 0
    assert called == 1
