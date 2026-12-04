import unittest
from datetime import date,timedelta
import synthesis_forward as s
from adaptive_flow import BUY,REDUCE,WAIT,VERSION

class SynthesisTests(unittest.TestCase):
    def test_missing_is_unknown_and_reverse_explicit(self):
        a,b=s.METHODS[:2]
        self.assertIsNone(s.action({a:BUY},((a,b),"agree")))
        self.assertEqual(s.action({a:BUY,b:BUY},((a,b),"reverse_agree")),REDUCE)
        self.assertEqual(s.action({a:BUY,b:REDUCE},((a,b),"agree")),WAIT)
    def test_future_only_and_exact_marks(self):
        state={"schema":s.VERSION,"tracks":{}}
        day=date(2026,1,1);report={"seen_at":"one","assets":[{"symbol":"GLD","flow_asof":"2026-01-01","horizons":{"1H":{"adaptive_version":VERSION,"adaptive_methods":{m:BUY for m in s.METHODS}}}}]}
        r=s.advance(state,[(day,report)],{},day,outcome=lambda *x:None,score=lambda *x:0)
        self.assertEqual(r["track_summary"]["GLD/1H"]["pending"],s.SLOTS)
        self.assertEqual(r["track_summary"]["GLD/1H"]["exact"],0)
        r=s.advance(state,[(day,report)],{},day,outcome=lambda *x:None,score=lambda *x:0)
        self.assertEqual(r["track_summary"]["GLD/1H"]["pending"],s.SLOTS)
        nextday=day+timedelta(days=20)
        r=s.advance(state,[],{},nextday,outcome=lambda *x:(nextday,2.0),score=lambda a,e,c:e-c)
        self.assertEqual(r["track_summary"]["GLD/1H"]["exact"],s.SLOTS)
        self.assertFalse(r["live_allowed"])
