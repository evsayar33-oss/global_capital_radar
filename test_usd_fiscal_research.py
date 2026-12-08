import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import usd_fiscal_research as u

T=datetime(2026,12,5,tzinfo=timezone.utc)

def supply():
    d=T.date()-timedelta(days=1)
    return {d-timedelta(days=i): 300e9-i*1e8+i*i*1000 for i in range(220)}

def row(t, val, flow=10., baseline=100.):
    r=u.assemble(t,{}, {}, {})
    r.pop("sha256")
    r["features"]={"flow_7d":flow};r["market_values"]={"DTWEXBGS":{"date":str(t.date()-timedelta(days=1)),"value":val,"baseline_7d":{"date":str(t.date()-timedelta(days=8)),"value":baseline}}}
    return {**r,"sha256":u.digest(r)}

class Tests(unittest.TestCase):
    def test_supply_no_current_or_duplicate_no_fill(self):
        def raw(ds):return json.dumps([{"date":str(int(datetime.combine(d,datetime.min.time(),timezone.utc).timestamp())),"totalCirculating":{"peggedUSD":v}} for d,v in ds])
        d=T.date()-timedelta(days=1)
        self.assertEqual(u.stable_rows(raw([(d,20),(T.date(),99)]),d),{d:20.})
        with self.assertRaises(ValueError):u.stable_rows(raw([(d,20),(d,20)]),d)
        s=supply();s.pop(d-timedelta(days=7))
        f,_=u.stable_features(s,d);self.assertNotIn("flow_7d",f);self.assertIn("flow_30d",f)
    def test_fiscal_and_matched_date_and_scenarios(self):
        d=T.date()-timedelta(days=1)
        data={"stable":supply(),"DGS3MO":{d:4,d-timedelta(days=1):4.2},"DFF":{d-timedelta(days=1):4.5},"DGS10":{d:4.7},"public_debt":{d:30e12,d-timedelta(days=365):29e12},"gross_debt":{d:40e12},"CPIAUCSL":{date(2026,11,1):310,date(2025,11,1):300}}
        x=u.assemble(T,data,{},{});u.validate(x)
        self.assertEqual(x["market_values"]["bill_policy_spread_bp"]["date"],str(d-timedelta(days=1)))
        self.assertAlmostEqual(x["market_values"]["bill_policy_spread_bp"]["value"],-30)
        self.assertAlmostEqual(x["fiscal_context"]["usd_domestic_purchasing_power_yoy_pct"],100*(300/310-1))
        self.assertEqual(len(x["scenario_not_forecast"]),9)
        self.assertEqual(x["scenario_not_forecast"][0]["hypothetical_net_bill_demand_usd"],0)
        self.assertEqual(x["scenario_not_forecast"][-1]["hypothetical_net_bill_demand_usd"],0)
        self.assertFalse(x["trade_authorized"]);self.assertEqual(x["status"],"PARTIAL")
    def test_forward_first_observed_nonoverlap_and_reverse(self):
        rows=[row(T,101),row(T+timedelta(days=1),101.5),row(T+timedelta(days=8),105),row(T+timedelta(days=9),104)]
        s=u.evaluate(rows);track=next(x for x in s["tracks"] if x["feature"]=="flow_7d" and x["target"]=="DTWEXBGS" and x["horizon_days"]==7 and x["polarity"]==1)
        self.assertEqual(track["nonoverlap_matched_n"],1);self.assertEqual(track["directional_hits"],1);self.assertEqual(track["status"],"INSUFFICIENT_SAMPLE")
        inv=next(x for x in s["tracks"] if x["feature"]=="flow_7d" and x["target"]=="DTWEXBGS" and x["horizon_days"]==7 and x["polarity"]==-1)
        self.assertEqual(inv["directional_hits"],0)
        self.assertFalse(s["trade_authorized"])
    def test_immutable_duplicate_and_corruption(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);r=row(T,101);u.persist(root,r)
            later=row(T+timedelta(hours=1),101);u.persist(root,later)
            self.assertEqual(len(list((root/"events").glob("*.json"))),1)
            self.assertEqual(json.loads((root/"latest.json").read_bytes())["sha256"],r["sha256"])
            r["features"]["flow_7d"]=0
            with self.assertRaises(ValueError):u.persist(root,r)
    def test_unavailable_never_fake_positive(self):
        def fail(*a):raise RuntimeError("PRIVATE API KEY")
        x=u.collect(T,fail,fail);self.assertFalse(x["features"])
        self.assertEqual(x["status"],"PARTIAL");self.assertNotIn("PRIVATE",json.dumps(x))
        self.assertEqual(u.evaluate([x])["tracks"],[])

class QuarterlyClockTests(unittest.TestCase):
    def test_completed_quarter_is_not_stale_at_start_label_age(self):
        now=datetime(2026,12,8,tzinfo=timezone.utc)
        old=date(2026,4,1)
        row=u.assemble(now,{"FYGFGDQ188S":{old:97.36667}}, {}, {})
        p=row["market_values"]["FYGFGDQ188S"]
        self.assertEqual(p["date"],"2026-04-01")
        self.assertEqual(p["period_end"],"2026-06-30")
        self.assertEqual(p["value"],97.36667)
        self.assertNotIn("FYGFGDQ188S",row["missing"])
        u.validate(row)

    def test_unfinished_quarter_and_stale_history_never_pass(self):
        key="FYGFGDQ188S"
        rows={date(2026,4,1):97.,date(2026,10,1):99.}
        p=u.market_point(key,rows,date(2026,12,7),200)
        self.assertEqual(p["value"],97.)
        self.assertIsNone(u.market_point(key,{date(2025,10,1):100.},date(2026,12,7),200))
        self.assertEqual(u.market_point(key,rows,date(2026,12,31),200)["value"],99.)
        with self.assertRaises(ValueError):
            u.market_point(key,{date(2026,4,2):100.},date(2026,12,7),200)

    def test_collect_rejects_future_quarter_and_preserves_native_source(self):
        def fred(key):
            if key == "FYGFGDQ188S":
                return {date(2026,4,1):97.,date(2026,10,1):99.},{"source":"FRED API"}
            raise ValueError("missing")
        def reader(url):raise ValueError("missing")
        row=u.collect(T,reader,fred)
        self.assertEqual(row["market_values"]["FYGFGDQ188S"]["value"],97.)
        self.assertEqual(row["source_receipts"]["FYGFGDQ188S"]["series_samples"],1)

class H10FiscalTests(unittest.TestCase):
    def test_stale_fx_recovers_with_native_provenance(self):
        from test_macro_sources import h10_fixture
        now=datetime(2026,12,7,tzinfo=timezone.utc)
        def fred(key):
            if key in ("DEXJPUS","DEXUSEU"):
                return {date(2026,11,20):150.0},{"source":"FRED"}
            raise RuntimeError("PRIVATE SECRET")
        def reader(url):
            if "dat00_ja.htm" in url:return h10_fixture("DEXJPUS",[("3-DEC-25","150"),("4-DEC-26","160")])
            if "dat00_eu.htm" in url:return h10_fixture("DEXUSEU",[("3-DEC-25","1.1"),("4-DEC-26","1.08")])
            raise RuntimeError("PRIVATE SECRET")
        x=u.collect(now,reader,fred)
        for key,value in [("DEXJPUS",160),("DEXUSEU",1.08)]:
            self.assertEqual(x["market_values"][key]["value"],value)
            source=x["source_receipts"][key]["source"]
            self.assertEqual(source["source"],"Federal Reserve Board H.10")
            self.assertIn("federalreserve.gov",source["url"])
            self.assertFalse(source["historical_vintage_verified"])
            self.assertNotIn(key,x["missing"])
        self.assertNotIn("PRIVATE",json.dumps(x))

if __name__=="__main__":unittest.main()
