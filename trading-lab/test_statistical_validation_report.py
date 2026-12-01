import unittest

import numpy as np
import pandas as pd

from statistical_validation_report import build_report


class StatisticalValidationReportTests(unittest.TestCase):
    def make_payload(self, periods=120):
        rng = np.random.default_rng(77)
        dates = pd.date_range("2025-01-01", periods=periods, freq="D", tz="UTC")
        results = []
        for index, strategy_id in enumerate(("S_A", "S_B", "S_C", "S_D", "S_E", "S_F")):
            returns = rng.normal(0.0004 * (index + 1), 0.008, periods)
            equity = 6000 * np.cumprod(1 + returns)
            points = [
                {"timestamp": date.isoformat(), "equity_usdt": float(value)}
                for date, value in zip(dates, equity)
            ]
            results.append({"strategy_id": strategy_id, "test_equity_curve": points})
        return {"results": results}

    def test_report_aligns_daily_curves_and_calculates_all_diagnostics(self):
        report = build_report(self.make_payload(), trials=54)
        self.assertEqual(report["daily_return_observations"], 119)
        self.assertEqual(len(report["strategies"]), 6)
        self.assertEqual(report["dsr_trial_assumption"]["trials_used"], 54)
        self.assertEqual(
            set(report["strategies"]["S_A"]["deflated_sharpe_sensitivity_by_trial_count"]),
            {"1", "6", "54"},
        )
        self.assertGreaterEqual(report["cscv_pbo"]["pbo"], 0.0)
        self.assertLessEqual(report["cscv_pbo"]["pbo"], 1.0)
        self.assertIn("3", report["strategies"]["S_A"]["bootstrap_95pct_by_block_length_days"])
        self.assertEqual(report["cscv_pbo"]["candidate_universe"], "six exact-live strategies only")

    def test_report_uses_common_date_intersection(self):
        payload = self.make_payload()
        payload["results"][0]["test_equity_curve"] = payload["results"][0]["test_equity_curve"][5:]
        report = build_report(payload)
        self.assertEqual(report["daily_return_observations"], 114)

    def test_report_rejects_nonpositive_equity(self):
        payload = self.make_payload()
        payload["results"][0]["test_equity_curve"][10]["equity_usdt"] = 0
        with self.assertRaises(ValueError):
            build_report(payload)

    def test_report_rejects_missing_curve(self):
        payload = self.make_payload()
        payload["results"][0].pop("test_equity_curve")
        with self.assertRaises(ValueError):
            build_report(payload)

    def test_full_54_candidate_universe_runs_cscv(self):
        live = self.make_payload()
        rng = np.random.default_rng(91)
        dates = pd.date_range("2025-01-01", periods=120, freq="D", tz="UTC")
        candidates = []
        for i in range(48):
            returns = rng.normal(0.0001, 0.009, 120)
            equity = 6000 * np.cumprod(1 + returns)
            candidates.append({
                "candidate": f"HYP_{i}",
                "symbol": ("BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT")[i % 4],
                "timeframe": ("15m", "1h")[i % 2],
                "test_equity_curve": [
                    {"timestamp": date.isoformat(), "equity_usdt": float(value)}
                    for date, value in zip(dates, equity)
                ],
            })
        report = build_report(live, candidate_payload={"results": candidates}, trials=54)
        self.assertEqual(len(report["strategies"]), 54)
        self.assertEqual(report["cscv_pbo"]["strategies"], 54)
        self.assertEqual(report["cscv_pbo"]["candidate_universe"],
                         "48 cross-asset candidates plus six exact-live strategies (54 total)")

    def test_full_universe_rejects_incomplete_candidate_registry(self):
        live = self.make_payload()
        with self.assertRaises(ValueError):
            build_report(live, candidate_payload={"results": []})


if __name__ == "__main__":
    unittest.main()
