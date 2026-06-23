from position_reconciler import reconcile_positions


def test_matching_empty_state_is_consistent():
    result = reconcile_positions(internal_state={"pending_orders": [], "open_positions": []}, exchange_open_orders=[], exchange_positions=[])
    assert result.consistent is True
    assert result.decision == "OK"


def test_mismatch_blocks_trading_and_recommends_kill_switch():
    result = reconcile_positions(
        internal_state={"pending_orders": [{"symbol": "BTCUSDC"}], "open_positions": []},
        exchange_open_orders=[],
        exchange_positions=[],
    )
    assert result.consistent is False
    assert result.decision == "NO_TRADE"
    assert result.kill_switch_recommended is True
