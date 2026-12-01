import unittest
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "freqtrade" / "user_data" / "strategies"))

import strategy_lab_v3 as lab
from ashur_keltner_signals import add_ashur_keltner_indicators


class FedyaKeltnerParityTests(unittest.TestCase):
    def synthetic_ohlcv(self, rows=2400):
        rng = np.random.default_rng(20261201)
        returns = rng.normal(0.00025, 0.012, rows)
        close = 100 * np.exp(np.cumsum(returns))
        open_price = np.concatenate(([close[0]], close[:-1]))
        spread = rng.uniform(0.001, 0.012, rows)
        high = np.maximum(open_price, close) * (1 + spread)
        low = np.minimum(open_price, close) * (1 - spread)
        volume = rng.uniform(100, 5000, rows)
        return pd.DataFrame({
            "date": pd.date_range("2025-01-01", periods=rows, freq="4h", tz="UTC"),
            "timestamp": pd.date_range("2025-01-01", periods=rows, freq="4h", tz="UTC"),
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        })

    def test_entry_and_exit_flags_match_ashur_reference(self):
        source = self.synthetic_ohlcv()
        expected = lab.signal_columns(lab.indicators(source.copy()))
        actual = add_ashur_keltner_indicators(source.copy())
        np.testing.assert_array_equal(
            actual["ashur_enter_long"].to_numpy(dtype=int),
            expected["kel_entry"].fillna(False).to_numpy(dtype=int),
        )
        np.testing.assert_array_equal(
            actual["ashur_exit_long"].to_numpy(dtype=int),
            expected["kel_exit"].fillna(False).to_numpy(dtype=int),
        )

    def test_adapter_does_not_generate_signals_before_warmup(self):
        source = self.synthetic_ohlcv(180)
        actual = add_ashur_keltner_indicators(source)
        self.assertEqual(int(actual["ashur_enter_long"].sum()), 0)
        self.assertTrue(actual["adx"].isna().iloc[:20].all())


if __name__ == "__main__":
    unittest.main()
