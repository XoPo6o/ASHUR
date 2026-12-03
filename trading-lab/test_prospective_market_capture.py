import tempfile
import unittest
from pathlib import Path

from prospective_market_capture import (
    MarketCaptureStore, capture_stream, validate_closed_candles
)


def candle(ts, **overrides):
    row = {"open_time_ms": ts, "open": 10, "high": 11, "low": 9,
           "close": 10.5, "volume": 100, "close_time_ms": ts + 899999}
    row.update(overrides)
    return row


class MarketCaptureTests(unittest.TestCase):
    def test_closed_contiguous_batch_passes(self):
        self.assertEqual(len(validate_closed_candles(
            [candle(0), candle(900000)], "15m", now_ms=1800000)), 2)

    def test_open_candle_rejected(self):
        with self.assertRaisesRegex(ValueError, "unclosed"):
            validate_closed_candles([candle(900000)], "15m", now_ms=1000000)

    def test_gap_rejected(self):
        with self.assertRaisesRegex(ValueError, "gap"):
            validate_closed_candles([candle(0), candle(1800000)], "15m", now_ms=2700000)

    def test_duplicate_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            validate_closed_candles([candle(0), candle(0)], "15m", now_ms=1800000)

    def test_append_is_idempotent_and_conflicts_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = MarketCaptureStore(Path(tmp) / "capture.sqlite")
            batch = [candle(0)]
            self.assertEqual(store.append("BTCUSDT", "15m", "binance-public", batch), 1)
            self.assertEqual(store.append("BTCUSDT", "15m", "binance-public", batch), 0)
            with self.assertRaisesRegex(ValueError, "conflicting"):
                store.append("BTCUSDT", "15m", "other-provider", batch)
            self.assertTrue(store.audit()["valid"])

    def test_audit_rejects_semantically_invalid_candle_even_with_recomputed_hash(self):
        import hashlib
        import json
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "capture.sqlite"
            store = MarketCaptureStore(path)
            store.append("BTCUSDT", "15m", "binance-public", [candle(0)])
            invalid = candle(0, high=1, low=9)
            raw = json.dumps(invalid, sort_keys=True, separators=(",", ":"), allow_nan=False)
            digest = hashlib.sha256(raw.encode()).hexdigest()
            with sqlite3.connect(path) as db:
                db.execute("DROP TRIGGER candles_no_update")
                db.execute("UPDATE candles SET candle_json=?, sha256=?", (raw, digest))
            result = store.audit()
            self.assertFalse(result["valid"])
            self.assertTrue(result["semantic_errors"])

    def test_audit_rejects_metadata_identity_tampering(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "capture.sqlite"
            store = MarketCaptureStore(path)
            with sqlite3.connect(path) as db:
                db.execute("DROP TRIGGER IF EXISTS metadata_no_update")
                db.execute("UPDATE metadata SET value='wrong' WHERE key='baseline_id'")
            self.assertFalse(store.audit()["valid"])

    def test_store_identity_is_pinned(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "capture.sqlite"
            MarketCaptureStore(path)
            with self.assertRaisesRegex(ValueError, "identity mismatch"):
                MarketCaptureStore(path, baseline_id="other")


if __name__ == "__main__":
    unittest.main(verbosity=2)
