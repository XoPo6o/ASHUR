import unittest

import numpy as np

from statistical_validation import (
    circular_block_bootstrap,
    cscv_pbo,
    deflated_sharpe_ratio,
    sharpe_ratio,
)


class StatisticalValidationTests(unittest.TestCase):
    def test_sharpe_annualizes(self):
        values = [0.01, -0.005, 0.012, 0.004, -0.002]
        self.assertAlmostEqual(
            sharpe_ratio(values, periods_per_year=4),
            sharpe_ratio(values) * 2,
        )

    def test_sharpe_zero_volatility(self):
        self.assertEqual(sharpe_ratio([0.0] * 8), 0.0)
        self.assertTrue(np.isinf(sharpe_ratio([0.01] * 8)))

    def test_bootstrap_is_reproducible_and_bounded(self):
        values = np.random.default_rng(17).normal(0.001, 0.01, 120)
        a = circular_block_bootstrap(values, replications=300, seed=99)
        b = circular_block_bootstrap(values, replications=300, seed=99)
        self.assertEqual(a, b)
        self.assertEqual(a["observations"], 120)
        self.assertLessEqual(a["mean_return_ci"][0], a["mean_return_ci"][1])
        self.assertLessEqual(a["annualized_sharpe_ci"][0], a["annualized_sharpe_ci"][1])

    def test_bootstrap_rejects_bad_data(self):
        with self.assertRaises(ValueError):
            circular_block_bootstrap([0.01, float("nan")] * 10)

    def test_dsr_penalizes_more_trials(self):
        values = np.random.default_rng(23).normal(0.001, 0.01, 500)
        one = deflated_sharpe_ratio(values, trials=1)
        many = deflated_sharpe_ratio(values, trials=100)
        self.assertLessEqual(many["dsr_probability"], one["dsr_probability"])
        self.assertEqual(many["trials"], 100)

    def test_dsr_rejects_zero_volatility(self):
        with self.assertRaises(ValueError):
            deflated_sharpe_ratio([0.01] * 20, trials=5)

    def test_cscv_partition_count_and_range(self):
        rng = np.random.default_rng(42)
        matrix = rng.normal(0.0002, 0.01, size=(160, 6))
        result = cscv_pbo(matrix, n_splits=4)
        self.assertEqual(result["partitions"], 35)
        self.assertGreaterEqual(result["pbo"], 0.0)
        self.assertLessEqual(result["pbo"], 1.0)
        self.assertEqual(sum(result["selected_strategy_counts"].values()), 35)

    def test_cscv_rejects_misaligned_or_nonfinite(self):
        with self.assertRaises(ValueError):
            cscv_pbo([[0.1, 0.2]] * 7, n_splits=4)
        bad = np.ones((32, 3))
        bad[0, 0] = np.nan
        with self.assertRaises(ValueError):
            cscv_pbo(bad)

    def test_cscv_rejects_invalid_split_count(self):
        with self.assertRaises(ValueError):
            cscv_pbo(np.ones((32, 3)), n_splits=1)


if __name__ == "__main__":
    unittest.main()
