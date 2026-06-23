import pandas as pd

from walk_forward_validator import WalkForwardSplit, _overfit_warning, split_walk_forward


def frame(rows=100):
    return pd.DataFrame({"timestamp": pd.date_range("2025-01-01", periods=rows, freq="5min", tz="UTC"), "open": 100, "high": 101, "low": 99, "close": 100, "volume": 1})


def test_walk_forward_split_is_60_20_20():
    splits = split_walk_forward(frame(100))

    assert splits["development"].rows == 60
    assert splits["validation"].rows == 20
    assert splits["test"].rows == 20


def test_untouched_test_not_usable_for_tuning():
    splits = split_walk_forward(frame(50))

    assert splits["development"].tuning_allowed is True
    assert splits["validation"].tuning_allowed is True
    assert splits["test"].tuning_allowed is False


def test_overfit_warning_when_dev_good_test_bad():
    splits = {
        "development": WalkForwardSplit("development", "", "", 60, True, expectancy_r=0.4),
        "test": WalkForwardSplit("test", "", "", 20, False, expectancy_r=-0.2),
    }

    assert _overfit_warning(splits) is True
