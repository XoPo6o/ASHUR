import tempfile
import unittest
from pathlib import Path

from prospective_orchestrator import (\n    EXPECTED_CANDIDATE_COUNT, TIMEFRAMES, parse_utc_midnight, persist_record,\n)\nfrom prospective_candidate_engine import CANDIDATES\nfrom prospective_market_capture import SYMBOLS
from prospective_shadow_store import ProspectiveShadowStore
from test_prospective_record_validator import sample


class ProspectiveOrchestratorTests(unittest.TestCase):
    def test_frozen_research_cohort_contains_exactly_48_candidates(self):
        self.assertEqual(len(CANDIDATES), 6)
        self.assertEqual(len(SYMBOLS), 4)
        self.assertEqual(len(TIMEFRAMES), 2)
        self.assertEqual(len(CANDIDATES) * len(SYMBOLS) * len(TIMEFRAMES),
                         EXPECTED_CANDIDATE_COUNT)
        self.assertEqual(EXPECTED_CANDIDATE_COUNT, 48)

    def test_observation_start_must_be_utc_midnight(self):
        self.assertEqual(
            parse_utc_midnight("2026-12-02T00:00:00Z").isoformat(),
            "2026-12-02T00:00:00+00:00",
        )
        with self.assertRaisesRegex(ValueError, "00:00:00 UTC"):
            parse_utc_midnight("2026-12-02T00:15:00Z")
        with self.assertRaisesRegex(ValueError, "timezone-aware UTC"):
            parse_utc_midnight("2026-12-02T00:00:00")

    def test_daily_record_retry_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            store = ProspectiveShadowStore(
                Path(temp) / "shadow.sqlite3",
                registry_id="ASHUR-PROFIT-ENGINEERING-2026-12-01",
                baseline_id="ashur-paper-30d-2026-11-25-v2",
                cohort="research-only",
            )
            record = sample()
            first = persist_record(store, record)
            second = persist_record(store, record)
            self.assertEqual(first, second)
            self.assertEqual(store.get(record["candidate_id"], record["utc_date"]), record)

    def test_conflicting_daily_retry_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            store = ProspectiveShadowStore(
                Path(temp) / "shadow.sqlite3",
                registry_id="ASHUR-PROFIT-ENGINEERING-2026-12-01",
                baseline_id="ashur-paper-30d-2026-11-25-v2",
                cohort="research-only",
            )
            record = sample()
            persist_record(store, record)
            changed = dict(record)
            changed["net_pnl_usdt"] = 1.0
            changed["ending_equity_usdt"] = changed["starting_equity_usdt"] + 1.0
            with self.assertRaisesRegex(ValueError, "record conflict"):
                persist_record(store, changed)


if __name__ == "__main__":
    unittest.main(verbosity=2)
