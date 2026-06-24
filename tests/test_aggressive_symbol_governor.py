from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta, timezone

from aggressive_symbol_governor import (
    AggressiveSymbolGovernor,
    REASON_DAILY,
    REASON_EXTENDED,
    REASON_LOSSES,
)
from models import TradeSetup
from time_utils import BUDAPEST_TZ


NOW = datetime(2026, 6, 24, 10, 0, tzinfo=timezone.utc)


def setup(symbol: str = "AVAXUSDC") -> TradeSetup:
    return TradeSetup(
        symbol=symbol,
        market="SPOT",
        direction="LONG",
        trend="quick",
        entry_low=10.0,
        entry_high=10.0,
        tp1=10.1,
        tp2=10.5,
        sl=9.9,
        rr=5.0,
        reason="test",
        invalidation="test",
        strategy="quick_scalp_pullback",
    )


def closed_trade(
    identity: str,
    pnl: float,
    *,
    symbol: str = "AVAXUSDC",
    opened_at: datetime | None = None,
    closed_at: datetime | None = None,
):
    opened_at = opened_at or (NOW - timedelta(hours=1))
    closed_at = closed_at or (NOW - timedelta(minutes=30))
    return {
        "position_id": f"PP-{identity}",
        "source_order_id": f"PO-{identity}",
        "symbol": symbol,
        "market": "SPOT",
        "direction": "LONG",
        "strategy": "quick_scalp_pullback",
        "opened_at": opened_at.isoformat(),
        "closed_at": closed_at.isoformat(),
        "realized_pnl_usdc": pnl,
    }


def base_state():
    return {
        "pending_orders": [],
        "open_positions": [],
        "closed_trades": [],
    }


def write_rejects(root, rows):
    local_now = NOW.astimezone(BUDAPEST_TZ)
    path = root / "logs" / "scanner" / f"{local_now:%Y-%m-%d}_rejected.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "timestamp_budapest",
        "run_id",
        "status",
        "symbol",
        "market",
        "direction",
        "strategy",
        "reason",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return path


def reject_row(minutes_ago, reason="QUICK_SCALP_TOO_EXTENDED"):
    stamp = (NOW.astimezone(BUDAPEST_TZ) - timedelta(minutes=minutes_ago)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    return {
        "timestamp_budapest": stamp,
        "run_id": "test",
        "status": "REJECTED",
        "symbol": "AVAXUSDC",
        "market": "SPOT",
        "direction": "LONG",
        "strategy": "quick_scalp_pullback",
        "reason": reason,
    }


def test_three_recent_too_extended_rejects_start_30_minute_cooldown(tmp_path):
    write_rejects(tmp_path, [reject_row(5), reject_row(3), reject_row(1)])
    governor = AggressiveSymbolGovernor(tmp_path, clock=lambda: NOW)

    allowed, reason, metadata = governor.pre_scan("AVAXUSDC")

    assert allowed is False
    assert reason == REASON_EXTENDED
    assert metadata["too_extended_streak"] == 3


def test_other_reject_breaks_too_extended_streak(tmp_path):
    write_rejects(
        tmp_path,
        [
            reject_row(5),
            reject_row(3, "QUICK_SCALP_TREND_NOT_OK"),
            reject_row(1),
        ],
    )
    governor = AggressiveSymbolGovernor(tmp_path, clock=lambda: NOW)

    allowed, reason, _metadata = governor.pre_scan("AVAXUSDC")

    assert allowed is True
    assert reason == "OK"


def test_two_trades_on_same_symbol_hit_daily_limit(tmp_path):
    state = base_state()
    state["closed_trades"] = [
        closed_trade("1", 0.2),
        closed_trade("2", 0.1),
    ]
    governor = AggressiveSymbolGovernor(tmp_path, clock=lambda: NOW)

    allowed, reason, metadata = governor.check_order(state, setup())

    assert allowed is False
    assert reason == REASON_DAILY
    assert metadata["daily_trade_count"] == 2


def test_two_consecutive_losses_start_two_hour_cooldown(tmp_path):
    state = base_state()
    state["closed_trades"] = [
        closed_trade("1", -0.2, closed_at=NOW - timedelta(minutes=50)),
        closed_trade("2", -0.3, closed_at=NOW - timedelta(minutes=20)),
    ]
    governor = AggressiveSymbolGovernor(tmp_path, clock=lambda: NOW)

    allowed, reason, metadata = governor.check_order(state, setup())

    assert allowed is False
    assert reason == REASON_LOSSES
    assert metadata["consecutive_losses"] == 2


def test_winner_breaks_consecutive_loss_sequence(tmp_path):
    yesterday = NOW - timedelta(days=1)
    state = base_state()
    state["closed_trades"] = [
        closed_trade(
            "1",
            -0.2,
            opened_at=yesterday,
            closed_at=NOW - timedelta(minutes=50),
        ),
        closed_trade(
            "2",
            0.1,
            opened_at=yesterday,
            closed_at=NOW - timedelta(minutes=20),
        ),
    ]
    governor = AggressiveSymbolGovernor(tmp_path, clock=lambda: NOW)

    allowed, reason, _metadata = governor.check_order(state, setup())

    assert allowed is True
    assert reason == "OK"


def test_check_setup_reads_separate_aggressive_paper_state(tmp_path):
    state = base_state()
    state["closed_trades"] = [
        closed_trade("1", 0.2),
        closed_trade("2", 0.1),
    ]
    state_path = tmp_path / "state" / "paper_state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state), encoding="utf-8")
    governor = AggressiveSymbolGovernor(tmp_path, clock=lambda: NOW)

    allowed, reason, metadata = governor.check_setup(setup())

    assert allowed is False
    assert reason == REASON_DAILY
    assert metadata["daily_trade_count"] == 2
