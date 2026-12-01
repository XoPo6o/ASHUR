"""Pure pandas implementation of the exact ASHUR BNB 4h Keltner signal.

This helper is for candle-level signal parity only. It does not model fills,
position sizing, stops, targets, fees, slippage or portfolio risk.
"""
from __future__ import annotations

import pandas as pd


def add_ashur_keltner_indicators(dataframe: pd.DataFrame) -> pd.DataFrame:
    df = dataframe.copy()
    for period in (20, 50, 200):
        df[f"ema{period}"] = df["close"].ewm(span=period, adjust=False).mean()

    previous_close = df["close"].shift(1)
    true_range = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - previous_close).abs(),
            (df["low"] - previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    atr = true_range.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()

    up = df["high"].diff()
    down = -df["low"].diff()
    plus_dm = up.where((up > down) & (up > 0), 0.0)
    minus_dm = down.where((down > up) & (down > 0), 0.0)
    atr_wilder = true_range.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean() / atr_wilder
    minus_di = 100 * minus_dm.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean() / atr_wilder
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, float("nan"))
    df["adx"] = dx.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()

    df["atr"] = atr
    df["keltner_upper"] = df["ema20"] + 2.0 * atr
    df["ashur_enter_long"] = (
        (df["close"] > df["keltner_upper"])
        & (df["ema50"] > df["ema200"])
        & (df["adx"] > 15)
    ).astype(int)
    df["ashur_exit_long"] = (
        (df["close"] < df["ema20"])
        | (df["ema50"] < df["ema200"])
    ).astype(int)
    return df
