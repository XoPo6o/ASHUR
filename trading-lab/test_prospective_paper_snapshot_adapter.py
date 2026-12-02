import hashlib
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from prospective_paper_snapshot_adapter import (
    BASELINE_ID, EXPECTED_ACCOUNTS, REGISTRY_ID, capture_existing_paper_accounts,
)


def make_paper_db(path: Path, *, baseline_id=BASELINE_ID, mark_at=None):
    snapshot = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
    mark_at = mark_at or snapshot - timedelta(minutes=5)
    with sqlite3.connect(path) as db:
        db.executescript("""
        CREATE TABLE ashur_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE shadow_accounts(
          strategy_id TEXT PRIMARY KEY,label TEXT NOT NULL,symbol TEXT NOT NULL,
          interval TEXT NOT NULL,grade TEXT NOT NULL,cash REAL NOT NULL,
          starting_cash REAL NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE shadow_positions(
          strategy_id TEXT PRIMARY KEY,symbol TEXT NOT NULL,qty REAL NOT NULL,
          entry REAL NOT NULL,entry_fee REAL NOT NULL,stop REAL NOT NULL,
          target REAL NOT NULL,opened_at TEXT NOT NULL);
        CREATE TABLE shadow_trades(
          id INTEGER PRIMARY KEY AUTOINCREMENT,strategy_id TEXT NOT NULL,
          symbol TEXT NOT NULL,entry REAL NOT NULL,exit REAL NOT NULL,
          qty REAL NOT NULL,fees REAL NOT NULL,pnl REAL NOT NULL,
          reason TEXT NOT NULL,opened_at TEXT NOT NULL,closed_at TEXT NOT NULL);
        CREATE TABLE shadow_marks(strategy_id TEXT PRIMARY KEY,price REAL NOT NULL,updated_at TEXT NOT NULL);
        """)
        db.execute("INSERT INTO ashur_meta VALUES('paper_baseline_id',?)", (baseline_id,))
        for sid, (symbol, timeframe) in EXPECTED_ACCOUNTS.items():
            interval = {"15m":"15","1h":"60","4h":"240","1d":"D"}[timeframe]
            db.execute(
                "INSERT INTO shadow_accounts VALUES(?,?,?,?,?,?,?,?)",
                (sid, sid, symbol, interval, "TEST", 1000.0, 1000.0, snapshot.isoformat()),
            )
            db.execute(
                "INSERT INTO shadow_marks VALUES(?,?,?)",
                (sid, 95000.0 if symbol == "BTC/USDT" else 500.0, mark_at.isoformat()),
            )
        db.execute(
            "INSERT INTO shadow_positions VALUES(?,?,?,?,?,?,?,?)",
            ("BNB_4H_KELTNER_ADX","BNB/USDT",0.01,500.0,0.005,450.0,700.0,
             (snapshot-timedelta(hours=1)).isoformat()),
        )
        db.execute(
            """INSERT INTO shadow_trades(strategy_id,symbol,entry,exit,qty,fees,pnl,reason,opened_at,closed_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            ("BNB_4H_ADX_TREND","BNB/USDT",500.0,510.0,0.1,0.101,0.899,"SIGNAL",
             (snapshot-timedelta(hours=2)).isoformat(),(snapshot-timedelta(hours=1)).isoformat()),
        )


class PaperSnapshotAdapterTests(unittest.TestCase):
    def test_read_only_snapshot_exports_all_six_accounts_as_insufficient(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "paper.sqlite3"
            store_path = root / "six-paper-daily.sqlite3"
            make_paper_db(db_path)
            before = hashlib.sha256(db_path.read_bytes()).hexdigest()
            result = capture_existing_paper_accounts(
                paper_db_path=db_path, daily_store_path=store_path,
                source_commit="a"*40, snapshot_at_utc="2026-12-02T12:00:00Z",
            )
            after = hashlib.sha256(db_path.read_bytes()).hexdigest()
            self.assertEqual(before, after)
            self.assertTrue(result["live_database_opened_read_only"])
            self.assertEqual(result["account_count"], 6)
            self.assertTrue(all(x["status"] == "INSUFFICIENT_EVIDENCE" for x in result["records"]))
            self.assertEqual(result["daily_store_integrity"], "ok")
            self.assertTrue(any(x["strategy_id"] == "BNB_4H_KELTNER_ADX" for x in result["records"]))

    def test_identical_snapshot_retry_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "paper.sqlite3"
            make_paper_db(db_path)
            args = dict(
                paper_db_path=db_path, daily_store_path=root/"six-paper.sqlite3",
                source_commit="a"*40, snapshot_at_utc="2026-12-02T12:00:00Z",
            )
            first = capture_existing_paper_accounts(**args)
            second = capture_existing_paper_accounts(**args)
            self.assertTrue(all(x["store_disposition"] == "APPENDED" for x in first["records"]))
            self.assertTrue(all(x["store_disposition"] == "UNCHANGED" for x in second["records"]))

    def test_stale_mark_fails_closed_without_writing_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "paper.sqlite3"
            make_paper_db(db_path, mark_at=datetime(2026,12,2,11,0,tzinfo=timezone.utc))
            with self.assertRaisesRegex(ValueError, "stale Paper mark"):
                capture_existing_paper_accounts(
                    paper_db_path=db_path, daily_store_path=root/"six-paper.sqlite3",
                    source_commit="a"*40, snapshot_at_utc="2026-12-02T12:00:00Z",
                )
            if (root/"six-paper.sqlite3").exists():
                with sqlite3.connect(root/"six-paper.sqlite3") as db:
                    count = db.execute("SELECT COUNT(*) FROM daily_records").fetchone()[0]
                self.assertEqual(count, 0)

    def test_baseline_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "paper.sqlite3"
            make_paper_db(db_path, baseline_id="wrong-baseline")
            with self.assertRaisesRegex(ValueError, "baseline_id mismatch"):
                capture_existing_paper_accounts(
                    paper_db_path=db_path, daily_store_path=root/"six-paper.sqlite3",
                    source_commit="a"*40, snapshot_at_utc="2026-12-02T12:00:00Z",
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
