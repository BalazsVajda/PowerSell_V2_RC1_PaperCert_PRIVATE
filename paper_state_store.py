from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
import time
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from time_utils import iso_utc, today_budapest
from safe_log_writer import safe_append_csv

SCHEMA_VERSION = 1
CHECKSUM_FIELD = "checksum"


class PaperStateError(RuntimeError):
    pass


class PaperStateRecoveryFailed(PaperStateError):
    pass


class PaperStateConsistencyError(PaperStateError):
    pass


class PaperStateBusinessInvalid(PaperStateConsistencyError):
    pass


class PaperStateLockError(PaperStateError):
    pass


class PaperStateWriteFailed(PaperStateError):
    pass


class PaperStateSourceMismatch(PaperStateRecoveryFailed):
    pass


@dataclass(frozen=True)
class PaperStateRecovery:
    source: str
    revision: int
    revision_before: int
    revision_after: int
    pending: int
    open: int
    closed: int
    equity: float
    recovered_daily_pnl: float
    canonical_daily_pnl: float
    persisted_daily_pnl_before: float
    daily_pnl_date: str
    last_processed_event_id: str
    daily_stop_active: bool
    stale_pending_found: int
    stale_pending_expired: int

    def to_console(self) -> str:
        return (
            "PAPER_STATE_RECOVERY:\n"
            f"- source: {self.source}\n"
            f"- revision_before: {self.revision_before}\n"
            f"- revision_after: {self.revision_after}\n"
            f"- canonical_daily_pnl: {self.canonical_daily_pnl}\n"
            f"- persisted_daily_pnl_before: {self.persisted_daily_pnl_before}\n"
            f"- recovered_daily_pnl: {self.recovered_daily_pnl}\n"
            f"- daily_pnl_date: {self.daily_pnl_date}\n"
            f"- last_processed_event_id: {self.last_processed_event_id}\n"
            f"- state_revision: {self.revision}\n"
            f"- stale_pending_found: {self.stale_pending_found}\n"
            f"- stale_pending_expired: {self.stale_pending_expired}\n"
            f"- pending_after: {self.pending}\n"
            f"- open_after: {self.open}\n"
            f"- closed: {self.closed}\n"
            f"- equity: {self.equity}\n"
            f"- daily_stop_active: {str(self.daily_stop_active).lower()}"
        )


def default_paper_state(total_equity_usdc: float, *, run_id: str = "", market_data_source: str = "UNKNOWN") -> dict[str, Any]:
    equity = float(total_equity_usdc)
    return {
        "schema_version": SCHEMA_VERSION,
        "state_stream_id": f"PS-{uuid4().hex}",
        "updated_at_utc": iso_utc(),
        "paper_equity_usdc": equity,
        "initial_equity_usdc": equity,
        "realized_pnl_usdc": 0.0,
        "daily_pnl_usdc": 0.0,
        "daily_pnl_date": today_budapest(),
        "pending_orders": [],
        "open_positions": [],
        "closed_trades": [],
        "last_processed_event_id": "",
        "processed_event_ids": [],
        "last_run_id": run_id,
        "state_revision": 0,
        "last_processed_close_time": {},
        "market_data_source": market_data_source,
        CHECKSUM_FIELD: "",
    }


class PaperStateStore:
    def __init__(
        self,
        state_path: str | Path,
        *,
        total_equity_usdc: float = 700.0,
        log_dir: str | Path | None = None,
        project_root: str | Path | None = None,
        runtime_lock_required: bool = False,
        run_id: str = "",
        max_daily_loss_usdc: float | None = None,
        quick_scalp_pending_ttl_seconds: int = 900,
        normal_pending_ttl_seconds: int = 86400,
        market_data_source: str = "UNKNOWN",
        enforce_market_data_source: bool = False,
    ):
        self.state_path = Path(state_path)
        self.total_equity_usdc = float(total_equity_usdc)
        self.log_dir = Path(log_dir) if log_dir is not None else self.state_path.parent.parent / "logs"
        self.project_root = Path(project_root) if project_root is not None else self.state_path.parent.parent
        self.runtime_lock_required = runtime_lock_required
        self.run_id = run_id
        self.max_daily_loss_usdc = max_daily_loss_usdc
        self.quick_scalp_pending_ttl_seconds = int(quick_scalp_pending_ttl_seconds)
        self.normal_pending_ttl_seconds = int(normal_pending_ttl_seconds)
        self.market_data_source = str(market_data_source or "UNKNOWN")
        self.enforce_market_data_source = bool(enforce_market_data_source)

    @property
    def backup_path(self) -> Path:
        return self.state_path.with_suffix(self.state_path.suffix + ".bak")

    @property
    def tmp_path(self) -> Path:
        return self.state_path.with_suffix(self.state_path.suffix + ".tmp")

    def load_recover(self) -> tuple[dict[str, Any], PaperStateRecovery]:
        attempts: list[tuple[str, Path]] = [("PRIMARY", self.state_path), ("BACKUP", self.backup_path)]
        for source, path in attempts:
            try:
                state = self._read_valid_state(path)
                self._assert_source_compatible(state)
                self.validate_consistency(state)
                return self._recover_and_commit_if_needed(state, source)
            except PaperStateSourceMismatch:
                raise
            except PaperStateError:
                continue

        try:
            state = self.replay_events()
            self.validate_consistency(state)
            return self._recover_and_commit_if_needed(state, "EVENT_REPLAY")
        except PaperStateError:
            if self.state_path.exists() or self.backup_path.exists():
                raise PaperStateRecoveryFailed("PAPER_STATE_RECOVERY_FAILED")

        state = self.new_state()
        return state, self._recovery("EMPTY", state)

    def new_state(self) -> dict[str, Any]:
        return sign_state(default_paper_state(self.total_equity_usdc, run_id=self.run_id, market_data_source=self.market_data_source))

    def archive_current(self) -> Path | None:
        if not self.state_path.exists():
            return None
        archive_dir = self.state_path.parent / "archive"
        archive_dir.mkdir(parents=True, exist_ok=True)
        stamp = iso_utc().replace("-", "").replace(":", "").split(".")[0].replace("T", "_").replace("+0000", "")
        target = archive_dir / f"paper_state_{stamp}.json"
        shutil.copy2(self.state_path, target)
        return target

    def save(self, state: dict[str, Any], *, changed: bool = True, lock_owner_pid: int | None = None) -> dict[str, Any]:
        self._assert_can_write(lock_owner_pid)
        state = normalize_state(state, self.total_equity_usdc)
        state["state_revision"] = int(state.get("state_revision", 0) or 0) + 1
        state["updated_at_utc"] = iso_utc()
        state["last_run_id"] = self.run_id or state.get("last_run_id", "")
        state["market_data_source"] = self.market_data_source or state.get("market_data_source", "UNKNOWN")
        state = sign_state(state)
        self.validate_consistency(state)
        self._atomic_write(state)
        return state

    def _assert_source_compatible(self, state: dict[str, Any]) -> None:
        persisted = str(state.get("market_data_source") or "UNKNOWN")
        current = str(self.market_data_source or "UNKNOWN")
        if not self.enforce_market_data_source:
            return
        if persisted == "UNKNOWN" or current == "UNKNOWN" or persisted == current:
            return
        raise PaperStateSourceMismatch(f"PAPER_STATE_SOURCE_MISMATCH: persisted={persisted} current={current}")

    def validate_business(self, state: dict[str, Any]) -> None:
        self.validate_consistency(state)
        canonical_pnl, canonical_date = self.canonical_daily_pnl(state)
        if round(float(state.get("daily_pnl_usdc", 0.0) or 0.0), 6) != canonical_pnl:
            raise PaperStateBusinessInvalid("PAPER_STATE_BUSINESS_INVALID: daily PnL mismatch")
        if str(state.get("daily_pnl_date", "")) != canonical_date:
            raise PaperStateBusinessInvalid("PAPER_STATE_BUSINESS_INVALID: daily PnL date mismatch")
        stale = self.find_stale_pending_orders(state)
        if stale:
            raise PaperStateBusinessInvalid("PAPER_STATE_BUSINESS_INVALID: stale pending order")

    def replay_events(self) -> dict[str, Any]:
        files = sorted((self.log_dir / "paper").glob("*_paper_events.csv"))
        if not files:
            raise PaperStateRecoveryFailed("no paper event logs")
        rows: list[dict[str, Any]] = []
        for path in files:
            with path.open("r", newline="", encoding="utf-8") as f:
                rows.extend(csv.DictReader(f))
        reset_index = -1
        for idx, row in enumerate(rows):
            event_type = row.get("event_type") or row.get("status")
            if event_type == "PAPER_RESET":
                reset_index = idx
        state = self.new_state()
        for row in rows[reset_index + 1 :]:
            payload = _payload_from_row(row)
            event_type = row.get("event_type") or row.get("status") or payload.get("event_type", "")
            event_id = event_id_for_row(row, payload)
            if event_id and event_id in set(state.get("processed_event_ids", [])):
                continue
            apply_event_to_state(state, event_type, payload, event_id=event_id)
        if state.get("processed_event_ids") and int(state.get("state_revision", 0) or 0) <= 0:
            state["state_revision"] = len(state.get("processed_event_ids", []))
        return sign_state(normalize_state(state, self.total_equity_usdc))

    def validate_consistency(self, state: dict[str, Any]) -> None:
        validate_state_shape(state)
        pending_ids = {str(order.get("order_id")) for order in state.get("pending_orders", [])}
        filled_ids = {str(pos.get("source_order_id")) for pos in state.get("open_positions", [])}
        if pending_ids & filled_ids:
            raise PaperStateConsistencyError("STATE_RECONCILIATION_FAILED: order pending and filled")
        open_ids = {str(pos.get("position_id")) for pos in state.get("open_positions", [])}
        closed_ids = {str(pos.get("position_id")) for pos in state.get("closed_trades", [])}
        if open_ids & closed_ids:
            raise PaperStateConsistencyError("STATE_RECONCILIATION_FAILED: position open and closed")
        if float(state.get("paper_equity_usdc", 0.0)) < 0:
            raise PaperStateConsistencyError("STATE_RECONCILIATION_FAILED: negative equity")
        realized = round(float(state.get("realized_pnl_usdc", 0.0)), 6)
        trade_realized = round(sum(float(t.get("realized_pnl_usdc", 0.0) or 0.0) for t in state.get("closed_trades", [])), 6)
        open_partial = round(sum(float(p.get("realized_pnl_usdc", 0.0) or 0.0) for p in state.get("open_positions", [])), 6)
        if abs(realized - round(trade_realized + open_partial, 6)) > 0.05:
            raise PaperStateConsistencyError("STATE_RECONCILIATION_FAILED: realized PnL mismatch")
        active_quick = [
            item
            for item in list(state.get("pending_orders", [])) + list(state.get("open_positions", []))
            if item.get("strategy") == "quick_scalp_pullback"
        ]
        if len(active_quick) > 1:
            raise PaperStateConsistencyError("STATE_RECONCILIATION_FAILED: quick scalp max 1 active")
        active_breakout = [
            item
            for item in list(state.get("pending_orders", [])) + list(state.get("open_positions", []))
            if item.get("strategy") == "breakout_momentum"
        ]
        if len(active_breakout) > 1:
            raise PaperStateConsistencyError("STATE_RECONCILIATION_FAILED: breakout momentum max 1 active")

    def canonical_daily_pnl(self, state: dict[str, Any]) -> tuple[float, str]:
        return canonical_daily_pnl(state, log_dir=self.log_dir)

    def find_stale_pending_orders(self, state: dict[str, Any], *, now_utc: datetime | None = None) -> list[dict[str, Any]]:
        now_utc = now_utc or datetime.now(timezone.utc)
        stale: list[dict[str, Any]] = []
        for order in state.get("pending_orders", []):
            ttl = self.quick_scalp_pending_ttl_seconds if order.get("strategy") == "quick_scalp_pullback" else self.normal_pending_ttl_seconds
            age = _age_seconds(order.get("created_at"), now_utc)
            if age is not None and age > ttl:
                stale.append({"order": order, "age_seconds": int(age), "ttl_seconds": int(ttl)})
        return stale

    def expire_stale_pending_orders(self, state: dict[str, Any]) -> tuple[dict[str, Any], int, int]:
        next_state = deepcopy(state)
        stale = self.find_stale_pending_orders(next_state)
        if not stale:
            return next_state, 0, 0
        stale_ids = {item["order"].get("order_id") for item in stale}
        next_state["pending_orders"] = [order for order in next_state.get("pending_orders", []) if order.get("order_id") not in stale_ids]
        expired = 0
        for item in stale:
            order = item["order"]
            event_id = f"PE-EXPIRE-{order.get('order_id')}"
            if event_id in set(next_state.get("processed_event_ids", [])):
                continue
            payload = {
                "event_id": event_id,
                "event_type": "PAPER_ORDER_EXPIRED_RECOVERY",
                "order_id": order.get("order_id", ""),
                "symbol": order.get("symbol", ""),
                "strategy": order.get("strategy", ""),
                "created_at": order.get("created_at", ""),
                "recovered_at": iso_utc(),
                "age_seconds": item["age_seconds"],
                "ttl_seconds": item["ttl_seconds"],
                "reason": "RECOVERY_PENDING_TIMEOUT",
            }
            next_state.setdefault("processed_event_ids", []).append(event_id)
            next_state["last_processed_event_id"] = event_id
            self._log_paper_event("PAPER_ORDER_EXPIRED_RECOVERY", payload)
            expired += 1
        return next_state, len(stale), expired

    def _recover_and_commit_if_needed(self, state: dict[str, Any], source: str) -> tuple[dict[str, Any], PaperStateRecovery]:
        revision_before = int(state.get("state_revision", 0) or 0)
        persisted_daily_before = float(state.get("daily_pnl_usdc", 0.0) or 0.0)
        next_state, stale_found, stale_expired = self.expire_stale_pending_orders(state)
        stream_id_added = bool(next_state.pop("_state_stream_id_was_missing", False))
        canonical_pnl, canonical_date = self.canonical_daily_pnl(next_state)
        changed = (
            stream_id_added
            or round(float(next_state.get("daily_pnl_usdc", 0.0) or 0.0), 6) != canonical_pnl
            or str(next_state.get("daily_pnl_date", "")) != canonical_date
            or stale_expired > 0
        )
        next_state["daily_pnl_usdc"] = canonical_pnl
        next_state["daily_pnl_date"] = canonical_date
        if changed:
            next_state = self.save(next_state, changed=True)
        recovery = self._recovery(
            source,
            next_state,
            revision_before=revision_before,
            persisted_daily_pnl_before=persisted_daily_before,
            stale_pending_found=stale_found,
            stale_pending_expired=stale_expired,
        )
        return next_state, recovery

    def _read_valid_state(self, path: Path) -> dict[str, Any]:
        if not path.exists() or path.stat().st_size <= 0:
            raise PaperStateRecoveryFailed(f"missing state: {path}")
        try:
            with path.open("r", encoding="utf-8") as f:
                raw = json.load(f)
        except Exception as exc:  # noqa: BLE001
            raise PaperStateRecoveryFailed(f"invalid state json: {path}") from exc
        if not isinstance(raw, dict):
            raise PaperStateRecoveryFailed("state is not an object")
        raw_checksum_ok = verify_checksum(raw)
        stream_id_was_missing = "state_stream_id" not in raw
        state = normalize_state(raw, self.total_equity_usdc)
        if stream_id_was_missing:
            state["_state_stream_id_was_missing"] = True
        if int(state.get("schema_version", 0) or 0) != SCHEMA_VERSION:
            raise PaperStateRecoveryFailed("schema_version mismatch")
        if not raw_checksum_ok and not verify_checksum(state):
            raise PaperStateRecoveryFailed("checksum mismatch")
        return state

    def _atomic_write(self, state: dict[str, Any]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        with self.tmp_path.open("w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        if self.state_path.exists():
            shutil.copy2(self.state_path, self.backup_path)
        self._replace_with_retry(self.tmp_path, self.state_path)

    def _replace_with_retry(self, source: Path, target: Path) -> None:
        delay = 0.1
        last_error: PermissionError | None = None
        for attempt in range(1, 11):
            try:
                os.replace(source, target)
                return
            except PermissionError as exc:
                if not _is_retryable_windows_write_error(exc):
                    raise
                last_error = exc
                print(f"STATE_WRITE_RETRY attempt={attempt} error={type(exc).__name__}: {exc} path={target}")
                if attempt >= 10:
                    break
                time.sleep(delay)
                delay = min(delay * 2, 2.0)
        raise PaperStateWriteFailed(f"PAPER_STATE_WRITE_FAILED: {target}: {last_error}")

    def _assert_can_write(self, lock_owner_pid: int | None) -> None:
        lock_path = self.project_root / "runtime" / "powersell.lock"
        if not lock_path.exists():
            if self.runtime_lock_required:
                raise PaperStateLockError("runtime lock required for paper state write")
            return
        try:
            data = json.loads(lock_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise PaperStateLockError("runtime lock unreadable") from exc
        active_pid = int(data.get("pid", -1))
        expected = int(lock_owner_pid if lock_owner_pid is not None else os.getpid())
        if active_pid != expected:
            raise PaperStateLockError("runtime lock owner mismatch")

    def _recovery(
        self,
        source: str,
        state: dict[str, Any],
        *,
        revision_before: int | None = None,
        persisted_daily_pnl_before: float | None = None,
        stale_pending_found: int = 0,
        stale_pending_expired: int = 0,
    ) -> PaperStateRecovery:
        revision = int(state.get("state_revision", 0) or 0)
        return PaperStateRecovery(
            source=source,
            revision=revision,
            revision_before=revision if revision_before is None else revision_before,
            revision_after=revision,
            pending=len(state.get("pending_orders", [])),
            open=len(state.get("open_positions", [])),
            closed=len(state.get("closed_trades", [])),
            equity=round(float(state.get("paper_equity_usdc", 0.0)), 6),
            recovered_daily_pnl=round(float(state.get("daily_pnl_usdc", 0.0)), 6),
            canonical_daily_pnl=round(float(state.get("daily_pnl_usdc", 0.0)), 6),
            persisted_daily_pnl_before=round(float(state.get("daily_pnl_usdc", 0.0) if persisted_daily_pnl_before is None else persisted_daily_pnl_before), 6),
            daily_pnl_date=str(state.get("daily_pnl_date", "")),
            last_processed_event_id=str(state.get("last_processed_event_id", "")),
            daily_stop_active=_daily_stop_active(state, self.max_daily_loss_usdc),
            stale_pending_found=stale_pending_found,
            stale_pending_expired=stale_pending_expired,
        )

    def _log_paper_event(self, event_type: str, payload: dict[str, Any]) -> None:
        path = self.log_dir / "paper" / f"{today_budapest()}_paper_events.csv"
        fields = [
            "timestamp_budapest",
            "run_id",
            "status",
            "event_type",
            "event_id",
            "symbol",
            "market",
            "direction",
            "order_id",
            "position_id",
            "payload_json",
        ]
        row = {
            "timestamp_budapest": iso_utc(),
            "run_id": self.run_id,
            "status": event_type,
            "event_type": event_type,
            "event_id": payload.get("event_id", ""),
            "symbol": payload.get("symbol", ""),
            "market": payload.get("market", ""),
            "direction": payload.get("direction", ""),
            "order_id": payload.get("order_id", ""),
            "position_id": payload.get("position_id", ""),
            "payload_json": json.dumps(payload, ensure_ascii=False, sort_keys=True),
        }
        safe_append_csv(path, fields, row)


def normalize_state(raw: dict[str, Any], total_equity_usdc: float) -> dict[str, Any]:
    state = deepcopy(raw)
    if "schema_version" not in state:
        realized = float(state.get("realized_pnl_usdc", 0.0) or 0.0)
        initial = float(state.get("initial_equity_usdc", total_equity_usdc) or total_equity_usdc)
        state = {
            **default_paper_state(initial),
            **state,
            "schema_version": SCHEMA_VERSION,
            "paper_equity_usdc": float(state.get("paper_equity_usdc", initial + realized)),
            "daily_pnl_usdc": float(state.get("daily_pnl_usdc", 0.0) or 0.0),
            "daily_pnl_date": str(state.get("daily_pnl_date") or today_budapest()),
            "state_revision": int(state.get("state_revision", 0) or 0),
        }
    state.setdefault("pending_orders", [])
    state.setdefault("open_positions", [])
    state.setdefault("closed_trades", [])
    state.setdefault("last_processed_event_id", "")
    state.setdefault("processed_event_ids", [])
    state.setdefault("last_run_id", "")
    state.setdefault("state_stream_id", f"PS-{uuid4().hex}")
    state.setdefault("state_revision", 0)
    state.setdefault("last_processed_close_time", {})
    state.setdefault("market_data_source", "UNKNOWN")
    state.setdefault("initial_equity_usdc", float(total_equity_usdc))
    state.setdefault("daily_pnl_date", today_budapest())
    state["realized_pnl_usdc"] = float(state.get("realized_pnl_usdc", 0.0) or 0.0)
    state["daily_pnl_usdc"] = float(state.get("daily_pnl_usdc", 0.0) or 0.0)
    state["daily_pnl_date"] = str(state.get("daily_pnl_date", ""))
    state["paper_equity_usdc"] = round(float(state.get("initial_equity_usdc", total_equity_usdc)) + state["realized_pnl_usdc"], 6)
    state["schema_version"] = SCHEMA_VERSION
    state.setdefault(CHECKSUM_FIELD, "")
    return state


def validate_state_shape(state: dict[str, Any]) -> None:
    required = [
        "schema_version",
        "state_stream_id",
        "updated_at_utc",
        "paper_equity_usdc",
        "realized_pnl_usdc",
        "daily_pnl_usdc",
        "daily_pnl_date",
        "pending_orders",
        "open_positions",
        "closed_trades",
        "last_processed_event_id",
        "last_run_id",
        "state_revision",
        CHECKSUM_FIELD,
    ]
    missing = [key for key in required if key not in state]
    if missing:
        raise PaperStateConsistencyError(f"STATE_RECONCILIATION_FAILED: missing {missing}")
    for key in ("pending_orders", "open_positions", "closed_trades"):
        if not isinstance(state.get(key), list):
            raise PaperStateConsistencyError(f"STATE_RECONCILIATION_FAILED: {key} not list")
    for order in state.get("pending_orders", []):
        if not order.get("order_id") or order.get("status") not in {"PENDING", "OPEN", "CANCELLED"}:
            raise PaperStateConsistencyError("STATE_RECONCILIATION_FAILED: invalid order")
    for position in state.get("open_positions", []):
        if not position.get("position_id") or position.get("status") != "OPEN":
            raise PaperStateConsistencyError("STATE_RECONCILIATION_FAILED: invalid open position")
    for trade in state.get("closed_trades", []):
        if not trade.get("position_id") or trade.get("status", "CLOSED") != "CLOSED":
            raise PaperStateConsistencyError("STATE_RECONCILIATION_FAILED: invalid closed trade")


def sign_state(state: dict[str, Any]) -> dict[str, Any]:
    signed = deepcopy(state)
    signed[CHECKSUM_FIELD] = checksum(signed)
    return signed


def verify_checksum(state: dict[str, Any]) -> bool:
    expected = str(state.get(CHECKSUM_FIELD, ""))
    return bool(expected) and expected == checksum(state)


def checksum(state: dict[str, Any]) -> str:
    payload = deepcopy(state)
    payload[CHECKSUM_FIELD] = ""
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def apply_event_to_state(state: dict[str, Any], event_type: str, payload: dict[str, Any], *, event_id: str = "") -> None:
    processed = state.setdefault("processed_event_ids", [])
    if event_id and event_id in set(processed):
        return
    if event_type == "PAPER_RESET":
        fresh = default_paper_state(float(payload.get("paper_equity_usdc", state.get("initial_equity_usdc", 700.0))))
        state.clear()
        state.update(fresh)
    elif event_type == "PAPER_ORDER_PLACED":
        order = {k: v for k, v in payload.items() if k not in {"event_type", "event_id", "action"}}
        if order.get("order_id") and not any(item.get("order_id") == order.get("order_id") for item in state["pending_orders"]):
            order["status"] = "PENDING"
            state["pending_orders"].append(order)
    elif event_type == "PAPER_ORDER_FILLED":
        order_id = payload.get("order_id")
        state["pending_orders"] = [item for item in state["pending_orders"] if item.get("order_id") != order_id]
        position = payload.get("position") if isinstance(payload.get("position"), dict) else _position_from_fill(payload)
        if position.get("position_id") and not any(item.get("position_id") == position.get("position_id") for item in state["open_positions"]):
            state["open_positions"].append(position)
    elif event_type in {"PAPER_ORDER_CANCELLED", "PAPER_ORDER_EXPIRED", "PAPER_ORDER_EXPIRED_RECOVERY"}:
        order_id = payload.get("order_id")
        state["pending_orders"] = [item for item in state["pending_orders"] if item.get("order_id") != order_id]
    elif event_type == "PAPER_POSITION_CLOSED":
        position_id = payload.get("position_id")
        source = None
        remaining = []
        for position in state["open_positions"]:
            if position.get("position_id") == position_id:
                source = position
            else:
                remaining.append(position)
        state["open_positions"] = remaining
        trade = payload.get("position") if isinstance(payload.get("position"), dict) else (source.copy() if source else payload.copy())
        trade.update({k: v for k, v in payload.items() if k not in {"event_type", "event_id", "position"}})
        trade["status"] = "CLOSED"
        if position_id and not any(item.get("position_id") == position_id for item in state["closed_trades"]):
            state["closed_trades"].append(trade)
        if "realized_pnl_usdc" in payload:
            state["realized_pnl_usdc"] = sum(float(t.get("realized_pnl_usdc", 0.0) or 0.0) for t in state["closed_trades"])
    if event_id:
        processed.append(event_id)
        state["last_processed_event_id"] = event_id
    state.update(normalize_state(state, float(state.get("initial_equity_usdc", 700.0))))


def _position_from_fill(payload: dict[str, Any]) -> dict[str, Any]:
    now = str(payload.get("updated_at") or payload.get("created_at") or iso_utc())
    return {
        "position_id": payload.get("position_id", ""),
        "source_order_id": payload.get("order_id", ""),
        "symbol": payload.get("symbol", ""),
        "market": payload.get("market", ""),
        "direction": payload.get("direction", ""),
        "status": "OPEN",
        "opened_at": now,
        "updated_at": now,
        "entry": payload.get("entry", 0.0),
        "tp1": payload.get("tp1", 0.0),
        "tp2": payload.get("tp2", 0.0),
        "sl": payload.get("sl", 0.0),
        "current_sl": payload.get("sl", 0.0),
        "qty_initial": payload.get("qty", 0.0),
        "qty_remaining": payload.get("qty", 0.0),
        "notional": payload.get("notional", 0.0),
        "margin_usdc": payload.get("margin_usdc", 0.0),
        "leverage": payload.get("leverage", 1.0),
        "entry_fee_usdc": 0.0,
        "strategy": payload.get("strategy", ""),
        "realized_pnl_usdc": 0.0,
    }


def _payload_from_row(row: dict[str, Any]) -> dict[str, Any]:
    raw = row.get("payload_json") or "{}"
    try:
        payload = json.loads(raw)
        return payload if isinstance(payload, dict) else {}
    except json.JSONDecodeError:
        return {}


def recover_daily_pnl(state: dict[str, Any], *, budapest_date: str | None = None) -> tuple[float, str]:
    current_date = budapest_date or today_budapest()
    pnl = 0.0
    for trade in state.get("closed_trades", []):
        closed_at = str(trade.get("closed_at_budapest") or trade.get("closed_at") or "")
        if closed_at.startswith(current_date):
            pnl += float(trade.get("realized_pnl_usdc", 0.0) or 0.0)
    return round(pnl, 6), current_date


def canonical_daily_pnl(state: dict[str, Any], *, log_dir: str | Path | None = None, budapest_date: str | None = None) -> tuple[float, str]:
    current_date = budapest_date or today_budapest()
    closed: dict[str, float] = {}
    for trade in state.get("closed_trades", []):
        closed_at = str(trade.get("closed_at_budapest") or trade.get("closed_at") or "")
        if not closed_at.startswith(current_date):
            continue
        key = str(trade.get("position_id") or trade.get("event_id") or json.dumps(trade, sort_keys=True))
        closed[key] = float(trade.get("realized_pnl_usdc", 0.0) or 0.0)

    if log_dir is not None:
        for path in sorted((Path(log_dir) / "paper").glob("*_paper_events.csv")):
            try:
                with path.open("r", newline="", encoding="utf-8") as f:
                    rows = list(csv.DictReader(f))
            except Exception:
                continue
            for row in rows:
                payload = _payload_from_row(row)
                event_type = row.get("event_type") or row.get("status") or payload.get("event_type", "")
                if event_type != "PAPER_POSITION_CLOSED":
                    continue
                closed_at = str(payload.get("closed_at_budapest") or payload.get("closed_at") or "")
                if not closed_at.startswith(current_date):
                    continue
                key = str(payload.get("position_id") or event_id_for_row(row, payload))
                closed[key] = float(payload.get("realized_pnl_usdc", 0.0) or 0.0)
    return round(sum(closed.values()), 6), current_date


def event_id_for_row(row: dict[str, Any], payload: dict[str, Any] | None = None) -> str:
    payload = payload or {}
    explicit = str(payload.get("event_id") or row.get("event_id") or "").strip()
    if explicit:
        return explicit
    stable = {
        "event_type": row.get("event_type") or row.get("status") or payload.get("event_type", ""),
        "status": row.get("status", ""),
        "symbol": row.get("symbol", ""),
        "market": row.get("market", ""),
        "direction": row.get("direction", ""),
        "order_id": row.get("order_id", ""),
        "position_id": row.get("position_id", ""),
        "payload_json": row.get("payload_json", ""),
    }
    encoded = json.dumps(stable, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "LEGACY-" + hashlib.sha256(encoded).hexdigest()[:24]


def _daily_stop_active(state: dict[str, Any], max_daily_loss_usdc: float | None) -> bool:
    if max_daily_loss_usdc is None:
        return False
    return float(state.get("daily_pnl_usdc", 0.0) or 0.0) <= -abs(float(max_daily_loss_usdc))


def _is_retryable_windows_write_error(exc: PermissionError) -> bool:
    winerror = getattr(exc, "winerror", None)
    if winerror in {5, 32}:
        return True
    return getattr(exc, "errno", None) in {13, 32}


def _age_seconds(created_at: Any, now_utc: datetime) -> float | None:
    if not created_at:
        return None
    raw = str(created_at).replace("Z", "+00:00")
    try:
        created = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return max(0.0, (now_utc - created.astimezone(timezone.utc)).total_seconds())
