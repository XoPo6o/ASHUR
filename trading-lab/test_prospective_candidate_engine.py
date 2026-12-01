import unittest
from unittest.mock import patch
import pandas as pd
import numpy as np

from prospective_candidate_engine import prepare_candidate_frame, replay_daily, CANDIDATES
import strategy_lab_v3 as lab


def sample_frame(n=800):
    # Deterministic trending OHLCV data to exercise indicators without network access.
    close = 100 + np.arange(n)*0.08 + np.sin(np.arange(n)/8)*1.2
    timestamps = pd.date_range("2024-01-01", periods=n, freq="15min", tz="UTC")
    return pd.DataFrame({
        "timestamp":timestamps,
        "open":close-0.03,
        "high":close+0.35,
        "low":close-0.35,
        "close":close,
        "volume":1000+np.arange(n)%37,
    })


class ProspectiveCandidateEngineTests(unittest.TestCase):
    def test_all_six_hypotheses_are_registered(self):
        self.assertEqual(len(CANDIDATES), 6)

    def test_preparation_builds_boolean_signals(self):
        frame=prepare_candidate_frame(sample_frame(),"15m")
        for name in CANDIDATES.values():
            entry, exit_=__import__("strategy_lab_v3").STRATEGIES[name]
            self.assertEqual(str(frame[entry].dtype), "bool")
            self.assertEqual(str(frame[exit_].dtype), "bool")

    def test_replay_outputs_reconciled_daily_marks_and_trades(self):
        frame=prepare_candidate_frame(sample_frame(),"15m")
        daily,trades=replay_daily(frame,"EMA20_RECLAIM_TREND","BTC/USDT","15m",observation_start_utc="2024-01-03T04:00:00Z")
        self.assertGreater(len(daily),0)
        for row in daily:
            self.assertAlmostEqual(row["net_pnl_usdt"],
                                   row["ending_equity_usdt"]-row["starting_equity_usdt"],places=6)
            self.assertEqual(row["gap_count"],0)
        self.assertEqual(daily[0]["status"], "INVALID_DATA")
        self.assertEqual(daily[0]["data_quality_reason"], "PARTIAL_UTC_DAY")
        self.assertEqual(daily[-1]["status"], "INVALID_DATA")
        self.assertTrue(all(row["status"] == "VALID" for row in daily[1:-1]))
        self.assertIsInstance(trades,list)
        self.assertTrue(all(t["entry_at"] >= "2024-01-03T04:00:00+00:00" for t in trades))
        self.assertTrue(all(r["starting_equity_usdt"] > 0 for r in daily))

    def test_intrabar_exit_does_not_reenter_retroactively_at_same_open(self):
        timestamps = pd.date_range("2024-01-01", periods=212, freq="15min", tz="UTC")
        frame = pd.DataFrame({
            "timestamp": timestamps,
            "open": [100.0] * 212,
            "high": [101.0] * 212,
            "low": [99.9] * 212,
            "close": [100.0] * 212,
            "atr": [1.0] * 212,
            "entry_signal": [False] * 212,
            "exit_signal": [False] * 212,
        })
        # A signal is confirmed on candle 205, entry occurs at candle 206 open.
        # Candle 206 also confirms another signal, but candle 207 stops the open
        # position intrabar. That second signal must not create a fill at candle
        # 207's already-passed open after the stop has happened.
        frame.loc[205:206, "entry_signal"] = True
        frame.loc[207, "low"] = 90.0
        with patch.dict(lab.STRATEGIES, {"test_reentry_guard": ("entry_signal", "exit_signal")}):
            with patch.dict("prospective_candidate_engine.CANDIDATES", {"TEST_REENTRY_GUARD": "test_reentry_guard"}):
                with patch.object(lab, "ATR_STOP_MULTIPLE", 1.0):
                    daily, trades = replay_daily(
                        frame, "TEST_REENTRY_GUARD", "BTC/USDT", "15m",
                        observation_start_utc="2024-01-03T03:15:00Z",
                        fee_rate=0.0, slippage_rate=0.0,
                    )
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["reason"], "STOP")
        self.assertEqual(trades[0]["entry_at"], timestamps[206].isoformat())
        self.assertEqual(trades[0]["exit_at"], timestamps[207].isoformat())

    def test_unknown_candidate_fails_closed(self):
        frame=prepare_candidate_frame(sample_frame(),"15m")
        with self.assertRaisesRegex(ValueError,"unknown candidate"):
            replay_daily(frame,"NOT_REGISTERED","BTC/USDT","15m",observation_start_utc="2024-01-03T04:00:00Z")

    def test_candle_gap_rejected(self):
        frame=sample_frame().drop(index=100).reset_index(drop=True)
        with self.assertRaisesRegex(ValueError,"candle gap"):
            prepare_candidate_frame(frame,"15m")

    def test_duplicate_timestamps_rejected(self):
        frame=sample_frame()
        frame.loc[1,"timestamp"]=frame.loc[0,"timestamp"]
        with self.assertRaisesRegex(ValueError,"unique and increasing"):
            prepare_candidate_frame(frame,"15m")


if __name__=="__main__":
    unittest.main(verbosity=2)
