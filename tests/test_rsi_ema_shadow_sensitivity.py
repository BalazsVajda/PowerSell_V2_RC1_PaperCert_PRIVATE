import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from rsi_ema_shadow_sensitivity import (
    Profile,
    chronological_split,
    evaluate_profile,
    generate_profiles,
    load_rows,
    max_consecutive_losses,
    metric_block,
    profile_matches,
    run_sensitivity,
)


def make_row(
    index: int,
    *,
    side: str = "SHORT",
    rsi: float = 45.0,
    outcome: float = 1.0,
    symbol: str = "BTCUSDC",
    regime: str = "FAST_PULLBACK",
    p25: float = 0.1,
    ema_1_ok: bool = True,
    ema_5_ok: bool = True,
    ema_15_ok: bool = True,
):
    source = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(minutes=index)

    def pair(ok: bool, fast_base: float, slow_base: float):
        if side == "LONG":
            return (fast_base + 1, slow_base) if ok else (fast_base - 1, slow_base)
        return (fast_base - 1, slow_base) if ok else (fast_base + 1, slow_base)

    e7_1, e25_1 = pair(ema_1_ok, 100, 100)
    e7_5, e25_5 = pair(ema_5_ok, 100, 100)
    e25_15, e99_15 = pair(ema_15_ok, 100, 100)
    return {
        "setup_id": f"SU-{index}",
        "source_candle_time_utc": source.isoformat().replace("+00:00", "Z"),
        "source_sort": source,
        "status": "RESOLVED",
        "strategy_name": "quick_scalp_pullback",
        "side": side,
        "market_regime": regime,
        "symbol": symbol,
        "reject_reason": "TEST",
        "shadow_outcome_r": outcome,
        "rsi_1m": rsi,
        "ema7_1m": e7_1,
        "ema25_1m": e25_1,
        "ema7_5m": e7_5,
        "ema25_5m": e25_5,
        "ema25_15m": e25_15,
        "ema99_15m": e99_15,
        "price_to_ema25_pct_1m": p25,
    }


def baseline_profile():
    return next(p for p in generate_profiles() if p.profile_id == "RSI_BASELINE__NONE__EMA25_OFF")


def write_source(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "setup_id",
        "source_candle_time_utc",
        "status",
        "strategy_name",
        "side",
        "market_regime",
        "symbol",
        "reject_reason",
        "shadow_outcome_r",
        "rsi_1m",
        "ema7_1m",
        "ema25_1m",
        "ema7_5m",
        "ema25_5m",
        "ema25_15m",
        "ema99_15m",
        "price_to_ema25_pct_1m",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row[key] for key in fieldnames})


def test_generate_profiles_is_controlled_matrix():
    profiles = generate_profiles()
    assert len(profiles) == 45
    assert len({profile.profile_id for profile in profiles}) == 45
    assert baseline_profile().ema_mode == "NONE"


def test_baseline_rsi_is_side_specific():
    profile = baseline_profile()
    assert profile_matches(profile, make_row(1, side="SHORT", rsi=45))
    assert not profile_matches(profile, make_row(2, side="SHORT", rsi=60))
    assert profile_matches(profile, make_row(3, side="LONG", rsi=55))
    assert not profile_matches(profile, make_row(4, side="LONG", rsi=40))


def test_ema_5m_direction_filter_works_for_both_sides():
    profile = next(
        p
        for p in generate_profiles()
        if p.profile_id == "RSI_BASELINE__EMA_5M_DIRECTION__EMA25_OFF"
    )
    assert profile_matches(profile, make_row(1, side="SHORT", ema_5_ok=True))
    assert not profile_matches(profile, make_row(2, side="SHORT", ema_5_ok=False))
    assert profile_matches(profile, make_row(3, side="LONG", rsi=55, ema_5_ok=True))


def test_all_timeframe_alignment_requires_all_three():
    profile = next(
        p
        for p in generate_profiles()
        if p.profile_id == "RSI_BASELINE__EMA_ALL_TF_ALIGNED__EMA25_OFF"
    )
    assert profile_matches(profile, make_row(1, ema_1_ok=True, ema_5_ok=True, ema_15_ok=True))
    assert not profile_matches(profile, make_row(2, ema_1_ok=False, ema_5_ok=True, ema_15_ok=True))


def test_ema25_proximity_filter_is_absolute():
    profile = next(
        p
        for p in generate_profiles()
        if p.profile_id == "RSI_BASELINE__NONE__EMA25_0P20"
    )
    assert profile_matches(profile, make_row(1, p25=0.20))
    assert profile_matches(profile, make_row(2, p25=-0.19))
    assert not profile_matches(profile, make_row(3, p25=-0.21))


def test_chronological_split_is_deterministic():
    rows = [make_row(index) for index in range(10)]
    train, validation, cutoff = chronological_split(rows, 0.7)
    assert len(train) == 7
    assert len(validation) == 3
    assert cutoff == rows[7]["source_candle_time_utc"]


def test_metric_block_and_loss_streak():
    rows = [
        make_row(1, outcome=-1),
        make_row(2, outcome=-1),
        make_row(3, outcome=2),
        make_row(4, outcome=-1),
    ]
    metrics = metric_block(rows)
    assert metrics["average_r"] == pytest.approx(-0.25)
    assert metrics["profit_factor_r"] == pytest.approx(2 / 3)
    assert max_consecutive_losses(rows) == 2


def test_evaluate_profile_marks_low_validation_sample():
    result = evaluate_profile(baseline_profile(), [make_row(i) for i in range(20)], [make_row(30)])
    assert result["guardrail_pass"] is False
    assert "LOW_VALIDATION_SAMPLE" in result["sample_warning"]


def test_load_rows_exports_invalid_and_duplicate_records(tmp_path):
    source = tmp_path / "setups.csv"
    rows = [make_row(1), make_row(1)]
    write_source(source, rows)
    valid, invalid = load_rows(source)
    assert len(valid) == 1
    assert len(invalid) == 1
    assert invalid[0]["error_code"] == "INVALID_SOURCE_ROW"


def test_run_sensitivity_writes_reports_and_keeps_sources_unchanged(tmp_path):
    project = tmp_path / "project"
    data = tmp_path / "data"
    project.mkdir()
    source = data / "reports" / "shadow_outcome_audit" / "shadow_outcome_setups.csv"
    rows = []
    for index in range(60):
        rows.append(
            make_row(
                index,
                outcome=2.0 if index % 3 == 0 else -1.0,
                symbol="BTCUSDC" if index % 2 == 0 else "ETHUSDC",
                regime="FAST_PULLBACK" if index % 2 == 0 else "STRONG_TREND",
            )
        )
    write_source(source, rows)
    shadow = data / "logs" / "shadow_outcome" / "shadow_outcome_state.json"
    paper = data / "state" / "paper_state.json"
    shadow.parent.mkdir(parents=True)
    paper.parent.mkdir(parents=True)
    shadow.write_text('{"schema_version":1,"setups":{}}', encoding="utf-8")
    paper.write_text('{"state_revision":1,"open_positions":[],"pending_orders":[]}', encoding="utf-8")
    source_before = source.read_bytes()
    shadow_before = shadow.read_bytes()
    paper_before = paper.read_bytes()

    result = run_sensitivity(
        project_path=project,
        data_dir=data,
        expected_branch="test-branch",
        git_context=("test-branch", "abc123"),
    )

    output = data / "reports" / "rsi_ema_shadow_sensitivity"
    assert (output / "rsi_ema_sensitivity_summary.json").is_file()
    assert (output / "rsi_ema_sensitivity_profiles.csv").is_file()
    assert (output / "rsi_ema_sensitivity_selected_setups.csv").is_file()
    assert (output / "rsi_ema_sensitivity_invalid_records.csv").is_file()
    summary = json.loads((output / "rsi_ema_sensitivity_summary.json").read_text(encoding="utf-8"))
    assert summary["profile_count"] == 45
    assert summary["recommendation"] == "HOLD_ANALYSIS_ONLY"
    assert result["summary"]["git_head"] == "abc123"
    assert source.read_bytes() == source_before
    assert shadow.read_bytes() == shadow_before
    assert paper.read_bytes() == paper_before
