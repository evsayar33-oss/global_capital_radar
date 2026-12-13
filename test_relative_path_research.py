import unittest
from datetime import date,timedelta
from copy import deepcopy
from adaptive_flow import BASE, BUY, REDUCE, WAIT
from relative_path_research import relative_path, excursions, study

class RelativePath(unittest.TestCase):
    def setUp(self):
        day=date(2026,1,1)
        self.dates=[day+timedelta(days=i) for i in range(1,5)]
        self.cash={d:(100.,100.) for d in self.dates}
        self.asset={d:(100.,v) for d,v in zip(self.dates,(95.,110.,90.,104.))}
        self.row={"day":str(day),"end":str(self.dates[-1]),"excess_pp":4.,
                  "methods":{BASE:BUY,"M01_raw_percentile":REDUCE}}

    def test_exact_adverse_and_peak_to_trough(self):
        p,err=relative_path(self.row,self.asset,self.cash)
        self.assertIsNone(err)
        self.assertAlmostEqual(excursions(p,BUY)["adverse_pp"],10.)
        self.assertAlmostEqual(excursions(p,BUY)["drawdown_pp"],20.)
        self.assertAlmostEqual(excursions(p,REDUCE)["drawdown_pp"],15.)
        t={"GLD/1H":[self.row]};orig=deepcopy(t)
        r=study(t,{"GLD":self.asset,"SGOV":self.cash})
        self.assertEqual(t,orig)
        rec=r["tracks"]["GLD/1H"]["strategy_recovery"]
        self.assertIn("M01_raw_percentile",rec["original_nonpositive_diagnostic"])
        self.assertNotIn(BASE,rec["original_nonpositive_diagnostic"])
        self.assertTrue(rec["outcome_conditioned"])
        self.assertEqual(r["tracks"]["GLD/1H"]["paths"],1)
        m=r["tracks"]["GLD/1H"]["methods"][BASE]
        self.assertAlmostEqual(m["worst_drawdown_pp"],20.)
        self.assertEqual(m["mean_underwater_fraction"],.5)
        self.assertEqual(m["longest_underwater_observed_sessions"],1)
        self.assertEqual(m["recovered_positive_marks"],1)
        self.assertEqual(excursions([0,-1,-2,3],BUY)["longest_underwater_sessions"],2)

    def test_recovery_is_censored_and_directional(self):
        self.assertEqual(excursions([0,-1,-2,3],BUY)["first_adverse_to_positive_sessions"],2)
        self.assertTrue(excursions([0,-1,-2,0],BUY)["recovery_censored"])
        self.assertIsNone(excursions([0,1,2],BUY)["first_adverse_to_positive_sessions"])
        self.assertFalse(excursions([0,1,2],BUY)["recovery_censored"])
        self.assertEqual(excursions([0,1,2,-3],REDUCE)["first_adverse_to_positive_sessions"],2)

    def test_missing_and_revisions_are_unknown(self):
        b=dict(self.asset);del b[self.dates[1]]
        self.assertEqual(relative_path(self.row,b,self.cash),(None,"MISSING_PRICE_PATH"))
        self.assertEqual(relative_path(dict(self.row,excess_pp=5.),self.asset,self.cash),(None,"ENDPOINT_MISMATCH"))

    def test_no_active_path_not_zero_risk(self):
        t={"GLD/1H":[dict(self.row,methods={BASE:WAIT})]}
        r=study(t,{"GLD":self.asset,"SGOV":self.cash})["tracks"]["GLD/1H"]["methods"][BASE]
        self.assertEqual(r["active_with_path"],0)
        self.assertIsNone(r["worst_adverse_pp"])

if __name__=="__main__":unittest.main()
