import unittest

from bybit_l2_capture import parse_orderbook_response


class BybitL2CaptureTests(unittest.TestCase):
    def setUp(self):
        self.payload = {
            "retCode": 0,
            "retMsg": "OK",
            "result": {
                "s": "BTCUSDT",
                "ts": 100_000,
                "u": 12345,
                "seq": 67890,
                "b": [["99.9", "2.0"], ["99.8", "3.0"]],
                "a": [["100.1", "1.0"], ["100.2", "2.0"]],
            },
        }

    def test_parses_timestamped_snapshot_and_spread(self):
        snapshot = parse_orderbook_response(
            self.payload, symbol="BTCUSDT", captured_at_ms=100_100
        )
        self.assertEqual(snapshot["source"], "bybit_v5_public_spot_orderbook")
        self.assertEqual(snapshot["book_age_ms"], 100)
        self.assertEqual(snapshot["update_id"], 12345)
        self.assertAlmostEqual(snapshot["spread_bps"], 20.0)
        self.assertEqual(len(snapshot["bids"]), 2)
        self.assertEqual(len(snapshot["asks"]), 2)

    def test_rejects_api_error_and_symbol_mismatch(self):
        with self.assertRaisesRegex(ValueError, "retCode=10006"):
            parse_orderbook_response(
                {**self.payload, "retCode": 10006, "retMsg": "rate limit"},
                symbol="BTCUSDT", captured_at_ms=100_100,
            )
        with self.assertRaisesRegex(ValueError, "symbol mismatch"):
            parse_orderbook_response(self.payload, symbol="ETHUSDT", captured_at_ms=100_100)

    def test_rejects_stale_or_future_snapshot(self):
        with self.assertRaisesRegex(ValueError, "stale or future"):
            parse_orderbook_response(
                self.payload, symbol="BTCUSDT", captured_at_ms=110_000,
                max_book_age_ms=1_000,
            )
        with self.assertRaisesRegex(ValueError, "stale or future"):
            parse_orderbook_response(
                self.payload, symbol="BTCUSDT", captured_at_ms=99_999,
            )

    def test_rejects_unsorted_or_crossed_book(self):
        bad = {**self.payload, "result": {
            **self.payload["result"], "a": [["100.2", "1"], ["100.1", "1"]]
        }}
        with self.assertRaisesRegex(ValueError, "ascending price"):
            parse_orderbook_response(bad, symbol="BTCUSDT", captured_at_ms=100_100)
        crossed = {**self.payload, "result": {
            **self.payload["result"], "b": [["101", "1"]], "a": [["100", "1"]]
        }}
        with self.assertRaisesRegex(ValueError, "crossed or locked"):
            parse_orderbook_response(crossed, symbol="BTCUSDT", captured_at_ms=100_100)

    def test_rejects_boolean_or_invalid_capture_timestamps(self):
        with self.assertRaisesRegex(ValueError, "captured_at_ms must be a non-negative integer"):
            parse_orderbook_response(self.payload, symbol="BTCUSDT", captured_at_ms=True)
        with self.assertRaisesRegex(ValueError, "max_book_age_ms must be a non-negative integer"):
            parse_orderbook_response(self.payload, symbol="BTCUSDT", captured_at_ms=100_100, max_book_age_ms=True)
        bad = {**self.payload, "retCode": False}
        with self.assertRaisesRegex(ValueError, "retCode=False"):
            parse_orderbook_response(bad, symbol="BTCUSDT", captured_at_ms=100_100)

    def test_rejects_empty_or_invalid_levels(self):
        empty = {**self.payload, "result": {**self.payload["result"], "b": []}}
        with self.assertRaisesRegex(ValueError, "non-empty list"):
            parse_orderbook_response(empty, symbol="BTCUSDT", captured_at_ms=100_100)
        invalid = {**self.payload, "result": {
            **self.payload["result"], "a": [["100.1", "nan"]]
        }}
        with self.assertRaisesRegex(ValueError, "invalid price/quantity"):
            parse_orderbook_response(invalid, symbol="BTCUSDT", captured_at_ms=100_100)


if __name__ == "__main__":
    unittest.main(verbosity=2)
