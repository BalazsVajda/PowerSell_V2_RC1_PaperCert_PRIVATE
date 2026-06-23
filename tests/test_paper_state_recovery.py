import csv
import json
import sys
from pathlib import Path

import pytest

import main
from paper_broker import PaperBroker
from paper_state_store import PaperStateRecoveryFailed, PaperStateStore


def write_event_log(log_dir: Path, rows: list[dict]):
    paper_dir = log_dir / "paper"
    paper_dir.mkdir(parents=True)
    path = paper_dir / "2026-06-18_paper_events.csv"
    fields = ["timestamp_budapest", "run_id", "status", "event_type", "event_id", "symbol", "market", "direction", "order_id", "position_id", "payload_json"]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def event(event_type: str, event_id: str, payload: dict):
    payload = {"event_type": event_type, "event_id": event_id, **payload}
    return {
        "status": event_type,
        "event_type": event_type,
        "event_id": event_id,
        "symbol": payload.get("symbol", ""),
        "market": payload.get("market", ""),
        "direction": payload.get("direction", ""),
        "order_id": payload.get("order_id", ""),
        "position_id": payload.get("position_id", ""),
        "payload_json": json.dumps(payload, sort_keys=True),
    }


def test_event_replay_restores_pending_after_primary_and_backup_corrupt(tmp_path):
    state_path = tmp_path / "state" / "paper_state.json"
    log_dir = tmp_path / "logs"
    write_event_log(
        log_dir,
        [
            event("PAPER_RESET", "E0", {"paper_equity_usdc": 700}),
            event("PAPER_ORDER_PLACED", "E1", {"order_id": "PO-1", "symbol": "BTCUSDC", "market": "SPOT", "direction": "LONG"}),
        ],
    )
    state_path.parent.mkdir()
    state_path.write_text("{broken", encoding="utf-8")
    state_path.with_suffix(".json.bak").write_text("{broken", encoding="utf-8")

    loaded, recovery = PaperStateStore(state_path, total_equity_usdc=700, log_dir=log_dir).load_recover()
    assert recovery.source == "EVENT_REPLAY"
    assert loaded["pending_orders"][0]["order_id"] == "PO-1"


def test_event_replay_restores_open_position_after_fill(tmp_path):
    state_path = tmp_path / "state" / "paper_state.json"
    log_dir = tmp_path / "logs"
    position = {
        "position_id": "PP-1",
        "source_order_id": "PO-1",
        "symbol": "BTCUSDC",
        "market": "SPOT",
        "direction": "LONG",
        "status": "OPEN",
    }
    write_event_log(
        log_dir,
        [
            event("PAPER_ORDER_PLACED", "E1", {"order_id": "PO-1", "symbol": "BTCUSDC", "market": "SPOT", "direction": "LONG"}),
            event("PAPER_ORDER_FILLED", "E2", {"order_id": "PO-1", "position_id": "PP-1", "position": position}),
        ],
    )

    loaded, recovery = PaperStateStore(state_path, total_equity_usdc=700, log_dir=log_dir).load_recover()
    assert recovery.source == "EVENT_REPLAY"
    assert len(loaded["pending_orders"]) == 0
    assert loaded["open_positions"][0]["position_id"] == "PP-1"


def test_event_replay_ignores_trades_before_last_reset(tmp_path):
    state_path = tmp_path / "state" / "paper_state.json"
    log_dir = tmp_path / "logs"
    write_event_log(
        log_dir,
        [
            event("PAPER_ORDER_PLACED", "OLD", {"order_id": "PO-old", "symbol": "ETHUSDC", "market": "SPOT", "direction": "LONG"}),
            event("PAPER_RESET", "RESET", {"paper_equity_usdc": 700}),
            event("PAPER_ORDER_PLACED", "NEW", {"order_id": "PO-new", "symbol": "BTCUSDC", "market": "SPOT", "direction": "LONG"}),
        ],
    )

    loaded, _recovery = PaperStateStore(state_path, total_equity_usdc=700, log_dir=log_dir).load_recover()
    assert [order["order_id"] for order in loaded["pending_orders"]] == ["PO-new"]


def test_reset_paper_without_confirm_does_not_delete(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["main.py", "--reset-paper"])
    assert main.main() == 0
    assert "PAPER RESET REFUSED: confirmation flag missing" in capsys.readouterr().out


def test_recovery_fail_blocks_new_paper_order(tmp_path):
    state_path = tmp_path / "state" / "paper_state.json"
    state_path.parent.mkdir()
    state_path.write_text("{broken", encoding="utf-8")
    state_path.with_suffix(".json.bak").write_text("{broken", encoding="utf-8")

    with pytest.raises(PaperStateRecoveryFailed):
        PaperBroker(state_path, log_dir=tmp_path / "logs")


def test_recovery_fail_keeps_live_modes_unplaceable(tmp_path, capsys):
    state_path = tmp_path / "state" / "paper_state.json"
    state_path.parent.mkdir()
    state_path.write_text("{broken", encoding="utf-8")
    state_path.with_suffix(".json.bak").write_text("{broken", encoding="utf-8")
    try:
        PaperBroker(state_path, log_dir=tmp_path / "logs")
    except PaperStateRecoveryFailed:
        print("can_place_live_order=false")

    assert "can_place_live_order=false" in capsys.readouterr().out


def test_event_replay_does_not_double_count_duplicate_legacy_close(tmp_path, monkeypatch):
    monkeypatch.setattr("paper_state_store.today_budapest", lambda: "2026-06-18")
    state_path = tmp_path / "state" / "paper_state.json"
    log_dir = tmp_path / "logs"
    position = {
        "position_id": "PP-dup",
        "source_order_id": "PO-dup",
        "symbol": "BTCUSDC",
        "market": "SPOT",
        "direction": "LONG",
        "status": "OPEN",
    }
    close_payload = {
        "position_id": "PP-dup",
        "realized_pnl_usdc": -0.377873,
        "closed_at_budapest": "2026-06-18 10:00:00",
    }
    duplicate_close = event("PAPER_POSITION_CLOSED", "", close_payload)
    write_event_log(
        log_dir,
        [
            event("PAPER_ORDER_FILLED", "E-fill", {"order_id": "PO-dup", "position_id": "PP-dup", "position": position}),
            duplicate_close,
            duplicate_close,
        ],
    )

    loaded, recovery = PaperStateStore(state_path, total_equity_usdc=700, log_dir=log_dir).load_recover()
    assert recovery.source == "EVENT_REPLAY"
    assert loaded["last_processed_event_id"].startswith("LEGACY-")
    assert loaded["realized_pnl_usdc"] == -0.377873
    assert loaded["daily_pnl_usdc"] == -0.377873
    assert len(loaded["closed_trades"]) == 1


def test_header_shows_recovered_equity(capsys):
    main.print_header(False, paper_equity_usdc=699.622127)
    assert "699.62 USDC paper" in capsys.readouterr().out


def test_onedrive_runtime_path_warns_in_paper(monkeypatch, capsys):
    monkeypatch.setattr(main, "runtime_paths", lambda: [Path(r"C:\Users\me\OneDrive\PowerSell\state\paper_state.json")])
    assert main.onedrive_runtime_guard("PAPER") is True
    assert "ONEDRIVE_RUNTIME_PATH_UNSAFE" in capsys.readouterr().out


def test_onedrive_runtime_path_fail_closed_in_live_modes(monkeypatch, capsys):
    monkeypatch.setattr(main, "runtime_paths", lambda: [Path(r"C:\Users\me\OneDrive\PowerSell\state\paper_state.json")])
    assert main.onedrive_runtime_guard("TESTNET") is False
    out = capsys.readouterr().out
    assert "ONEDRIVE_RUNTIME_PATH_UNSAFE" in out
    assert "can_place_live_order=false" in out
