import unittest

from prospective_record_validator import validate_daily_record, validate_batch


def sample(**overrides):
    record = {
        "registry_id": "ASHUR-PROFIT-ENGINEERING-2026-12-01",
        "baseline_id": "ashur-paper-30d-2026-11-25-v2",
        "candidate_id": "EMA20_RECLAIM_TREND_BTCUSDT_15m",
        "candidate_version": "v1",
        "source_commit": "a" * 40,
        "symbol": "BTC/USDT",
        "timeframe": "15m",
        "utc_date": "2026-12-01",
        "data_provider": "binance-public",
        "candle_count": 96,
        "gap_count": 0,
        "starting_equity_usdt": 10000.0,
        "ending_equity_usdt": 10012.5,
        "net_pnl_usdt": 12.5,
        "fees_usdt": 1.2,
        "slippage_estimate_usdt": 0.6,
        "closed_trades": 2,
        "wins": 1,
        "losses": 1,
        "exposure_pct": 45.0,
        "turnover_usdt": 1200.0,
        "max_intraday_drawdown_pct": 0.8,
        "entry_signal_timestamps_utc": ["2026-12-01T01:00:00Z"],
        "exit_signal_timestamps_utc": ["2026-12-01T04:00:00+00:00"],
        "simulated_fill_prices": [95000.0, 95600.0],
        "exit_reasons": ["SIGNAL", "STOP"],
        "mark_freshness": "FRESH",
        "reconciliation_status": "RECONCILED",
        "status": "VALID",
    }
    record.update(overrides)
    return record


class ProspectiveRecordValidatorTests(unittest.TestCase):
    def test_valid_record_passes(self):
        self.assertEqual(validate_daily_record(sample())["status"], "VALID")

    def test_baseline_identity_is_required(self):
        record = sample()
        del record["baseline_id"]
        with self.assertRaisesRegex(ValueError, "baseline_id"):
            validate_daily_record(record)

    def test_pnl_must_reconcile(self):
        with self.assertRaisesRegex(ValueError, "does not reconcile"):
            validate_daily_record(sample(net_pnl_usdt=13.0))

    def test_valid_record_rejects_candle_gap(self):
        with self.assertRaisesRegex(ValueError, "cannot contain candle gaps"):
            validate_daily_record(sample(gap_count=1))

    def test_valid_record_rejects_stale_mark(self):
        with self.assertRaisesRegex(ValueError, "stale/missing marks"):
            validate_daily_record(sample(mark_freshness="STALE"))

    def test_valid_record_requires_reconciliation(self):
        with self.assertRaisesRegex(ValueError, "must be reconciled"):
            validate_daily_record(sample(reconciliation_status="UNRECONCILED"))

    def test_commit_sha_is_validated(self):
        with self.assertRaisesRegex(ValueError, "Git SHA"):
            validate_daily_record(sample(source_commit="not-a-sha"))

    def test_timestamp_must_be_utc_and_aware(self):
        with self.assertRaisesRegex(ValueError, "timezone-aware UTC"):
            validate_daily_record(sample(entry_signal_timestamps_utc=["2026-12-01T01:00:00"]))

    def test_batch_rejects_missing_day(self):
        result = validate_batch(
            [sample()],
            expected_candidate_ids=["EMA20_RECLAIM_TREND_BTCUSDT_15m"],
            expected_utc_dates=["2026-12-01", "2026-12-02"],
        )
        self.assertFalse(result["valid"])
        self.assertEqual(len(result["missing_records"]), 1)

    def test_batch_rejects_duplicate_candidate_day(self):
        result = validate_batch(
            [sample(), sample()],
            expected_candidate_ids=["EMA20_RECLAIM_TREND_BTCUSDT_15m"],
            expected_utc_dates=["2026-12-01"],
        )
        self.assertFalse(result["valid"])
        self.assertTrue(any("duplicate" in error for error in result["errors"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
