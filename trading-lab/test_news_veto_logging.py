"""Regression tests for deduplicated high-risk news veto events."""
import sqlite3
import unittest

import live_shadow_worker as worker


class TestEntryRejectionReasons(unittest.TestCase):
    def test_open_result_maps_to_distinct_diagnostic_blockers(self):
        expected = {
            "DAILY_LOSS_LIMIT": "DAILY_LOSS_LIMIT",
            "ZERO_POSITION_SIZE": "ZERO_POSITION_SIZE",
            "INSUFFICIENT_CASH": "INSUFFICIENT_CASH",
            "OPENED": "ENTRY_OPEN_FAILED",
            None: "ENTRY_OPEN_FAILED",
        }
        for result, blocker in expected.items():
            with self.subTest(result=result):
                self.assertEqual(worker.entry_rejection_blocker(result), blocker)


class TestNewsVetoLogging(unittest.TestCase):
    def test_news_veto_event_is_deduplicated_per_strategy_candle_and_headline(self):
        conn = sqlite3.connect(":memory:")
        worker.init_db(conn)
        headline = {"id": "headline-1", "title": "Exchange exploit reported"}

        self.assertTrue(worker.log_news_veto_once(conn, "BNB_15M_EMA_TREND", "candle-100", headline))
        conn.commit()
        self.assertFalse(worker.log_news_veto_once(conn, "BNB_15M_EMA_TREND", "candle-100", headline))
        self.assertTrue(worker.log_news_veto_once(conn, "BNB_15M_EMA_TREND", "candle-115", headline))
        self.assertTrue(worker.log_news_veto_once(
            conn, "BNB_15M_EMA_TREND", "candle-115",
            {"id": "headline-2", "title": "Second exchange exploit"}
        ))

        rows = conn.execute(
            "SELECT strategy_id,event,details FROM shadow_events WHERE event='NEWS_VETO' ORDER BY id"
        ).fetchall()
        self.assertEqual(len(rows), 3)
        self.assertIn("candle=candle-100; news_id=headline-1", rows[0][2])
        self.assertIn("candle=candle-115; news_id=headline-1", rows[1][2])
        self.assertIn("candle=candle-115; news_id=headline-2", rows[2][2])
        conn.close()


    def test_signal_diagnostics_summary_counts_blockers_and_donchian_votes(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        worker.init_db(conn)
        worker.event(
            conn, "BNB_4H_KELTNER_ADX", "CHECK",
            "candle=1; entry=False; exit=False; cooldown=False; "
            "entry_blockers=close_above_keltner,adx_above_15; "
            "exit_triggers=none; entry_gates={\"close_above_keltner\": false, \"adx_above_15\": false}; entry_detail={}"
        )
        worker.event(
            conn, "BNB_1H_DONCHIAN_ADX25", "CHECK",
            "candle=2; entry=True; exit=False; cooldown=False; "
            "entry_blockers=none; exit_triggers=none; "
            "entry_gates={\"donchian_votes_at_least_2\": true, \"close_above_ema200\": true, \"adx_above_25\": true}; "
            "entry_detail={\"close_above_dh20\": true, \"close_above_dh55\": true, \"close_above_dh100\": false}"
        )
        conn.commit()

        summary = worker.signal_diagnostics_summary(conn, window_hours=24)
        keltner = summary["by_strategy"]["BNB_4H_KELTNER_ADX"]
        donchian = summary["by_strategy"]["BNB_1H_DONCHIAN_ADX25"]

        self.assertEqual(summary["window_hours"], 24)
        self.assertEqual(keltner["checks"], 1)
        self.assertEqual(keltner["entry_signals"], 0)
        self.assertEqual(keltner["blocker_counts"]["close_above_keltner"], 1)
        self.assertEqual(keltner["blocker_counts"]["adx_above_15"], 1)
        self.assertEqual(donchian["checks"], 1)
        self.assertEqual(donchian["entry_signals"], 1)
        self.assertEqual(donchian["gate_pass_counts"]["donchian_votes_at_least_2"], 1)
        self.assertFalse(donchian["latest_entry_detail"]["close_above_dh100"])
        conn.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
