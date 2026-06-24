from __future__ import annotations

import json
from pathlib import Path

import pytest

from powersell_auto_audit.core import atomic_write_json, source_fingerprint
from powersell_auto_audit.gate import approve_batch, build_approval_request, reject_batch


def _material(project: Path, batch: Path, *, critical: int = 0, passed: bool = True) -> None:
    project.mkdir(parents=True, exist_ok=True)
    (project / "main.py").write_text("print('paper')\n", encoding="utf-8")
    batch.mkdir(parents=True, exist_ok=True)
    atomic_write_json(batch / "audit_report.json", {"critical_count": critical, "warning_count": 0})
    atomic_write_json(
        batch / "test_report.json",
        {"passed": passed, "source_fingerprint": source_fingerprint(project)},
    )
    build_approval_request(batch_id="b1", project_root=project, batch_dir=batch)


def test_clean_tested_batch_can_be_approved(tmp_path: Path) -> None:
    project = tmp_path / "project"
    batch = tmp_path / "batch"
    _material(project, batch)

    decision = approve_batch(
        batch_id="b1",
        project_root=project,
        batch_dir=batch,
        approver="Balazs",
    )

    assert decision["decision"] == "APPROVED"
    assert json.loads((batch / "decision.json").read_text())["approver"] == "Balazs"


def test_source_change_requires_retest(tmp_path: Path) -> None:
    project = tmp_path / "project"
    batch = tmp_path / "batch"
    _material(project, batch)
    (project / "main.py").write_text("print('changed')\n", encoding="utf-8")

    with pytest.raises(ValueError, match="SOURCE_CHANGED_RETEST_REQUIRED"):
        approve_batch(
            batch_id="b1",
            project_root=project,
            batch_dir=batch,
            approver="Balazs",
        )


def test_critical_batch_requires_explicit_reason(tmp_path: Path) -> None:
    project = tmp_path / "project"
    batch = tmp_path / "batch"
    _material(project, batch, critical=1)

    with pytest.raises(ValueError, match="CRITICAL_FINDINGS_REQUIRE_EXPLICIT_ACCEPTANCE"):
        approve_batch(
            batch_id="b1",
            project_root=project,
            batch_dir=batch,
            approver="Balazs",
        )
    with pytest.raises(ValueError, match="CRITICAL_ACCEPTANCE_REASON_TOO_SHORT"):
        approve_batch(
            batch_id="b1",
            project_root=project,
            batch_dir=batch,
            approver="Balazs",
            accept_critical=True,
            reason="fixed",
        )

    decision = approve_batch(
        batch_id="b1",
        project_root=project,
        batch_dir=batch,
        approver="Balazs",
        accept_critical=True,
        reason="A gyökérok javítva és a teljes tesztkapu sikeres.",
    )
    assert decision["accepted_critical_findings"] is True


def test_rejection_is_audited(tmp_path: Path) -> None:
    batch = tmp_path / "batch"
    batch.mkdir()

    decision = reject_batch(
        batch_id="b2",
        batch_dir=batch,
        approver="Balazs",
        reason="További vizsgálat kell.",
    )

    assert decision["decision"] == "REJECTED"
