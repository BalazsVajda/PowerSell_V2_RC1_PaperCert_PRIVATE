"""Compatibility entrypoint for the deterministic PowerSell batch auditor."""

from powersell_auto_audit import AuditReport, Finding, audit_batch, capture_log_offsets, report_markdown, source_fingerprint, write_audit_report

__all__ = ["AuditReport", "Finding", "audit_batch", "capture_log_offsets", "report_markdown", "source_fingerprint", "write_audit_report"]
