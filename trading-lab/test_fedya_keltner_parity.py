import unittest
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "freqtrade" / "user_data" / "strategies"))

import live_shadow_worker as worker
import strategy_lab_v3 as lab
from ashur_keltner_signals import (
    STRATEGY_TIMEFRAMES,
    add_ashur_strategy_indicators,
    apply_ashur_strategy_signals,
)


class FedyaSignalParityTests(unittest.TestCase):
    def synthetic_ohlcv(self, rows=2400):
        rng = np.random.default_rng(20261201)
        returns = rng.normal(0.00025, 0.012, rows)
        close = 100 * np.exp(np.cumsum(returns))
        open_price = np.concatenate(([close[0]], close[:-1]))
        spread = rng.uniform(0.001, 0.012, rows)
        high = np.maximum(open_price, close) * (1 + spread)
        low = np.minimum(open_price, close) * (1 - spread)
        volume = rng.uniform(100, 5000, rows)
        dates = pd.date_range("2025-01-01", periods=rows, freq="4h", tz="UTC")
        return pd.DataFrame({
            "date": dates,
            "timestamp": dates,
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        })

    def test_all_six_entry_and_exit_flags_match_live_worker(self):
        source = self.synthetic_ohlcv()
        reference = lab.indicators(source.copy())
        reference = reference.rename(columns={
            "donchian20": "dh20",
            "donchian55": "dh55",
            "donchian100": "dh100",
            "donchian20low": "dl20",
            "donchian10low": "dl10",
            "atr_pct_p80": "atr_p80",
        })
        actual_base = add_ashur_strategy_indicators(source.copy())

        self.assertEqual(len(STRATEGY_TIMEFRAMES), 6)
        for strategy_id in STRATEGY_TIMEFRAMES:
            with self.subTest(strategy_id=strategy_id):
                actual = apply_ashur_strategy_signals(actual_base, strategy_id)
                expected = [
                    worker.signal_diagnostics(row, strategy_id)
                    for _, row in reference.iterrows()
                ]
                expected_entry = np.asarray([item["entry"] for item in expected], dtype=int)
                expected_exit = np.asarray([item["exit"] for item in expected], dtype=int)
                np.testing.assert_array_equal(
                    actual["ashur_enter_long"].to_numpy(dtype=int), expected_entry
                )
                np.testing.assert_array_equal(
                    actual["ashur_exit_long"].to_numpy(dtype=int), expected_exit
                )

    def test_donchian_channels_use_only_completed_prior_candles(self):
        source = self.synthetic_ohlcv(300)
        actual = add_ashur_strategy_indicators(source)
        expected = source["high"].rolling(20).max().shift(1)
        pd.testing.assert_series_equal(
            actual["donchian20"], expected, check_names=False
        )
        self.assertTrue(actual["donchian20"].iloc[:20].isna().all())

    def test_no_entry_before_adx_warmup(self):
        source = self.synthetic_ohlcv(20)
        actual = add_ashur_strategy_indicators(source)
        for strategy_id in STRATEGY_TIMEFRAMES:
            result = apply_ashur_strategy_signals(actual, strategy_id)
            self.assertEqual(int(result["ashur_enter_long"].sum()), 0)
        self.assertTrue(actual["adx"].isna().all())


if __name__ == "__main__":
    unittest.main()
