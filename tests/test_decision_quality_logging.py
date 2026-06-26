import json

import pandas as pd

from decision_journal import canonical_decision_record
from decision_quality import (
    DecisionQualityLogger,
    build_quality_metadata,
)
from models import RejectedSetup
from shadow_trade_logger import ShadowTradeLogger


def sample_frame(offset: float = 0.0) -> pd.DataFrame:
    rows = 240
    close = pd.Series([100.0 + offset + index * 0.02 for index in range(rows)])
    return pd.DataFrame(
        {
            "open": close - 0.01,
            "high": close + 0.05,
            "low": close - 0.05,
            "close": close,
            "volume": [1000.0 + index for index in range(rows)],
            "close_time": pd.date_range(
                "2026-06-25T00:00:00Z",
                periods=rows,
                freq="min",
            ),
        }
    )


def test_quality_metadata_has_deterministic_setup_id_and_indicator_snapshot():
    data = {
        "1m": sample_frame(),
        "5m": sample_frame(1.0),
        "15m": sample_frame(2.0),
    }

    first = build_quality_metadata(
        symbol="BTCUSDC",
        market="SPOT",
        strategy_name="quick_scalp_pullback",
        strategy_version="2.0.0",
        side="LONG",
        market_regime="FAST_PULLBACK",
        data=data,
        reject_reason="QUICK_SCALP_TOO_EXTENDED",
    )
    second = build_quality_metadata(
        symbol="BTCUSDC",
        market="SPOT",
        strategy_name="quick_scalp_pullback",
        strategy_version="2.0.0",
        side="LONG",
        market_regime="FAST_PULLBACK",
        data=data,
        reject_reason="QUICK_SCALP_TOO_EXTENDED",
    )

    assert first["setup_id"] == second["setup_id"]
    assert first["setup_id"].startswith("SU-")
    assert first["rsi_1m"] is not None
    assert first["rsi_5m"] is not None
    assert first["rsi_15m"] is not None
    assert first["ema7_1m"] is not None
    assert first["ema200_15m"] is not None
    assert first["price_to_ema25_pct_5m"] is not None
    assert first["hypothesis_source"] == "GENERIC_ATR_OBSERVER"
    assert first["hypothetical_rr"] == 2.0


def test_setup_id_changes_when_source_candle_changes():
    original = sample_frame()
    changed = sample_frame()
    changed.loc[changed.index[-1], "close_time"] = pd.Timestamp(
        "2026-06-26T00:00:00Z"
    )

    first = build_quality_metadata(
        symbol="ETHUSDC",
        market="FUTURES",
        strategy_name="breakout_momentum",
        side="SHORT",
        market_regime="BREAKOUT_READY",
        data={"5m": original},
    )
    second = build_quality_metadata(
        symbol="ETHUSDC",
        market="FUTURES",
        strategy_name="breakout_momentum",
        side="SHORT",
        market_regime="BREAKOUT_READY",
        data={"5m": changed},
    )

    assert first["setup_id"] != second["setup_id"]


def test_decision_quality_logger_marks_first_observation_only(tmp_path):
    metadata = build_quality_metadata(
        symbol="SOLUSDC",
        market="SPOT",
        strategy_name="quick_scalp_pullback",
        side="LONG",
        market_regime="FAST_PULLBACK",
        data={"1m": sample_frame()},
    )
    payload = {
        "decision_id": "DR-1",
        "symbol": "SOLUSDC",
        "market": "SPOT",
        "side": "LONG",
        "strategy_name": "quick_scalp_pullback",
        "metadata": metadata,
    }

    logger = DecisionQualityLogger(tmp_path)
    first = logger.log("REJECTED", payload)
    second = logger.log("REJECTED", payload)

    assert first["unique_setup"] is True
    assert second["unique_setup"] is False

    rows = [
        json.loads(line)
        for line in logger.path.read_text(encoding="utf-8").splitlines()
    ]
    assert len(rows) == 2
    assert rows[0]["setup_id"] == rows[1]["setup_id"]


def test_decision_journal_promotes_quality_fields_from_metadata():
    metadata = build_quality_metadata(
        symbol="BNBUSDC",
        market="SPOT",
        strategy_name="quick_scalp_pullback",
        side="LONG",
        market_regime="FAST_PULLBACK",
        data={"1m": sample_frame()},
    )
    metadata["unique_setup"] = True

    row = canonical_decision_record(
        "candidate_rejected",
        {
            "decision_id": "DR-quality",
            "symbol": "BNBUSDC",
            "market": "SPOT",
            "side": "LONG",
            "strategy_name": "quick_scalp_pullback",
            "metadata": metadata,
            "reason": "QUICK_SCALP_NO_PULLBACK",
        },
    )

    assert row["setup_id"] == metadata["setup_id"]
    assert row["unique_setup"] is True
    assert row["rsi_1m"] is not None
    assert row["hypothetical_entry"] is not None


def test_shadow_csv_preserves_quality_metadata(tmp_path):
    metadata = build_quality_metadata(
        symbol="ADAUSDC",
        market="FUTURES",
        strategy_name="breakout_momentum",
        side="SHORT",
        market_regime="BREAKOUT_READY",
        data={"5m": sample_frame()},
    )
    metadata["unique_setup"] = True
    reject = RejectedSetup(
        "ADAUSDC",
        "FUTURES",
        "BREAKOUT_RETEST_MISSING",
        direction="SHORT",
        strategy="breakout_momentum",
        metadata=metadata,
    )

    logger = ShadowTradeLogger(tmp_path)
    rows = logger.log_best_rejected([reject], cycle=9)

    assert rows[0]["setup_id"] == metadata["setup_id"]
    assert rows[0]["unique_setup"] is True
    assert rows[0]["market_regime"] == "BREAKOUT_READY"
    assert rows[0]["rsi_5m"] is not None
    assert rows[0]["hypothetical_entry"] is not None
