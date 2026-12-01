"""Freqtrade adapter for ASHUR BNB 4h Keltner signal-parity testing only.

Do not use for live trading or P&L comparison until ASHUR risk sizing, ATR stop,
4R target, fees, slippage and intrabar execution have been separately matched.
"""
from __future__ import annotations

from pandas import DataFrame
from freqtrade.strategy import IStrategy

from ashur_keltner_signals import add_ashur_keltner_indicators


class AshurBnb4hKeltnerParity(IStrategy):
    INTERFACE_VERSION = 3

    timeframe = "4h"
    can_short = False
    startup_candle_count = 250
    process_only_new_candles = True
    use_exit_signal = True

    # Signal-parity adapter only. These are deliberately non-equivalent placeholders,
    # so this class must not be used to interpret backtest P&L or deployed live.
    minimal_roi = {}
    stoploss = -0.99

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        return add_ashur_keltner_indicators(dataframe)

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        mask = dataframe["ashur_enter_long"] == 1
        dataframe.loc[mask, "enter_long"] = 1
        dataframe.loc[mask, "enter_tag"] = "ashur_keltner"
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        mask = dataframe["ashur_exit_long"] == 1
        dataframe.loc[mask, "exit_long"] = 1
        dataframe.loc[mask, "exit_tag"] = "ashur_keltner"
        return dataframe
