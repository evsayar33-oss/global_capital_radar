import base64,hashlib,json,unittest
from datetime import datetime,timezone,date
from peer_flow_learning import *
from adaptive_flow import BUY,REDUCE
from test_source_agreement import candidate,report
from alternative_forward import run,VERSION_ALT

NOW=datetime(2026,12,14,12,5,tzinfo=timezone.utc)

def fixture(gross=.02,n=3):
    allbits=(1<<len(NAMES))-1
    bit=1<<NAMES.index("gcr_publisher_agreement_v1:weekly_raw_robust:confirm")
    return {"schema":SCHEMA,"catalogue_sha":CATALOGUE_SHA,"methods":list(NAMES),"paper_approved":False,
            "live_allowed":False,"selection_permitted":False,"observed_at":int(NOW.timestamp())-60,
            "tracks":{"SPY/1G":{"groups":[[format(bit,"x"),n,0,n,gross],[format(allbits^bit,"x"),0,0,0,0]]}}}

def source(report):
    raw=json.dumps(report).encode()
    return lambda url,limit: {"object":{"sha":"a"*40,"type":"commit"}} if url.endswith("/git/ref/heads/main") else {"sha":"a"*40,"committer":{"date":NOW.isoformat()}} if "/git/commits/" in url else {
        "path":PATH,"type":"file","encoding":"base64","size":len(raw),
        "sha":hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest(),"content":base64.b64encode(raw).decode()}

class PeerLoop(unittest.TestCase):
    def test_waiting_and_real_descriptive_feedback(self):
        empty=fetch(NOW,source(fixture(0,0)))
        self.assertEqual(empty["status"],"WAITING_LOCAL_OUTCOMES")
        a=fetch(NOW,source(fixture()))
        self.assertEqual(a["status"],"FEEDBACK_VERIFIED")
        self.assertEqual(a["suggestions"][0]["feedback"],"POSITIVE_DESCRIPTIVE")
        state={"schema":VERSION_ALT,"providers":{}}
        admitted=admit(state,a,NOW.date())
        self.assertEqual(set(admitted),{"SPY/P01_robust_relaxed_v1","SPY/P02_robust_tight_v1"})
        old=json.loads(json.dumps(admitted))
        self.assertEqual(admit(state,empty,NOW.date()),old)
        self.assertFalse(any("gross" in v["feedback"] for v in old.values()))
        b=fetch(NOW,source(fixture(-.02)))
        self.assertIn("SPY/P03_robust_reverse_v1",admit(state,b,NOW.date()))

    def test_local_forward_and_integrity(self):
        state={"schema":VERSION_ALT,"providers":{}}
        feedback=fetch(NOW,source(fixture()))
        a=candidate("ETFIQ_HISTORY",10);b=candidate("STATE_STREET_HISTORY",12)
        # Native fixture includes real raw features in the provider-native shape.
        for c in (a,b):
            c["horizons"]["1H"]["adaptive_features"]["raw_only_v1"].update(ewma=2,rank=90,persistence=.8)
        r=report(a,b)
        r["seen_at"]=NOW.isoformat()
        day=NOW.date()
        # The source-native baseline and peer challenger are both retained.
        # Avoid relying on the intentionally minimal fixture's unrelated features.
        from unittest.mock import patch
        with patch("alternative_forward.current_provider_rows",return_value={}):
            result=run(state,[(day,r)],{},day,outcome=lambda *x:None,score=lambda *x:0,summary=lambda a:{"n":len(a)},costs=(.10,),peer_feedback=feedback)
        t=result[PROVIDER]["SPY/1H/P01_robust_relaxed_v1"]
        self.assertEqual(t["pending"]["action"],BUY)
        self.assertEqual(t["exact"],0)
        self.assertFalse(t["promotion_allowed"])
        self.assertEqual(t["pending"]["source_scope"],"PEER_DESIGN_LOCAL_PROSPECTIVE_ONLY")
        self.assertIn("P01_robust_relaxed_v1",t["pending"]["agreement_evidence"]["peer_admissions"])
        broken=fixture();broken["paper_approved"]=True
        self.assertEqual(fetch(NOW,source(broken))["status"],"SOURCE_UNAVAILABLE")
