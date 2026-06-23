import csv

from models import RejectedSetup
from paper_broker import PaperBroker
from shadow_trade_logger import SHADOW_FIELDS, ShadowTradeLogger


def read_rows(path):
    with path.open("r", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_shadow_logger_creates_shadow_dir_and_csv(tmp_path):
    logger = ShadowTradeLogger(tmp_path)

    logger.log_best_rejected(
        [RejectedSetup("BTCUSDC", "FUTURES", "LONG_TREND_NEM_OK", direction="LONG")],
        cycle=7,
    )

    assert (tmp_path / "shadow").is_dir()
    assert logger.shadow_path.exists()
    rows = read_rows(logger.shadow_path)
    assert list(rows[0].keys()) == SHADOW_FIELDS
    assert rows[0]["symbol"] == "BTCUSDC"
    assert rows[0]["status"] == "SHADOW_OPEN"


def test_shadow_trade_does_not_modify_paper_equity(tmp_path):
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700)
    before = broker.summary()

    logger = ShadowTradeLogger(tmp_path)
    logger.log_best_rejected(
        [RejectedSetup("BTCUSDC", "FUTURES", "LONG_TREND_NEM_OK", direction="LONG")],
        cycle=1,
    )

    after = broker.summary()
    assert after["equity_usdc"] == before["equity_usdc"]
    assert after["pending_orders"] == before["pending_orders"]
    assert after["open_positions"] == before["open_positions"]


def test_shadow_trade_deduplicates_symbol_market_side_per_cycle(tmp_path):
    logger = ShadowTradeLogger(tmp_path)
    rejected = [
        RejectedSetup("BTCUSDC", "FUTURES", "LONG_TREND_NEM_OK", direction="LONG"),
        RejectedSetup("BTCUSDC", "FUTURES", "LONG_RSI_NEM_OK", direction="LONG"),
        RejectedSetup("ETHUSDC", "FUTURES", "LONG_TREND_NEM_OK", direction="LONG"),
    ]

    rows = logger.log_best_rejected(rejected, cycle=3)

    assert len(rows) == 2
    keys = {(row["symbol"], row["market"], row["side"]) for row in rows}
    assert keys == {("BTCUSDC", "FUTURES", "LONG"), ("ETHUSDC", "FUTURES", "LONG")}


def test_shadow_trade_missing_entry_sl_tp_logs_empty_fields(tmp_path):
    logger = ShadowTradeLogger(tmp_path)

    logger.log_best_rejected(
        [{"symbol": "SOLUSDC", "market": "FUTURES", "direction": "SHORT", "reason": "SHORT_TREND_NEM_OK"}],
        cycle=4,
    )

    rows = read_rows(logger.shadow_path)
    assert rows[0]["entry"] == ""
    assert rows[0]["sl"] == ""
    assert rows[0]["tp1"] == ""
    assert rows[0]["tp2"] == ""
