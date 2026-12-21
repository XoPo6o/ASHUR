import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone

from portfolio_risk import (
    calculate_portfolio_snapshot,
    evaluate_entry_risk,
    evaluate_latches,
    init_risk_state,
    update_persistent_latches,
)


class PortfolioRiskTests(unittest.TestCase):
    def test_equity_uses_cash_plus_net_liquidation_once(self):
        now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        snapshot = calculate_portfolio_snapshot(
            accounts=[{"strategy_id": "A", "symbol": "BTC/USDT", "cash": 900.0}],
            positions=[{
                "strategy_id": "A", "symbol": "BTC/USDT", "qty": 1.0,
                "entry": 100.0, "entry_fee": 0.1, "stop": 90.0,
            }],
            marks={"BTC/USDT": {"price": 110.0, "updated_at": now.isoformat()}},
            now=now,
        )
        expected_liquidation = 110.0 * (1 - 0.0005) * (1 - 0.001)
        self.assertTrue(snapshot["complete"])
        self.assertAlmostEqual(snapshot["liquidation_value"], expected_liquidation)
        self.assertAlmostEqual(snapshot["equity"], 900.0 + expected_liquidation)
        self.assertAlmostEqual(snapshot["open_risk"], 100.1 - 90.0 * (1 - 0.0005) * (1 - 0.001))

    def test_duplicate_accounts_are_rejected(self):
        now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "duplicate account strategy_id"):
            calculate_portfolio_snapshot(
                accounts=[
                    {"strategy_id": "A", "symbol": "BTC/USDT", "cash": 500.0},
                    {"strategy_id": "A", "symbol": "BTC/USDT", "cash": 500.0},
                ],
                positions=[],
                marks={"BTC/USDT": {"price": 90000, "updated_at": now.isoformat()}},
                now=now,
            )

    def test_orphan_or_mismatched_open_positions_are_rejected(self):
        now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        mark = {"price": 90000, "updated_at": now.isoformat()}
        account = [{"strategy_id": "A", "symbol": "BTC/USDT", "cash": 900.0}]
        base_position = {
            "strategy_id": "A", "symbol": "BTC/USDT", "qty": 0.01,
            "entry": 90000.0, "entry_fee": 0.1, "stop": 85000.0,
        }
        with self.assertRaisesRegex(ValueError, "unknown strategy_id"):
            calculate_portfolio_snapshot(
                accounts=account,
                positions=[{**base_position, "strategy_id": "UNKNOWN"}],
                marks={"BTC/USDT": mark},
                now=now,
            )
        with self.assertRaisesRegex(ValueError, "symbol mismatch"):
            calculate_portfolio_snapshot(
                accounts=account,
                positions=[{**base_position, "symbol": "ETH/USDT"}],
                marks={"BTC/USDT": mark, "ETH/USDT": mark},
                now=now,
            )
        with self.assertRaisesRegex(ValueError, "duplicate open position"):
            calculate_portfolio_snapshot(
                accounts=account,
                positions=[base_position, base_position],
                marks={"BTC/USDT": mark},
                now=now,
            )

    def test_first_initialization_requires_explicit_historical_baselines(self):
        conn = sqlite3.connect(":memory:")
        now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "requires explicit historical"):
            update_persistent_latches(conn, equity=5800, now=now)
        initialized = update_persistent_latches(
            conn, equity=5800, now=now,
            initial_peak_equity=6000,
            initial_daily_start_equity=6000,
        )
        self.assertEqual(initialized["peak_equity"], 6000)
        self.assertEqual(initialized["daily_start_equity"], 6000)
        self.assertTrue(initialized["daily_latched"])
        self.assertFalse(initialized["hard_latched"])
        conn.close()

    def test_risk_state_survives_reopen_and_does_not_touch_baseline(self):
        handle, path = tempfile.mkstemp(suffix=".sqlite")
        os.close(handle)
        try:
            first = sqlite3.connect(path)
            first.execute("CREATE TABLE paper_baseline (baseline_id TEXT PRIMARY KEY)")
            first.execute(
                "INSERT INTO paper_baseline (baseline_id) VALUES (?)",
                ("ashur-paper-30d-2026-11-25-v2",),
            )
            day_one = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
            update_persistent_latches(first, equity=6000, now=day_one, initial_peak_equity=6000, initial_daily_start_equity=6000)
            update_persistent_latches(first, equity=5500, now=day_one)
            first.commit()
            first.close()

            restarted = sqlite3.connect(path)
            init_risk_state(restarted)
            row = restarted.execute(
                "SELECT hard_latched, peak_equity FROM portfolio_risk_state WHERE singleton_id=1"
            ).fetchone()
            baseline = restarted.execute(
                "SELECT baseline_id FROM paper_baseline"
            ).fetchone()
            self.assertEqual(tuple(row), (1, 6000.0))
            self.assertEqual(tuple(baseline), ("ashur-paper-30d-2026-11-25-v2",))
            restarted.close()
        finally:
            os.unlink(path)

    def test_invalid_long_stop_is_rejected(self):
        now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "stop must be below entry"):
            calculate_portfolio_snapshot(
                accounts=[{"strategy_id": "A", "symbol": "BTC/USDT", "cash": 900.0}],
                positions=[{
                    "strategy_id": "A", "symbol": "BTC/USDT", "qty": 1.0,
                    "entry": 100.0, "entry_fee": 0.1, "stop": 101.0,
                }],
                marks={"BTC/USDT": {"price": 110.0, "updated_at": now.isoformat()}},
                now=now,
            )

    def test_stale_or_missing_symbol_mark_fails_closed(self):
        now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        snapshot = calculate_portfolio_snapshot(
            accounts=[
                {"strategy_id": "A", "symbol": "BTC/USDT", "cash": 1000.0},
                {"strategy_id": "B", "symbol": "ETH/USDT", "cash": 1000.0},
            ],
            positions=[],
            marks={"BTC/USDT": {"price": 90000, "updated_at": now.isoformat()}},
            now=now,
        )
        self.assertFalse(snapshot["complete"])
        self.assertEqual(snapshot["missing_or_stale_symbols"], ["ETH/USDT"])

    def test_daily_and_hard_latches_are_sticky_and_persist(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_risk_state(conn)
        day_one = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        first = update_persistent_latches(conn, equity=6000, now=day_one, initial_peak_equity=6000, initial_daily_start_equity=6000)
        self.assertFalse(first["would_block_new_entries"])

        daily = update_persistent_latches(conn, equity=5870, now=day_one)
        self.assertTrue(daily["daily_latched"])
        self.assertFalse(daily["hard_latched"])

        hard = update_persistent_latches(conn, equity=5500, now=day_one)
        self.assertTrue(hard["hard_latched"])
        self.assertIsNotNone(hard["hard_latch_at"])

        day_two = datetime(2026, 12, 1, 1, 0, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "UTC day rollover requires explicit"):
            update_persistent_latches(conn, equity=5900, now=day_two)
        recovered = update_persistent_latches(
            conn, equity=5900, now=day_two, new_day_start_equity=6000
        )
        self.assertFalse(recovered["daily_latched"])
        self.assertTrue(recovered["hard_latched"])
        self.assertEqual(recovered["daily_start_equity"], 6000)
        conn.close()

    def test_reconstructed_day_start_can_raise_high_watermark(self):
        conn = sqlite3.connect(":memory:")
        day_one = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        update_persistent_latches(
            conn, equity=6000, now=day_one,
            initial_peak_equity=6000, initial_daily_start_equity=6000,
        )
        day_two = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
        result = update_persistent_latches(
            conn, equity=6100, now=day_two, new_day_start_equity=6200,
        )
        self.assertEqual(result["peak_equity"], 6200)
        self.assertAlmostEqual(result["drawdown_pct"], (6200-6100)/6200*100)
        conn.close()

    def test_initial_day_start_is_included_in_high_watermark(self):
        conn = sqlite3.connect(":memory:")
        now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
        result = update_persistent_latches(
            conn, equity=6100, now=now,
            initial_peak_equity=6000, initial_daily_start_equity=6200,
        )
        self.assertEqual(result["peak_equity"], 6200)
        self.assertAlmostEqual(result["drawdown_pct"], (6200-6100)/6200*100)
        conn.close()

    def test_corrupt_persistent_latch_flags_fail_closed(self):
        conn = sqlite3.connect(":memory:")
        now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        update_persistent_latches(
            conn, equity=6000, now=now,
            initial_peak_equity=6000, initial_daily_start_equity=6000,
        )
        conn.execute("UPDATE portfolio_risk_state SET daily_latched=2")
        with self.assertRaisesRegex(ValueError, "stored latch flags"):
            update_persistent_latches(conn, equity=6000, now=now)
        conn.close()

    def test_persisted_risk_configuration_cannot_change_silently(self):
        conn = sqlite3.connect(":memory:")
        now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        update_persistent_latches(
            conn, equity=6000, now=now,
            initial_peak_equity=6000, initial_daily_start_equity=6000,
        )
        with self.assertRaisesRegex(ValueError, "persisted risk configuration changed"):
            update_persistent_latches(
                conn, equity=6000, now=now,
                limits={"daily_loss_pct": 5.0},
            )
        conn.close()

    def test_out_of_order_risk_state_timestamp_fails_closed(self):
        conn = sqlite3.connect(":memory:")
        later = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        earlier = datetime(2026, 11, 30, 11, 0, tzinfo=timezone.utc)
        update_persistent_latches(
            conn, equity=6000, now=later,
            initial_peak_equity=6000, initial_daily_start_equity=6000,
        )
        with self.assertRaisesRegex(ValueError, "ahead of the requested evaluation"):
            update_persistent_latches(conn, equity=6000, now=earlier)
        conn.close()

    def test_high_watermark_never_moves_down(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        update_persistent_latches(conn, equity=6000, now=now, initial_peak_equity=6000, initial_daily_start_equity=6000)
        lower = update_persistent_latches(conn, equity=5900, now=now)
        self.assertEqual(lower["peak_equity"], 6000)
        conn.close()

    def test_entry_risk_respects_total_symbol_and_incomplete_mark_caps(self):
        snapshot = {
            "complete": True,
            "equity": 1000.0,
            "open_risk": 10.0,
            "open_risk_by_symbol": {"BTC/USDT": 5.0, "SOL/USDT": 5.0},
        }
        allowed = evaluate_entry_risk(
            snapshot, symbol="ETH/USDT", proposed_stop_risk=4.0,
            limits={"max_open_risk_pct": 1.5, "max_symbol_risk_pct": 0.75},
        )
        self.assertTrue(allowed["allowed"])
        blocked_total = evaluate_entry_risk(
            snapshot, symbol="ETH/USDT", proposed_stop_risk=6.0,
            limits={"max_open_risk_pct": 1.5, "max_symbol_risk_pct": 0.75},
        )
        self.assertFalse(blocked_total["allowed"])
        self.assertIn("PORTFOLIO_OPEN_RISK_CAP", blocked_total["reason"])
        blocked_symbol = evaluate_entry_risk(
            snapshot, symbol="BTC/USDT", proposed_stop_risk=3.0,
            limits={"max_open_risk_pct": 2.0, "max_symbol_risk_pct": 0.75},
        )
        self.assertIn("SYMBOL_OPEN_RISK_CAP", blocked_symbol["reason"])
        incomplete = evaluate_entry_risk(
            {**snapshot, "complete": False}, symbol="BTC/USDT",
            proposed_stop_risk=1.0,
        )
        self.assertFalse(incomplete["allowed"])
        self.assertEqual(incomplete["reason"], "INCOMPLETE_OR_STALE_PORTFOLIO_MARKS")

    def test_entry_risk_rejects_inconsistent_total_and_symbol_risk(self):
        snapshot = {
            "complete": True,
            "equity": 1000.0,
            "open_risk": 10.0,
            "open_risk_by_symbol": {"BTC/USDT": 5.0},
        }
        with self.assertRaisesRegex(ValueError, "does not reconcile"):
            evaluate_entry_risk(
                snapshot, symbol="ETH/USDT", proposed_stop_risk=1.0,
            )

    def test_entry_risk_rejects_invalid_risk_in_any_symbol(self):
        snapshot = {
            "complete": True,
            "equity": 1000.0,
            "open_risk": 10.0,
            "open_risk_by_symbol": {"BTC/USDT": 5.0, "SOL/USDT": True},
        }
        with self.assertRaisesRegex(ValueError, "not boolean"):
            evaluate_entry_risk(
                snapshot, symbol="BTC/USDT", proposed_stop_risk=1.0,
            )


    def test_latch_thresholds_use_high_watermark_and_daily_start(self):
        result = evaluate_latches(
            equity=920,
            daily_start_equity=1000,
            peak_equity=1000,
            limits={"daily_loss_pct": 5, "max_drawdown_pct": 10},
        )
        self.assertEqual(result["daily_loss_pct"], 8)
        self.assertEqual(result["drawdown_pct"], 8)
        self.assertTrue(result["daily_latched"])
        self.assertFalse(result["hard_latched"])


    def test_invalid_risk_limits_fail_closed(self):
        snapshot = {
            "complete": True,
            "equity": 1000.0,
            "open_risk": 0.0,
            "open_risk_by_symbol": {},
        }
        with self.assertRaisesRegex(ValueError, "max_open_risk_pct"):
            evaluate_entry_risk(
                snapshot, symbol="BTC/USDT", proposed_stop_risk=1.0,
                limits={"max_open_risk_pct": float("nan")},
            )
        with self.assertRaisesRegex(ValueError, "max_drawdown_pct"):
            evaluate_latches(
                equity=900.0, daily_start_equity=1000.0, peak_equity=1000.0,
                limits={"max_drawdown_pct": 101.0},
            )

    def test_negative_entry_fee_is_rejected(self):
        now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "entry_fee must be finite and non-negative"):
            calculate_portfolio_snapshot(
                accounts=[{"strategy_id": "A", "symbol": "BTC/USDT", "cash": 900.0}],
                positions=[{
                    "strategy_id": "A", "symbol": "BTC/USDT", "qty": 1.0,
                    "entry": 100.0, "entry_fee": -0.1, "stop": 90.0,
                }],
                marks={"BTC/USDT": {"price": 110.0, "updated_at": now.isoformat()}},
                now=now,
            )


    def test_unknown_limit_keys_are_rejected(self):
        snapshot = {
            "complete": True,
            "equity": 1000.0,
            "open_risk": 0.0,
            "open_risk_by_symbol": {},
        }
        with self.assertRaisesRegex(ValueError, "unknown risk limit keys"):
            evaluate_entry_risk(
                snapshot, symbol="BTC/USDT", proposed_stop_risk=1.0,
                limits={"max_open_risk_percent": 1.0},
            )

    def test_malformed_mark_is_treated_as_missing_and_fails_closed(self):
        now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        result = calculate_portfolio_snapshot(
            accounts=[{"strategy_id": "A", "symbol": "BTC/USDT", "cash": 1000}],
            positions=[],
            marks={"BTC/USDT": {"price": 90000}},
            now=now,
        )
        self.assertFalse(result["complete"])
        self.assertEqual(result["missing_or_stale_symbols"], ["BTC/USDT"])

    def test_future_persisted_utc_date_fails_closed(self):
        conn = sqlite3.connect(":memory:")
        today = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        update_persistent_latches(
            conn, equity=6000, now=today,
            initial_peak_equity=6000, initial_daily_start_equity=6000,
        )
        conn.execute("UPDATE portfolio_risk_state SET utc_date='2026-12-01'")
        with self.assertRaisesRegex(ValueError, "ahead of the requested evaluation"):
            update_persistent_latches(conn, equity=6000, now=today)
        conn.close()

    def test_boolean_financial_inputs_are_rejected(self):
        now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "account cash must be numeric, not boolean"):
            calculate_portfolio_snapshot(
                accounts=[{"strategy_id": "A", "symbol": "BTC/USDT", "cash": True}],
                positions=[],
                marks={"BTC/USDT": {"price": 90000, "updated_at": now.isoformat()}},
                now=now,
            )
        with self.assertRaisesRegex(ValueError, "mark must be numeric, not boolean"):
            calculate_portfolio_snapshot(
                accounts=[{"strategy_id": "A", "symbol": "BTC/USDT", "cash": 1000}],
                positions=[],
                marks={"BTC/USDT": {"price": True, "updated_at": now.isoformat()}},
                now=now,
            )

    def test_account_identity_must_be_real_nonempty_strings(self):
        now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "non-empty string"):
            calculate_portfolio_snapshot(
                accounts=[{"strategy_id": None, "symbol": "BTC/USDT", "cash": 1000}],
                positions=[],
                marks={"BTC/USDT": {"price": 90000, "updated_at": now.isoformat()}},
                now=now,
            )

    def test_boolean_thresholds_and_latches_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "daily_loss_pct must be numeric"):
            evaluate_latches(
                equity=900, daily_start_equity=1000, peak_equity=1000,
                limits={"daily_loss_pct": True},
            )
        with self.assertRaisesRegex(ValueError, "latch states must be booleans"):
            evaluate_latches(
                equity=1000, daily_start_equity=1000, peak_equity=1000,
                daily_latched="false",
            )
        with self.assertRaisesRegex(ValueError, "proposed_stop_risk must be numeric"):
            evaluate_entry_risk(
                {"complete": True, "equity": 1000, "open_risk": 0, "open_risk_by_symbol": {}},
                symbol="BTC/USDT", proposed_stop_risk=True,
            )

    def test_mark_age_must_be_a_non_negative_integer(self):
        now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "non-negative integer"):
            calculate_portfolio_snapshot(
                accounts=[{"strategy_id": "A", "symbol": "BTC/USDT", "cash": 1000.0}],
                positions=[],
                marks={"BTC/USDT": {"price": 90000, "updated_at": now.isoformat()}},
                now=now,
                max_mark_age_seconds=1.5,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
