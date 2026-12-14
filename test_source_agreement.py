import unittest
from datetime import date
from adaptive_flow import VERSION,BUY,WAIT
from alternative_forward import run,VERSION_ALT
from source_agreement import diagnostics,forward_rows,PROVIDER,METHODS

def candidate(provider,value,day="2026-12-11"):
    return {"symbol":"SPY","provider":provider,"flow_asof":day,"status":"OBSERVED","stale":False,
            "provenance":{"units":"USD"},"daily_flow_usd":value*1e6,
            "horizons":{"1H":{"adaptive_version":VERSION,"adaptive_source_digest":"a"*64 if provider=="ETFIQ_HISTORY" else "b"*64,
              "pressure_start":"2026-12-04","pressure_end":day,"directional_sessions":5,
              "adaptive_features":{"source_end":day,"raw":value,
                 "raw_only_v1":{"raw":value,"robust":2 if value>0 else -2}}}}}

def report(*rows):
    return {"seen_at":"2026-12-11T22:00:00+00:00","continuity":{"assets":{"SPY":{"candidates":list(rows)}}}}

class AgreementTests(unittest.TestCase):
    def test_conflict_and_date_mismatch_not_certified(self):
        a=candidate("ETFIQ_HISTORY",10);b=candidate("STATE_STREET_HISTORY",-11)
        r=report(a,b)
        self.assertEqual(diagnostics(r)["direction_conflicts"],1)
        self.assertEqual(forward_rows(r)[0]["horizons"]["1H"]["adaptive_methods"][METHODS[0]],WAIT)
        b["flow_asof"]="2026-12-10"
        self.assertFalse(forward_rows(r))
        self.assertFalse(diagnostics(r)["matched_assets"])

    def test_distinct_channel_pair_is_prospective_only(self):
        a=candidate("ETFIQ_HISTORY",10);b=candidate("STATE_STREET_HISTORY",11)
        r=report(a,b)
        self.assertFalse(diagnostics(r)["independent_upstream_proven"])
        state={"schema":VERSION_ALT,"providers":{}}
        day=date(2026,12,11)
        # Native report must contain complete features; isolate this new group
        # when testing the settlement contract.
        from unittest.mock import patch
        with patch("alternative_forward.current_provider_rows",return_value={PROVIDER:forward_rows(r)}):
            result=run(state,[(day,r)],{},day,outcome=lambda *x:None,score=lambda *x:0,summary=lambda a:{"n":len(a)},costs=(.10,))
        t=result[PROVIDER]["SPY/1H/"+METHODS[0]]
        self.assertEqual(t["pending"]["action"],BUY)
        self.assertEqual(t["pending"]["source_scope"],"CROSS_PUBLISHER_AGREEMENT_RESEARCH_ONLY")
        self.assertFalse(t["pending"]["agreement_evidence"]["independent_upstream_proven"])
        self.assertFalse(t["promotion_allowed"])
        self.assertEqual(t["exact"],0)

    def test_same_publisher_and_misaligned_horizon_rejected(self):
        a=candidate("ETFIQ_HISTORY",10);b=candidate("ETFIQ_DAILY",11)
        self.assertFalse(forward_rows(report(a,b)))
        b=candidate("STATE_STREET_HISTORY",11);b["horizons"]["1H"]["pressure_start"]="2026-12-03"
        self.assertFalse(forward_rows(report(a,b)))
