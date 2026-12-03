"""Unit tests for isolated news research measurement helpers."""
import unittest
from datetime import datetime, timedelta, timezone

from news_research import directional_returns, horizon_statuses


class HorizonStatusTests(unittest.TestCase):
    def setUp(self):
        self.event = datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc)

    def test_observation_inside_grace_window_is_ready(self):
        observed = self.event + timedelta(minutes=16)
        statuses = horizon_statuses(self.event, observed, max_lateness_seconds=600)
        self.assertEqual(statuses["15m"], "ready")
        self.assertEqual(statuses["1h"], "pending")

    def test_missed_sampling_window_is_explicitly_missed(self):
        observed = self.event + timedelta(minutes=17)
        statuses = horizon_statuses(self.event, observed, max_lateness_seconds=600)
        self.assertEqual(statuses["5m"], "missed")
        self.assertEqual(statuses["15m"], "ready")

    def test_completed_horizon_is_never_reopened(self):
        observed = self.event + timedelta(days=2)
        statuses = horizon_statuses(self.event, observed, completed={"1h"})
        self.assertEqual(statuses["1h"], "complete")
        self.assertEqual(statuses["24h"], "missed")

    def test_naive_timestamps_are_treated_as_utc(self):
        observed = datetime(2026, 12, 3, 10, 6)
        statuses = horizon_statuses(self.event, observed)
        self.assertEqual(statuses["5m"], "ready")


class DirectionalReturnTests(unittest.TestCase):
    def test_long_and_short_costs_reduce_returns(self):
        long_result = directional_returns(100, 102, "long")
        short_result = directional_returns(100, 98, "short")
        self.assertGreater(long_result["gross_return"], long_result["net_return"])
        self.assertGreater(short_result["gross_return"], short_result["net_return"])
        self.assertGreater(long_result["net_return"], 0)
        self.assertGreater(short_result["net_return"], 0)

    def test_adverse_move_is_negative_after_costs(self):
        result = directional_returns(100, 99, "long")
        self.assertLess(result["net_return"], 0)

    def test_invalid_inputs_fail_closed(self):
        with self.assertRaises(ValueError):
            directional_returns(0, 100)
        with self.assertRaises(ValueError):
            directional_returns(100, 101, "buy")
        with self.assertRaises(ValueError):
            directional_returns(float("nan"), 100)
        with self.assertRaises(ValueError):
            directional_returns(100, float("inf"))
        with self.assertRaises(ValueError):
            directional_returns(100, 101, fee_rate=float("nan"))

    def test_round_trip_cost_is_nonzero_at_flat_price(self):
        result = directional_returns(100, 100, "long")
        self.assertLess(result["net_return"], 0)
        self.assertGreater(result["estimated_cost_drag"], 0)


if __name__ == "__main__":
    unittest.main()
