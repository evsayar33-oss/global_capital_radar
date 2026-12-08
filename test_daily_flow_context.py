import unittest
from datetime import date,timedelta
from daily_flow_context import features,relative_ranks
class DailyContext(unittest.TestCase):
    def test_real_calendar_alignment_and_reference_excludes_current(self):
        ds=[date(2026,9,1)+timedelta(days=i) for i in range(60) if (date(2026,9,1)+timedelta(days=i)).weekday()<5]
        values={d:(i%5-2)*1e6 for i,d in enumerate(ds)}
        meta={"source":"ETFIQ","source_digest":"x"*64}
        a=features(values,ds,{ds[-2]:100e6},ds,meta)
        values[ds[-1]]=100e6
        b=features(values,ds,{ds[-2]:100e6},ds,meta)
        self.assertGreater(b["signed_raw_z"],a["signed_raw_z"])
        self.assertEqual(b["daily_flow_aum_pct"],100)
        self.assertEqual(a["lookback_observed_sessions"],b["lookback_observed_sessions"])
        with self.assertRaises(ValueError):features(values,ds,{},{*ds},meta)
    def test_rank_only_same_date(self):
        rows=[{"daily_research_context":{"status":"OBSERVED","source_date":"2026-12-04","signed_raw_z":float(i)}} for i in range(4)]
        old={"daily_research_context":{"status":"OBSERVED","source_date":"2026-12-03","signed_raw_z":100.}}
        relative_ranks(rows+[old])
        self.assertEqual(rows[-1]["daily_research_context"]["same_date_z_rank_signed"],.75)
        self.assertNotIn("same_date_z_rank_signed",old["daily_research_context"])
