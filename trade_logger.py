from __future__ import annotations

import csv
import json
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from models import PositionSize, RejectedSetup, TradeSetup
from safe_log_writer import safe_append_csv, safe_append_jsonl
from time_utils import today_budapest, ts_budapest


class TradeLogger:
    """CSV/JSONL naplózó PowerSell V1.4-hoz.

    Elfogadott setup, reject, error, paper event és run summary külön fájlba kerül.
    """

    def __init__(self, log_dir: str | Path = "logs", run_id: str | None = None):
        self.log_dir = Path(log_dir)
        self.run_id = run_id or uuid4().hex[:12]
        self.scanner_dir = self.log_dir / "scanner"
        self.error_dir = self.log_dir / "errors"
        self.audit_dir = self.log_dir / "audit"
        self.paper_dir = self.log_dir / "paper"
        for d in [self.scanner_dir, self.error_dir, self.audit_dir, self.paper_dir]:
            d.mkdir(parents=True, exist_ok=True)

    @property
    def accepted_path(self) -> Path:
        return self.scanner_dir / f"{today_budapest()}_accepted.csv"

    @property
    def rejected_path(self) -> Path:
        return self.scanner_dir / f"{today_budapest()}_rejected.csv"

    @property
    def paper_path(self) -> Path:
        return self.paper_dir / f"{today_budapest()}_paper_events.csv"

    @property
    def error_path(self) -> Path:
        return self.error_dir / f"{today_budapest()}_errors.log"

    @property
    def audit_path(self) -> Path:
        return self.audit_dir / f"{today_budapest()}_run_summary.jsonl"

    def log_setup(self, setup: TradeSetup, size: PositionSize | None = None, status: str = "ACCEPTED") -> Path:
        row = self._base_row(status=status)
        row.update(setup.to_dict())
        if size:
            row.update({f"size_{k}": v for k, v in size.to_dict().items()})
        fields = [
            "timestamp_budapest",
            "run_id",
            "status",
            "symbol",
            "market",
            "direction",
            "strategy",
            "timeframe_primary",
            "timeframe_context",
            "trend",
            "entry_low",
            "entry_high",
            "tp1",
            "tp2",
            "sl",
            "rr",
            "reason",
            "invalidation",
            "size_qty",
            "size_notional",
            "size_margin_usdc",
            "size_risk_usdc",
            "size_entry_mid",
            "size_risk_per_unit",
            "size_leverage",
            "size_risk_pct_total_equity",
        ]
        self._append_csv(self.accepted_path, fields, row)
        return self.accepted_path

    def log_reject(self, reject: RejectedSetup | str, status: str = "REJECTED") -> Path:
        row = self._base_row(status=status)
        if isinstance(reject, RejectedSetup):
            row.update(reject.to_dict())
        else:
            row.update({"symbol": "", "market": "", "direction": "", "strategy": "", "reason": str(reject)})
        fields = ["timestamp_budapest", "run_id", "status", "symbol", "market", "direction", "strategy", "reason"]
        self._append_csv(self.rejected_path, fields, row)
        return self.rejected_path

    def log_paper_event(self, event_type: str, payload: dict[str, Any]) -> Path:
        row = self._base_row(status=event_type)
        clean_payload = self._json_clean(payload)
        row.update(
            {
                "event_type": event_type,
                "event_id": clean_payload.get("event_id", ""),
                "symbol": clean_payload.get("symbol", ""),
                "market": clean_payload.get("market", ""),
                "direction": clean_payload.get("direction", ""),
                "order_id": clean_payload.get("order_id", clean_payload.get("source_order_id", "")),
                "position_id": clean_payload.get("position_id", ""),
                "payload_json": json.dumps(clean_payload, ensure_ascii=False, sort_keys=True),
            }
        )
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
        self._append_csv(self.paper_path, fields, row)
        return self.paper_path

    def log_error(self, message: str, exc: Exception | None = None) -> Path:
        line = f"[{ts_budapest()}] run_id={self.run_id} ERROR {message}"
        if exc is not None:
            line += f" | {type(exc).__name__}: {exc}"
        safe_append_jsonl(self.error_path, {"line": line})
        return self.error_path

    def log_run_summary(self, summary: dict[str, Any]) -> Path:
        row = self._base_row(status="RUN_SUMMARY")
        row.update(self._json_clean(summary))
        safe_append_jsonl(self.audit_path, row)
        return self.audit_path

    def _base_row(self, status: str) -> dict[str, Any]:
        return {"timestamp_budapest": ts_budapest(), "run_id": self.run_id, "status": status}

    @staticmethod
    def _append_csv(path: Path, fields: list[str], row: dict[str, Any]) -> None:
        safe_append_csv(path, fields, row)

    def _json_clean(self, obj: Any) -> Any:
        if is_dataclass(obj):
            return self._json_clean(asdict(obj))
        if isinstance(obj, dict):
            return {str(k): self._json_clean(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self._json_clean(v) for v in obj]
        if hasattr(obj, "isoformat"):
            return obj.isoformat()
        return obj
