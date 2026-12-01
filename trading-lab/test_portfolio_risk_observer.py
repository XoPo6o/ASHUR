import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from portfolio_risk_observer import observe_database


class PortfolioRiskObserverTests(unittest.TestCase):
    def setUp(self):
        handle, self.path = tempfile.mkstemp(suffix=".sqlite3")
        import os
        os.close(handle)
        self.now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
        self.strategy_ids = [
            "BNB_15M_EMA_TREND",
            "BNB_1H_DONCHIAN_ADX25",
            "BNB_4H_ADX_TREND",
            "BNB_4H_KELTNER_ADX",
            "SOL_4H_DONCHIAN_VOL",
            "BNB_1D_DONCHIAN55",
        ]
        with sqlite3.connect(self.path) as conn:
            conn.executescript("""
                CREATE TABLE ashur_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE shadow_accounts(
                    strategy_id TEXT PRIMARY KEY, symbol TEXT NOT NULL,
                    cash REAL NOT NULL, starting_cash REAL NOT NULL
                );
                CREATE TABLE shadow_positions(
                    strategy_id TEXT PRIMARY KEY, symbol TEXT NOT NULL,
                    qty REAL NOT NULL, entry REAL NOT NULL,
                    entry_fee REAL NOT NULL, stop REAL NOT NULL
                );
                CREATE TABLE shadow_marks(
                    strategy_id TEXT PRIMARY KEY, price REAL NOT NULL,
                    updated_at TEXT NOT NULL
                );
                INSERT INTO ashur_meta VALUES
                    ('paper_baseline_id','ashur-paper-30d-2026-11-25-v2');
                INSERT INTO ashur_meta VALUES
                    ('paper_baseline_at','2026-11-25T00:00:00+00:00');
            """)
            for index, strategy_id in enumerate(self.strategy_ids):
                symbol = "SOL/USDT" if strategy_id == "SOL_4H_DONCHIAN_VOL" else "BNB/USDT"
                cash = 900.0 if index == 0 else 1000.0
                conn.execute(
                    "INSERT INTO shadow_accounts VALUES (?,?,?,?)",
                    (strategy_id, symbol, cash, 1000.0),
                )
                mark = 3000.0 if symbol == "SOL/USDT" else 101000.0
                conn.execute(
                    "INSERT INTO shadow_marks VALUES (?,?,?)",
                    (strategy_id, mark, "2026-12-01T11:59:00+00:00"),
                )
            conn.execute(
                "INSERT INTO shadow_positions VALUES (?,?,?,?,?,?)",
                (self.strategy_ids[0], "BNB/USDT", 0.001, 100000.0, 0.1, 95000.0),
            )

    def tearDown(self):
        Path(self.path).unlink(missing_ok=True)

    def test_returns_read_only_snapshot_and_preserves_baseline(self):
        with sqlite3.connect(self.path) as conn:
            before = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
            ).fetchone()[0]
            cash_before = conn.execute(
                "SELECT cash FROM shadow_accounts WHERE strategy_id=?",
                (self.strategy_ids[0],),
            ).fetchone()[0]

        result = observe_database(self.path, now=self.now)

        self.assertEqual(result["mode"], "READ_ONLY")
        self.assertEqual(result["baseline_id"], "ashur-paper-30d-2026-11-25-v2")
        self.assertTrue(result["snapshot"]["complete"])
        self.assertAlmostEqual(result["snapshot"]["cash"], 5900.0)
        self.assertEqual(result["historical_latches"]["status"], "NOT_EVALUATED")
        self.assertEqual(result["entry_authorization"], "NOT_PROVIDED")
        self.assertEqual(result["database_mutations"], 0)

        with sqlite3.connect(self.path) as conn:
            after = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
            ).fetchone()[0]
            cash_after = conn.execute(
                "SELECT cash FROM shadow_accounts WHERE strategy_id=?",
                (self.strategy_ids[0],),
            ).fetchone()[0]
        self.assertEqual(before, after)
        self.assertEqual(cash_before, cash_after)

    def test_latest_mark_is_selected_by_normalized_utc_time(self):
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                "UPDATE shadow_marks SET updated_at=? WHERE strategy_id=?",
                ("2026-12-01T13:55:00+02:00", self.strategy_ids[0]),
            )
            for strategy_id in self.strategy_ids[1:4] + self.strategy_ids[5:6]:
                conn.execute(
                    "UPDATE shadow_marks SET updated_at=? WHERE strategy_id=?",
                    ("2026-12-01T11:50:00+00:00", strategy_id),
                )
        result = observe_database(self.path, now=self.now)
        self.assertTrue(result["snapshot"]["complete"])
        self.assertAlmostEqual(
            result["snapshot"]["liquidation_value"],
            0.001 * 101000 * (1 - 0.0005) * (1 - 0.001),
        )

    def test_missing_one_strategy_mark_fails_closed_for_its_symbol(self):
        with sqlite3.connect(self.path) as conn:
            conn.execute("DELETE FROM shadow_marks WHERE strategy_id=?", (self.strategy_ids[0],))
        result = observe_database(self.path, now=self.now)
        self.assertFalse(result["snapshot"]["complete"])
        self.assertIn("BNB/USDT", result["snapshot"]["missing_or_stale_symbols"])
        self.assertIn(self.strategy_ids[0], result["mark_accounts_missing_or_stale"])

    def test_stale_mark_is_reported_and_not_used(self):
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                "UPDATE shadow_marks SET updated_at=? WHERE strategy_id=?",
                ("2026-12-01T11:00:00+00:00", self.strategy_ids[1]),
            )
        result = observe_database(self.path, now=self.now)
        self.assertFalse(result["snapshot"]["complete"])
        self.assertIn("BNB/USDT", result["snapshot"]["missing_or_stale_symbols"])
        self.assertIn(self.strategy_ids[1], result["mark_accounts_missing_or_stale"])

    def test_missing_strategy_account_refuses_partial_portfolio(self):
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                "DELETE FROM shadow_accounts WHERE strategy_id=?",
                (self.strategy_ids[0],),
            )
        with self.assertRaisesRegex(ValueError, "strategy identity set mismatch"):
            observe_database(self.path, now=self.now)

    def test_missing_baseline_refuses_snapshot(self):
        with sqlite3.connect(self.path) as conn:
            conn.execute("DELETE FROM ashur_meta WHERE key='paper_baseline_id'")
        with self.assertRaisesRegex(ValueError, "baseline ID mismatch"):
            observe_database(self.path, now=self.now)

    def test_naive_observer_timestamp_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            observe_database(self.path, now=datetime(2026, 12, 1, 12, 0))

    def test_negative_mark_age_limit_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "non-negative integer"):
            observe_database(self.path, now=self.now, max_mark_age_seconds=-1)

    def test_database_is_opened_read_only(self):
        result = observe_database(self.path, now=self.now)
        self.assertEqual(result["database_mutations"], 0)
        with sqlite3.connect(self.path) as conn:
            tables = {
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        self.assertNotIn("portfolio_risk_state", tables)


if __name__ == "__main__":
    unittest.main(verbosity=2)
