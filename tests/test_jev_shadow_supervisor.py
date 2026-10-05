import json
from unittest.mock import Mock

from jev_shadow_supervisor import JevShadowSupervisor, sanitize_state
from paper_broker import PaperBroker


def payload(**overrides):
    data = {
        "timestamp_hu": "2026-10-05 08:00:00",
        "cycle": 42,
        "symbol": "BTCUSDC",
        "market": "FUTURES",
        "side": "LONG",
        "trend_5m": "UP",
        "trend_15m": "UP",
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
        "candidate_reason": "test candidate",
    }
    data.update(overrides)
    return data


def fake_response():
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {
        "model": "jev-test",
        "answers": {
            "action": {
                "type": "choice",
                "choice": "PAPER_CANDIDATE",
                "confidence": 0.81,
                "probabilities": {
                    "REJECT": 0.04,
                    "WATCH": 0.10,
                    "PAPER_CANDIDATE": 0.81,
                    "UNCERTAIN": 0.05,
                },
            },
            "setup_quality": {
                "type": "choice",
                "choice": "STRONG",
                "confidence": 0.75,
                "probabilities": {"POOR": 0.05, "MEDIUM": 0.15, "STRONG": 0.75, "UNCERTAIN": 0.05},
            },
            "regime_fit": {
                "type": "choice",
                "choice": "GOOD",
                "confidence": 0.80,
                "probabilities": {"BAD": 0.05, "UNCLEAR": 0.15, "GOOD": 0.80},
            },
            "signal_conflict": {
                "type": "choice",
                "choice": "LOW",
                "confidence": 0.70,
                "probabilities": {"LOW": 0.70, "MEDIUM": 0.25, "HIGH": 0.05},
            },
        },
        "usage": {"input_tokens": 200, "output_tokens": 40},
    }
    return response


def test_disabled_does_not_call_network_or_write_log(tmp_path):
    http_post = Mock(side_effect=AssertionError("network must not be called"))
    supervisor = JevShadowSupervisor(
        enabled=False,
        api_key="secret",
        log_dir=tmp_path / "jev",
        http_post=http_post,
    )

    result = supervisor.evaluate_if_enabled(
        payload(),
        baseline_decision="TRADE_CANDIDATE",
        source_kind="ACCEPTED_CANDIDATE",
    )

    assert result is None
    http_post.assert_not_called()
    assert not (tmp_path / "jev").exists()


def test_missing_api_key_is_safe_and_never_influences_trading(tmp_path):
    supervisor = JevShadowSupervisor(enabled=True, api_key="", log_dir=tmp_path / "jev")

    result = supervisor.evaluate_if_enabled(
        payload(),
        baseline_decision="TRADE_CANDIDATE",
        source_kind="ACCEPTED_CANDIDATE",
    )

    assert result["status"] == "UNAVAILABLE"
    assert result["can_influence_trading"] is False
    assert result["can_place_paper_order"] is False
    assert result["can_live_execute"] is False
    assert (tmp_path / "jev" / "2026-10-05_jev_shadow.jsonl").exists()


def test_api_request_is_typed_sanitized_and_shadow_only(tmp_path):
    response = fake_response()
    http_post = Mock(return_value=response)
    supervisor = JevShadowSupervisor(
        enabled=True,
        api_key="typesafe-test-key",
        model="jev-latest",
        timeout_sec=1.0,
        log_dir=tmp_path / "jev",
        http_post=http_post,
    )
    dangerous = Mock()
    state = payload(
        openai_api_key="must-not-leave-process",
        binance_order=dangerous,
        paper_broker=dangerous,
    )

    result = supervisor.evaluate_if_enabled(
        state,
        baseline_decision="TRADE_CANDIDATE",
        source_kind="ACCEPTED_CANDIDATE",
    )

    assert result["status"] == "OK"
    assert result["action"]["choice"] == "PAPER_CANDIDATE"
    assert result["setup_quality"]["choice"] == "STRONG"
    assert result["can_influence_trading"] is False
    assert result["can_place_paper_order"] is False
    assert result["can_live_execute"] is False

    request = http_post.call_args.kwargs
    sent_state = json.loads(request["json"]["state"])
    assert "openai_api_key" not in sent_state
    assert "binance_order" not in sent_state
    assert "paper_broker" not in sent_state
    assert request["json"]["questions"]["action"]["type"] == "choice"
    assert set(request["json"]["questions"]["action"]["criteria"]) == {
        "REJECT",
        "WATCH",
        "PAPER_CANDIDATE",
        "UNCERTAIN",
    }


def test_api_failure_degrades_safely_and_logs(tmp_path):
    http_post = Mock(side_effect=TimeoutError("simulated timeout"))
    supervisor = JevShadowSupervisor(
        enabled=True,
        api_key="typesafe-test-key",
        log_dir=tmp_path / "jev",
        http_post=http_post,
    )

    result = supervisor.evaluate_if_enabled(
        payload(),
        baseline_decision="NO_TRADE",
        source_kind="SHADOW_REJECT",
    )

    assert result["status"] == "ERROR"
    assert result["action"]["choice"] == "UNCERTAIN"
    assert result["can_influence_trading"] is False
    assert result["can_place_paper_order"] is False
    assert result["can_live_execute"] is False
    assert "simulated timeout" in result["error"]


def test_unknown_choice_cannot_escape_allowed_shadow_values(tmp_path):
    response = fake_response()
    response.json.return_value["answers"]["action"]["choice"] = "LIVE_BUY_NOW"
    http_post = Mock(return_value=response)
    supervisor = JevShadowSupervisor(
        enabled=True,
        api_key="typesafe-test-key",
        log_dir=tmp_path / "jev",
        http_post=http_post,
    )

    result = supervisor.evaluate_if_enabled(
        payload(),
        baseline_decision="TRADE_CANDIDATE",
        source_kind="ACCEPTED_CANDIDATE",
    )

    assert result["action"]["choice"] == "UNCERTAIN"
    assert result["status"] == "DEGRADED"
    assert result["can_live_execute"] is False


def test_shadow_supervisor_does_not_touch_order_or_paper_state(tmp_path):
    binance_order = Mock(side_effect=AssertionError("order must never be called"))
    broker = PaperBroker(tmp_path / "paper_state.json", total_equity_usdc=700)
    before = broker.summary()
    response = fake_response()
    http_post = Mock(return_value=response)
    supervisor = JevShadowSupervisor(
        enabled=True,
        api_key="typesafe-test-key",
        log_dir=tmp_path / "jev",
        http_post=http_post,
    )

    result = supervisor.evaluate_if_enabled(
        payload(binance_order=binance_order, paper_broker=broker),
        baseline_decision="TRADE_CANDIDATE",
        source_kind="ACCEPTED_CANDIDATE",
    )

    after = broker.summary()
    assert result["can_influence_trading"] is False
    assert after["equity_usdc"] == before["equity_usdc"]
    assert after["open_positions"] == before["open_positions"]
    assert after["pending_orders"] == before["pending_orders"]
    binance_order.assert_not_called()


def test_sanitize_state_is_allowlist_based_and_drops_non_primitives():
    state = sanitize_state(
        payload(
            secret="never-send-this",
            candidate_reason=Mock(),
        )
    )
    assert "secret" not in state
    assert "candidate_reason" not in state
    assert state["symbol"] == "BTCUSDC"


def test_malformed_non_uncertain_choices_use_deterministic_safe_fallbacks(tmp_path):
    response = fake_response()
    response.json.return_value["answers"]["regime_fit"]["choice"] = "INVALID"
    response.json.return_value["answers"]["signal_conflict"]["choice"] = "INVALID"
    supervisor = JevShadowSupervisor(
        enabled=True,
        api_key="typesafe-test-key",
        log_dir=tmp_path / "jev",
        http_post=Mock(return_value=response),
    )

    result = supervisor.evaluate_if_enabled(
        payload(),
        baseline_decision="TRADE_CANDIDATE",
        source_kind="ACCEPTED_CANDIDATE",
    )

    assert result["regime_fit"]["choice"] == "UNCLEAR"
    assert result["signal_conflict"]["choice"] == "HIGH"
    assert result["status"] == "DEGRADED"
