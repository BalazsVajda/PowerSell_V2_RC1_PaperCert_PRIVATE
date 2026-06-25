from __future__ import annotations

from pathlib import Path

from powersell_auto_audit.collect import capture_log_offsets
from powersell_auto_audit.core import source_fingerprint
from powersell_auto_audit.runner import AutoAuditSupervisor


def test_source_fingerprint_ignores_runtime_directories(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text("x = 1\n", encoding="utf-8")
    first = source_fingerprint(tmp_path)
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "run.jsonl").write_text("runtime\n", encoding="utf-8")
    assert source_fingerprint(tmp_path) == first
    (tmp_path / "main.py").write_text("x = 2\n", encoding="utf-8")
    assert source_fingerprint(tmp_path) != first


def test_capture_offsets_records_existing_files(tmp_path: Path) -> None:
    path = tmp_path / "audit" / "2026_run_summary.jsonl"
    path.parent.mkdir()
    path.write_text("{}\n", encoding="utf-8")
    assert capture_log_offsets(tmp_path)["audit/2026_run_summary.jsonl"] == path.stat().st_size


def test_batch_command_is_fixed_to_paper_mode(tmp_path: Path) -> None:
    supervisor = AutoAuditSupervisor(
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        python_executable="python",
    )
    command = supervisor.build_batch_command(
        cycles=1000,
        interval_seconds=60,
        offline=False,
        quick_scalp=True,
        breakout_momentum=False,
        scan_only=False,
    )
    assert command[command.index("--mode") + 1] == "paper"
    assert "--max-cycles" in command
    assert command[command.index("--max-cycles") + 1] == "1000"
    assert "live" not in command


def test_interval_below_safety_minimum_is_refused(tmp_path: Path) -> None:
    supervisor = AutoAuditSupervisor(
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        python_executable="python",
    )
    try:
        supervisor.build_batch_command(
            cycles=1,
            interval_seconds=29,
            offline=True,
            quick_scalp=False,
            breakout_momentum=False,
            scan_only=True,
        )
    except ValueError as exc:
        assert str(exc) == "INTERVAL_MINIMUM_IS_30_SECONDS"
    else:
        raise AssertionError("unsafe interval was accepted")
