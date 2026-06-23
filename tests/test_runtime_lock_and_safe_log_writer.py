import json
from pathlib import Path

from market_data_health import MarketDataHealth, log_market_data_health
from runtime_lock import RuntimeLockAlreadyRunning, acquire_runtime_lock
from safe_log_writer import critical_log_write_failed, critical_no_trade_payload, safe_append_jsonl


def test_two_bot_loop_instances_are_blocked(tmp_path, monkeypatch):
    first = acquire_runtime_lock(tmp_path)
    monkeypatch.setattr("runtime_lock._pid_alive", lambda pid: True)
    try:
        try:
            acquire_runtime_lock(tmp_path)
        except RuntimeLockAlreadyRunning as exc:
            assert exc.pid == first.pid
        else:
            raise AssertionError("second lock acquire must fail")
    finally:
        first.release()


def test_stale_lock_can_be_removed(tmp_path, monkeypatch):
    lock_dir = tmp_path / "runtime"
    lock_dir.mkdir()
    (lock_dir / "powersell.lock").write_text(json.dumps({"pid": 999999}), encoding="utf-8")
    monkeypatch.setattr("runtime_lock._pid_alive", lambda pid: False)
    lock = acquire_runtime_lock(tmp_path)
    try:
        assert lock.acquired is True
        assert json.loads(lock.path.read_text(encoding="utf-8"))["pid"] == lock.pid
    finally:
        lock.release()


def test_permission_error_does_not_crash_and_creates_fallback(tmp_path, monkeypatch):
    original_open = Path.open
    target = tmp_path / "logs" / "market_data" / "2026-01-01_market_data_health.jsonl"

    def flaky_open(self, *args, **kwargs):
        if self == target:
            raise PermissionError("locked")
        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", flaky_open)
    result = safe_append_jsonl(target, {"ok": True})
    assert result.ok is False
    assert result.fallback_path is not None
    assert result.fallback_path.exists()
    assert "log_errors" in str(result.fallback_path)


def test_market_data_log_permission_error_does_not_crash_paper(tmp_path, monkeypatch):
    original_open = Path.open
    target_name = "market_data_health.jsonl"

    def flaky_open(self, *args, **kwargs):
        if str(self).endswith(target_name):
            raise PermissionError("locked")
        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", flaky_open)
    health = MarketDataHealth("BTCUSDC", "SPOT", "SCANNER", "OFFLINE_FIXTURE", True, "OK", [])
    result = log_market_data_health(tmp_path / "logs", health, cycle=1)
    assert result.ok is False
    assert result.fallback_path is not None
    assert result.fallback_path.exists()


def test_live_testnet_log_write_fail_blocks_live_order(tmp_path, monkeypatch):
    original_open = Path.open
    target = tmp_path / "logs" / "audit" / "x.jsonl"

    def flaky_open(self, *args, **kwargs):
        if self == target:
            raise PermissionError("locked")
        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", flaky_open)
    result = safe_append_jsonl(target, {"event": "audit"})
    assert critical_log_write_failed("TESTNET", result) is True
    payload = critical_no_trade_payload("TESTNET", result)
    assert payload["can_place_live_order"] is False
    assert payload["decision"] == "NO_TRADE"
    assert payload["reason"] == "CRITICAL_LOG_WRITE_FAILED"
