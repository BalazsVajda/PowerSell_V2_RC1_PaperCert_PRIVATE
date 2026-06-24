from safe_run_guard import (
    backup_runtime_bundle,
    has_active_state,
    load_state,
    read_marker,
    state_counts,
    write_marker,
)


def test_state_counts_and_active_detection():
    state = {
        "pending_orders": [{"order_id": "1"}],
        "open_positions": [],
    }
    assert state_counts(state) == (1, 0)
    assert has_active_state(state) is True
    assert has_active_state(
        {"pending_orders": [], "open_positions": []}
    ) is False


def test_marker_roundtrip(tmp_path):
    path = tmp_path / "runtime" / "session.json"
    write_marker(path, {"status": "RUNNING", "cycle": 3})
    loaded = read_marker(path)
    assert loaded["status"] == "RUNNING"
    assert loaded["cycle"] == 3
    assert loaded["updated_at_utc"]


def test_backup_copies_state_and_logs(tmp_path):
    state_dir = tmp_path / "state"
    state_dir.mkdir(parents=True)
    (state_dir / "paper_state.json").write_text(
        '{"pending_orders": [], "open_positions": []}',
        encoding="utf-8",
    )
    paper_dir = tmp_path / "logs" / "paper"
    paper_dir.mkdir(parents=True)
    (paper_dir / "events.csv").write_text("x", encoding="utf-8")

    backup = backup_runtime_bundle(tmp_path)

    assert (backup / "paper_state.json").exists()
    assert (backup / "logs" / "paper" / "events.csv").exists()
    assert load_state(backup / "paper_state.json")["pending_orders"] == []
