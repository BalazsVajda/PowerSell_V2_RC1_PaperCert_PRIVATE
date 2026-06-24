from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from models import TradeSetup
from time_utils import BUDAPEST_TZ, now_utc

MAX_DAILY_TRADES = 2
LOSS_LIMIT = 2
LOSS_COOLDOWN = timedelta(hours=2)
REASON_DAILY = "PORTFOLIO_SYMBOL_DAILY_LIMIT"
REASON_LOSSES = "PORTFOLIO_SYMBOL_COOLDOWN_AFTER_LOSSES"


class PortfolioSymbolGovernor:
    """Shared symbol limits across quick scalp, breakout and pullback."""

    def __init__(self, *, clock=now_utc):
        self.clock = clock

    def check_order(
        self,
        paper_state: dict[str, Any],
        setup: TradeSetup,
    ) -> tuple[bool, str, dict[str, Any]]:
        symbol = str(setup.symbol or "").strip().upper()
        now = _utc(self.clock())
        closed = _closed_symbol_trades(paper_state, symbol)
        losses, last_loss = _latest_consecutive_losses(closed)

        if losses >= LOSS_LIMIT and last_loss is not None:
            until = last_loss + LOSS_COOLDOWN
            if now < until:
                return False, REASON_LOSSES, {
                    "symbol": symbol,
                    "candidate_strategy": setup.strategy,
                    "consecutive_losses": losses,
                    "cooldown_until_utc": until.isoformat(timespec="seconds"),
                }

        daily_count = _daily_trade_count(paper_state, symbol, now)
        if daily_count >= MAX_DAILY_TRADES:
            return False, REASON_DAILY, {
                "symbol": symbol,
                "candidate_strategy": setup.strategy,
                "daily_trade_count": daily_count,
            }

        return True, "OK", {
            "symbol": symbol,
            "candidate_strategy": setup.strategy,
            "daily_trade_count": daily_count,
            "consecutive_losses": losses,
        }


def _closed_symbol_trades(
    state: dict[str, Any],
    symbol: str,
) -> list[dict[str, Any]]:
    items = [
        item
        for item in state.get("closed_trades", [])
        if str(item.get("symbol", "")).strip().upper() == symbol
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
            if str(item.get("symbol", "")).strip().upper() != symbol:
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


def _parse_utc(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return _utc(parsed)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
