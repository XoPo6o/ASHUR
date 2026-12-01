import math
import unittest

from research_validation import (
    cscv_pbo,
    deflated_sharpe_ratio,
    expected_max_sharpe,
    moving_block_bootstrap_mean_ci,
    probabilistic_sharpe_ratio,
    regime_summary,
    sharpe_ratio,
)


class StatisticalValidationTests(unittest.TestCase):
    def test_sharpe_is_unannualized(self):
        values = [0.01, 0.02, -0.01, 0.02]
        self.assertAlmostEqual(sharpe_ratio(values), sum(values) / 4 / (
            sum((x - sum(values) / 4) ** 2 for x in values) / 3
        ) ** 0.5)

    def test_psr_is_bounded(self):
        result = probabilistic_sharpe_ratio([0.01, 0.02, 0.015, -0.002, 0.01, 0.013])
        self.assertGreaterEqual(result, 0.0)
        self.assertLessEqual(result, 1.0)

    def test_psr_against_higher_benchmark_is_lower(self):
        values = [0.01, 0.02, 0.015, -0.002, 0.01, 0.013, 0.009, 0.011]
        self.assertGreater(
            probabilistic_sharpe_ratio(values, 0.0),
            probabilistic_sharpe_ratio(values, 0.5),
        )

    def test_expected_max_sharpe_increases_with_trials(self):
        self.assertGreater(expected_max_sharpe(100), expected_max_sharpe(10))

    def test_dsr_is_bounded(self):
        result = deflated_sharpe_ratio(
            [0.01, 0.02, 0.015, -0.002, 0.01, 0.013, 0.009, 0.011], 48
        )
        self.assertGreaterEqual(result, 0.0)
        self.assertLessEqual(result, 1.0)

    def test_cscv_reports_all_combinations(self):
        rows = [
            [0.01, 0.02, 0.01, 0.02, 0.01, 0.02, 0.01, 0.02],
            [0.02, 0.01, 0.02, 0.01, 0.02, 0.01, 0.02, 0.01],
            [0.00, 0.00, 0.01, 0.00, 0.00, 0.01, 0.00, 0.00],
        ]
        result = cscv_pbo(rows, partitions=4)
        self.assertEqual(result["splits"], 6)
        self.assertEqual(len(result["lambdas"]), 6)
        self.assertGreaterEqual(result["pbo"], 0.0)
        self.assertLessEqual(result["pbo"], 1.0)

    def test_cscv_detects_in_sample_winner_that_fails_oos(self):
        # Candidate 0 wins in the first half but loses in the second half.
        rows = [
            [0.10, 0.10, 0.10, 0.10, -0.10, -0.10, -0.10, -0.10],
            [0.01, 0.01, 0.01, 0.01, 0.02, 0.02, 0.02, 0.02],
        ]
        result = cscv_pbo(rows, partitions=4)
        self.assertGreater(result["pbo"], 0.0)

    def test_bootstrap_is_reproducible(self):
        values = [0.01, -0.005, 0.02, 0.003, -0.002, 0.01, 0.004, 0.006]
        a = moving_block_bootstrap_mean_ci(values, iterations=200, seed=7)
        b = moving_block_bootstrap_mean_ci(values, iterations=200, seed=7)
        self.assertEqual(a, b)
        self.assertLessEqual(a["lower"], a["upper"])

    def test_bootstrap_interval_contains_sample_mean_for_stable_series(self):
        values = [0.001, 0.0011, 0.0009, 0.00105, 0.00095] * 10
        result = moving_block_bootstrap_mean_ci(values, block_size=3, iterations=500)
        self.assertLessEqual(result["lower"], result["mean"])
        self.assertGreaterEqual(result["upper"], result["mean"])

    def test_regime_summary_counts_observations(self):
        result = regime_summary(
            ["trend", "trend", "range", "range"],
            [0.02, -0.01, 0.005, -0.002],
        )
        self.assertEqual(result["trend"]["observations"], 2)
        self.assertEqual(result["range"]["observations"], 2)
        self.assertAlmostEqual(result["trend"]["total_compounded_return"], 0.02 * 0.99 - 1 + 1)

    def test_rejects_non_finite_returns(self):
        with self.assertRaises(ValueError):
            sharpe_ratio([0.1, math.nan, 0.2])

    def test_rejects_unequal_cscv_series(self):
        with self.assertRaises(ValueError):
            cscv_pbo([[0.1] * 8, [0.2] * 7], partitions=4)

    def test_rejects_invalid_partition_count(self):
        with self.assertRaises(ValueError):
            cscv_pbo([[0.1] * 8, [0.2] * 8], partitions=3)


if __name__ == "__main__":
    unittest.main()
