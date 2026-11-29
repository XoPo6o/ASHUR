"""Regression tests for deduplicated high-risk news veto events."""
import sqlite3
import unittest

import live_shadow_worker as worker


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
