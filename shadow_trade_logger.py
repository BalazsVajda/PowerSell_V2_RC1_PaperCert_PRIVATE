from __future__ import annotations

import csv
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any, Iterable

from decision_quality import DECISION_QUALITY_FIELDS
from models import RejectedSetup
from time_utils import today_budapest, ts_budapest


SHADOW_FIELDS = [
    "timestamp_hu",
    "cycle",
    "symbol",
    "market",
    "side",
    "source",
    "reject_reason",
    "shadow_reason",
    "score",
    "entry",
    "sl",
    "tp1",
    "tp2",
    "rr",
    "status",
    "outcome",
    "notes",
    *DECISION_QUALITY_FIELDS,
    "market_regime",
    "strategy_name",
]

HARD_BLOCKED_SHADOW_REASONS = {
    "SPOT_SHORT_TILOS",
}


class ShadowTradeLogger:
    """Diagnostics-only shadow trade CSV logger.

    This class deliberately has no broker or exchange dependency. It only writes
    rows for rejected scanner setups that are useful to review later.
    """

    def __init__(self, log_dir: str | Path = "logs"):
        self.log_dir = Path(log_dir)
        self.shadow_dir = self.log_dir / "shadow"
        self.shadow_dir.mkdir(parents=True, exist_ok=True)

    @property
    def shadow_path(self) -> Path:
        return self.shadow_dir / f"{today_budapest()}_shadow_trades_decision_quality_v1.csv"

    def log_shadow_trade(
        self,
        rejected: RejectedSetup | dict[str, Any] | str,
        *,
        cycle: int | None = None,
        source: str = "scanner_rejected",
        status: str = "SHADOW_OPEN",
        outcome: str = "",
        notes: str = "",
    ) -> Path:
        row = self._row_from_reject(rejected)
        row.update(
            {
                "timestamp_hu": ts_budapest(),
                "cycle": cycle if cycle is not None else "",
                "source": source,
                "shadow_reason": "NO_GOOD_ENTRY_BUT_REJECTED_SETUP",
                "status": status,
                "outcome": outcome,
                "notes": notes,
            }
        )
        self._append_csv(self.shadow_path, SHADOW_FIELDS, row)
        return self.shadow_path

    def log_best_rejected(
        self,
        rejected: Iterable[RejectedSetup | dict[str, Any] | str],
        *,
        cycle: int | None = None,
        limit: int = 3,
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        seen: set[tuple[str, str, str]] = set()

        candidates: list[tuple[int, dict[str, Any]]] = []
        for idx, rejected_item in enumerate(rejected):
            row = self._row_from_reject(rejected_item)
            if not self._is_shadowable(row):
                continue
            candidates.append((idx, row))

        for _idx, item in sorted(candidates, key=self._sort_key):
            key = (str(item.get("symbol", "")), str(item.get("market", "")), str(item.get("side", "")))
            if key in seen:
                continue
            seen.add(key)
            item.update(
                {
                    "timestamp_hu": ts_budapest(),
                    "cycle": cycle if cycle is not None else "",
                    "source": "scanner_rejected",
                    "shadow_reason": "NO_GOOD_ENTRY_BUT_REJECTED_SETUP",
                    "status": "SHADOW_OPEN",
                    "outcome": "",
                    "notes": "",
                }
            )
            self._append_csv(self.shadow_path, SHADOW_FIELDS, item)
            rows.append({field: item.get(field, "") for field in SHADOW_FIELDS})
            if len(rows) >= limit:
                break

        return rows

    @staticmethod
    def _is_shadowable(row: dict[str, Any]) -> bool:
        market = str(row.get("market", "")).strip().upper()
        side = str(row.get("side", "")).strip().upper()
        reject_reason = str(row.get("reject_reason", "")).strip().upper()

        # Shadow rows model executable hypotheses. A SPOT SHORT can never be
        # executed by this system, so logging it as SHADOW_OPEN pollutes the
        # shadow performance sample and downstream supervisor inputs.
        if market == "SPOT" and side == "SHORT":
            return False
        return reject_reason not in HARD_BLOCKED_SHADOW_REASONS

    @staticmethod
    def _sort_key(candidate: tuple[int, dict[str, Any]]) -> tuple[float, int]:
        index, row = candidate
        score = row.get("score", "")
        try:
            score_value = float(score)
        except (TypeError, ValueError):
            score_value = 0.0
        return (-score_value, index)

    @staticmethod
    def _row_from_reject(rejected: RejectedSetup | dict[str, Any] | str) -> dict[str, Any]:
        if isinstance(rejected, RejectedSetup):
            data = rejected.to_dict()
        elif is_dataclass(rejected):
            data = asdict(rejected)
        elif isinstance(rejected, dict):
            data = rejected
        else:
            data = {"reason": str(rejected)}

        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        row = {
            "timestamp_hu": "",
            "cycle": "",
            "symbol": data.get("symbol", ""),
            "market": data.get("market", ""),
            "side": data.get("direction", data.get("side", "")),
            "source": "",
            "reject_reason": data.get("reason", data.get("reject_reason", "")),
            "shadow_reason": "",
            "score": data.get("score", metadata.get("score", "")),
            "entry": data.get("entry", data.get("entry_mid", metadata.get("hypothetical_entry", ""))),
            "sl": data.get("sl", metadata.get("hypothetical_sl", "")),
            "tp1": data.get("tp1", metadata.get("hypothetical_tp1", "")),
            "tp2": data.get("tp2", metadata.get("hypothetical_tp2", "")),
            "rr": data.get("rr", metadata.get("hypothetical_rr", "")),
            "status": "",
            "outcome": "",
            "notes": "",
            "market_regime": data.get("market_regime", metadata.get("market_regime", "")),
            "strategy_name": data.get("strategy", data.get("strategy_name", "")),
        }
        for field in DECISION_QUALITY_FIELDS:
            row[field] = data.get(field, metadata.get(field, ""))
        return row

    @staticmethod
    def _append_csv(path: Path, fields: list[str], row: dict[str, Any]) -> None:
        exists = path.exists() and path.stat().st_size > 0
        safe_row = {field: row.get(field, "") for field in fields}
        with path.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            if not exists:
                writer.writeheader()
            writer.writerow(safe_row)
