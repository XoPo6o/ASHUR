import sqlite3
import tempfile
import unittest
from pathlib import Path

from prospective_trade_store import ProspectiveTradeStore


def sample():
    return {
        "candidate_id":"EMA20_RECLAIM_TREND_BTCUSDT_15m","symbol":"BTC/USDT","timeframe":"15m",
        "entry_at":"2026-12-01T01:15:00+00:00","exit_at":"2026-12-01T02:15:00+00:00",
        "entry_signal_at":"2026-12-01T01:00:00+00:00","entry_fill":95000.0,
        "exit_fill":95600.0,"qty":0.01,"net_pnl_usdt":5.7,"fees_usdt":1.9,"reason":"SIGNAL"
    }


class ProspectiveTradeStoreTests(unittest.TestCase):
    def test_append_and_hash_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=ProspectiveTradeStore(Path(tmp)/"trades.sqlite",registry_id="R",baseline_id="B")
            self.assertEqual(len(store.append(sample())),64)
            self.assertTrue(store.audit()["valid"])
            self.assertEqual(store.audit()["trade_count"],1)

    def test_identical_trade_retry_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=ProspectiveTradeStore(Path(tmp)/"trades.sqlite",registry_id="R",baseline_id="B")
            trade = sample()
            first = store.append(trade)
            second = store.append(trade)
            self.assertEqual(first, second)
            self.assertEqual(store.audit()["trade_count"], 1)

    def test_conflicting_duplicate_trade_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=ProspectiveTradeStore(Path(tmp)/"trades.sqlite",registry_id="R",baseline_id="B")
            store.append(sample())
            conflicting = sample()
            conflicting["net_pnl_usdt"] = 99.0
            with self.assertRaisesRegex(ValueError, "conflicting trade"):
                store.append(conflicting)


    def test_zero_fee_model_is_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=ProspectiveTradeStore(Path(tmp)/"trades.sqlite",registry_id="R",baseline_id="B")
            trade = sample()
            trade["fees_usdt"] = 0.0
            self.assertEqual(len(store.append(trade)), 64)

    def test_rejects_trade_with_exit_before_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=ProspectiveTradeStore(Path(tmp)/"trades.sqlite",registry_id="R",baseline_id="B")
            trade = sample()
            trade["exit_at"] = "2026-12-01T01:00:00+00:00"
            with self.assertRaisesRegex(ValueError, "exit_at cannot precede entry_at"):
                store.append(trade)

    def test_rejects_signal_timestamp_after_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=ProspectiveTradeStore(Path(tmp)/"trades.sqlite",registry_id="R",baseline_id="B")
            trade = sample()
            trade["entry_signal_at"] = "2026-12-01T01:30:00+00:00"
            with self.assertRaisesRegex(ValueError, "cannot follow entry_at"):
                store.append(trade)

    def test_rejects_boolean_and_nonfinite_trade_metrics(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=ProspectiveTradeStore(Path(tmp)/"trades.sqlite",registry_id="R",baseline_id="B")
            trade = sample()
            trade["net_pnl_usdt"] = float("inf")
            with self.assertRaisesRegex(ValueError, "net_pnl_usdt must be finite"):
                store.append(trade)
            trade = sample()
            trade["qty"] = True
            with self.assertRaisesRegex(ValueError, "qty must be numeric, not boolean"):
                store.append(trade)

    def test_audit_rejects_rehashed_invalid_trade_payload(self):
        import hashlib
        import json
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trades.sqlite"
            store = ProspectiveTradeStore(path, registry_id="R", baseline_id="B")
            trade = sample()
            store.append(trade)
            changed = dict(trade)
            changed["entry_fill"] = float("nan")
            raw = json.dumps(changed, sort_keys=True, separators=(",", ":"))
            digest = hashlib.sha256(raw.encode()).hexdigest()
            with sqlite3.connect(path) as db:
                db.execute("DROP TRIGGER trades_no_update")
                db.execute(
                    "UPDATE trades SET trade_json=?,trade_sha256=? WHERE candidate_id=?",
                    (raw, digest, trade["candidate_id"]),
                )
            result = store.audit()
            self.assertFalse(result["valid"])
            self.assertTrue(result["semantic_errors"])

    def test_append_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"trades.sqlite"
            store=ProspectiveTradeStore(path,registry_id="R",baseline_id="B")
            store.append(sample())
            with sqlite3.connect(path) as db:
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("DELETE FROM trades")


if __name__=="__main__":
    unittest.main(verbosity=2)
