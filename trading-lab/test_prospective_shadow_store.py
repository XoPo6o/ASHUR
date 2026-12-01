import sqlite3
import tempfile
import unittest
from pathlib import Path

from prospective_shadow_store import ProspectiveShadowStore
from test_prospective_record_validator import sample


REGISTRY = "ASHUR-PROFIT-ENGINEERING-2026-12-01"
BASELINE = "ashur-paper-30d-2026-11-25-v2"


class ProspectiveShadowStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "forward-shadow.sqlite3"
        self.store = ProspectiveShadowStore(
            self.path, registry_id=REGISTRY, baseline_id=BASELINE, cohort="research-only"
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_append_and_read_record_with_hash_verification(self):
        record = sample()
        digest = self.store.append(record)
        self.assertEqual(len(digest), 64)
        self.assertEqual(self.store.get(record["candidate_id"], record["utc_date"]), record)

    def test_duplicate_candidate_day_is_rejected(self):
        record = sample()
        self.store.append(record)
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.store.append(record)

    def test_registry_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "registry_id"):
            self.store.append(sample(registry_id="OTHER-REGISTRY"))

    def test_record_baseline_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "baseline_id"):
            self.store.append(sample(baseline_id="other-baseline"))

    def test_store_identity_cannot_be_reused_for_another_baseline(self):
        with self.assertRaisesRegex(ValueError, "identity mismatch"):
            ProspectiveShadowStore(
                self.path, registry_id=REGISTRY, baseline_id="different-baseline", cohort="research-only"
            )

    def test_records_are_append_only(self):
        record = sample()
        self.store.append(record)
        with sqlite3.connect(self.path) as conn:
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                conn.execute(
                    "UPDATE daily_records SET record_json='{}' WHERE candidate_id=?",
                    (record["candidate_id"],),
                )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                conn.execute(
                    "DELETE FROM daily_records WHERE candidate_id=?",
                    (record["candidate_id"],),
                )

    def test_audit_detects_missing_candidate_day(self):
        record = sample()
        self.store.append(record)
        result = self.store.audit(
            expected_candidate_ids=[record["candidate_id"], "OTHER"],
            expected_utc_dates=["2026-12-01"],
        )
        self.assertFalse(result["valid"])
        self.assertEqual(result["missing_records"], [("OTHER", "2026-12-01")])

    def test_audit_integrity_accepts_valid_records(self):
        self.store.append(sample())
        result = self.store.audit_integrity()
        self.assertTrue(result["valid"])
        self.assertEqual(result["record_count"], 1)
        self.assertEqual(result["errors"], [])

    def test_audit_integrity_rejects_record_hash_tampering(self):
        record = sample()
        self.store.append(record)
        with sqlite3.connect(self.path) as conn:
            conn.execute("DROP TRIGGER daily_records_no_update")
            conn.execute(
                "UPDATE daily_records SET record_json=? WHERE candidate_id=?",
                ('{"tampered":true}', record["candidate_id"]),
            )
        result = self.store.audit_integrity()
        self.assertFalse(result["valid"])
        self.assertIn("record hash mismatch", result["errors"][0])

    def test_audit_integrity_rejects_invalid_record_even_with_recomputed_hash(self):
        import hashlib
        import json
        record = sample()
        self.store.append(record)
        changed = dict(record)
        changed["net_pnl_usdt"] = 999.0
        raw = json.dumps(changed, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        with sqlite3.connect(self.path) as conn:
            conn.execute("DROP TRIGGER daily_records_no_update")
            conn.execute(
                "UPDATE daily_records SET record_json=?, record_sha256=? WHERE candidate_id=?",
                (raw, digest, record["candidate_id"]),
            )
        result = self.store.audit_integrity()
        self.assertFalse(result["valid"])
        self.assertTrue(any("invalid stored record" in error for error in result["errors"]))

    def test_sqlite_integrity_check(self):
        self.store.append(sample())
        self.assertEqual(self.store.integrity_check(), "ok")


if __name__ == "__main__":
    unittest.main(verbosity=2)
