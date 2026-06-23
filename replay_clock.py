from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import pandas as pd

from historical_data_schema import REPLAY_LOOKAHEAD_VIOLATION


@dataclass(frozen=True)
class ReplayClock:
    timestamps: tuple[pd.Timestamp, ...]
    warmup_candles: int = 120

    @classmethod
    def from_frames(cls, frames: Iterable[pd.DataFrame], *, warmup_candles: int = 120) -> "ReplayClock":
        common: set[pd.Timestamp] | None = None
        for df in frames:
            stamps = set(pd.to_datetime(df["timestamp"], utc=True))
            common = stamps if common is None else common & stamps
        ordered = tuple(sorted(common or ()))
        return cls(ordered[warmup_candles:], warmup_candles=warmup_candles)


def closed_slice(df: pd.DataFrame, timestamp: pd.Timestamp, *, warmup_candles: int = 1) -> pd.DataFrame:
    ts = pd.Timestamp(timestamp)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    out = df[df["timestamp"] <= ts].copy()
    if len(out) < warmup_candles:
        return out.iloc[0:0].copy()
    if (out["timestamp"] > ts).any():
        raise ValueError(REPLAY_LOOKAHEAD_VIOLATION)
    return out.reset_index(drop=True)


def future_slice(df: pd.DataFrame, timestamp: pd.Timestamp, *, limit: int = 20) -> pd.DataFrame:
    ts = pd.Timestamp(timestamp)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    return df[df["timestamp"] > ts].head(limit).copy().reset_index(drop=True)


def assert_no_lookahead(input_df: pd.DataFrame, decision_timestamp: pd.Timestamp) -> None:
    ts = pd.Timestamp(decision_timestamp)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    if not input_df.empty and pd.to_datetime(input_df["timestamp"], utc=True).max() > ts:
        raise ValueError(REPLAY_LOOKAHEAD_VIOLATION)
