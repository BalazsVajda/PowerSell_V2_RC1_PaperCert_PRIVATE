from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from .audit import audit_batch, write_audit_report
from .collect import capture_log_offsets
from .core import (
    RESTART_FOR_CODE_CHANGE,
    SupervisorLock,
    atomic_write_json,
    compact_utc_timestamp,
    load_json,
    run_command,
    safe_process_env,
    source_fingerprint,
    utc_now_iso,
)
from .gate import build_approval_request, decision_is_current, run_test_gate


class AutoAuditSupervisor:
    def __init__(
        self,
        *,
        project_root: str | Path,
        data_dir: str | Path,
        python_executable: str,
    ):
        self.project_root = Path(project_root).resolve()
        self.data_dir = Path(data_dir).resolve()
        self.python_executable = python_executable
        self.log_dir = self.data_dir / "logs"
        self.state_path = self.data_dir / "state" / "paper_state.json"
        self.report_root = self.data_dir / "reports" / "auto_audit"
        self.runtime_root = self.data_dir / "runtime" / "auto_audit"
        self.controller_state_path = self.runtime_root / "controller_state.json"
        self.lock_path = self.runtime_root / "supervisor.lock"
        self.report_root.mkdir(parents=True, exist_ok=True)
        self.runtime_root.mkdir(parents=True, exist_ok=True)

    def batch_dir(self, batch_id: str) -> Path:
        return self.report_root / batch_id

    def state(self) -> dict[str, Any]:
        return load_json(self.controller_state_path, {}) or {}

    def set_state(self, **updates: Any) -> dict[str, Any]:
        state = self.state()
        state.update(updates, updated_at=utc_now_iso())
        atomic_write_json(self.controller_state_path, state)
        return state

    def new_batch_id(self) -> str:
        return f"batch-{compact_utc_timestamp()}-{uuid4().hex[:8]}"

    def build_batch_command(
        self,
        *,
        cycles: int,
        interval_seconds: int,
        offline: bool,
        quick_scalp: bool,
        breakout_momentum: bool,
        scan_only: bool,
    ) -> list[str]:
        if cycles <= 0:
            raise ValueError("CYCLES_MUST_BE_POSITIVE")
        if interval_seconds < 30:
            raise ValueError("INTERVAL_MINIMUM_IS_30_SECONDS")
        command = [
            self.python_executable,
            "main.py",
            "--loop",
            "--max-cycles",
            str(cycles),
            "--interval-seconds",
            str(interval_seconds),
            "--mode",
            "paper",
        ]
        if offline:
            command.append("--offline")
        if quick_scalp:
            command.append("--quick-scalp")
        if breakout_momentum:
            command.append("--breakout-momentum")
        if scan_only:
            command.append("--scan-only")
        return command

    def execute_batch(
        self,
        *,
        cycles: int,
        interval_seconds: int,
        offline: bool,
        quick_scalp: bool,
        breakout_momentum: bool,
        scan_only: bool,
        batch_timeout_seconds: int,
        test_timeout_seconds: int,
    ) -> tuple[str, dict[str, Any]]:
        batch_id = self.new_batch_id()
        batch_dir = self.batch_dir(batch_id)
        batch_dir.mkdir(parents=True, exist_ok=False)
        offsets = capture_log_offsets(self.log_dir)
        batch_start_fingerprint = source_fingerprint(self.project_root)
        started_at = utc_now_iso()
        command = self.build_batch_command(
            cycles=cycles,
            interval_seconds=interval_seconds,
            offline=offline,
            quick_scalp=quick_scalp,
            breakout_momentum=breakout_momentum,
            scan_only=scan_only,
        )
        meta = {
            "batch_id": batch_id,
            "started_at": started_at,
            "expected_cycles": cycles,
            "interval_seconds": interval_seconds,
            "command": command,
            "paper_only": True,
            "automatic_code_changes_allowed": False,
            "batch_start_source_fingerprint": batch_start_fingerprint,
            "offsets": offsets,
        }
        atomic_write_json(batch_dir / "batch_meta.json", meta)
        self.set_state(status="RUNNING", batch_id=batch_id, expected_cycles=cycles)
        env = safe_process_env()
        env.update(
            POWERSELL_DATA_DIR=str(self.data_dir),
            OFFLINE_MODE="true" if offline else "false",
        )
        result = run_command(
            name="powersell-batch",
            command=command,
            cwd=self.project_root,
            env=env,
            stdout_path=batch_dir / "runner.stdout.log",
            stderr_path=batch_dir / "runner.stderr.log",
            timeout_seconds=batch_timeout_seconds,
        )
        atomic_write_json(batch_dir / "runner_result.json", result.to_dict())
        report = audit_batch(
            batch_id=batch_id,
            log_dir=self.log_dir,
            state_path=self.state_path,
            offsets=offsets,
            expected_cycles=cycles,
            process_exit_code=result.returncode,
            started_at=started_at,
            finished_at=result.finished_at,
        )
        report_paths = write_audit_report(report, batch_dir)
        tests = run_test_gate(
            batch_id=batch_id,
            project_root=self.project_root,
            data_dir=self.data_dir,
            python_executable=self.python_executable,
            timeout_seconds=test_timeout_seconds,
        )
        request = build_approval_request(batch_id=batch_id, project_root=self.project_root, batch_dir=batch_dir)
        self.set_state(
            status="AWAITING_APPROVAL" if tests["passed"] else "TEST_FAILED",
            batch_id=batch_id,
            critical_count=report.critical_count,
            warning_count=report.warning_count,
            tests_passed=tests["passed"],
            audit_report=report_paths["json"],
            approval_request=str(batch_dir / "approval_request.json"),
        )
        return batch_id, request

    def rerun_test_gate(self, *, batch_id: str, timeout_seconds: int) -> dict[str, Any]:
        target = self.batch_dir(batch_id)
        if not target.exists():
            raise ValueError("BATCH_NOT_FOUND")
        tests = run_test_gate(
            batch_id=batch_id,
            project_root=self.project_root,
            data_dir=self.data_dir,
            python_executable=self.python_executable,
            timeout_seconds=timeout_seconds,
        )
        request = build_approval_request(batch_id=batch_id, project_root=self.project_root, batch_dir=target)
        (target / "decision.json").unlink(missing_ok=True)
        self.set_state(
            status="AWAITING_APPROVAL" if tests["passed"] else "TEST_FAILED",
            batch_id=batch_id,
            tests_passed=tests["passed"],
        )
        return request

    def wait_for_decision(self, *, batch_id: str, poll_seconds: int) -> tuple[str, bool]:
        target = self.batch_dir(batch_id)
        decision_path = target / "decision.json"
        while True:
            decision = load_json(decision_path, {}) or {}
            if decision.get("decision") in {"APPROVED", "REJECTED"}:
                if not decision_is_current(decision=decision, project_root=self.project_root, batch_dir=target):
                    self.set_state(status="RETEST_REQUIRED", batch_id=batch_id)
                    return "RETEST_REQUIRED", False
                if decision["decision"] == "REJECTED":
                    self.set_state(status="REJECTED", batch_id=batch_id, decision=decision)
                    return "REJECTED", False
                meta = load_json(target / "batch_meta.json", {}) or {}
                code_changed = meta.get("batch_start_source_fingerprint") != source_fingerprint(self.project_root)
                self.set_state(status="APPROVED", batch_id=batch_id, decision=decision, code_changed=code_changed)
                return "APPROVED", code_changed
            time.sleep(max(1, poll_seconds))

    def run_forever(
        self,
        *,
        cycles: int,
        interval_seconds: int,
        offline: bool,
        quick_scalp: bool,
        breakout_momentum: bool,
        scan_only: bool,
        batch_timeout_seconds: int,
        test_timeout_seconds: int,
        wait_for_approval: bool,
        approval_poll_seconds: int,
    ) -> int:
        blocked_states = {
            "TEST_FAILED",
            "RETEST_REQUIRED",
            "REJECTED",
            "INTERRUPTED_REVIEW_REQUIRED",
            "UNKNOWN_STATE_BLOCKED",
        }
        with SupervisorLock(self.lock_path):
            while True:
                existing = self.state()
                status = str(existing.get("status", "")).strip().upper()
                existing_batch_id = str(existing.get("batch_id", "")).strip()

                if status == "RUNNING":
                    self.set_state(
                        status="INTERRUPTED_REVIEW_REQUIRED",
                        batch_id=existing_batch_id,
                        blocked_reason="PREVIOUS_BATCH_DID_NOT_COMPLETE",
                    )
                    print(
                        "SUPERVISOR_BLOCKED status=INTERRUPTED_REVIEW_REQUIRED "
                        f"batch_id={existing_batch_id or '-'}"
                    )
                    return 0

                if status == "AWAITING_APPROVAL":
                    if not existing_batch_id:
                        self.set_state(
                            status="UNKNOWN_STATE_BLOCKED",
                            batch_id="",
                            previous_status=status,
                            blocked_reason="MISSING_BATCH_ID",
                        )
                        print("SUPERVISOR_BLOCKED status=UNKNOWN_STATE_BLOCKED batch_id=-")
                        return 0
                    batch_id = existing_batch_id
                elif status in blocked_states:
                    print(f"SUPERVISOR_BLOCKED status={status} batch_id={existing_batch_id or '-'}")
                    return 0
                elif status not in {"", "APPROVED"}:
                    self.set_state(
                        status="UNKNOWN_STATE_BLOCKED",
                        batch_id=existing_batch_id,
                        previous_status=status,
                        blocked_reason="UNRECOGNIZED_CONTROLLER_STATE",
                    )
                    print(
                        "SUPERVISOR_BLOCKED status=UNKNOWN_STATE_BLOCKED "
                        f"batch_id={existing_batch_id or '-'}"
                    )
                    return 0
                else:
                    batch_id, request = self.execute_batch(
                        cycles=cycles,
                        interval_seconds=interval_seconds,
                        offline=offline,
                        quick_scalp=quick_scalp,
                        breakout_momentum=breakout_momentum,
                        scan_only=scan_only,
                        batch_timeout_seconds=batch_timeout_seconds,
                        test_timeout_seconds=test_timeout_seconds,
                    )
                    print(
                        f"BATCH_AUDITED batch_id={batch_id} critical={request['critical_count']} "
                        f"warnings={request['warning_count']} tests_passed={str(request['tests_passed']).lower()}"
                    )

                if not wait_for_approval:
                    return 0

                pending = str(self.state().get("status", "AWAITING_APPROVAL")).strip().upper()
                if pending != "AWAITING_APPROVAL":
                    print(f"SUPERVISOR_BLOCKED status={pending} batch_id={batch_id}")
                    return 0

                print(f"AWAITING_APPROVAL batch_id={batch_id}")
                decision, code_changed = self.wait_for_decision(
                    batch_id=batch_id,
                    poll_seconds=approval_poll_seconds,
                )
                if decision == "REJECTED":
                    return 0
                if decision == "RETEST_REQUIRED":
                    return 1
                if code_changed:
                    return RESTART_FOR_CODE_CHANGE


def status_json(supervisor: AutoAuditSupervisor) -> str:
    state = supervisor.state()
    batch_id = str(state.get("batch_id", ""))
    if batch_id:
        batch_dir = supervisor.batch_dir(batch_id)
        state["approval_request"] = load_json(batch_dir / "approval_request.json", {}) or {}
        state["decision"] = load_json(batch_dir / "decision.json", {}) or {}
    return json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True)
