"""Regression tests for deduplicated high-risk news veto events and entry telemetry."""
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

    def test_entry_gate_events_are_deduplicated_per_candle_and_blocker_set(self):
        conn = sqlite3.connect(":memory:")
        worker.init_db(conn)

        self.assertTrue(worker.log_entry_gate_event_once(
            conn, "BNB_15M_EMA_TREND", "ENTRY_BLOCKED", "candle-1",
            ["INTRABAR_PROTECTION_BLOCK", "POSITION_ALREADY_OPEN"],
        ))
        self.assertFalse(worker.log_entry_gate_event_once(
            conn, "BNB_15M_EMA_TREND", "ENTRY_BLOCKED", "candle-1",
            ["POSITION_ALREADY_OPEN", "INTRABAR_PROTECTION_BLOCK"],
        ))
        self.assertTrue(worker.log_entry_gate_event_once(
            conn, "BNB_15M_EMA_TREND", "ENTRY_BLOCKED", "candle-2",
            ["INTRABAR_PROTECTION_BLOCK", "POSITION_ALREADY_OPEN"],
        ))
        self.assertEqual(conn.execute(
            "SELECT COUNT(*) FROM shadow_events WHERE event='ENTRY_BLOCKED'"
        ).fetchone()[0], 2)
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
            "candle=2; entry=True; raw_entry_signal=True; exit=False; cooldown=False; "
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

    def test_entry_funnel_counts_raw_signals_news_and_execution_separately(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        worker.init_db(conn)
        sid = "BNB_15M_EMA_TREND"

        worker.event(conn, sid, "RAW_ENTRY_SIGNAL", "candle=100; blockers=RAW_SIGNAL")
        worker.event(conn, sid, "NEWS_GATE_PASS", "candle=100; blockers=NEWS_CLEAR")
        worker.event(conn, sid, "ENTRY_ATTEMPT", "candle=100; blockers=GATES_PASSED")
        worker.event(conn, sid, "OPEN", "paper BUY; qty=1")
        worker.event(conn, sid, "CLOSE", "TARGET; net_pnl=-1.25")
        worker.event(conn, sid, "RAW_ENTRY_SIGNAL", "candle=101; blockers=RAW_SIGNAL")
        worker.event(conn, sid, "NEWS_GATE_VETO", "candle=101; blockers=NEWS_VETO")
        worker.event(conn, sid, "NEWS_VETO", "candle=101; news_id=headline-1; title=Exchange exploit")
        worker.event(conn, sid, "ENTRY_BLOCKED", "candle=102; blockers=INTRABAR_PROTECTION_BLOCK")
        worker.event(conn, sid, "ENTRY_REJECTED", "candle=103; blockers=ZERO_POSITION_SIZE")
        now = worker.now()
        conn.execute(
            """INSERT INTO shadow_trades
               (strategy_id,symbol,entry,exit,qty,fees,pnl,reason,opened_at,closed_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (sid, "BNB/USDT", 600, 598, 1, 0.20, -1.25, "STOP", now, now),
        )
        conn.commit()

        item = worker.signal_diagnostics_summary(conn, 24)["by_strategy"][sid]
        self.assertEqual(item["raw_entry_signals"], 2)
        self.assertEqual(item["entry_signals_after_news"], 1)
        self.assertEqual(item["news_passes"], 1)
        self.assertEqual(item["news_vetoes"], 1)
        self.assertEqual(item["news_gate_not_evaluated"], 0)
        self.assertEqual(item["news_veto_headlines"], 1)
        self.assertEqual(item["entry_attempts"], 1)
        self.assertEqual(item["entries_opened"], 1)
        self.assertEqual(item["positions_closed"], 1)
        self.assertEqual(item["closed_trades"], 1)
        self.assertAlmostEqual(item["realized_pnl_after_fees"], -1.25)
        self.assertAlmostEqual(item["fees_paid"], 0.20)
        self.assertEqual(item["entry_blocked"], 1)
        self.assertEqual(item["entry_rejected"], 1)
        self.assertEqual(item["entry_gate_blocker_counts"]["INTRABAR_PROTECTION_BLOCK"], 1)
        self.assertEqual(item["entry_gate_blocker_counts"]["ZERO_POSITION_SIZE"], 1)
        conn.close()

    def test_legacy_check_entry_is_not_counted_as_raw_and_coverage_is_reported(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        worker.init_db(conn)
        sid = "BNB_15M_EMA_TREND"
        worker.event(
            conn, sid, "CHECK",
            "candle=legacy; entry=True; exit=False; cooldown=False; entry_blockers=none; "
            "exit_triggers=none; entry_gates={}; entry_detail={}",
        )
        worker.event(
            conn, sid, "CHECK",
            "candle=current; entry=True; raw_entry_signal=True; exit=False; cooldown=False; "
            "entry_blockers=none; exit_triggers=none; entry_gates={}; entry_detail={}",
        )

        result = worker.signal_diagnostics_summary(conn, 24)
        item = result["by_strategy"][sid]
        self.assertEqual(item["raw_entry_signals"], 1)
        self.assertIsNotNone(result["telemetry_coverage"]["started_at"])
        self.assertGreaterEqual(result["telemetry_coverage"]["hours"], 0)
        self.assertLessEqual(result["telemetry_coverage"]["hours"], 24)
        conn.close()

    def test_signal_summary_counts_strategy_errors_per_strategy(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        worker.init_db(conn)
        worker.event(conn, "BNB_15M_EMA_TREND", "ERROR", "TimeoutError: paper open failed")
        worker.event(conn, "BNB_15M_EMA_TREND", "ERROR", "sqlite3.OperationalError: database is locked")
        worker.event(conn, "BNB_4H_KELTNER_ADX", "ERROR", "RuntimeError: market data unavailable")

        summary = worker.signal_diagnostics_summary(conn, 24)["by_strategy"]
        ema = summary["BNB_15M_EMA_TREND"]
        keltner = summary["BNB_4H_KELTNER_ADX"]
        self.assertEqual(ema["strategy_errors"], 2)
        self.assertEqual(ema["strategy_error_type_counts"]["TimeoutError"], 1)
        self.assertEqual(ema["strategy_error_type_counts"]["sqlite3.OperationalError"], 1)
        self.assertIsNotNone(ema["latest_strategy_error_at"])
        self.assertEqual(keltner["strategy_errors"], 1)
        self.assertEqual(keltner["strategy_error_type_counts"]["RuntimeError"], 1)
        conn.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
