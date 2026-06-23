from kill_switch import evaluate_kill_switch


def test_kill_switch_file_blocks_orders(tmp_path):
    (tmp_path / "KILL_SWITCH_ON").write_text("1", encoding="utf-8")
    state = evaluate_kill_switch(config_dir=tmp_path)
    assert state.active is True
    assert "KILL_SWITCH_FILE_PRESENT" in state.reasons


def test_kill_switch_limits_block_orders(tmp_path):
    state = evaluate_kill_switch(
        config_dir=tmp_path,
        daily_pnl_usdc=-21,
        daily_loss_limit_usdc=21,
        rejected_or_failed_orders=3,
        api_error_count=3,
        market_data_fresh=False,
        state_consistent=False,
        open_count=2,
        pending_count=2,
    )
    assert state.active is True
    assert "DAILY_LOSS_LIMIT_REACHED" in state.reasons
    assert "MARKET_DATA_STALE" in state.reasons
