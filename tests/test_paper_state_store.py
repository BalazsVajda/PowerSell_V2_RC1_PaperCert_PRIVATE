import json
import os
from pathlib import Path

import pytest

from models import TradeSetup
from paper_state_store import (
    PaperStateWriteFailed,
    PaperStateBusinessInvalid,
    PaperStateLockError,
    PaperStateStore,
    apply_event_to_state,
    default_paper_state,
    event_id_for_row,
    sign_state,
)
from risk_manager import RiskManager


def test_equity_and_realized_pnl_restart_after_save(tmp_path):
    store = PaperStateStore(tmp_path / "state" / "paper_state.json", total_equity_usdc=700)
    state = store.new_state()
    state["realized_pnl_usdc"] = 12.5
    state["closed_trades"].append({"position_id": "PP-1", "status": "CLOSED", "realized_pnl_usdc": 12.5})
    state = store.save(state)

    loaded, recovery = PaperStateStore(store.state_path, total_equity_usdc=700).load_recover()
    assert recovery.source == "PRIMARY"
    assert loaded["paper_equity_usdc"] == 712.5
    assert loaded["realized_pnl_usdc"] == 12.5


def test_tmp_write_left_behind_does_not_corrupt_primary(tmp_path):
    store = PaperStateStore(tmp_path / "state" / "paper_state.json", total_equity_usdc=700)
    saved = store.save(store.new_state())
    store.tmp_path.write_text("{not-json", encoding="utf-8")

    loaded, recovery = PaperStateStore(store.state_path, total_equity_usdc=700).load_recover()
    assert recovery.source == "PRIMARY"
    assert loaded["checksum"] == saved["checksum"]


def test_two_bot_instances_cannot_write_same_paper_state(tmp_path):
    project_root = tmp_path
    runtime = project_root / "runtime"
    runtime.mkdir()
    (runtime / "powersell.lock").write_text(json.dumps({"pid": os.getpid() + 10000}), encoding="utf-8")
    store = PaperStateStore(project_root / "state" / "paper_state.json", project_root=project_root)

    with pytest.raises(PaperStateLockError):
        store.save(store.new_state())


def test_close_event_id_is_idempotent():
    state = default_paper_state(700)
    state["open_positions"].append(
        {
            "position_id": "PP-1",
            "source_order_id": "PO-1",
            "symbol": "BTCUSDC",
            "market": "SPOT",
            "direction": "LONG",
            "status": "OPEN",
            "realized_pnl_usdc": 0.0,
        }
    )
    payload = {"position_id": "PP-1", "realized_pnl_usdc": 5.0}
    apply_event_to_state(state, "PAPER_POSITION_CLOSED", payload, event_id="E-close-1")
    apply_event_to_state(state, "PAPER_POSITION_CLOSED", payload, event_id="E-close-1")

    assert len(state["closed_trades"]) == 1
    assert state["realized_pnl_usdc"] == 5.0
    assert state["paper_equity_usdc"] == 705.0


def test_explicit_reset_archives_current_state(tmp_path):
    from paper_broker import PaperBroker

    state_path = tmp_path / "state" / "paper_state.json"
    broker = PaperBroker(state_path)
    broker.reset()

    archives = list((state_path.parent / "archive").glob("paper_state_*.json"))
    assert archives


def test_backup_recovery_when_primary_corrupt(tmp_path):
    store = PaperStateStore(tmp_path / "state" / "paper_state.json", total_equity_usdc=700)
    store.save(store.new_state())
    state = store.new_state()
    state["pending_orders"].append({"order_id": "PO-1", "status": "PENDING"})
    backup_state = sign_state(state)
    store.backup_path.write_text(json.dumps(backup_state), encoding="utf-8")
    store.state_path.write_text("{broken", encoding="utf-8")

    loaded, recovery = PaperStateStore(store.state_path, total_equity_usdc=700).load_recover()
    assert recovery.source == "BACKUP"
    assert len(loaded["pending_orders"]) == 1


def test_same_budapest_day_restart_preserves_daily_pnl(tmp_path, monkeypatch):
    monkeypatch.setattr("paper_state_store.today_budapest", lambda: "2026-06-18")
    store = PaperStateStore(tmp_path / "state" / "paper_state.json", total_equity_usdc=700)
    state = store.new_state()
    state["realized_pnl_usdc"] = -0.377873
    state["closed_trades"].append(
        {
            "position_id": "PP-loss",
            "status": "CLOSED",
            "realized_pnl_usdc": -0.377873,
            "closed_at_budapest": "2026-06-18 09:01:00",
        }
    )
    store.save(state)

    loaded, recovery = PaperStateStore(store.state_path, total_equity_usdc=700).load_recover()
    assert loaded["daily_pnl_date"] == "2026-06-18"
    assert loaded["daily_pnl_usdc"] == -0.377873
    assert recovery.recovered_daily_pnl == -0.377873


def test_new_budapest_day_resets_daily_pnl_but_keeps_total(tmp_path, monkeypatch):
    monkeypatch.setattr("paper_state_store.today_budapest", lambda: "2026-06-19")
    store = PaperStateStore(tmp_path / "state" / "paper_state.json", total_equity_usdc=700)
    state = store.new_state()
    state["realized_pnl_usdc"] = -0.377873
    state["closed_trades"].append(
        {
            "position_id": "PP-yesterday",
            "status": "CLOSED",
            "realized_pnl_usdc": -0.377873,
            "closed_at_budapest": "2026-06-18 23:55:00",
        }
    )
    store.save(state)

    loaded, _recovery = PaperStateStore(store.state_path, total_equity_usdc=700).load_recover()
    assert loaded["daily_pnl_date"] == "2026-06-19"
    assert loaded["daily_pnl_usdc"] == 0.0
    assert loaded["realized_pnl_usdc"] == -0.377873
    assert loaded["paper_equity_usdc"] == 699.622127


def test_daily_stop_stays_active_after_restart(tmp_path, monkeypatch):
    from paper_broker import PaperBroker

    monkeypatch.setattr("paper_state_store.today_budapest", lambda: "2026-06-18")
    monkeypatch.setattr("paper_broker.today_budapest", lambda: "2026-06-18")
    store = PaperStateStore(tmp_path / "state" / "paper_state.json", total_equity_usdc=700)
    state = store.new_state()
    state["realized_pnl_usdc"] = -22.0
    state["closed_trades"].append(
        {
            "position_id": "PP-stop",
            "status": "CLOSED",
            "realized_pnl_usdc": -22.0,
            "closed_at_budapest": "2026-06-18 12:00:00",
        }
    )
    store.save(state)

    broker = PaperBroker(store.state_path, total_equity_usdc=700, max_daily_loss_usdc=21)
    ok, reason = broker.can_open_new()
    assert ok is False
    assert "PAPER_NAPI_STOP" in reason


def test_state_revision_increments_on_atomic_commit(tmp_path):
    store = PaperStateStore(tmp_path / "state" / "paper_state.json", total_equity_usdc=700)
    first = store.save(store.new_state())
    second = store.save(first)
    assert second["state_revision"] > first["state_revision"]


def test_legacy_event_without_id_gets_deterministic_id():
    row = {
        "event_type": "PAPER_POSITION_CLOSED",
        "status": "PAPER_POSITION_CLOSED",
        "position_id": "PP-1",
        "payload_json": '{"position_id":"PP-1","realized_pnl_usdc":-1.0}',
    }
    assert event_id_for_row(row, {}) == event_id_for_row(row, {})
    assert event_id_for_row(row, {}).startswith("LEGACY-")


def test_windows_replace_retries_permission_error_then_succeeds(tmp_path, monkeypatch, capsys):
    store = PaperStateStore(tmp_path / "state" / "paper_state.json", total_equity_usdc=700)
    calls = {"count": 0}
    original_replace = os.replace

    def flaky_replace(source, target):
        calls["count"] += 1
        if calls["count"] <= 3:
            raise PermissionError(13, "denied")
        return original_replace(source, target)

    monkeypatch.setattr("paper_state_store.os.replace", flaky_replace)
    monkeypatch.setattr("paper_state_store.time.sleep", lambda _seconds: None)

    saved = store.save(store.new_state())
    loaded, recovery = PaperStateStore(store.state_path, total_equity_usdc=700).load_recover()

    assert calls["count"] == 4
    assert recovery.source == "PRIMARY"
    assert loaded["checksum"] == saved["checksum"]
    out = capsys.readouterr().out
    assert out.count("STATE_WRITE_RETRY") == 3
    assert "attempt=1" in out
    assert "attempt=3" in out


def test_windows_replace_final_failure_raises_write_failed(tmp_path, monkeypatch, capsys):
    store = PaperStateStore(tmp_path / "state" / "paper_state.json", total_equity_usdc=700)
    monkeypatch.setattr("paper_state_store.os.replace", lambda _source, _target: (_ for _ in ()).throw(PermissionError(13, "denied")))
    monkeypatch.setattr("paper_state_store.time.sleep", lambda _seconds: None)

    with pytest.raises(PaperStateWriteFailed):
        store.save(store.new_state())

    assert capsys.readouterr().out.count("STATE_WRITE_RETRY") == 10


def test_write_failure_does_not_create_in_memory_or_disk_order(tmp_path, monkeypatch):
    from paper_broker import PaperBroker

    state_path = tmp_path / "state" / "paper_state.json"
    broker = PaperBroker(state_path, total_equity_usdc=700)
    before = broker.summary()
    monkeypatch.setattr("paper_state_store.os.replace", lambda _source, _target: (_ for _ in ()).throw(PermissionError(13, "denied")))
    monkeypatch.setattr("paper_state_store.time.sleep", lambda _seconds: None)

    setup = TradeSetup("TESTUSDC", "FUTURES", "LONG", "up", 100, 100, 103, 105, 98, 2.5, "test", "sl")
    size = RiskManager(paper_total_equity_usdc=700).validate_setup(setup).position_size
    ok, reason, order = broker.place_order_from_setup(setup, size)

    assert ok is False
    assert reason == "PAPER_STATE_WRITE_FAILED"
    assert order is None
    assert broker.summary()["pending_orders"] == before["pending_orders"]
    loaded, _recovery = PaperStateStore(state_path, total_equity_usdc=700).load_recover()
    assert len(loaded["pending_orders"]) == before["pending_orders"]
    can_open, block_reason = broker.can_open_new()
    assert can_open is False
    assert block_reason == "PAPER_STATE_WRITE_FAILED"


def test_recovery_computed_daily_pnl_is_persisted_to_json(tmp_path, monkeypatch):
    monkeypatch.setattr("paper_state_store.today_budapest", lambda: "2026-06-18")
    state_path = tmp_path / "state" / "paper_state.json"
    log_dir = tmp_path / "logs"
    store = PaperStateStore(state_path, total_equity_usdc=700, log_dir=log_dir)
    state = store.new_state()
    state["realized_pnl_usdc"] = -0.475874
    state["paper_equity_usdc"] = 699.524126
    state["daily_pnl_usdc"] = 0.0
    state["daily_pnl_date"] = ""
    state["closed_trades"].append(
        {
            "position_id": "PP-raw",
            "status": "CLOSED",
            "realized_pnl_usdc": -0.475874,
            "closed_at_budapest": "2026-06-18 11:00:00",
        }
    )
    state = sign_state(state)
    state_path.parent.mkdir(parents=True)
    state_path.write_text(json.dumps(state), encoding="utf-8")

    loaded, recovery = PaperStateStore(state_path, total_equity_usdc=700, log_dir=log_dir).load_recover()
    raw = json.loads(state_path.read_text(encoding="utf-8"))

    assert recovery.persisted_daily_pnl_before == 0.0
    assert loaded["daily_pnl_usdc"] == -0.475874
    assert raw["daily_pnl_usdc"] == -0.475874
    assert raw["daily_pnl_date"] == "2026-06-18"
    assert raw["state_revision"] > state["state_revision"]


def test_paper_reset_does_not_zero_daily_stop_pnl(tmp_path, monkeypatch):
    from paper_broker import PaperBroker

    monkeypatch.setattr("paper_state_store.today_budapest", lambda: "2026-06-18")
    monkeypatch.setattr("paper_broker.today_budapest", lambda: "2026-06-18")
    broker = PaperBroker(tmp_path / "state" / "paper_state.json", total_equity_usdc=700, max_daily_loss_usdc=21)
    broker.store._log_paper_event(
        "PAPER_POSITION_CLOSED",
        {
            "event_id": "E-stop",
            "event_type": "PAPER_POSITION_CLOSED",
            "position_id": "PP-stop",
            "realized_pnl_usdc": -22.0,
            "closed_at_budapest": "2026-06-18 12:00:00",
        },
    )
    broker.state["daily_pnl_usdc"] = -22.0
    broker.state["daily_pnl_date"] = "2026-06-18"
    broker._save()

    broker.reset()
    reloaded = PaperBroker(broker.state_path, total_equity_usdc=700, max_daily_loss_usdc=21)
    ok, reason = reloaded.can_open_new()

    assert reloaded.state["daily_pnl_usdc"] == -22.0
    assert ok is False
    assert "PAPER_NAPI_STOP" in reason


def test_stale_quick_scalp_pending_expires_on_recovery(tmp_path, monkeypatch):
    monkeypatch.setattr("paper_state_store.today_budapest", lambda: "2026-06-18")
    state_path = tmp_path / "state" / "paper_state.json"
    log_dir = tmp_path / "logs"
    store = PaperStateStore(state_path, total_equity_usdc=700, log_dir=log_dir, quick_scalp_pending_ttl_seconds=900)
    state = store.new_state()
    state["pending_orders"].append(
        {
            "order_id": "PO-old",
            "symbol": "BTCUSDC",
            "market": "SPOT",
            "direction": "SHORT",
            "status": "PENDING",
            "strategy": "quick_scalp_pullback",
            "created_at": "2020-06-18T03:46:09+00:00",
        }
    )
    state = sign_state(state)
    state_path.parent.mkdir(parents=True)
    state_path.write_text(json.dumps(state), encoding="utf-8")
    loaded, recovery = PaperStateStore(state_path, total_equity_usdc=700, log_dir=log_dir, quick_scalp_pending_ttl_seconds=900).load_recover()

    assert loaded["pending_orders"] == []
    assert recovery.stale_pending_found == 1
    assert recovery.stale_pending_expired == 1
    assert loaded["last_processed_event_id"] == "PE-EXPIRE-PO-old"
    events = list((log_dir / "paper").glob("*_paper_events.csv"))
    assert events
    assert "PAPER_ORDER_EXPIRED_RECOVERY" in events[0].read_text(encoding="utf-8")


def test_stale_pending_expiry_not_duplicated_on_restart(tmp_path, monkeypatch):
    monkeypatch.setattr("paper_state_store.today_budapest", lambda: "2026-06-18")
    state_path = tmp_path / "state" / "paper_state.json"
    log_dir = tmp_path / "logs"
    store = PaperStateStore(state_path, total_equity_usdc=700, log_dir=log_dir, quick_scalp_pending_ttl_seconds=900)
    state = store.new_state()
    state["pending_orders"].append(
        {
            "order_id": "PO-old",
            "symbol": "BTCUSDC",
            "market": "SPOT",
            "direction": "SHORT",
            "status": "PENDING",
            "strategy": "quick_scalp_pullback",
            "created_at": "2020-06-18T03:46:09+00:00",
        }
    )
    store.save(state)
    first, _ = PaperStateStore(state_path, total_equity_usdc=700, log_dir=log_dir, quick_scalp_pending_ttl_seconds=900).load_recover()
    second, recovery = PaperStateStore(state_path, total_equity_usdc=700, log_dir=log_dir, quick_scalp_pending_ttl_seconds=900).load_recover()

    import csv

    rows = []
    for path in (log_dir / "paper").glob("*_paper_events.csv"):
        with path.open("r", newline="", encoding="utf-8") as f:
            rows.extend(csv.DictReader(f))
    assert first["pending_orders"] == []
    assert second["pending_orders"] == []
    assert sum(1 for row in rows if row["event_type"] == "PAPER_ORDER_EXPIRED_RECOVERY") == 1
    assert recovery.stale_pending_expired == 0


def test_stale_pending_cannot_fill_after_recovery(tmp_path, monkeypatch):
    import pandas as pd
    from paper_broker import PaperBroker

    monkeypatch.setattr("paper_state_store.today_budapest", lambda: "2026-06-18")
    state_path = tmp_path / "state" / "paper_state.json"
    store = PaperStateStore(state_path, total_equity_usdc=700, log_dir=tmp_path / "logs", quick_scalp_pending_ttl_seconds=900)
    state = store.new_state()
    state["pending_orders"].append(
        {
            "order_id": "PO-stale-fill",
            "symbol": "BTCUSDC",
            "market": "SPOT",
            "direction": "SHORT",
            "status": "PENDING",
            "strategy": "quick_scalp_pullback",
            "created_at": "2020-06-18T03:46:09+00:00",
            "entry": 100.0,
            "tp1": 99.0,
            "tp2": 98.0,
            "sl": 101.0,
            "qty": 1.0,
            "notional": 100.0,
            "margin_usdc": 100.0,
            "leverage": 1.0,
        }
    )
    store.save(state)
    broker = PaperBroker(state_path, total_equity_usdc=700, log_dir=tmp_path / "logs", quick_scalp_pending_ttl_seconds=900)
    broker.process_market_candles("BTCUSDC", "SPOT", pd.DataFrame([{"high": 100.5, "low": 99.5, "close_time": "2026-06-18 04:30:00+00:00"}]))

    assert broker.summary()["pending_orders"] == 0
    assert broker.summary()["open_positions"] == 0


def test_business_validation_fails_on_daily_mismatch(tmp_path, monkeypatch):
    monkeypatch.setattr("paper_state_store.today_budapest", lambda: "2026-06-18")
    store = PaperStateStore(tmp_path / "state" / "paper_state.json", total_equity_usdc=700)
    state = store.new_state()
    state["realized_pnl_usdc"] = -1.0
    state["paper_equity_usdc"] = 699.0
    state["daily_pnl_usdc"] = 0.0
    state["daily_pnl_date"] = "2026-06-18"
    state["closed_trades"].append(
        {
            "position_id": "PP-mismatch",
            "status": "CLOSED",
            "realized_pnl_usdc": -1.0,
            "closed_at_budapest": "2026-06-18 10:00:00",
        }
    )
    with pytest.raises(PaperStateBusinessInvalid):
        store.validate_business(state)
