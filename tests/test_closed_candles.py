import pandas as pd

from sample_data import make_ohlcv
from time_utils import now_utc


def test_offline_sample_uses_closed_candles_only():
    df = make_ohlcv("TESTUSDC", rows=20, minutes=5)
    assert (df["close_time"] <= pd.Timestamp(now_utc())).all()
