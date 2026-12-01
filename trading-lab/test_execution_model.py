import unittest

from execution_model import DEFAULT_TAKER_FEE_RATE, simulate_spot_market_order


class SpotExecutionModelTests(unittest.TestCase):
    def setUp(self):
        self.book = {
            "timestamp_ms": 10_000,
            "bids": [["99.9", "2.0"], ["99.8", "3.0"]],
            "asks": [["100.1", "1.0"], ["100.2", "2.0"], ["100.5", "5.0"]],
        }

    def run_order(self, **kwargs):
        kwargs.setdefault("side", "buy")
        kwargs.setdefault("quantity", 1.0)
        kwargs.setdefault("now_ms", 10_100)
        return simulate_spot_market_order(self.book, **kwargs)

    def test_buy_sweeps_asks_and_reports_vwap_and_base_fee(self):
        result = self.run_order()
        self.assertEqual(result["status"], "FILLED")
        self.assertAlmostEqual(result["filled_qty"], 1.0)
        self.assertAlmostEqual(result["average_fill_price"], 100.1)
        self.assertAlmostEqual(result["fee_base"], 0.001)
        self.assertAlmostEqual(result["net_base_received"], 0.999)
        self.assertEqual(result["fee_quote"], 0.0)

    def test_buy_sweeps_multiple_levels(self):
        result = self.run_order(quantity=2.0)
        expected_vwap = (100.1 + 100.2) / 2
        self.assertAlmostEqual(result["average_fill_price"], expected_vwap)
        self.assertEqual(len(result["fills"]), 2)

    def test_sell_sweeps_bids_and_deducts_quote_fee(self):
        result = simulate_spot_market_order(
            self.book, side="sell", quantity=3.0, now_ms=10_100
        )
        self.assertEqual(result["status"], "FILLED")
        self.assertAlmostEqual(result["average_fill_price"], (2 * 99.9 + 99.8) / 3)
        self.assertAlmostEqual(result["fee_quote"], result["quote_notional"] * 0.001)
        self.assertAlmostEqual(result["net_quote_received"], result["quote_notional"] - result["fee_quote"])

    def test_insufficient_depth_returns_partial_fill(self):
        result = self.run_order(quantity=10.0)
        self.assertEqual(result["status"], "PARTIALLY_FILLED")
        self.assertAlmostEqual(result["filled_qty"], 8.0)
        self.assertAlmostEqual(result["remaining_qty"], 2.0)
        self.assertAlmostEqual(result["fee_base"], 0.008)

    def test_slippage_tolerance_leaves_deep_levels_unfilled(self):
        result = self.run_order(quantity=3.0, slippage_tolerance_bps=5.0)
        self.assertEqual(result["status"], "PARTIALLY_FILLED")
        self.assertAlmostEqual(result["filled_qty"], 1.0)
        self.assertAlmostEqual(result["remaining_qty"], 2.0)

    def test_adverse_impact_is_applied_and_can_block_fill(self):
        result = self.run_order(adverse_impact_bps=10.0)
        self.assertGreater(result["average_fill_price"], 100.1)
        blocked = self.run_order(adverse_impact_bps=20.0, slippage_tolerance_bps=5.0)
        self.assertEqual(blocked["status"], "UNFILLED")

    def test_spread_above_limit_rejects_before_sweep(self):
        result = self.run_order(max_spread_bps=1.0)
        self.assertEqual(result["status"], "REJECTED")
        self.assertEqual(result["reason"], "SPREAD_ABOVE_LIMIT")
        self.assertEqual(result["filled_qty"], 0.0)

    def test_stale_and_future_order_books_reject(self):
        stale = {**self.book, "timestamp_ms": 1}
        result = simulate_spot_market_order(
            stale, side="buy", quantity=1.0, now_ms=10_100, max_book_age_ms=100
        )
        self.assertEqual(result["reason"], "STALE_OR_FUTURE_ORDER_BOOK")
        future = {**self.book, "timestamp_ms": 10_200}
        result = simulate_spot_market_order(
            future, side="buy", quantity=1.0, now_ms=10_100
        )
        self.assertEqual(result["status"], "REJECTED")

    def test_participation_cap_limits_executable_quantity(self):
        result = self.run_order(
            quantity=3.0, recent_base_volume=10.0, max_participation_rate=0.1
        )
        self.assertEqual(result["status"], "PARTIALLY_FILLED")
        self.assertAlmostEqual(result["filled_qty"], 1.0)
        self.assertAlmostEqual(result["participation_cap_qty"], 1.0)

    def test_participation_cap_requires_volume_and_valid_rate(self):
        with self.assertRaisesRegex(ValueError, "recent_base_volume is required"):
            self.run_order(max_participation_rate=0.1)
        with self.assertRaisesRegex(ValueError, "must be <= 1"):
            self.run_order(recent_base_volume=10.0, max_participation_rate=1.1)

    def test_invalid_or_crossed_books_fail_closed(self):
        bad_order = {**self.book, "asks": [["100.2", "1"], ["100.1", "1"]]}
        with self.assertRaisesRegex(ValueError, "ascending price"):
            simulate_spot_market_order(bad_order, side="buy", quantity=1, now_ms=10_100)
        crossed = {**self.book, "bids": [["101", "1"]], "asks": [["100", "1"]]}
        with self.assertRaisesRegex(ValueError, "crossed or locked"):
            simulate_spot_market_order(crossed, side="buy", quantity=1, now_ms=10_100)

    def test_boolean_execution_parameters_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "quantity must be numeric, not boolean"):
            self.run_order(quantity=True)
        with self.assertRaisesRegex(ValueError, "taker_fee_rate must be numeric, not boolean"):
            self.run_order(taker_fee_rate=True)
        bad_book = {
            **self.book,
            "asks": [[True, "1.0"]],
        }
        with self.assertRaisesRegex(ValueError, "boolean"):
            simulate_spot_market_order(bad_book, side="buy", quantity=1.0, now_ms=10_100)

    def test_invalid_numbers_and_sides_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "side must"):
            self.run_order(side="short")
        with self.assertRaisesRegex(ValueError, "quantity must"):
            self.run_order(quantity=0)
        with self.assertRaisesRegex(ValueError, "taker_fee_rate"):
            self.run_order(taker_fee_rate=float("nan"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
