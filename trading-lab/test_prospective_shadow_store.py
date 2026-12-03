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

    def test_sqlite_integrity_check(self):
        self.store.append(sample())
        self.assertEqual(self.store.integrity_check(), "ok")

    def test_observation_start_and_source_commit_are_immutable_experiment_identity(self):
        start = "2026-12-03T00:00:00Z"
        source = "a" * 40
        pinned_path = Path(self.temp.name) / "pinned-experiment.sqlite3"
        pinned = ProspectiveShadowStore(
            pinned_path, registry_id=REGISTRY, baseline_id=BASELINE, cohort="research-only",
            observation_start_utc=start, source_commit=source,
        )
        with sqlite3.connect(pinned_path) as conn:
            metadata = dict(conn.execute("SELECT key,value FROM store_metadata"))
        self.assertEqual(metadata["observation_start_utc"], start)
        self.assertEqual(metadata["source_commit"], source)
        # Same experiment can reopen, but neither the clock nor source revision can be rewritten.
        ProspectiveShadowStore(
            pinned_path, registry_id=REGISTRY, baseline_id=BASELINE, cohort="research-only",
            observation_start_utc=start, source_commit=source,
        )
        with self.assertRaisesRegex(ValueError, "identity mismatch"):
            ProspectiveShadowStore(
                pinned_path, registry_id=REGISTRY, baseline_id=BASELINE, cohort="research-only",
                observation_start_utc="2026-12-02T00:00:00Z", source_commit=source,
            )
        with self.assertRaisesRegex(ValueError, "identity mismatch"):
            ProspectiveShadowStore(
                pinned_path, registry_id=REGISTRY, baseline_id=BASELINE, cohort="research-only",
                observation_start_utc=start, source_commit="b" * 40,
            )

    def test_experiment_metadata_requires_both_fields_and_valid_utc_midnight(self):
        invalid_path = Path(self.temp.name) / "invalid-experiment.sqlite3"
        with self.assertRaisesRegex(ValueError, "must be supplied together"):
            ProspectiveShadowStore(
                invalid_path, registry_id=REGISTRY, baseline_id=BASELINE, cohort="research-only",
                observation_start_utc="2026-12-03T00:00:00Z",
            )
        with self.assertRaisesRegex(ValueError, "UTC midnight"):
            ProspectiveShadowStore(
                invalid_path, registry_id=REGISTRY, baseline_id=BASELINE, cohort="research-only",
                observation_start_utc="2026-12-03T00:01:00Z", source_commit="a" * 40,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
