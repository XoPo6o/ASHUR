"""Pure pandas signal implementation for ASHUR's six exact-live PAPER strategies.

Signal parity only. No exchange access, orders, stake sizing, stops, targets,
fees, slippage or portfolio logic.
"""
from __future__ import annotations

import pandas as pd


STRATEGY_TIMEFRAMES = {
    "BNB_4H_KELTNER_ADX": "4h",
    "BNB_4H_ADX_TREND": "4h",
    "BNB_1H_DONCHIAN_ADX25": "1h",
    "BNB_15M_EMA_TREND": "15m",
    "SOL_4H_DONCHIAN_VOL": "4h",
    "BNB_1D_DONCHIAN55": "1d",
}


def add_ashur_strategy_indicators(dataframe: pd.DataFrame) -> pd.DataFrame:
    df = dataframe.copy()
    for period in (20, 50, 100, 200):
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
    df["atr"] = atr
    df["atr_pct"] = atr / df["close"]

    up = df["high"].diff()
    down = -df["low"].diff()
    plus_dm = up.where((up > down) & (up > 0), 0.0)
    minus_dm = down.where((down > up) & (down > 0), 0.0)
    atr_wilder = true_range.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean() / atr_wilder
    minus_di = 100 * minus_dm.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean() / atr_wilder
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, float("nan"))
    df["adx"] = dx.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()

    df["donchian20"] = df["high"].rolling(20).max().shift(1)
    df["donchian55"] = df["high"].rolling(55).max().shift(1)
    df["donchian100"] = df["high"].rolling(100).max().shift(1)
    df["donchian20low"] = df["low"].rolling(20).min().shift(1)
    df["donchian10low"] = df["low"].rolling(10).min().shift(1)
    df["atr_pct_p80"] = df["atr_pct"].rolling(100, min_periods=50).quantile(0.80)
    df["keltner_upper"] = df["ema20"] + 2.0 * atr
    return df


def apply_ashur_strategy_signals(dataframe: pd.DataFrame, strategy_id: str) -> pd.DataFrame:
    df = dataframe.copy()
    close = df["close"]

    if strategy_id == "BNB_4H_KELTNER_ADX":
        entry = (close > df["keltner_upper"]) & (df["ema50"] > df["ema200"]) & (df["adx"] > 15)
        exit_signal = (close < df["ema20"]) | (df["ema50"] < df["ema200"])
    elif strategy_id == "BNB_4H_ADX_TREND":
        entry = (df["ema50"] > df["ema200"]) & (df["adx"] > 20) & (close > df["ema50"])
        exit_signal = (df["ema50"] < df["ema200"]) | (close < df["ema50"])
    elif strategy_id == "BNB_1H_DONCHIAN_ADX25":
        votes = (
            (close > df["donchian20"]).astype(int)
            + (close > df["donchian55"]).astype(int)
            + (close > df["donchian100"]).astype(int)
        )
        entry = (votes >= 2) & (close > df["ema200"]) & (df["adx"] > 25)
        exit_signal = (close < df["donchian20low"]) | (close < df["ema100"])
    elif strategy_id == "BNB_15M_EMA_TREND":
        entry = (close > df["ema20"]) & (df["ema20"] > df["ema50"]) & (df["adx"] > 12)
        exit_signal = (close < df["ema50"]) | (df["ema20"] < df["ema50"])
    elif strategy_id == "SOL_4H_DONCHIAN_VOL":
        entry = (close > df["donchian55"]) & (close > df["ema200"]) & (df["atr_pct"] < df["atr_pct_p80"])
        exit_signal = (close < df["donchian20low"]) | (close < df["ema100"])
    elif strategy_id == "BNB_1D_DONCHIAN55":
        entry = (close > df["donchian55"]) & (close > df["ema200"])
        exit_signal = close < df["donchian10low"]
    else:
        raise ValueError(f"Unknown ASHUR strategy_id: {strategy_id}")

    df["ashur_enter_long"] = entry.fillna(False).astype(int)
    df["ashur_exit_long"] = exit_signal.fillna(False).astype(int)
    return df


def add_ashur_keltner_indicators(dataframe: pd.DataFrame) -> pd.DataFrame:
    """Backward-compatible helper for the first Keltner adapter."""
    return apply_ashur_strategy_signals(
        add_ashur_strategy_indicators(dataframe),
        "BNB_4H_KELTNER_ADX",
    )
