import tempfile
from datetime import date
import unittest
from pathlib import Path
from unittest.mock import Mock

from prospective_orchestrator import (
    EXPECTED_CANDIDATE_COUNT, TIMEFRAMES, audit_stores_before_replay,
    completed_trades_before_utc_day, parse_utc_midnight, persist_record,
    validate_source_revision,
)
from prospective_candidate_engine import CANDIDATES
from prospective_market_capture import SYMBOLS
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

    def test_store_preflight_rejects_corrupt_capture_before_replay(self):
        capture, shadow, trades = Mock(), Mock(), Mock()
        capture.audit.return_value = {"valid": False}
        trades.audit.return_value = {"valid": True}
        shadow.audit_integrity.return_value = {"valid": True}
        with self.assertRaisesRegex(RuntimeError, "market-capture preflight"):
            audit_stores_before_replay(capture, shadow, trades)
        trades.audit.assert_called_once()
        shadow.audit_integrity.assert_called_once()

    def test_store_preflight_rejects_corrupt_trade_journal(self):
        capture, shadow, trades = Mock(), Mock(), Mock()
        capture.audit.return_value = {"valid": True}
        trades.audit.return_value = {"valid": False}
        shadow.integrity_check.return_value = "ok"
        with self.assertRaisesRegex(RuntimeError, "simulated-trade preflight"):
            audit_stores_before_replay(capture, shadow, trades)

    def test_store_preflight_rejects_corrupt_shadow_database(self):
        capture, shadow, trades = Mock(), Mock(), Mock()
        capture.audit.return_value = {"valid": True}
        trades.audit.return_value = {"valid": True}
        shadow.audit_integrity.return_value = {"valid": False, "errors": ["record hash mismatch"]}
        with self.assertRaisesRegex(RuntimeError, "prospective-shadow preflight"):
            audit_stores_before_replay(capture, shadow, trades)

    def test_current_utc_day_trades_are_not_persisted_as_closed_evidence(self):
        trades = [
            {"exit_at": "2026-12-01T23:59:59+00:00", "candidate_id": "old"},
            {"exit_at": "2026-12-02T00:00:00+00:00", "candidate_id": "today"},
            {"exit_at": "2026-12-02T11:30:00Z", "candidate_id": "today-later"},
        ]
        completed = completed_trades_before_utc_day(trades, date(2026, 12, 2))
        self.assertEqual([trade["candidate_id"] for trade in completed], ["old"])

    def test_trade_journal_rejects_naive_or_non_utc_exit_timestamp(self):
        for stamp in ("2026-12-01T23:59:59", "2026-12-02T01:00:00+01:00"):
            with self.subTest(stamp=stamp):
                with self.assertRaisesRegex(ValueError, "timezone-aware UTC"):
                    completed_trades_before_utc_day(
                        [{"exit_at": stamp}], __import__("datetime").date(2026, 12, 2)
                    )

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

    def test_source_commit_must_match_running_revision(self):
        expected = "a" * 40
        self.assertEqual(validate_source_revision(expected, expected_source_commit=expected), expected)
        with self.assertRaisesRegex(ValueError, "does not match"):
            validate_source_revision("b" * 40, expected_source_commit=expected)
        with self.assertRaisesRegex(ValueError, "full lowercase"):
            validate_source_revision("NOT-A-SHA", expected_source_commit=expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
