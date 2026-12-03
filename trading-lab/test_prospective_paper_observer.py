import base64
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from prospective_paper_observer import (
    PaperObserverStore, normalize_status, canonical_json,
    BASELINE_ID, REGISTRY_ID, audit_shadow_database, decode_sqlite_response,
    fetch_runtime_database, extract_signed_download_url,
)


def status_payload():
    accounts = []
    strategy_ids = [
        "BNB_15M_EMA_TREND",
        "BNB_1H_DONCHIAN_ADX25",
        "BNB_4H_ADX_TREND",
        "BNB_4H_KELTNER_ADX",
        "SOL_4H_DONCHIAN_VOL",
        "BNB_1D_DONCHIAN55",
    ]
    for index, strategy_id in enumerate(strategy_ids):
        accounts.append({
            "strategy_id": strategy_id,
            "starting_cash": 10000.0,
            "cash": 10001.0,
            "equity": 10001.0,
            "net_pnl": 1.0,
            "realized_pnl": 1.0,
            "unrealized_pnl": 0.0,
            "trades": 1,
            "fees": 0.2,
            "last_price": 100.0,
            "position": None,
            "protection_status": "OK",
            "recent_trades_30d": [{
                "id": index + 1,
                "entry": 100.0,
                "exit": 101.0,
                "qty": 1.0,
                "net_pnl": 1.0,
                "fees": 0.2,
                "reason": "SIGNAL",
                "opened_at": "2026-11-30T01:00:00Z",
                "closed_at": "2026-11-30T02:00:00Z",
            }],
        })
    return {
        "mode": "PAPER_ONLY",
        "updated_at": "2026-12-01T09:00:00Z",
        "experiment": {"baseline_id": BASELINE_ID},
        "worker_health": {"all_strategies_ok": True, "error_count": 0},
        "accounts": accounts,
    }


class ProspectivePaperObserverTests(unittest.TestCase):
    def test_normalizes_exactly_six_paper_accounts(self):
        snapshots, trades, health = normalize_status(
            status_payload(), captured_at_utc="2026-12-01T09:05:00Z"
        )
        self.assertEqual(len(snapshots), 6)
        self.assertEqual(len(trades), 6)
        self.assertEqual(health["account_count"], 6)
        self.assertEqual(snapshots[0]["registry_id"], REGISTRY_ID)

    def test_rejects_wrong_mode_baseline_or_account_count(self):
        payload = status_payload()
        payload["mode"] = "LIVE"
        with self.assertRaisesRegex(ValueError, "non-PAPER_ONLY"):
            normalize_status(payload, captured_at_utc="2026-12-01T09:05:00Z")
        payload = status_payload()
        payload["experiment"]["baseline_id"] = "wrong"
        with self.assertRaisesRegex(ValueError, "baseline ID"):
            normalize_status(payload, captured_at_utc="2026-12-01T09:05:00Z")
        payload = status_payload()
        payload["accounts"].pop()
        with self.assertRaisesRegex(ValueError, "exactly six"):
            normalize_status(payload, captured_at_utc="2026-12-01T09:05:00Z")


    def test_rejects_unknown_strategy_identity_even_when_count_is_six(self):
        payload = status_payload()
        payload["accounts"][0]["strategy_id"] = "UNKNOWN_STRATEGY"
        with self.assertRaisesRegex(ValueError, "strategy identity set mismatch"):
            normalize_status(payload, captured_at_utc="2026-12-01T09:05:00Z")

    def test_rejects_stale_or_future_worker_heartbeat(self):
        payload = status_payload()
        with self.assertRaisesRegex(ValueError, "heartbeat is stale"):
            normalize_status(payload, captured_at_utc="2026-12-01T09:16:00Z")
        payload = status_payload()
        payload["updated_at"] = "2026-12-01T09:06:01Z"
        with self.assertRaisesRegex(ValueError, "unexpectedly in the future"):
            normalize_status(payload, captured_at_utc="2026-12-01T09:05:00Z")

    def test_rejects_non_finite_or_boolean_financial_fields(self):
        payload = status_payload()
        payload["accounts"][0]["equity"] = float("nan")
        with self.assertRaisesRegex(ValueError, "equity must be finite"):
            normalize_status(payload, captured_at_utc="2026-12-01T09:05:00Z")
        payload = status_payload()
        payload["accounts"][0]["fees"] = True
        with self.assertRaisesRegex(ValueError, "fees must be numeric, not boolean"):
            normalize_status(payload, captured_at_utc="2026-12-01T09:05:00Z")

    def test_rejects_invalid_trade_count_and_worker_error_count_types(self):
        payload = status_payload()
        payload["accounts"][0]["trades"] = True
        with self.assertRaisesRegex(ValueError, "non-negative integer"):
            normalize_status(payload, captured_at_utc="2026-12-01T09:05:00Z")
        payload = status_payload()
        payload["worker_health"]["error_count"] = False
        with self.assertRaisesRegex(ValueError, "worker health is not clean"):
            normalize_status(payload, captured_at_utc="2026-12-01T09:05:00Z")

    def test_rejects_degraded_worker_health(self):
        payload = status_payload()
        payload["worker_health"]["error_count"] = 1
        with self.assertRaisesRegex(ValueError, "worker health is not clean"):
            normalize_status(payload, captured_at_utc="2026-12-01T09:05:00Z")

    def test_observer_store_is_retry_safe_and_append_only(self):
        snapshots, trades, _ = normalize_status(
            status_payload(), captured_at_utc="2026-12-01T09:05:00Z"
        )
        with tempfile.TemporaryDirectory() as temp:
            store = PaperObserverStore(Path(temp) / "paper-observer.sqlite3")
            first = store.append(snapshots, trades)
            later_snapshots, later_trades, _ = normalize_status(
                status_payload(), captured_at_utc="2026-12-01T09:15:00Z"
            )
            second = store.append(later_snapshots, later_trades)
            self.assertEqual(first["snapshots_inserted"], 6)
            self.assertEqual(first["trades_inserted"], 6)
            self.assertEqual(second["snapshots_unchanged_retries"], 6)
            self.assertEqual(second["trades_unchanged_retries"], 6)
            self.assertTrue(store.audit()["valid"])

    def test_read_only_sqlite_trade_count_reconciliation(self):
        payload = status_payload()
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "shadow.db"
            with sqlite3.connect(db_path) as db:
                db.execute("CREATE TABLE ashur_meta(key TEXT PRIMARY KEY,value TEXT)")
                db.execute("INSERT INTO ashur_meta VALUES('paper_baseline_id',?)", (BASELINE_ID,))
                db.execute("""CREATE TABLE shadow_trades(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,strategy_id TEXT NOT NULL,symbol TEXT NOT NULL,
                    entry REAL NOT NULL,exit REAL NOT NULL,qty REAL NOT NULL,fees REAL NOT NULL,
                    pnl REAL NOT NULL,reason TEXT NOT NULL,opened_at TEXT NOT NULL,closed_at TEXT NOT NULL)""")
                for account in payload["accounts"]:
                    trade = account["recent_trades_30d"][0]
                    db.execute("""INSERT INTO shadow_trades
                        (id,strategy_id,symbol,entry,exit,qty,fees,pnl,reason,opened_at,closed_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                        (trade["id"],account["strategy_id"],"BNBUSDT",trade["entry"],trade["exit"],
                         1.0,trade["fees"],trade["net_pnl"],trade["reason"],trade["opened_at"],trade["closed_at"]))
            raw = db_path.read_bytes()
            encoded = json.dumps({"content": base64.b64encode(raw).decode(), "encoding": "base64"}).encode()
            self.assertEqual(decode_sqlite_response(encoded), raw)
            result = audit_shadow_database(raw, payload["accounts"])
            self.assertTrue(result["valid"])
            self.assertEqual(result["account_trade_count"], result["sqlite_trade_count"])


    def test_sqlite_reconciliation_rejects_orphan_strategy_trades(self):
        payload = status_payload()
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "shadow.db"
            with sqlite3.connect(db_path) as db:
                db.execute("CREATE TABLE ashur_meta(key TEXT PRIMARY KEY,value TEXT)")
                db.execute("INSERT INTO ashur_meta VALUES('paper_baseline_id',?)", (BASELINE_ID,))
                db.execute("""CREATE TABLE shadow_trades(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,strategy_id TEXT NOT NULL,symbol TEXT NOT NULL,
                    entry REAL NOT NULL,exit REAL NOT NULL,qty REAL NOT NULL,fees REAL NOT NULL,
                    pnl REAL NOT NULL,reason TEXT NOT NULL,opened_at TEXT NOT NULL,closed_at TEXT NOT NULL)""")
                for account in payload["accounts"]:
                    t = account["recent_trades_30d"][0]
                    db.execute("INSERT INTO shadow_trades VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (t["id"],account["strategy_id"],"BNBUSDT",100.0,101.0,1.0,0.2,1.0,
                         "SIGNAL",t["opened_at"],t["closed_at"]))
                db.execute("""INSERT INTO shadow_trades
                    (strategy_id,symbol,entry,exit,qty,fees,pnl,reason,opened_at,closed_at)
                    VALUES('UNEXPECTED_STRATEGY','BNBUSDT',100,101,1,.2,1,'SIGNAL','2026-11-30T01:00:00Z','2026-11-30T02:00:00Z')""")
            result = audit_shadow_database(db_path.read_bytes(), payload["accounts"])
            self.assertFalse(result["valid"])
            self.assertIn("UNEXPECTED_STRATEGY", result["financial_mismatches"])
            self.assertEqual(
                result["financial_mismatches"]["UNEXPECTED_STRATEGY"]["reason"],
                "unexpected_strategy_in_sqlite",
            )

    def test_sqlite_reconciliation_fails_on_trade_count_mismatch(self):
        payload = status_payload()
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "shadow.db"
            with sqlite3.connect(db_path) as db:
                db.execute("CREATE TABLE ashur_meta(key TEXT PRIMARY KEY,value TEXT)")
                db.execute("INSERT INTO ashur_meta VALUES('paper_baseline_id',?)", (BASELINE_ID,))
                db.execute("""CREATE TABLE shadow_trades(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,strategy_id TEXT NOT NULL,symbol TEXT NOT NULL,
                    entry REAL NOT NULL,exit REAL NOT NULL,qty REAL NOT NULL,fees REAL NOT NULL,
                    pnl REAL NOT NULL,reason TEXT NOT NULL,opened_at TEXT NOT NULL,closed_at TEXT NOT NULL)""")
            result = audit_shadow_database(db_path.read_bytes(), payload["accounts"])
            self.assertFalse(result["valid"])
            self.assertEqual(len(result["financial_mismatches"]), 6)

    def test_observer_audit_rejects_metadata_tampering(self):
        snapshots, trades, _ = normalize_status(
            status_payload(), captured_at_utc="2026-12-01T09:05:00Z"
        )
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "observer.sqlite3"
            store = PaperObserverStore(path)
            store.append(snapshots, trades)
            with sqlite3.connect(path) as db:
                db.execute("DROP TRIGGER metadata_no_update")
                db.execute("UPDATE metadata SET value='wrong' WHERE key='baseline_id'")
            self.assertFalse(store.audit()["valid"])
            self.assertFalse(store.audit()["metadata_valid"])

    def test_observer_audit_rejects_rehashed_wrong_identity(self):
        snapshots, trades, _ = normalize_status(
            status_payload(), captured_at_utc="2026-12-01T09:05:00Z"
        )
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "observer.sqlite3"
            store = PaperObserverStore(path)
            store.append(snapshots, trades)
            changed = dict(snapshots[0])
            changed["baseline_id"] = "wrong-baseline"
            raw = canonical_json(changed)
            digest = hashlib.sha256(raw.encode()).hexdigest()
            with sqlite3.connect(path) as db:
                db.execute("DROP TRIGGER account_snapshots_no_update")
                db.execute(
                    "UPDATE account_snapshots SET snapshot_json=?,snapshot_sha256=? WHERE strategy_id=?",
                    (raw, digest, snapshots[0]["strategy_id"]),
                )
            result = store.audit()
            self.assertFalse(result["valid"])
            self.assertTrue(result["snapshot_errors"])

    def test_conflicting_trade_retry_fails_closed(self):
        snapshots, trades, _ = normalize_status(
            status_payload(), captured_at_utc="2026-12-01T09:05:00Z"
        )
        with tempfile.TemporaryDirectory() as temp:
            store = PaperObserverStore(Path(temp) / "paper-observer.sqlite3")
            store.append(snapshots, trades)
            changed = dict(trades[0])
            changed["net_pnl"] = 99.0
            with self.assertRaisesRegex(ValueError, "conflicting Paper trade"):
                store.append([], [changed])

    def test_financial_reconciliation_rejects_pnl_or_fee_mismatch(self):
        payload = status_payload()
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "shadow.db"
            with sqlite3.connect(db_path) as db:
                db.execute("CREATE TABLE ashur_meta(key TEXT PRIMARY KEY,value TEXT)")
                db.execute("INSERT INTO ashur_meta VALUES('paper_baseline_id',?)", (BASELINE_ID,))
                db.execute("""CREATE TABLE shadow_trades(
                    id INTEGER PRIMARY KEY,strategy_id TEXT,symbol TEXT,entry REAL,exit REAL,
                    qty REAL,fees REAL,pnl REAL,reason TEXT,opened_at TEXT,closed_at TEXT)""")
                for account in payload["accounts"]:
                    t = account["recent_trades_30d"][0]
                    db.execute("INSERT INTO shadow_trades VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (t["id"],account["strategy_id"],"BNBUSDT",100.0,101.0,1.0,0.2,1.0,
                         "SIGNAL",t["opened_at"],t["closed_at"]))
            payload["accounts"][0]["realized_pnl"] = 9.0
            payload["accounts"][0]["fees"] = 9.0
            result = audit_shadow_database(db_path.read_bytes(), payload["accounts"])
            self.assertFalse(result["valid"])
            self.assertIn("realized_pnl", result["financial_mismatches"]["BNB_15M_EMA_TREND"])
            self.assertIn("fees", result["financial_mismatches"]["BNB_15M_EMA_TREND"])

    def test_signed_download_url_must_be_https_and_present(self):
        self.assertEqual(
            extract_signed_download_url(b'{"attributes":{"url":"https://cdn.example.test/file?sig=abc"}}'),
            "https://cdn.example.test/file?sig=abc",
        )
        for raw in (b'{"attributes":{"url":"http://cdn.example.test/file"}}', b'{"attributes":{}}'):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    extract_signed_download_url(raw)

    def test_runtime_database_uses_signed_url_without_forwarding_api_token(self):
        sqlite_bytes = b"SQLite format 3\x00" + b"test"
        class Response:
            def __init__(self, payload): self.payload = payload
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return self.payload
        calls = []
        def opener(request, timeout=0):
            calls.append(request)
            if len(calls) == 1:
                return Response(b'{"attributes":{"url":"https://cdn.example.test/file?sig=abc"}}')
            return Response(sqlite_bytes)
        result = fetch_runtime_database("secret-token", "server-1", opener=opener)
        self.assertEqual(result, sqlite_bytes)
        self.assertIn("/files/download?", calls[0].full_url)
        self.assertEqual(calls[0].get_header("Authorization"), "Bearer secret-token")
        self.assertEqual(calls[1].full_url, "https://cdn.example.test/file?sig=abc")
        self.assertIsNone(calls[1].get_header("Authorization"))

    def test_runtime_database_propagates_download_api_failure(self):
        def opener(request, timeout=0):
            raise OSError("API unavailable")
        with self.assertRaisesRegex(OSError, "API unavailable"):
            fetch_runtime_database("secret-token", "server-1", opener=opener)


if __name__ == "__main__":
    unittest.main(verbosity=2)
