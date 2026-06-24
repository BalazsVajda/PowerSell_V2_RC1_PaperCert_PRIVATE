from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def load_state(path: str | Path) -> dict[str, Any]:
    target = Path(path)
    if not target.exists():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def state_counts(state: dict[str, Any]) -> tuple[int, int]:
    pending = len(state.get("pending_orders", []) or [])
    open_ = len(state.get("open_positions", []) or [])
    return pending, open_


def has_active_state(state: dict[str, Any]) -> bool:
    pending, open_ = state_counts(state)
    return pending > 0 or open_ > 0


def read_marker(path: str | Path) -> dict[str, Any]:
    target = Path(path)
    if not target.exists():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def write_marker(path: str | Path, payload: dict[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = dict(payload)
    data["updated_at_utc"] = datetime.now(timezone.utc).isoformat(
        timespec="seconds"
    )
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    os.replace(tmp, target)


def backup_runtime_bundle(data_dir: str | Path) -> Path:
    root = Path(data_dir)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    destination = root / "run_backups" / f"safe_run_{stamp}"
    destination.mkdir(parents=True, exist_ok=True)

    state_dir = root / "state"
    if state_dir.exists():
        for path in state_dir.glob("paper_state.json*"):
            if path.is_file():
                shutil.copy2(path, destination / path.name)

    for relative in (Path("logs") / "paper", Path("logs") / "audit"):
        source = root / relative
        if not source.exists():
            continue
        target = destination / relative
        target.mkdir(parents=True, exist_ok=True)
        for path in source.iterdir():
            if path.is_file():
                shutil.copy2(path, target / path.name)

    return destination
