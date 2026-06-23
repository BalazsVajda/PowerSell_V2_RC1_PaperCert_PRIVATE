from shadow_trade_logger import ShadowTradeLogger


def test_spot_short_is_not_opened_as_shadow_for_other_reject_reason(tmp_path):
    logger = ShadowTradeLogger(tmp_path)
    rows = logger.log_best_rejected(
        [
            {
                "symbol": "BTCUSDC",
                "market": "SPOT",
                "direction": "SHORT",
                "reason": "QUICK_SCALP_TIMEFRAME_MISMATCH",
            }
        ],
        cycle=1,
    )

    assert rows == []
