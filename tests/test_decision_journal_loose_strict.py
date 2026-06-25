from decision_journal import REQUIRED_DECISION_FIELDS, canonical_decision_record


def test_loose_strict_fields_have_neutral_defaults_without_changing_action():
    row = canonical_decision_record(
        "candidate_risk_accepted",
        {
            "decision_id": "DR-neutral",
            "final_action": "SHADOW",
            "hard_rule_result": "PASS",
        },
    )

    assert all(field in row for field in REQUIRED_DECISION_FIELDS)
    assert row["loose_reason"] == ""
    assert row["strict_would_reject"] is False
    assert row["strict_reject_reason"] == ""
    assert row["loose_rules_applied"] == []
    assert row["final_action"] == "SHADOW"
    assert row["hard_rule_result"] == "PASS"


def test_loose_strict_fields_are_promoted_from_candidate_metadata():
    row = canonical_decision_record(
        "candidate_risk_accepted",
        {
            "candidate": {
                "symbol": "BTCUSDC",
                "market": "SPOT",
                "side": "LONG",
                "metadata": {
                    "loose_reason": "EMA pullback accepted by loose observer",
                    "strict_would_reject": True,
                    "strict_reject_reason": "STRICT_RSI_THRESHOLD",
                    "loose_rules_applied": ["RSI_RELAXED", "EMA_DISTANCE_RELAXED"],
                },
            },
            "final_action": "SHADOW",
            "hard_rule_result": "PASS",
        },
    )

    assert row["loose_reason"] == "EMA pullback accepted by loose observer"
    assert row["strict_would_reject"] is True
    assert row["strict_reject_reason"] == "STRICT_RSI_THRESHOLD"
    assert row["loose_rules_applied"] == ["RSI_RELAXED", "EMA_DISTANCE_RELAXED"]
    assert row["final_action"] == "SHADOW"


def test_loose_strict_normalization_and_hard_reject_semantics_remain_intact():
    row = canonical_decision_record(
        "paper_order_skipped",
        {
            "strict_would_reject": "true",
            "strict_reject_reason": "SPOT_SHORT_TILOS",
            "loose_rules_applied": "RSI_RELAXED, EMA_DISTANCE_RELAXED",
            "hard_rule_result": "FAIL",
            "final_action": "PAPER_PENDING",
            "risk_reasons": ["SPOT_SHORT_TILOS"],
        },
    )

    assert row["strict_would_reject"] is True
    assert row["loose_rules_applied"] == ["RSI_RELAXED", "EMA_DISTANCE_RELAXED"]
    assert row["hard_rule_result"] == "FAIL"
    assert row["final_action"] == "REJECT"
