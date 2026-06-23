from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from safe_log_writer import safe_append_jsonl
from time_utils import today_budapest, ts_budapest


class StateContinuityError(RuntimeError):
    def __init__(self, reason: str, incident: dict[str, Any]):
        super().__init__("STATE_STREAM_CHANGED_DURING_RUN")
        self.reason = reason
        self.incident = incident


@dataclass(frozen=True)
class StateContinuitySnapshot:
    canonical_data_dir: str
    canonical_state_path: str
    state_stream_id: str
    initial_revision: int
    initial_source: str
    run_session_id: str
    closed_count: int
    realized_pnl_usdc: float
    runtime_lock_owner_pid: int | None = None


class StateContinuityGuard:
    def __init__(self, snapshot: StateContinuitySnapshot, *, log_dir: str | Path) -> None:
        self.snapshot = snapshot
        self.log_dir = Path(log_dir)
        self.previous_revision = int(snapshot.initial_revision)
        self.previous_closed_count = int(snapshot.closed_count)
        self.previous_realized_pnl = float(snapshot.realized_pnl_usdc)
        self.previous_source = str(snapshot.initial_source)

    @classmethod
    def from_state(
        cls,
        *,
        data_dir: str | Path,
        state_path: str | Path,
        state: dict[str, Any],
        source: str,
        log_dir: str | Path,
        runtime_lock_owner_pid: int | None = None,
    ) -> "StateContinuityGuard":
        snapshot = StateContinuitySnapshot(
            canonical_data_dir=str(Path(data_dir).resolve()),
            canonical_state_path=str(Path(state_path).resolve()),
            state_stream_id=str(state.get("state_stream_id", "")),
            initial_revision=int(state.get("state_revision", 0) or 0),
            initial_source=str(source or ""),
            run_session_id=f"RUN-{uuid4().hex[:12]}",
            closed_count=len(state.get("closed_trades", [])),
            realized_pnl_usdc=float(state.get("realized_pnl_usdc", 0.0) or 0.0),
            runtime_lock_owner_pid=runtime_lock_owner_pid,
        )
        return cls(snapshot, log_dir=log_dir)

    def console_lines(self) -> list[str]:
        return [
            "STATE CONTINUITY:",
            f"- data_dir: {self.snapshot.canonical_data_dir}",
            f"- state_path: {self.snapshot.canonical_state_path}",
            f"- stream_id: {self.snapshot.state_stream_id}",
            f"- initial_revision: {self.snapshot.initial_revision}",
            f"- source: {self.snapshot.initial_source}",
            f"- run_session_id: {self.snapshot.run_session_id}",
            "- guard_active: true",
        ]

    def check(
        self,
        *,
        data_dir: str | Path,
        state_path: str | Path,
        source: str,
        runtime_lock_owner_pid: int | None = None,
        cycle: int | None = None,
    ) -> dict[str, Any]:
        actual_data_dir = str(Path(data_dir).resolve())
        actual_state_path = str(Path(state_path).resolve())
        state = _read_state_no_create(Path(state_path))
        current_revision = int(state.get("state_revision", 0) or 0) if state else -1
        current_closed = len(state.get("closed_trades", [])) if state else -1
        current_realized = float(state.get("realized_pnl_usdc", 0.0) or 0.0) if state else 0.0
        current_stream = str(state.get("state_stream_id", "")) if state else ""
        reason = ""
        if actual_data_dir != self.snapshot.canonical_data_dir:
            reason = "DATA_DIR_CHANGED"
        elif actual_state_path != self.snapshot.canonical_state_path:
            reason = "STATE_PATH_CHANGED"
        elif state is None:
            reason = "STATE_FILE_DISAPPEARED"
        elif current_stream != self.snapshot.state_stream_id:
            reason = "STATE_STREAM_ID_CHANGED"
        elif current_revision < self.previous_revision:
            reason = "STATE_REVISION_DECREASED"
        elif current_closed < self.previous_closed_count:
            reason = "CLOSED_COUNT_DECREASED"
        elif self.previous_realized_pnl != 0 and abs(current_realized) < 1e-9:
            reason = "REALIZED_PNL_RESET"
        elif self.previous_source in {"PRIMARY", "BACKUP", "EVENT_REPLAY"} and str(source) == "EMPTY":
            reason = "NONEMPTY_TO_EMPTY_SOURCE"
        elif self.snapshot.runtime_lock_owner_pid is not None and runtime_lock_owner_pid is not None and runtime_lock_owner_pid != self.snapshot.runtime_lock_owner_pid:
            reason = "RUNTIME_LOCK_OWNER_CHANGED"
        if reason:
            incident = self._incident(
                reason=reason,
                cycle=cycle,
                actual_state_path=actual_state_path,
                actual_stream_id=current_stream,
                current_revision=current_revision,
                current_closed_count=current_closed,
                current_source=str(source),
            )
            self.log_incident(incident)
            raise StateContinuityError(reason, incident)
        self.previous_revision = current_revision
        self.previous_closed_count = current_closed
        self.previous_realized_pnl = current_realized
        self.previous_source = str(source)
        return {"state_continuity_ok": True, "state_stream_id": current_stream, "state_revision": current_revision}

    def log_incident(self, incident: dict[str, Any]) -> None:
        path = self.log_dir / "incidents" / f"{today_budapest()}_state_continuity.jsonl"
        safe_append_jsonl(path, incident)

    def _incident(
        self,
        *,
        reason: str,
        cycle: int | None,
        actual_state_path: str,
        actual_stream_id: str,
        current_revision: int,
        current_closed_count: int,
        current_source: str,
    ) -> dict[str, Any]:
        return {
            "timestamp_hu": ts_budapest(),
            "run_session_id": self.snapshot.run_session_id,
            "cycle": cycle if cycle is not None else 0,
            "canonical_data_dir": self.snapshot.canonical_data_dir,
            "expected_state_path": self.snapshot.canonical_state_path,
            "actual_state_path": actual_state_path,
            "expected_stream_id": self.snapshot.state_stream_id,
            "actual_stream_id": actual_stream_id,
            "previous_revision": self.previous_revision,
            "current_revision": current_revision,
            "previous_closed_count": self.previous_closed_count,
            "current_closed_count": current_closed_count,
            "previous_source": self.previous_source,
            "current_source": current_source,
            "reason": reason,
            "execution_enabled": False,
            "can_place_live_order": False,
        }


def _read_state_no_create(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else None
    except Exception:
        return None
