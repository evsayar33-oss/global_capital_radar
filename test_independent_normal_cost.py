from datetime import date
import unittest

from adaptive_evaluation import score,summary
from adaptive_flow import BUY,BASE,VERSION
from independent_forward import SCHEMA,advance,normal_cost_followthrough


class NormalCostFollowthroughTests(unittest.TestCase):
    def test_existing_lane_registers_after_1x_positive_2x_negative(self):
        track="SPY/1H/"+BASE
        settled={"registered":"2026-11-27","source":"2026-11-26","action":BUY,
                 "end":"2026-12-08","excess_pp":.15,"status":"EXACT"}
        state={"schema":SCHEMA,"tracks":{track:{"last_source":"2026-11-26","pending":None,
                                                 "completed":[settled.copy()],"waiting":"OBSERVING"}}}
        today=date(2026,12,12)
        report={"seen_at":"2026-12-12T08:00:00+00:00","assets":[{"symbol":"SPY","flow_asof":"2026-12-11",
                  "horizons":{"1H":{"adaptive_version":VERSION,"adaptive_methods":{BASE:BUY}}}}]}
        args=dict(outcome=lambda *_:None,score=score,summary=summary,costs=(.10,.30,.50))
        result=advance(state,[(today,report)],{},today,**args)[track]
        proof=result["normal_cost_followthrough"]
        self.assertAlmostEqual(proof["normal_mean_net_excess_pp"],.05)
        self.assertAlmostEqual(proof["stress_mean_net_excess_pp"],-.05)
        self.assertEqual(proof["status"],"FIRST_SEEN_OBSERVATION_REUSED")
        self.assertEqual(proof["observation_source"],"2026-12-11")
        self.assertFalse(proof["promotion_allowed"])
        self.assertEqual(proof["independent_review"],"NO_SEPARATE_VALIDATION_RECEIPT")
        self.assertEqual(state["tracks"][track]["completed"],[settled])
        self.assertEqual(advance(state,[(today,report)],{},today,**args)[track],result)
        self.assertEqual(set(result["cost_stress"]),{"0.1","0.3","0.5"})

    def test_never_uses_missing_or_nonpositive_evidence(self):
        self.assertIsNone(normal_cost_followthrough([],None,score=score,summary=summary))
        r={"action":BUY,"excess_pp":.10,"end":"2026-12-08"}
        self.assertIsNone(normal_cost_followthrough([r],None,score=score,summary=summary))
