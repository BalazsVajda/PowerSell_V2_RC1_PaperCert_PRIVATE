import pandas as pd

from models import TradeSetup
from strategy_pullback import long_pullback_setup, short_pullback_setup


def indicator_df(direction="long", rows=30):
    data = []
    for i in range(rows):
        if direction == "long":
            row = dict(
                close=100.6,
                high=102.0,
                low=96.0 + i * 0.01,
                volume=1000,
                ema_7=103.0,
                ema_25=100.0,
                ema_99=95.0,
                rsi_14=55.0,
                atr_14=2.0,
                macd_hist=0.2,
                volume_ma_20=800.0,
            )
        else:
            row = dict(
                close=99.4,
                high=104.0 - i * 0.01,
                low=98.0,
                volume=1000,
                ema_7=97.0,
                ema_25=100.0,
                ema_99=105.0,
                rsi_14=45.0,
                atr_14=2.0,
                macd_hist=-0.2,
                volume_ma_20=800.0,
            )
        data.append(row)
    return pd.DataFrame(data)


def test_long_pullback_returns_trade_setup():
    df5 = indicator_df("long")
    df15 = indicator_df("long")
    setup = long_pullback_setup("TESTUSDC", "SPOT", df5, df15)
    assert isinstance(setup, TradeSetup), setup
    assert setup.direction == "LONG"
    assert setup.entry_low < setup.entry_high
    assert setup.sl < setup.entry_low
    assert setup.tp2 > setup.tp1
    assert setup.rr >= 2


def test_short_pullback_returns_trade_setup():
    df5 = indicator_df("short")
    df15 = indicator_df("short")
    setup = short_pullback_setup("TESTUSDC", "FUTURES", df5, df15)
    assert isinstance(setup, TradeSetup), setup
    assert setup.direction == "SHORT"
    assert setup.entry_low < setup.entry_high
    assert setup.sl > setup.entry_high
    assert setup.tp2 < setup.tp1
    assert setup.rr >= 2
