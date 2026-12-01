import unittest
import pandas as pd
import numpy as np

from prospective_candidate_engine import prepare_candidate_frame, replay_daily
from prospective_record_adapter import adapt_daily_records


class ProspectiveRecordAdapterTests(unittest.TestCase):
    def test_replay_marks_pass_strict_daily_record_validator(self):
        n=900
        close=100+np.arange(n)*0.08+np.sin(np.arange(n)/8)*1.2
        frame=pd.DataFrame({
            "timestamp":pd.date_range("2024-01-01",periods=n,freq="15min",tz="UTC"),
            "open":close-0.03,"high":close+0.35,"low":close-0.35,
            "close":close,"volume":1000+np.arange(n)%37,
        })
        x=prepare_candidate_frame(frame,"15m")
        daily,trades=replay_daily(x,"EMA20_RECLAIM_TREND","BTC/USDT","15m",observation_start_utc="2024-01-03T04:00:00Z")
        records=adapt_daily_records(
            daily,trades,candidate_id="EMA20_RECLAIM_TREND_BTCUSDT_15m",
            symbol="BTC/USDT",timeframe="15m",candidate_version="v1",
            source_commit="a"*40,
        )
        self.assertGreater(len(records),0)
        self.assertEqual(records[0]["status"], "INVALID_DATA")
        self.assertEqual(records[0]["data_quality_reason"], "PARTIAL_UTC_DAY")
        self.assertEqual(records[-1]["status"], "INVALID_DATA")
        self.assertTrue(all(r["status"]=="VALID" for r in records[1:-1]))
        self.assertTrue(all(abs(r["net_pnl_usdt"]-(r["ending_equity_usdt"]-r["starting_equity_usdt"]))<=0.01 for r in records))

    def test_invalid_source_sha_fails_closed(self):
        with self.assertRaisesRegex(ValueError,"40-character"):
            adapt_daily_records([],[],candidate_id="x",symbol="BTC/USDT",timeframe="15m",
                                candidate_version="v1",source_commit="bad")


if __name__=="__main__":
    unittest.main(verbosity=2)
