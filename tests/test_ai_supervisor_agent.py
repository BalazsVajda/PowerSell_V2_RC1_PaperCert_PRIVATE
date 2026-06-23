import json
from unittest.mock import Mock

import pytest

from ai_supervisor_agent import RuleBasedSupervisor, evaluate_ai_supervisor, evaluate_and_log_ai_supervisor
from paper_broker import PaperBroker


def valid_payload(**overrides):
    payload = {
        "timestamp_hu": "2026-06-17 19:15:00",
        "cycle": 12,
        "symbol": "BTCUSDC",
        "market": "FUTURES",
        "side": "LONG",
        "trend_5m": "UP",
        "trend_15m": "DOWN",
        "reject_reason": "",
        "shadow_reason": "",
        "entry": 100000.0,
        "sl": 99500.0,
        "tp1": 101000.0,
        "tp2": 102000.0,
        "rr": 2.0,
        "paper_equity": 700.0,
        "open_positions": 0,
        "pending_positions": 0,
    }
    payload.update(overrides)
    return payload


def test_creates_ai_supervisor_log_dir_and_jsonl(tmp_path):
    log_dir = tmp_path / "logs" / "ai_supervisor"

    decision = evaluate_and_log_ai_supervisor(valid_payload(), log_dir=log_dir)

    assert log_dir.is_dir()
    log_path = log_dir / "2026-06-17_ai_supervisor_decisions.jsonl"
    assert log_path.is_file()
    record = json.loads(log_path.read_text(encoding="utf-8").splitlines()[0])
    assert record["decision"] == decision
    assert record["decision"]["decision"] == "SHADOW_ONLY"


def test_rule_based_supervisor_v15_wrapper_keeps_live_execution_disabled():
    supervisor = RuleBasedSupervisor()

    decision = supervisor.evaluate(valid_payload(trend_5m="UP", trend_15m="UP"))

    assert supervisor.version == "RuleBasedSupervisor V1.5"
    assert decision["decision"] == "PAPER_ALLOWED"
    assert decision["can_live_execute"] is False


def test_can_live_execute_is_always_false_for_all_decisions():
    cases = [
        valid_payload(reject_reason="Manual reject"),
        valid_payload(shadow_reason="Shadow only rule"),
        valid_payload(trend_5m="UP", trend_15m="DOWN"),
        valid_payload(trend_5m="UP", trend_15m="UP", rr=0),
        valid_payload(trend_5m="UP", trend_15m="UP", rr=1.0),
        valid_payload(trend_5m="UP", trend_15m="UP", rr=2.0, paper_equity=0),
        valid_payload(trend_5m="UP", trend_15m="UP", rr=2.0, open_positions=2, pending_positions=1),
        valid_payload(trend_5m="UP", trend_15m="UP", rr=2.0),
        {},
    ]

    for payload in cases:
        assert evaluate_ai_supervisor(payload)["can_live_execute"] is False


def test_agent_does_not_call_binance_order_or_paper_open_position():
    binance_order = Mock(side_effect=AssertionError("Binance order must not be called"))
    paper_broker = Mock()
    paper_broker.open_position.side_effect = AssertionError("paper open_position must not be called")

    payload = valid_payload(
        binance_order=binance_order,
        paper_broker=paper_broker,
        trend_5m="UP",
        trend_15m="UP",
    )

    decision = evaluate_ai_supervisor(payload)

    assert decision["decision"] == "PAPER_ALLOWED"
    binance_order.assert_not_called()
    paper_broker.open_position.assert_not_called()


def test_agent_does_not_modify_paper_equity(tmp_path):
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700)
    before = broker.summary()

    decision = evaluate_ai_supervisor(valid_payload(trend_5m="UP", trend_15m="UP", paper_broker=broker))

    after = broker.summary()
    assert decision["can_live_execute"] is False
    assert after["equity_usdc"] == before["equity_usdc"]
    assert after["pending_orders"] == before["pending_orders"]
    assert after["open_positions"] == before["open_positions"]


@pytest.mark.parametrize(
    "payload",
    [
        {},
        valid_payload(rr="not-a-number"),
        valid_payload(cycle="invalid"),
    ],
)
def test_invalid_or_incomplete_input_returns_no_trade(payload):
    decision = evaluate_ai_supervisor(payload)

    assert decision["decision"] == "NO_TRADE"
    assert decision["can_live_execute"] is False
