from __future__ import annotations

import json

import pytest

from paper_broker import PaperBroker
from paper_state_store import default_paper_state
from state_continuity_guard import StateContinuityError, StateContinuityGuard


def write_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")


def make_guard(tmp_path, state=None, *, source="PRIMARY", owner=123):
    state = state or default_paper_state(700)
    state_path = tmp_path / "state" / "paper_state.json"
    write_state(state_path, state)
    guard = StateContinuityGuard.from_state(
        data_dir=tmp_path,
        state_path=state_path,
        state=state,
        source=source,
        log_dir=tmp_path / "logs",
        runtime_lock_owner_pid=owner,
    )
    return guard, state_path, state


def assert_fails(guard, tmp_path, state_path, reason, *, source="PRIMARY", owner=123):
    with pytest.raises(StateContinuityError) as exc:
        guard.check(data_dir=tmp_path, state_path=state_path, source=source, runtime_lock_owner_pid=owner, cycle=2)
    assert exc.value.reason == reason
    incident = guard.log_dir / "incidents"
    assert list(incident.glob("*_state_continuity.jsonl"))


def test_revision_same_or_increases_passes(tmp_path):
    guard, state_path, state = make_guard(tmp_path)
    guard.check(data_dir=tmp_path, state_path=state_path, source="PRIMARY", runtime_lock_owner_pid=123, cycle=1)
    state["state_revision"] += 1
    write_state(state_path, state)

    result = guard.check(data_dir=tmp_path, state_path=state_path, source="PRIMARY", runtime_lock_owner_pid=123, cycle=2)

    assert result["state_continuity_ok"] is True
    assert result["state_revision"] == 1


def test_revision_decrease_fails(tmp_path):
    state = default_paper_state(700)
    state["state_revision"] = 5
    guard, state_path, state = make_guard(tmp_path, state)
    state["state_revision"] = 4
    write_state(state_path, state)

    assert_fails(guard, tmp_path, state_path, "STATE_REVISION_DECREASED")


def test_primary_to_empty_source_fails(tmp_path):
    guard, state_path, _state = make_guard(tmp_path, source="PRIMARY")

    assert_fails(guard, tmp_path, state_path, "NONEMPTY_TO_EMPTY_SOURCE", source="EMPTY")


def test_state_stream_id_change_fails(tmp_path):
    guard, state_path, state = make_guard(tmp_path)
    state["state_stream_id"] = "PS-other"
    write_state(state_path, state)

    assert_fails(guard, tmp_path, state_path, "STATE_STREAM_ID_CHANGED")


def test_state_file_disappears_fails_without_recreating_empty(tmp_path):
    guard, state_path, _state = make_guard(tmp_path)
    state_path.unlink()

    assert_fails(guard, tmp_path, state_path, "STATE_FILE_DISAPPEARED")
    assert not state_path.exists()


def test_data_dir_change_fails(tmp_path):
    guard, state_path, _state = make_guard(tmp_path)

    assert_fails(guard, tmp_path / "other", state_path, "DATA_DIR_CHANGED")


def test_closed_count_decrease_fails(tmp_path):
    state = default_paper_state(700)
    state["closed_trades"] = [{"position_id": "P1", "status": "CLOSED"}, {"position_id": "P2", "status": "CLOSED"}]
    guard, state_path, state = make_guard(tmp_path, state)
    state["closed_trades"] = [{"position_id": "P1", "status": "CLOSED"}]
    write_state(state_path, state)

    assert_fails(guard, tmp_path, state_path, "CLOSED_COUNT_DECREASED")


def test_realized_pnl_reset_fails(tmp_path):
    state = default_paper_state(700)
    state["realized_pnl_usdc"] = 12.5
    guard, state_path, state = make_guard(tmp_path, state)
    state["realized_pnl_usdc"] = 0.0
    write_state(state_path, state)

    assert_fails(guard, tmp_path, state_path, "REALIZED_PNL_RESET")


def test_runtime_lock_owner_change_fails(tmp_path):
    guard, state_path, _state = make_guard(tmp_path, owner=111)

    assert_fails(guard, tmp_path, state_path, "RUNTIME_LOCK_OWNER_CHANGED", owner=222)


def test_same_stream_survives_normal_restart(tmp_path):
    path = tmp_path / "paper_state.json"
    first = PaperBroker(path, total_equity_usdc=700)
    stream_id = first.state["state_stream_id"]

    second = PaperBroker(path, total_equity_usdc=700)

    assert second.state["state_stream_id"] == stream_id


def test_paper_reset_preserves_state_stream_id(tmp_path):
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700)
    stream_id = broker.state["state_stream_id"]

    broker.reset(archive=False)

    assert broker.state["state_stream_id"] == stream_id
