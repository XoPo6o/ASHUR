"""Synthetic-database tests for the read-only news audit."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from news_audit import audit_database, connect_readonly


class ReadOnlyAuditTests(unittest.TestCase):
    def setUp(self):
        handle = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.path = Path(handle.name)
        handle.close()
        with sqlite3.connect(self.path) as connection:
            connection.executescript("""
                CREATE TABLE shadow_trades(
                    id INTEGER PRIMARY KEY, strategy_id TEXT, symbol TEXT,
                    entry REAL, exit REAL, qty REAL, fees REAL, pnl REAL,
                    reason TEXT, opened_at TEXT, closed_at TEXT
                );
                CREATE TABLE shadow_events(
                    id INTEGER PRIMARY KEY, created_at TEXT, strategy_id TEXT,
                    event TEXT, details TEXT
                );
                CREATE TABLE news_items(
                    id TEXT PRIMARY KEY, symbol TEXT, title TEXT, url TEXT,
                    source TEXT, published_at TEXT, fetched_at TEXT,
                    sentiment TEXT, sentiment_score REAL, risk_score REAL,
                    high_risk INTEGER
                );
                CREATE TABLE news_veto_outcomes(
                    id INTEGER PRIMARY KEY, strategy_id TEXT, symbol TEXT,
                    news_id TEXT, headline TEXT, source TEXT, vetoed_at TEXT,
                    entry_reference REAL, price_1h REAL, return_1h REAL,
                    price_4h REAL, return_4h REAL, price_24h REAL, return_24h REAL
                );
                CREATE TABLE news_collection_runs(
                    id INTEGER PRIMARY KEY, started_at TEXT, finished_at TEXT,
                    source_count INTEGER, fetched_count INTEGER, inserted_count INTEGER,
                    error_count INTEGER, errors_json TEXT
                );
                INSERT INTO shadow_trades VALUES
                    (1,'S1','BNB/USDT',100,101,1,0.2,0.8,'SIGNAL','2026-12-01T00:00:00Z','2026-12-01T01:00:00Z'),
                    (2,'S1','BNB/USDT',101,99,1,0.2,-2.4,'SIGNAL','2026-12-02T00:00:00Z','2026-12-02T01:00:00Z');
                INSERT INTO shadow_events VALUES
                    (1,'2026-12-01T00:00:00Z','S1','NEWS_VETO','candle=1; news_id=n1; title=bad news'),
                    (2,'2026-12-01T00:15:00Z','S1','NEWS_VETO','candle=2; news_id=n1; title=bad news'),
                    (3,'2026-12-01T00:30:00Z','S1','NEWS_VETO','candle=3; news_id=n2; title=other bad news');
                INSERT INTO news_items VALUES
                    ('n1','BNB/USDT','Bad news','https://example.test/1','Example','2026-12-01','2026-12-01','bearish',-0.9,0.9,1);
                INSERT INTO news_veto_outcomes VALUES
                    (1,'S1','BNB/USDT','n1','Bad news','Example','2026-12-01T00:00:00Z',100,99,-0.01,NULL,NULL,NULL,NULL);
                INSERT INTO news_collection_runs VALUES
                    (1,'2026-12-01','2026-12-01',1,10,8,1,'[]');
            """)

    def tearDown(self):
        self.path.unlink(missing_ok=True)

    def test_reports_trades_and_keeps_veto_denominators_separate(self):
        report = audit_database(self.path)
        self.assertEqual(report["trades"]["closed_trades"], 2)
        self.assertAlmostEqual(report["trades"]["net_pnl"], -1.6)
        self.assertEqual(report["news"]["news_veto_events"], 3)
        self.assertEqual(report["news"]["unique_veto_strategy_headline_pairs"], 2)
        self.assertEqual(report["news"]["veto_pairs_missing_outcome"], 1)
        self.assertEqual(report["news"]["outcome_pairs_without_veto_event"], 0)
        self.assertEqual(report["news"]["veto_outcome_rows"], 1)
        self.assertEqual(report["news"]["measured_1h"], 1)
        self.assertEqual(report["news"]["measured_4h"], 0)
        self.assertEqual(report["news"]["unmatched_news_rows"], 0)

    def test_connection_is_query_only(self):
        connection = connect_readonly(self.path)
        try:
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute("INSERT INTO shadow_events VALUES(3,'x','S1','X','x')")
        finally:
            connection.close()

    def test_missing_file_is_not_created(self):
        missing = self.path.with_name("does-not-exist.db")
        with self.assertRaises(FileNotFoundError):
            audit_database(missing)
        self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
