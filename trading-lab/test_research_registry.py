import json
import unittest
from pathlib import Path


class ResearchRegistryTests(unittest.TestCase):
    def test_registered_universe_is_exactly_54_unique_trials(self):
        registry = json.loads(
            (Path(__file__).parent / "research_registry.json").read_text(encoding="utf-8")
        )
        self.assertEqual(registry["status"], "FROZEN_RESEARCH_REGISTRY")
        hypotheses = registry["cross_asset_hypotheses"]
        symbols = registry["common_protocol"]["symbols_cross_asset"]
        timeframes = registry["common_protocol"]["timeframes_cross_asset"]
        live = registry["live_paper_strategies"]
        self.assertEqual(len(hypotheses), 6)
        self.assertEqual(len(symbols), 4)
        self.assertEqual(len(timeframes), 2)
        self.assertEqual(len(hypotheses) * len(symbols) * len(timeframes), 48)
        self.assertEqual(registry["cross_asset_trial_count"], 48)
        self.assertEqual(len(live), 6)
        self.assertEqual(registry["known_trial_count"], 54)
        ids = [x["strategy_id"] for x in live]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(x["entry"] and x["exit"] and x["parameters"] for x in hypotheses))
        self.assertFalse(registry["common_protocol"]["live_worker_enabled"])
        self.assertFalse(registry["common_protocol"]["leverage"])

    def test_registry_keeps_known_trial_count_as_lower_bound(self):
        registry = json.loads(
            (Path(__file__).parent / "research_registry.json").read_text(encoding="utf-8")
        )
        self.assertIn("not an exhaustive count", registry["trial_count_semantics"])
        self.assertTrue(any("contaminated" in rule for rule in registry["interpretation_rules"]))


if __name__ == "__main__":
    unittest.main()
