import unittest

from portfolio_correlation import summarize_return_correlations


class PortfolioCorrelationTests(unittest.TestCase):
    def series(self, values, start=0):
        return {f"2026-01-{i + start + 1:02d}": float(value) for i, value in enumerate(values)}

    def test_perfect_positive_correlation_is_flagged(self):
        base = [float(i) for i in range(30)]
        result = summarize_return_correlations({
            "BTC": self.series(base),
            "ETH": self.series([2 * value + 3 for value in base]),
        })
        self.assertEqual(result["status"], "COMPLETE")
        self.assertAlmostEqual(result["pairs"][0]["correlation"], 1.0)
        self.assertEqual(len(result["high_positive_pairs"]), 1)

    def test_perfect_negative_correlation_is_not_a_positive_cluster(self):
        base = [float(i) for i in range(30)]
        result = summarize_return_correlations({
            "BTC": self.series(base),
            "ETH": self.series([-value for value in base]),
        })
        self.assertAlmostEqual(result["pairs"][0]["correlation"], -1.0)
        self.assertEqual(result["high_positive_pairs"], [])

    def test_uses_exact_common_timestamp_intersection(self):
        first = self.series(range(40))
        second = {key: value * 2 for key, value in list(first.items())[5:]}
        result = summarize_return_correlations({"A": first, "B": second})
        self.assertEqual(result["common_observations"], 35)
        self.assertEqual(result["coverage_on_common_intersection"]["A"], 35 / 40)
        self.assertEqual(result["coverage_on_common_intersection"]["B"], 1.0)

    def test_zero_variance_returns_undefined_not_zero(self):
        result = summarize_return_correlations({
            "A": self.series(range(30)),
            "FLAT": self.series([0.0] * 30),
        })
        self.assertEqual(result["status"], "PARTIAL_UNDEFINED_CORRELATION")
        self.assertIsNone(result["pairs"][0]["correlation"])
        self.assertEqual(result["undefined_pairs"][0]["reason"], "ZERO_VARIANCE_SERIES")

    def test_insufficient_common_observations_fail(self):
        a = self.series(range(30))
        b = {key: value for key, value in list(a.items())[10:]}
        with self.assertRaisesRegex(ValueError, "common observations"):
            summarize_return_correlations({"A": a, "B": b}, min_observations=30)

    def test_non_finite_returns_fail(self):
        a = self.series(range(30))
        b = dict(a)
        b["2026-01-01"] = float("nan")
        with self.assertRaisesRegex(ValueError, "non-finite"):
            summarize_return_correlations({"A": a, "B": b})

    def test_invalid_threshold_fails(self):
        with self.assertRaisesRegex(ValueError, "high_correlation_threshold"):
            summarize_return_correlations(
                {"A": self.series(range(30)), "B": self.series(range(30))},
                high_correlation_threshold=0,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
