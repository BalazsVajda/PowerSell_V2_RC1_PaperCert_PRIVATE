from models import TradeSetup
from risk_manager import RiskManager
from trade_logger import TradeLogger


def test_logger_creates_accepted_and_rejected_files(tmp_path):
    logger = TradeLogger(tmp_path, run_id="test-run")
    setup = TradeSetup(
        symbol="TESTUSDC",
        market="FUTURES",
        direction="LONG",
        trend="up",
        entry_low=100,
        entry_high=101,
        tp1=103,
        tp2=105.5,
        sl=98,
        rr=2,
        reason="test",
        invalidation="sl",
    )
    size = RiskManager(paper_total_equity_usdc=700).validate_setup(setup).position_size
    logger.log_setup(setup, size)
    logger.log_reject("TEST REJECT")
    assert logger.accepted_path.exists()
    assert logger.rejected_path.exists()
    assert "TESTUSDC" in logger.accepted_path.read_text(encoding="utf-8")
    assert "TEST REJECT" in logger.rejected_path.read_text(encoding="utf-8")
