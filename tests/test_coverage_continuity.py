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
