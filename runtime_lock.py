from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass
class RuntimeLock:
    path: Path
    pid: int
    acquired: bool = False
    stale_recovered: bool = False

    def release(self) -> None:
        if self.acquired and self.path.exists():
            try:
                data = _read_lock(self.path)
                if int(data.get("pid", -1)) == self.pid:
                    self.path.unlink()
            finally:
                self.acquired = False


class RuntimeLockAlreadyRunning(RuntimeError):
    def __init__(self, pid: int):
        super().__init__(f"POWERSHELL LOOP ALREADY RUNNING active_pid={pid}")
        self.pid = pid


def acquire_runtime_lock(project_root: str | Path = ".") -> RuntimeLock:
    root = Path(project_root)
    lock_path = root / "runtime" / "powersell.lock"
    pid = os.getpid()
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if lock_path.exists():
        data = _read_lock(lock_path)
        existing_pid = int(data.get("pid", -1))
        if existing_pid > 0 and _pid_alive(existing_pid):
            raise RuntimeLockAlreadyRunning(existing_pid)
        lock_path.unlink()
        stale_recovered = True
    else:
        stale_recovered = False
    with lock_path.open("x", encoding="utf-8") as f:
        json.dump({"pid": pid, "cwd": str(root.resolve())}, f, sort_keys=True)
    return RuntimeLock(lock_path, pid, acquired=True, stale_recovered=stale_recovered)


def _read_lock(path: Path) -> dict:
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False
