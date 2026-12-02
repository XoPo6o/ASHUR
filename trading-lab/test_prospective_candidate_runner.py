import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from prospective_candidate_runner import (
    BASELINE_ID, REGISTRY_ID, load_frozen_manifest, run_candidate_cohort,
)
from prospective_market_capture import INTERVALS


class ProspectiveRunnerTests(unittest.TestCase):
    def test_manifest_fails_closed_when_not_frozen_or_registry_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry = root / "registry.json"
            registry.write_text('{"registry_id":"ASHUR-PROFIT-ENGINEERING-2026-12-01"}')
            manifest = root / "manifest.json"
            base = {
                "status": "DRAFT", "registry_id": REGISTRY_ID, "baseline_id": BASELINE_ID,
                "registry_sha256": hashlib.sha256(registry.read_bytes()).hexdigest(), "source_commit": "a" * 40, "observation_start_utc": "2026-12-01T00:00:00Z",
                "provider": "binance-public", "live_worker_enabled": False, "leverage": False,
            }
            manifest.write_text(json.dumps(base))
            with self.assertRaisesRegex(ValueError, "not FROZEN"):
                load_frozen_manifest(manifest, registry)
            base["status"] = "FROZEN"
            base["registry_sha256"] = "0" * 64
            manifest.write_text(json.dumps(base))
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                load_frozen_manifest(manifest, registry)

    def test_manifest_requires_midnight_utc_and_live_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry = root / "registry.json"
            registry.write_text("{}")
            manifest = root / "manifest.json"
            payload = {
                "status": "FROZEN", "registry_id": REGISTRY_ID, "baseline_id": BASELINE_ID,
                "registry_sha256": hashlib.sha256(registry.read_bytes()).hexdigest(),
                "source_commit": "a" * 40, "observation_start_utc": "2026-12-01T00:15:00Z",
                "provider": "binance-public", "live_worker_enabled": False, "leverage": False,
            }
            manifest.write_text(json.dumps(payload))
            with self.assertRaisesRegex(ValueError, "midnight UTC"):
                load_frozen_manifest(manifest, registry)
            payload["observation_start_utc"] = "2026-12-01T00:00:00Z"
            payload["live_worker_enabled"] = True
            manifest.write_text(json.dumps(payload))
            with self.assertRaisesRegex(ValueError, "live_worker_enabled=false"):
                load_frozen_manifest(manifest, registry)

    def test_runner_replays_all_48_candidates_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            start = datetime(2026, 12, 1, tzinfo=timezone.utc)
            start_ms = int(start.timestamp() * 1000)
            cutoff = start_ms + 2 * INTERVALS["1d"]
            manifest = {
                "status": "FROZEN", "registry_id": REGISTRY_ID, "baseline_id": BASELINE_ID,
                "registry_sha256": "b" * 64, "source_commit": "a" * 40, "observation_start_utc": "2026-12-01T00:00:00Z",
                "provider": "binance-public", "live_worker_enabled": False, "leverage": False,
            }

            def fake_fetcher(symbol, timeframe, *, start_time_ms, end_time_ms, now_ms):
                interval = INTERVALS[timeframe]
                observation_bars = 96 if timeframe == "15m" else 24
                total = 205 + observation_bars + 1
                rows = []
                for i in range(total):
                    stamp = start_time_ms + i * interval
                    close = 100.0 + i * 0.03 + (i % 7) * 0.01
                    rows.append({
                        "open_time_ms": stamp, "close_time_ms": stamp + interval - 1,
                        "open": close - 0.02, "high": close + 0.4,
                        "low": close - 0.4, "close": close, "volume": 1000.0 + i % 13,
                    })
                return "binance-public", rows

            first = run_candidate_cohort(
                manifest=manifest, data_dir=root, now_ms=cutoff, fetcher=fake_fetcher,
            )
            self.assertEqual(first["candidate_count"], 48)
            self.assertEqual(len(first["captured_streams"]), 8)
            self.assertTrue(first["market_audit"]["valid"])
            self.assertTrue(first["trade_audit"]["valid"])
            self.assertEqual(first["daily_audit"]["expected_records"], 48)
            self.assertEqual(first["daily_audit"]["observed_records"], 48)
            self.assertTrue(first["daily_audit"]["valid"])
            self.assertEqual(first["mode"], "RESEARCH_ONLY_SHADOW")
            self.assertFalse(first["live_orders"])

            second = run_candidate_cohort(
                manifest=manifest, data_dir=root, now_ms=cutoff, fetcher=fake_fetcher,
            )
            self.assertEqual(second["saved_daily_records"], 0)
            self.assertEqual(second["unchanged_daily_records"], 48)
            self.assertTrue(second["daily_audit"]["valid"])

    def test_runner_does_not_pass_preflight_before_first_complete_utc_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            start = datetime(2026, 12, 1, tzinfo=timezone.utc)
            start_ms = int(start.timestamp() * 1000)
            manifest = {
                "status": "FROZEN", "registry_id": REGISTRY_ID, "baseline_id": BASELINE_ID,
                "registry_sha256": "b" * 64, "source_commit": "a" * 40,
                "observation_start_utc": "2026-12-01T00:00:00Z",
                "provider": "binance-public", "live_worker_enabled": False, "leverage": False,
            }

            def partial_fetcher(symbol, timeframe, *, start_time_ms, end_time_ms, now_ms):
                interval = INTERVALS[timeframe]
                rows = []
                for i in range(206):
                    stamp = start_time_ms + i * interval
                    close = 100.0 + i * 0.02
                    rows.append({
                        "open_time_ms": stamp, "close_time_ms": stamp + interval - 1,
                        "open": close - 0.02, "high": close + 0.4,
                        "low": close - 0.4, "close": close, "volume": 1000.0,
                    })
                return "binance-public", rows

            result = run_candidate_cohort(
                manifest=manifest, data_dir=root,
                now_ms=start_ms + INTERVALS["1d"], fetcher=partial_fetcher,
            )
            self.assertFalse(result["daily_audit"]["valid"])
            self.assertEqual(result["daily_audit"]["observed_records"], 0)
            self.assertIn("no complete UTC-day", result["daily_audit"]["reason"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
