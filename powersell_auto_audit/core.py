from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

AUDIT_SCHEMA_VERSION = 1
CRITICAL = "CRITICAL"
WARNING = "WARNING"
INFO = "INFO"
RESTART_FOR_CODE_CHANGE = 75

SOURCE_SUFFIXES = {
    ".py", ".toml", ".txt", ".yml", ".yaml", ".md", ".service", ".json"
}
SOURCE_EXCLUDED_PARTS = {
    ".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", "logs", "state", "runtime", "reports", "data", "journals",
}


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    message: str
    recommendation: str
    evidence: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AuditReport:
    batch_id: str
    started_at: str
    finished_at: str
    expected_cycles: int
    observed_cycles: int
    process_exit_code: int
    metrics: dict[str, Any]
    findings: list[Finding]
    suggestions: list[dict[str, str]]
    source_files: list[str]
    schema_version: int = AUDIT_SCHEMA_VERSION
    human_approval_required: bool = True
    automatic_code_changes_allowed: bool = False

    @property
    def critical_count(self) -> int:
        return sum(item.severity == CRITICAL for item in self.findings)

    @property
    def warning_count(self) -> int:
        return sum(item.severity == WARNING for item in self.findings)

    @property
    def restart_eligible(self) -> bool:
        return self.critical_count == 0

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload.update(
            critical_count=self.critical_count,
            warning_count=self.warning_count,
            restart_eligible=self.restart_eligible,
        )
        return payload


@dataclass(frozen=True)
class CommandResult:
    name: str
    command: list[str]
    returncode: int
    started_at: str
    finished_at: str
    duration_seconds: float
    stdout_path: str
    stderr_path: str
    timed_out: bool = False

    @property
    def passed(self) -> bool:
        return self.returncode == 0 and not self.timed_out

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["passed"] = self.passed
        return payload


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def compact_utc_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def atomic_write_text(path: str | Path, content: str) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    temporary.write_text(content, encoding="utf-8")
    os.replace(temporary, target)
    return target


def atomic_write_json(path: str | Path, payload: Mapping[str, Any]) -> Path:
    return atomic_write_text(
        path,
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )


def load_json(path: str | Path, default: Any = None) -> Any:
    target = Path(path)
    if not target.exists():
        return default
    try:
        return json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return default


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_fingerprint(project_root: str | Path) -> str:
    root = Path(project_root).resolve()
    digest = hashlib.sha256()
    files: list[Path] = []
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        relative = path.relative_to(root)
        if any(part in SOURCE_EXCLUDED_PARTS for part in relative.parts):
            continue
        files.append(path)
    for path in sorted(files, key=lambda item: item.relative_to(root).as_posix()):
        relative = path.relative_to(root).as_posix().encode("utf-8")
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()


def bool_env(name: str, default: bool = False, env: Mapping[str, str] | None = None) -> bool:
    values = os.environ if env is None else env
    return str(values.get(name, str(default))).strip().lower() in {"1", "true", "yes", "on", "y"}


def int_env(name: str, default: int, env: Mapping[str, str] | None = None) -> int:
    values = os.environ if env is None else env
    try:
        return int(float(str(values.get(name, default)).replace(",", ".")))
    except (TypeError, ValueError):
        return default


def safe_process_env(base: Mapping[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base is None else base)
    env.update(
        DRY_RUN="true",
        ENABLE_EXECUTION="false",
        ENABLE_PAPER_TRADE="true",
        LLM_ADVISOR_ENABLED="false",
    )
    return env


def run_command(
    *,
    name: str,
    command: Sequence[str],
    cwd: str | Path,
    env: Mapping[str, str],
    stdout_path: str | Path,
    stderr_path: str | Path,
    timeout_seconds: int = 0,
) -> CommandResult:
    import time

    started_wall = utc_now_iso()
    started = time.monotonic()
    stdout_target = Path(stdout_path)
    stderr_target = Path(stderr_path)
    stdout_target.parent.mkdir(parents=True, exist_ok=True)
    stderr_target.parent.mkdir(parents=True, exist_ok=True)
    timed_out = False
    returncode = 1
    with stdout_target.open("w", encoding="utf-8", errors="replace") as out, stderr_target.open(
        "w", encoding="utf-8", errors="replace"
    ) as err:
        try:
            completed = subprocess.run(
                list(command),
                cwd=str(cwd),
                env=dict(env),
                stdout=out,
                stderr=err,
                check=False,
                timeout=timeout_seconds if timeout_seconds > 0 else None,
            )
            returncode = completed.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            returncode = 124
            err.write(f"\nTIMEOUT after {timeout_seconds} seconds\n")
        except OSError as exc:
            returncode = 127
            err.write(f"\nOSERROR: {type(exc).__name__}: {exc}\n")
    return CommandResult(
        name=name,
        command=list(command),
        returncode=returncode,
        started_at=started_wall,
        finished_at=utc_now_iso(),
        duration_seconds=round(time.monotonic() - started, 4),
        stdout_path=str(stdout_target),
        stderr_path=str(stderr_target),
        timed_out=timed_out,
    )


class SupervisorLock:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.acquired = False

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            payload = load_json(self.path, {}) or {}
            pid = int(payload.get("pid", 0) or 0)
            if pid and _pid_alive(pid):
                raise RuntimeError(f"AUTO_AUDIT_ALREADY_RUNNING pid={pid}")
            self.path.unlink(missing_ok=True)
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"pid": os.getpid(), "created_at": utc_now_iso()}, handle)
        self.acquired = True

    def release(self) -> None:
        if self.acquired:
            self.path.unlink(missing_ok=True)
            self.acquired = False

    def __enter__(self) -> "SupervisorLock":
        self.acquire()
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.release()


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def python_command(python_executable: str | None = None) -> str:
    return python_executable or sys.executable
