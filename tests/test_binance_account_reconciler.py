
from binance_account_reconciler import reconcile_account
from binance_account_schema import BinanceAccountSnapshot


def snapshot(open_orders=1):
    return BinanceAccountSnapshot("now", "SPOT", [{"asset": "USDC", "free": "10", "locked": "0"}], [], open_orders, 0, {}, 0)


def test_reconciliation_mismatch_detected():
    report = reconcile_account(snapshot(open_orders=2), {"open_order_count": 0, "assets": ["USDC"]})

    assert report.status == "MISMATCH"
    assert "ACCOUNT_RECONCILIATION_MISMATCH" in report.reasons[0]
    assert report.recommended_action == "NO_TRADE"
    assert report.can_place_live_order is False


def test_reconciliation_ok_report_only():
    report = reconcile_account(snapshot(open_orders=0), {"open_order_count": 0, "assets": ["USDC"]})

    assert report.status == "OK"
    assert report.execution_enabled is False
