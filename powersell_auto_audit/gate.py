from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, Mapping

from .core import (
    CommandResult,
    atomic_write_json,
    load_json,
    run_command,
    safe_process_env,
    sha256_file,
    source_fingerprint,
    utc_now_iso,
)


def run_test_gate(
    *,
    batch_id: str,
    project_root: str | Path,
    data_dir: str | Path,
    python_executable: str,
    timeout_seconds: int,
) -> dict[str, Any]:
    root = Path(project_root).resolve()
    live_data_dir = Path(data_dir).resolve()
    batch_dir = live_data_dir / "reports" / "auto_audit" / batch_id
    test_logs = batch_dir / "tests"
    test_logs.mkdir(parents=True, exist_ok=True)

    live_env = safe_process_env()
    live_env["POWERSELL_DATA_DIR"] = str(live_data_dir)

    results: list[CommandResult] = []
    results.append(
        run_command(
            name="validate-paper-state",
            command=[python_executable, "main.py", "--validate-paper-state"],
            cwd=root,
            env=live_env,
            stdout_path=test_logs / "validate-paper-state.stdout.log",
            stderr_path=test_logs / "validate-paper-state.stderr.log",
            timeout_seconds=timeout_seconds,
        )
    )

    with tempfile.TemporaryDirectory(prefix="powersell-test-gate-") as temporary:
        temporary_root = Path(temporary)

        pytest_data = temporary_root / "pytest-data"
        pytest_env = safe_process_env(live_env)
        pytest_env.update(
            POWERSELL_DATA_DIR=str(pytest_data),
            OFFLINE_MODE="true",
        )
        results.append(
            run_command(
                name="pytest",
                command=[python_executable, "-m", "pytest", "-q"],
                cwd=root,
                env=pytest_env,
                stdout_path=test_logs / "pytest.stdout.log",
                stderr_path=test_logs / "pytest.stderr.log",
                timeout_seconds=timeout_seconds,
            )
        )

        smoke_data = temporary_root / "smoke-data"
        smoke_env = safe_process_env(live_env)
        smoke_env.update(
            POWERSELL_DATA_DIR=str(smoke_data),
            OFFLINE_MODE="true",
        )
        results.append(
            run_command(
                name="offline-smoke",
                command=[
                    python_executable,
                    "main.py",
                    "--offline",
                    "--loop",
                    "--max-cycles",
                    "1",
                    "--interval-seconds",
                    "30",
                    "--mode",
                    "paper",
                ],
                cwd=root,
                env=smoke_env,
                stdout_path=test_logs / "offline-smoke.stdout.log",
                stderr_path=test_logs / "offline-smoke.stderr.log",
                timeout_seconds=timeout_seconds,
            )
        )

    report = {
        "batch_id": batch_id,
        "tested_at": utc_now_iso(),
        "source_fingerprint": source_fingerprint(root),
        "passed": all(result.passed for result in results),
        "results": [result.to_dict() for result in results],
    }
    path = atomic_write_json(batch_dir / "test_report.json", report)
    report["test_report_sha256"] = sha256_file(path)
    return report


def build_approval_request(
    *,
    batch_id: str,
    project_root: str | Path,
    batch_dir: str | Path,
) -> dict[str, Any]:
    target = Path(batch_dir)
    audit_path = target / "audit_report.json"
    test_path = target / "test_report.json"
    audit = load_json(audit_path, {}) or {}
    tests = load_json(test_path, {}) or {}
    request = {
        "batch_id": batch_id,
        "created_at": utc_now_iso(),
        "status": "AWAITING_APPROVAL" if bool(tests.get("passed", False)) else "TEST_FAILED",
        "critical_count": int(audit.get("critical_count", 0) or 0),
        "warning_count": int(audit.get("warning_count", 0) or 0),
        "tests_passed": bool(tests.get("passed", False)),
        "audit_report_sha256": sha256_file(audit_path) if audit_path.exists() else "",
        "test_report_sha256": sha256_file(test_path) if test_path.exists() else "",
        "tested_source_fingerprint": str(tests.get("source_fingerprint", "")),
        "current_source_fingerprint": source_fingerprint(project_root),
        "automatic_code_changes_allowed": False,
        "human_approval_required": True,
    }
    atomic_write_json(target / "approval_request.json", request)
    return request


def validate_approval_material(
    *,
    project_root: str | Path,
    batch_dir: str | Path,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    target = Path(batch_dir)
    audit = load_json(target / "audit_report.json", {}) or {}
    tests = load_json(target / "test_report.json", {}) or {}
    request = load_json(target / "approval_request.json", {}) or {}
    if not audit or not tests or not request:
        raise ValueError("APPROVAL_MATERIAL_MISSING")
    if not tests.get("passed"):
        raise ValueError("TEST_GATE_NOT_PASSED")
    if request.get("audit_report_sha256") != sha256_file(target / "audit_report.json"):
        raise ValueError("AUDIT_REPORT_CHANGED")
    if request.get("test_report_sha256") != sha256_file(target / "test_report.json"):
        raise ValueError("TEST_REPORT_CHANGED")
    current = source_fingerprint(project_root)
    if tests.get("source_fingerprint") != current:
        raise ValueError("SOURCE_CHANGED_RETEST_REQUIRED")
    if request.get("tested_source_fingerprint") != current:
        raise ValueError("APPROVAL_REQUEST_STALE")
    return audit, tests, request


def approve_batch(
    *,
    batch_id: str,
    project_root: str | Path,
    batch_dir: str | Path,
    approver: str,
    reason: str = "",
    accept_critical: bool = False,
) -> dict[str, Any]:
    audit, tests, request = validate_approval_material(project_root=project_root, batch_dir=batch_dir)
    critical_count = int(audit.get("critical_count", 0) or 0)
    if critical_count and not accept_critical:
        raise ValueError("CRITICAL_FINDINGS_REQUIRE_EXPLICIT_ACCEPTANCE")
    if critical_count and len(reason.strip()) < 20:
        raise ValueError("CRITICAL_ACCEPTANCE_REASON_TOO_SHORT")
    if not approver.strip():
        raise ValueError("APPROVER_REQUIRED")
    decision = {
        "batch_id": batch_id,
        "decision": "APPROVED",
        "decided_at": utc_now_iso(),
        "approver": approver.strip(),
        "reason": reason.strip(),
        "accepted_critical_findings": bool(critical_count and accept_critical),
        "critical_count": critical_count,
        "audit_report_sha256": request["audit_report_sha256"],
        "test_report_sha256": request["test_report_sha256"],
        "source_fingerprint": tests["source_fingerprint"],
    }
    atomic_write_json(Path(batch_dir) / "decision.json", decision)
    return decision


def reject_batch(
    *,
    batch_id: str,
    batch_dir: str | Path,
    approver: str,
    reason: str,
) -> dict[str, Any]:
    if not approver.strip() or not reason.strip():
        raise ValueError("APPROVER_AND_REASON_REQUIRED")
    decision = {
        "batch_id": batch_id,
        "decision": "REJECTED",
        "decided_at": utc_now_iso(),
        "approver": approver.strip(),
        "reason": reason.strip(),
    }
    atomic_write_json(Path(batch_dir) / "decision.json", decision)
    return decision


def decision_is_current(
    *,
    decision: Mapping[str, Any],
    project_root: str | Path,
    batch_dir: str | Path,
) -> bool:
    target = Path(batch_dir)
    if str(decision.get("decision")) != "APPROVED":
        return True
    return (
        decision.get("source_fingerprint") == source_fingerprint(project_root)
        and decision.get("audit_report_sha256") == sha256_file(target / "audit_report.json")
        and decision.get("test_report_sha256") == sha256_file(target / "test_report.json")
    )
