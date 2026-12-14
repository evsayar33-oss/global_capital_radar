import unittest
from datetime import date,timedelta
from flow_continuity import observed
from alternative_forward import current_provider_rows,run,VERSION_ALT
from raw_flow_research import METHODS,candidates
from adaptive_flow import BUY,WAIT

class RawFlowTests(unittest.TestCase):
    def test_missing_and_flat_are_distinct(self):
        self.assertTrue(all(v is None for v in candidates({}).values()))
        self.assertEqual(candidates(dict(raw=0,robust=0,ewma=0,rank=0,persistence=0)),
                         dict.fromkeys(METHODS,WAIT))

    def test_provider_native_without_aum_registers_new_methods_only_forward(self):
        end=date(2026,12,11)
        days=sorted(end-timedelta(days=i) for i in range(150)
                    if (end-timedelta(days=i)).weekday()<5)
        raw={d:1_000_000*(1+(end-d).days//7%5) for d in days}
        for d in days[-5:]:raw[d]=100_000_000
        observation=observed("SPY","ETFIQ_HISTORY",raw,end,days,{})
        report={"seen_at":"2026-12-11T22:00:00+00:00","continuity":{"assets":{"SPY":{"candidates":[observation]}}}}
        row=current_provider_rows(report)["ETFIQ_HISTORY"][0]["horizons"]["1H"]
        self.assertIsNone(row["adaptive_features"]["normalized"])
        self.assertTrue(all(row["adaptive_methods"][m]==BUY for m in METHODS))
        self.assertTrue(all(row["adaptive_methods"][m] is None for m in ("M02_aum_percentile","M03_zscore")))
        state={"schema":VERSION_ALT,"providers":{}}
        r=run(state,[(end,report)],{},end,outcome=lambda *a:None,score=lambda *a:0,summary=lambda a:{"n":len(a)},costs=(.10,))
        for m in METHODS:
            t=r["ETFIQ_HISTORY"]["SPY/1H/"+m]
            self.assertEqual(t["pending"]["registered"],str(end))
            self.assertEqual(t["pending"]["action"],BUY)
            self.assertTrue(t["research_only"])
            self.assertFalse(t["promotion_allowed"])
