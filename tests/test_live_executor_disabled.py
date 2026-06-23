import pytest

from live_executor import LiveExecutor


def test_live_executor_disabled_by_default():
    with pytest.raises(RuntimeError, match="Live execution disabled by default"):
        LiveExecutor().place_order({"symbol": "BTCUSDC"})
