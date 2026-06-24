from __future__ import annotations

import json
from pathlib import Path

from .core import CRITICAL, INFO, AuditReport, Finding, atomic_write_json, atomic_write_text, sha256_file


def suggestions(findings: list[Finding]) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for item in findings:
        if item.severity == INFO:
            continue
        category = "🚫 Rossz irány kockázata" if item.severity == CRITICAL else "⚠️ Lehetséges vakfolt"
        result.append({
            "category": category,
            "code": item.code,
            "proposal": item.recommendation,
            "automatic_patch": "false",
        })
    if not result:
        result.append({
            "category": "🚀 Azonnal hasznos fejlesztés",
            "code": "CONTINUE_WITH_TEST_GATE",
            "proposal": "Az audit tiszta; futtasd a kötelező tesztkaput, majd kérj emberi jóváhagyást.",
            "automatic_patch": "false",
        })
    return result


def report_markdown(report: AuditReport) -> str:
    status = "BLOCKED" if report.critical_count else "TEST_GATE_REQUIRED"
    lines = [
        f"# PowerSell batch audit — {report.batch_id}", "",
        f"- Status: **{status}**",
        f"- Ciklus: **{report.observed_cycles}/{report.expected_cycles}**",
        f"- Process exit code: **{report.process_exit_code}**",
        f"- Kritikus: **{report.critical_count}**",
        f"- Figyelmeztetés: **{report.warning_count}**",
        "- Automatikus kódmódosítás: **TILTVA**",
        "- Emberi jóváhagyás: **KÖTELEZŐ**", "", "## Megállapítások", "",
    ]
    for item in report.findings:
        lines.extend([
            f"### {item.severity} — {item.code}", "", item.message, "",
            f"**Javaslat:** {item.recommendation}", "",
            f"**Bizonyíték:** `{json.dumps(dict(item.evidence), ensure_ascii=False, sort_keys=True)}`", "",
        ])
    lines.extend(["## Fő mérőszámok", "", "```json", json.dumps(report.metrics, ensure_ascii=False, indent=2, sort_keys=True), "```", ""])
    return "\n".join(lines)


def write_audit_report(report: AuditReport, output_dir: str | Path) -> dict[str, str]:
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    json_path = atomic_write_json(target / "audit_report.json", report.to_dict())
    markdown_path = atomic_write_text(target / "audit_report.md", report_markdown(report))
    proposal_lines = [
        f"# Patch proposal input — {report.batch_id}", "",
        "Ez csak javítási javaslat. A supervisor nem módosíthatja saját kódját.", "", "## Javaslatok", "",
    ]
    proposal_lines.extend(
        f"- **{item['category']} / {item['code']}**: {item['proposal']} (automatic_patch={item['automatic_patch']})"
        for item in report.suggestions
    )
    proposal_lines.extend(["", "## Kötelező kapu", "", "Minden patch külön branchben készüljön, majd paper-state validation, teljes pytest és izolált offline smoke test következzen.", ""])
    proposal_path = atomic_write_text(target / "patch_proposal.md", "\n".join(proposal_lines))
    return {
        "json": str(json_path),
        "markdown": str(markdown_path),
        "proposal": str(proposal_path),
        "json_sha256": sha256_file(json_path),
    }
