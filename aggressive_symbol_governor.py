from __future__ import annotations

import csv
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from models import TradeSetup
from time_utils import BUDAPEST_TZ, now_utc

QUICK_SCALP = "quick_scalp_pullback"
MAX_DAILY_TRADES = 2
LOSS_LIMIT = 2
LOSS_COOLDOWN = timedelta(hours=2)
EXTENDED_LIMIT = 3
EXTENDED_WINDOW = timedelta(minutes=10)
EXTENDED_COOLDOWN = timedelta(minutes=30)
EXTENDED_REASON = "QUICK_SCALP_TOO_EXTENDED"
REASON_EXTENDED = "QUICK_SCALP_SYMBOL_COOLDOWN_TOO_EXTENDED"
REASON_LOSSES = "QUICK_SCALP_SYMBOL_COOLDOWN_AFTER_LOSSES"
REASON_DAILY = "QUICK_SCALP_SYMBOL_DAILY_LIMIT"
REASON_STATE_UNAVAILABLE = "QUICK_SCALP_SYMBOL_GOVERNOR_STATE_UNAVAILABLE"


class AggressiveSymbolGovernor:
    def __init__(self, data_root: str | Path | None = None, *, clock=now_utc):
        self.data_root = (
            Path(data_root)
            if data_root is not None
            else Path(os.getenv("POWERSELL_DATA_DIR", r"C:\PowerSellDataV2_AGGRESSIVE_SYMBOL_COOLDOWN_V1"))
        )
        self.log_dir = self.data_root / "logs"
        self.paper_state_path = self.data_root / "state" / "paper_state.json"
        self.clock = clock

    def pre_scan(self, symbol: str) -> tuple[bool, str, dict[str, Any]]:
        symbol = _symbol(symbol)
        rows = self._recent_symbol_rejects(symbol)
        if len(rows) < EXTENDED_LIMIT:
            return True, "OK", {"symbol": symbol}

        last = rows[-EXTENDED_LIMIT:]
        if any(str(row.get("reason", "")).upper() != EXTENDED_REASON for row in last):
            return True, "OK", {"symbol": symbol}

        stamps = [_parse_budapest(row.get("timestamp_budapest")) for row in last]
        if any(stamp is None for stamp in stamps):
            return True, "OK", {"symbol": symbol}

        first = stamps[0]
        latest = stamps[-1]
        now = _utc(self.clock())
        if latest - first > EXTENDED_WINDOW:
            return True, "OK", {"symbol": symbol}

        until = latest + EXTENDED_COOLDOWN
        if now < until:
            return False, REASON_EXTENDED, {
                "symbol": symbol,
                "too_extended_streak": EXTENDED_LIMIT,
                "cooldown_until_utc": until.isoformat(timespec="seconds"),
            }
        return True, "OK", {"symbol": symbol}

    def check_setup(self, setup: TradeSetup) -> tuple[bool, str, dict[str, Any]]:
        try:
            state = json.loads(self.paper_state_path.read_text(encoding="utf-8"))
        except Exception:
            return False, REASON_STATE_UNAVAILABLE, {
                "symbol": _symbol(setup.symbol),
                "state_path": str(self.paper_state_path),
            }
        if not isinstance(state, dict):
            return False, REASON_STATE_UNAVAILABLE, {
                "symbol": _symbol(setup.symbol),
                "state_path": str(self.paper_state_path),
            }
        return self.check_order(state, setup)

    def check_order(
        self,
        paper_state: dict[str, Any],
        setup: TradeSetup,
    ) -> tuple[bool, str, dict[str, Any]]:
        symbol = _symbol(setup.symbol)
        if setup.strategy != QUICK_SCALP:
            return True, "OK", {"symbol": symbol}

        ok, reason, metadata = self.pre_scan(symbol)
        if not ok:
            return ok, reason, metadata

        closed = _closed_quick_scalps(paper_state, symbol)
        losses, last_loss = _latest_consecutive_losses(closed)
        now = _utc(self.clock())

        if losses >= LOSS_LIMIT and last_loss is not None:
            until = last_loss + LOSS_COOLDOWN
            if now < until:
                return False, REASON_LOSSES, {
                    "symbol": symbol,
                    "consecutive_losses": losses,
                    "cooldown_until_utc": until.isoformat(timespec="seconds"),
                }

        daily_count = _daily_trade_count(paper_state, symbol, now)
        if daily_count >= MAX_DAILY_TRADES:
            return False, REASON_DAILY, {
                "symbol": symbol,
                "daily_trade_count": daily_count,
            }

        return True, "OK", {
            "symbol": symbol,
            "daily_trade_count": daily_count,
            "consecutive_losses": losses,
        }

    def _recent_symbol_rejects(self, symbol: str) -> list[dict[str, str]]:
        day = _utc(self.clock()).astimezone(BUDAPEST_TZ).strftime("%Y-%m-%d")
        path = self.log_dir / "scanner" / f"{day}_rejected.csv"
        if not path.exists():
            return []
        try:
            with path.open("r", newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
        except Exception:
            return []
        return [
            row
            for row in rows
            if _symbol(row.get("symbol")) == symbol
            and str(row.get("strategy", "")) == QUICK_SCALP
        ]


def _closed_quick_scalps(
    state: dict[str, Any],
    symbol: str,
) -> list[dict[str, Any]]:
    items = [
        item
        for item in state.get("closed_trades", [])
        if _symbol(item.get("symbol")) == symbol
        and item.get("strategy") == QUICK_SCALP
    ]
    return sorted(
        items,
        key=lambda item: _parse_utc(item.get("closed_at"))
        or datetime.min.replace(tzinfo=timezone.utc),
    )


def _latest_consecutive_losses(
    items: list[dict[str, Any]],
) -> tuple[int, datetime | None]:
    count = 0
    last_time = None
    for item in reversed(items):
        if float(item.get("realized_pnl_usdc", 0.0) or 0.0) >= 0:
            break
        count += 1
        if last_time is None:
            last_time = _parse_utc(item.get("closed_at"))
    return count, last_time


def _daily_trade_count(
    state: dict[str, Any],
    symbol: str,
    now: datetime,
) -> int:
    today = now.astimezone(BUDAPEST_TZ).strftime("%Y-%m-%d")
    seen: set[str] = set()
    specs = (
        ("pending_orders", "created_at", "order_id"),
        ("open_positions", "opened_at", "source_order_id"),
        ("closed_trades", "opened_at", "source_order_id"),
    )
    for collection, time_key, id_key in specs:
        for item in state.get(collection, []):
            if (
                _symbol(item.get("symbol")) != symbol
                or item.get("strategy") != QUICK_SCALP
            ):
                continue
            stamp = _parse_utc(item.get(time_key))
            if (
                stamp is None
                or stamp.astimezone(BUDAPEST_TZ).strftime("%Y-%m-%d") != today
            ):
                continue
            identity = str(
                item.get(id_key)
                or item.get("position_id")
                or item.get("order_id")
            )
            if identity:
                seen.add(identity)
    return len(seen)


def _parse_budapest(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=BUDAPEST_TZ
        )
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc)


def _parse_utc(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return _utc(datetime.fromisoformat(text.replace("Z", "+00:00")))
    except ValueError:
        return None


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _symbol(value: object) -> str:
    return str(value or "").strip().upper()
