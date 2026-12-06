import sqlite3
import unittest
from datetime import datetime, timezone
from pathlib import Path
import tempfile

from publish_wall_snapshot import build_snapshot, update_history


class WallSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = sqlite3.connect(str(Path(self.temp.name) / "test.db"))
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE shadow_accounts(strategy_id TEXT PRIMARY KEY);
            CREATE TABLE shadow_positions(
                strategy_id TEXT,symbol TEXT,qty REAL,entry REAL,entry_fee REAL,stop REAL,target REAL,opened_at TEXT);
            CREATE TABLE shadow_trades(
                id INTEGER PRIMARY KEY,strategy_id TEXT,symbol TEXT,entry REAL,exit REAL,
                qty REAL,fees REAL,pnl REAL,reason TEXT,opened_at TEXT,closed_at TEXT);
            CREATE TABLE shadow_events(
                id INTEGER PRIMARY KEY,created_at TEXT,strategy_id TEXT,event TEXT,details TEXT);
            CREATE TABLE shadow_marks(strategy_id TEXT,price REAL,updated_at TEXT);
        """)
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.iso = self.now.isoformat()
        self.ids = ["S1", "S2", "S3", "S4", "S5", "S6"]
        self.status = {
            "updated_at": self.iso,
            "mode": "PAPER_ONLY",
            "experiment": {"baseline_id": "test-baseline"},
            "worker_health": {
                "all_strategies_ok": True, "successful_strategies": 6, "error_count": 0,
                "all_protections_ok": True, "protection_degraded_positions": 0,
                "protection_degraded_strategies": 0,
            },
            "signal_diagnostics": {"windows": {"24h": {"by_strategy": {}}}},
            "accounts": [{
                "strategy_id": sid, "symbol": "BNB/USDT",
                "net_pnl": 0.8 if sid == "S1" else 0.0,
                "realized_pnl": 0.8 if sid == "S1" else 0.0,
                "unrealized_pnl": 0.0,
                "equity": 1000.8 if sid == "S1" else 1000.0,
                "return_pct": 0.08 if sid == "S1" else 0.0, "starting_cash": 1000.0,
                "trades": 1 if sid == "S1" else 0,
                "fees": 0.2 if sid == "S1" else 0.0, "last_price": 100.0,
                "last_price_at": self.iso, "grade": "TEST",
            } for sid in self.ids],
        }
        self.db.execute(
            """INSERT INTO shadow_trades
               VALUES(1,'S1','BNB/USDT',100,101,1,0.2,0.8,'SIGNAL',?,?)""",
            (self.iso, self.iso),
        )
        self.db.execute(
            """INSERT INTO shadow_positions
               VALUES('S2','BNB/USDT',1,100,0.1,95,110,?)""",
            (self.iso,),
        )
        self.db.execute(
            """INSERT INTO shadow_events VALUES(1,?,'S1','CLOSE','net_pnl=0.8')""",
            (self.iso,),
        )
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_build_snapshot_preserves_telemetry_and_financial_ledger(self):
        snapshot = build_snapshot(
            self.status, {"attributes": {"current_state": "running"}},
            self.db, generated_at=self.now,
        )
        self.assertEqual(snapshot["mode"], "PAPER_ONLY")
        self.assertEqual(len(snapshot["accounts"]), 6)
        self.assertEqual(snapshot["signal_diagnostics"], self.status["signal_diagnostics"])
        self.assertEqual(snapshot["open_positions"][0]["strategy_id"], "S2")
        self.assertEqual(snapshot["ledger"]["total_closed_trades"], 1)
        self.assertEqual(snapshot["ledger"]["total_events"], 1)
        stats = snapshot["trade_stats"][0]
        self.assertEqual(stats["closed_trades"], 1)
        self.assertEqual(stats["wins"], 1)
        self.assertAlmostEqual(stats["fees"], 0.2)
        self.assertAlmostEqual(stats["positive_net_pnl"], 0.8)
        self.assertIsNone(stats["net_profit_factor"])

    def test_recent_events_include_raw_signal_and_news_gate_outcomes(self):
        for event_name in ("RAW_ENTRY_SIGNAL", "NEWS_GATE_PASS", "NEWS_GATE_VETO"):
            self.db.execute(
                "INSERT INTO shadow_events(created_at,strategy_id,event,details) VALUES(?,?,?,?)",
                (self.iso, "S1", event_name, "candle=1700000000000"),
            )
        self.db.commit()
        snapshot = build_snapshot(
            self.status, {"attributes": {"current_state": "running"}},
            self.db, generated_at=self.now,
        )
        recent_names = {event["event"] for event in snapshot["recent_events"]}
        self.assertTrue({"RAW_ENTRY_SIGNAL", "NEWS_GATE_PASS", "NEWS_GATE_VETO"}.issubset(recent_names))

    def test_rejects_stale_or_non_paper_status(self):
        stale = dict(self.status)
        stale["updated_at"] = "2020-01-01T00:00:00+00:00"
        with self.assertRaisesRegex(ValueError, "stale"):
            build_snapshot(stale, {}, self.db, generated_at=self.now)
        live = dict(self.status)
        live["mode"] = "LIVE"
        with self.assertRaisesRegex(ValueError, "PAPER_ONLY"):
            build_snapshot(live, {}, self.db, generated_at=self.now)

    def test_rejects_future_heartbeat(self):
        future = dict(self.status)
        future["updated_at"] = (self.now.replace(year=self.now.year + 1)).isoformat()
        with self.assertRaisesRegex(ValueError, "future"):
            build_snapshot(
                future, {"attributes": {"current_state": "running"}},
                self.db, generated_at=self.now,
            )

    def test_rejects_degraded_worker_or_protection_health(self):
        degraded = dict(self.status)
        degraded["worker_health"] = dict(self.status["worker_health"])
        degraded["worker_health"]["error_count"] = 1
        with self.assertRaisesRegex(ValueError, "strategy health is degraded"):
            build_snapshot(
                degraded, {"attributes": {"current_state": "running"}},
                self.db, generated_at=self.now,
            )
        unprotected = dict(self.status)
        unprotected["worker_health"] = dict(self.status["worker_health"])
        unprotected["worker_health"]["all_protections_ok"] = False
        with self.assertRaisesRegex(ValueError, "protection health is degraded"):
            build_snapshot(
                unprotected, {"attributes": {"current_state": "running"}},
                self.db, generated_at=self.now,
            )

    def test_rejects_fee_ledger_mismatch(self):
        bad = dict(self.status)
        bad["accounts"] = [dict(account) for account in self.status["accounts"]]
        bad["accounts"][0]["fees"] = 0.5
        with self.assertRaisesRegex(ValueError, "Fee ledger mismatch"):
            build_snapshot(
                bad, {"attributes": {"current_state": "running"}},
                self.db, generated_at=self.now,
            )

    def test_history_deduplicates_same_source_snapshot(self):
        snapshot = build_snapshot(
            self.status, {"attributes": {"current_state": "running"}},
            self.db, generated_at=self.now,
        )
        first = update_history({"points": []}, snapshot)
        second = update_history(first, snapshot)
        self.assertEqual(len(first["points"]), 1)
        self.assertEqual(len(second["points"]), 1)
        self.assertEqual(second["points"][0]["closed_trades"], 1)


if __name__ == "__main__":
    unittest.main()
