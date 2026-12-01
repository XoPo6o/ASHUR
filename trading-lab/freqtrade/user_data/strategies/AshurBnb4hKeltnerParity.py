"""Freqtrade v3 signal-parity adapters for ASHUR's six exact-live PAPER strategies.

These classes reproduce entry/exit flags only. Risk sizing, stop/target behavior,
fees, slippage and portfolio controls are intentionally not represented here.
Do not use these adapters for live trading or P&L qualification.
"""
from __future__ import annotations

from pandas import DataFrame
from freqtrade.strategy import IStrategy

from ashur_keltner_signals import (
    STRATEGY_TIMEFRAMES,
    add_ashur_strategy_indicators,
    apply_ashur_strategy_signals,
)


class _AshurSignalParityMixin:
    INTERFACE_VERSION = 3
    strategy_id = ""
    timeframe = "4h"
    startup_candle_count = 250
    process_only_new_candles = True
    use_exit_signal = True
    can_short = False

    # Signal-only adapter placeholders; not suitable for P&L or execution evaluation.
    minimal_roi = {}
    stoploss = -0.99

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        indicators = add_ashur_strategy_indicators(dataframe)
        return apply_ashur_strategy_signals(indicators, self.strategy_id)

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        mask = dataframe["ashur_enter_long"] == 1
        dataframe.loc[mask, "enter_long"] = 1
        dataframe.loc[mask, "enter_tag"] = self.strategy_id
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        mask = dataframe["ashur_exit_long"] == 1
        dataframe.loc[mask, "exit_long"] = 1
        dataframe.loc[mask, "exit_tag"] = self.strategy_id
        return dataframe


class AshurBnb4hKeltnerParity(_AshurSignalParityMixin, IStrategy):
    strategy_id = "BNB_4H_KELTNER_ADX"
    timeframe = STRATEGY_TIMEFRAMES[strategy_id]


class AshurBnb4hAdxTrendParity(_AshurSignalParityMixin, IStrategy):
    strategy_id = "BNB_4H_ADX_TREND"
    timeframe = STRATEGY_TIMEFRAMES[strategy_id]


class AshurBnb1hDonchianAdx25Parity(_AshurSignalParityMixin, IStrategy):
    strategy_id = "BNB_1H_DONCHIAN_ADX25"
    timeframe = STRATEGY_TIMEFRAMES[strategy_id]


class AshurBnb15mEmaTrendParity(_AshurSignalParityMixin, IStrategy):
    strategy_id = "BNB_15M_EMA_TREND"
    timeframe = STRATEGY_TIMEFRAMES[strategy_id]


class AshurSol4hDonchianVolParity(_AshurSignalParityMixin, IStrategy):
    strategy_id = "SOL_4H_DONCHIAN_VOL"
    timeframe = STRATEGY_TIMEFRAMES[strategy_id]


class AshurBnb1dDonchian55Parity(_AshurSignalParityMixin, IStrategy):
    strategy_id = "BNB_1D_DONCHIAN55"
    timeframe = STRATEGY_TIMEFRAMES[strategy_id]
