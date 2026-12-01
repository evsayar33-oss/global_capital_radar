import unittest
from datetime import date,timedelta
from independent_forward import advance,SCHEMA
from adaptive_flow import METHODS,VERSION,BUY
from adaptive_evaluation import score,summary
class Continuity(unittest.TestCase):
    def test_late_method_not_blocked_by_first(self):
        a,b=list(METHODS)[:2]
        day=date(2026,1,1)
        state={"schema":SCHEMA,"tracks":{}}
        def go(d,actions,source):
            reports=[(d,{"assets":[{"symbol":"GLD","flow_asof":source,"horizons":{"1H":{"adaptive_version":VERSION,"adaptive_methods":actions}}}]})]
            return advance(state,reports,{},d,outcome=lambda *x:None,score=score,summary=summary,costs=(.1,))
        go(day,{a:BUY},"one")
        out=go(day+timedelta(days=1),{a:BUY,b:BUY},"one")
        self.assertEqual(out["GLD/1H/"+b]["registered"],1)
        out=go(day+timedelta(days=30),{a:BUY,b:BUY},"two")
        self.assertEqual(out["GLD/1H/"+a]["unresolved"],1)
        self.assertEqual(out["GLD/1H/"+b]["registered"],2)

    def test_outage_creates_all_waiting_tracks(self):
        from horizons import PERIODS
        day=date(2026,1,1);state={'schema':SCHEMA,'tracks':{}}
        reports=[(day,{'assets':[{'symbol':'SPY','error':'unavailable','horizons':{}}]})]
        results=advance(state,reports,{},day,outcome=lambda *x:None,score=score,summary=summary,costs=(.1,))
        self.assertEqual(len(results),len(PERIODS)*len(METHODS))
        self.assertTrue(all(r['registered']==0 and r['status']=='WAITING_DATA' for r in results.values()))

    def test_most_recent_same_day_report_is_used(self):
        day=date(2026,1,1);state={'schema':SCHEMA,'tracks':{}};method=list(METHODS)[0]
        old={'seen_at':'2026-01-01T10:00:00+00:00','assets':[{'symbol':'GLD','error':'unavailable'}]}
        new={'seen_at':'2026-01-01T11:00:00+00:00','assets':[{'symbol':'GLD','flow_asof':'new','horizons':{'1H':{'adaptive_version':VERSION,'adaptive_methods':{method:BUY}}}}]}
        result=advance(state,[(day,old),(day,new)],{},day,outcome=lambda *x:None,score=score,summary=summary,costs=(.1,))
        self.assertEqual(result['GLD/1H/'+method]['registered'],1)

    def test_alternative_native_source_runs_without_primary(self):
        from flow_continuity import observed
        from alternative_forward import run,VERSION_ALT
        day=date(2026,1,1)
        days=[day-timedelta(days=i) for i in reversed(range(400)) if (day-timedelta(days=i)).weekday()<5]
        end=days[-1];raw={d:(i%11+1)*1e6 for i,d in enumerate(days)}
        aum={d:1e9+i*100000 for i,d in enumerate(days)}
        c=observed('GLD','TEST_PROVIDER',raw,end,days,{},aum_history=aum)
        self.assertIn('adaptive_features',c['horizons']['1H'])
        self.assertIsNotNone(c['horizons']['1H']['adaptive_methods']['M01_raw_percentile'])
        c2=observed('GLD','SECOND_PROVIDER',raw,end,days,{})
        self.assertIsNone(c2['horizons']['1H']['adaptive_methods']['M02_aum_percentile'])
        state={'schema':VERSION_ALT,'providers':{}}
        report={'seen_at':str(end)+'T21:00:00+00:00','assets':[{'symbol':'GLD','error':'primary missing'}],
                'continuity':{'assets':{'GLD':{'candidates':[c,c2]}}}}
        result=run(state,[(end,report)],{},end,outcome=lambda *x:None,score=score,summary=summary,costs=(.1,))
        self.assertEqual(result['TEST_PROVIDER']['GLD/1H/M01_raw_percentile']['registered'],1)
        self.assertEqual(result['SECOND_PROVIDER']['GLD/1H/M01_raw_percentile']['registered'],1)
        self.assertEqual(result['SECOND_PROVIDER']['GLD/1H/M02_aum_percentile']['registered'],0)
        self.assertEqual(result['TEST_PROVIDER']['GLD/1H/M01_raw_percentile']['pending']['provider'],'TEST_PROVIDER')
        self.assertEqual(result['TEST_PROVIDER']['GLD/1H/M01_raw_percentile']['pending']['registered'],str(end))
