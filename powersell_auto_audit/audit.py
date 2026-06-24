from __future__ import annotations

from pathlib import Path
from typing import Mapping

from .checks import run_checks
from .context import build_context, metrics
from .core import AuditReport, utc_now_iso
from .reporting import report_markdown, suggestions, write_audit_report


def audit_batch(
    *,
    batch_id: str,
    log_dir: str | Path,
    state_path: str | Path,
    offsets: Mapping[str, int],
    expected_cycles: int,
    process_exit_code: int,
    started_at: str,
    finished_at: str | None = None,
) -> AuditReport:
    context = build_context(
        log_dir=log_dir,
        state_path=state_path,
        offsets=offsets,
        expected_cycles=expected_cycles,
        process_exit_code=process_exit_code,
    )
    findings = run_checks(context)
    return AuditReport(
        batch_id=batch_id,
        started_at=started_at,
        finished_at=finished_at or utc_now_iso(),
        expected_cycles=expected_cycles,
        observed_cycles=context.observed_cycles,
        process_exit_code=process_exit_code,
        metrics=metrics(context),
        findings=findings,
        suggestions=suggestions(findings),
        source_files=context.source_files,
    )


__all__ = ["audit_batch", "report_markdown", "write_audit_report"]
