from unittest.mock import Mock

from llm_advisor import LLMAdvisor, llm_advisor_output
from paper_broker import PaperBroker


def advisor_payload(**overrides):
    payload = {
        "timestamp_hu": "2026-06-17 19:30:00",
        "cycle": 3,
        "symbol": "BTCUSDC",
        "market": "FUTURES",
        "side": "LONG",
        "trend_5m": "UP",
        "trend_15m": "DOWN",
        "reject_reason": "LONG_TREND_NEM_OK",
        "shadow_reason": "NO_GOOD_ENTRY_BUT_REJECTED_SETUP",
        "entry": "",
        "sl": "",
        "tp1": "",
        "tp2": "",
        "rr": "",
        "paper_equity": 700.0,
        "open_positions": 0,
        "pending_positions": 0,
    }
    payload.update(overrides)
    return payload


def test_llm_advisor_disabled_is_safe_and_logs_off_state(tmp_path, capsys):
    advisor = LLMAdvisor(enabled=False, api_key="", log_dir=tmp_path / "llm_advisor")

    result = advisor.advise_if_needed(advisor_payload(), has_shadow_trade=True)

    assert result["llm_decision"] == "WATCH"
    assert result["can_live_execute"] is False
    assert "LLM Advisor kikapcsolva" in capsys.readouterr().out
    assert (tmp_path / "llm_advisor" / "2026-06-17_llm_advisor.jsonl").exists()


def test_llm_advisor_missing_api_key_is_safe_skip(tmp_path, capsys):
    advisor = LLMAdvisor(enabled=True, api_key="", log_dir=tmp_path / "llm_advisor")

    result = advisor.advise_if_needed(advisor_payload(), has_shadow_trade=True)

    assert result["llm_decision"] == "WATCH"
    assert result["can_live_execute"] is False
    assert "OPENAI_API_KEY hianyzik" in result["risk_warning"]
    assert "LLM Advisor kikapcsolva" in capsys.readouterr().out


def test_llm_advisor_does_not_run_when_no_trigger(tmp_path):
    advisor = LLMAdvisor(enabled=True, api_key="", log_dir=tmp_path / "llm_advisor")

    result = advisor.advise_if_needed(advisor_payload())

    assert result is None
    assert not (tmp_path / "llm_advisor").exists()


def test_llm_advisor_can_live_execute_is_always_false():
    assert llm_advisor_output("PAPER_REVIEW", 0.9)["can_live_execute"] is False
    assert llm_advisor_output("HUMAN_CONFIRM_REQUIRED", 1.2)["can_live_execute"] is False
    assert llm_advisor_output("INVALID", 0.5)["can_live_execute"] is False


def test_llm_advisor_does_not_call_order_or_paper_open_position(tmp_path):
    binance_order = Mock(side_effect=AssertionError("Binance order must not be called"))
    paper_broker = Mock()
    paper_broker.open_position.side_effect = AssertionError("paper open_position must not be called")
    advisor = LLMAdvisor(enabled=False, api_key="", log_dir=tmp_path / "llm_advisor")

    result = advisor.advise_if_needed(
        advisor_payload(binance_order=binance_order, paper_broker=paper_broker),
        has_shadow_trade=True,
    )

    assert result["can_live_execute"] is False
    binance_order.assert_not_called()
    paper_broker.open_position.assert_not_called()


def test_llm_advisor_does_not_modify_paper_equity(tmp_path):
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700)
    before = broker.summary()
    advisor = LLMAdvisor(enabled=False, api_key="", log_dir=tmp_path / "llm_advisor")

    result = advisor.advise_if_needed(
        advisor_payload(paper_broker=broker),
        has_shadow_trade=True,
    )

    after = broker.summary()
    assert result["can_live_execute"] is False
    assert after["equity_usdc"] == before["equity_usdc"]
    assert after["open_positions"] == before["open_positions"]
    assert after["pending_orders"] == before["pending_orders"]
