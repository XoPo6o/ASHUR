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
        self.assertEqual(report["historical_holdout_status"], "CONTAMINATED_FOR_FINAL_SELECTION")
        self.assertEqual(report["selection_eligibility"], "DIAGNOSTIC_ONLY")
        self.assertFalse(report["promotion_eligible"])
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

    def test_report_rejects_internal_missing_daily_mark(self):
        payload = self.make_payload()
        payload["results"][0]["test_equity_curve"].pop(40)
        with self.assertRaisesRegex(ValueError, "missing daily marks"):
            build_report(payload)

    def test_report_rejects_missing_timestamp(self):
        payload = self.make_payload()
        payload["results"][0]["test_equity_curve"][20]["timestamp"] = None
        with self.assertRaisesRegex(ValueError, "missing or duplicate timestamps"):
            build_report(payload)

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

    def make_registry_inputs(self):
        live = self.make_payload()
        live_ids = [item["strategy_id"] for item in live["results"]]
        symbols = ["BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT"]
        timeframes = ["15m", "1h"]
        hypotheses = [
            "EMA20_RECLAIM_TREND", "EMA_PULLBACK_RSI40", "TRIPLE_HORIZON_MOMENTUM",
            "DONCHIAN20_ADX_VOLUME", "KELTNER_BREAKOUT_ADX", "SUPERTREND_10_3",
        ]
        protocol = {
            "symbols_cross_asset": symbols,
            "timeframes_cross_asset": timeframes,
            "chronological_splits": {"train": 0.6, "validation": 0.2, "held_out_test": 0.2},
            "initial_equity_usdt": 10000.0,
            "risk_per_trade_fraction": 0.005,
            "max_notional_fraction": 0.95,
            "atr_stop_multiple": 3.0,
            "reward_risk_multiple": 4.0,
            "fee_rate_each_side": 0.001,
            "slippage_rate_each_side": 0.0005,
        }
        registry = {
            "status": "FROZEN_RESEARCH_REGISTRY",
            "known_trial_count": 54,
            "cross_asset_trial_count": 48,
            "common_protocol": protocol,
            "cross_asset_hypotheses": [{"name": name} for name in hypotheses],
            "live_paper_strategies": [{"strategy_id": sid} for sid in live_ids],
        }
        shared_config = {
            "train_validation_test": [0.6, 0.2, 0.2],
            "risk_per_trade": 0.005,
            "max_notional_fraction": 0.95,
            "stop_atr_multiple": 3.0,
            "target_r_multiple": 4.0,
            "fee_each_side": 0.001,
            "slippage_each_side": 0.0005,
        }
        live["config"] = {
            **shared_config,
            "starting_equity_per_strategy_usdt": 10000.0,
            "strategies": live_ids,
        }
        rng = np.random.default_rng(91)
        dates = pd.date_range("2025-01-01", periods=120, freq="D", tz="UTC")
        candidates = []
        for hypothesis in hypotheses:
            for symbol in symbols:
                for timeframe in timeframes:
                    returns = rng.normal(0.0001, 0.009, 120)
                    equity = 10000 * np.cumprod(1 + returns)
                    candidates.append({
                        "candidate": hypothesis,
                        "symbol": symbol,
                        "timeframe": timeframe,
                        "test_equity_curve": [
                            {"timestamp": date.isoformat(), "equity_usdt": float(value)}
                            for date, value in zip(dates, equity)
                        ],
                    })
        candidate_payload = {
            "config": {
                **shared_config,
                "starting_equity_per_candidate_usdt": 10000.0,
                "symbols": symbols,
                "timeframes": timeframes,
                "candidates": hypotheses,
            },
            "results": candidates,
        }
        return live, candidate_payload, registry

    def test_full_54_candidate_universe_runs_cscv(self):
        live, candidates, registry = self.make_registry_inputs()
        report = build_report(
            live, candidate_payload=candidates, registry_payload=registry, trials=54
        )
        self.assertEqual(len(report["strategies"]), 54)
        self.assertEqual(report["cscv_pbo"]["strategies"], 54)
        self.assertEqual(report["cscv_pbo"]["candidate_universe"],
                         "48 cross-asset candidates plus six exact-live strategies (54 total)")

    def test_full_universe_rejects_incomplete_candidate_registry(self):
        live, candidates, registry = self.make_registry_inputs()
        candidates["results"].pop()
        with self.assertRaises(ValueError):
            build_report(live, candidate_payload=candidates, registry_payload=registry)

    def test_full_universe_rejects_protocol_mismatch(self):
        live, candidates, registry = self.make_registry_inputs()
        candidates["config"]["fee_each_side"] = 0.002
        with self.assertRaises(ValueError):
            build_report(live, candidate_payload=candidates, registry_payload=registry)


if __name__ == "__main__":
    unittest.main()
