from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from historical_data_schema import AUTO_PARAMETER_OPTIMIZATION, ReplayRequest
from historical_data_loader import load_historical_bundle
from replay_report import write_walk_forward_report


@dataclass(frozen=True)
class WalkForwardSplit:
    name: str
    start: str
    end: str
    rows: int
    tuning_allowed: bool
    expectancy_r: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "start": self.start,
            "end": self.end,
            "rows": self.rows,
            "tuning_allowed": self.tuning_allowed,
            "expectancy_r": self.expectancy_r,
        }


def split_walk_forward(df: pd.DataFrame, *, mode: str = "fixed_holdout") -> dict[str, WalkForwardSplit]:
    ordered = df.sort_values("timestamp").reset_index(drop=True)
    n = len(ordered)
    dev_end = int(n * 0.60)
    val_end = int(n * 0.80)
    parts = {
        "development": ordered.iloc[:dev_end],
        "validation": ordered.iloc[dev_end:val_end],
        "test": ordered.iloc[val_end:],
    }
    return {
        name: WalkForwardSplit(
            name=name,
            start=_edge(part, first=True),
            end=_edge(part, first=False),
            rows=len(part),
            tuning_allowed=name != "test",
        )
        for name, part in parts.items()
    }


def run_walk_forward(request: ReplayRequest) -> dict[str, Any]:
    bundle = load_historical_bundle(
        request.data_root,
        symbols=request.symbols[:1],
        markets=("SPOT",),
        timeframes=("5m",),
        start_date=request.start_date,
        end_date=request.end_date,
        require_all=False,
    )
    first = next(iter(bundle.frames.values()), pd.DataFrame())
    splits = split_walk_forward(first) if not first.empty else {}
    payload = {
        "auto_parameter_optimization": AUTO_PARAMETER_OPTIMIZATION,
        "mode": "fixed_holdout",
        "development_pct": 60,
        "validation_pct": 20,
        "test_pct": 20,
        "untouched_test_tuning_allowed": False,
        "splits": {name: split.to_dict() for name, split in splits.items()},
        "overfit_warning": _overfit_warning(splits),
    }
    write_walk_forward_report(request.output_root / "walk_forward", payload)
    return payload


def _overfit_warning(splits: dict[str, WalkForwardSplit]) -> bool:
    dev = splits.get("development")
    test = splits.get("test")
    if not dev or not test:
        return False
    return dev.expectancy_r > 0 and test.expectancy_r < 0


def _edge(df: pd.DataFrame, *, first: bool) -> str:
    if df.empty:
        return ""
    value = df.iloc[0 if first else -1]["timestamp"]
    return str(value)
