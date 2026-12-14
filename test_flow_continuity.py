import unittest,json,tempfile
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from unittest.mock import patch
from flow_continuity import observed,choose,issuer_history,issuer_share_context,etfiq_daily,collect
from experiments import record,compare

class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.today=date(2026,11,24)
        self.calendar=[date(2026,11,d) for d in (13,16,17,18,19,20,23)]
        self.now=datetime(2026,11,24,14,tzinfo=timezone.utc)
    def test_gap_never_bridged_and_no_daily_signal(self):
        raw={self.calendar[0]:100,self.calendar[-1]:200}
        r=observed("SPY","ETFIQ_HISTORY",raw,self.today,self.calendar,{})
        self.assertEqual(r["daily_count"],1)
        self.assertEqual(r["horizons"],{})
        self.assertEqual(r["daily_flow_usd"],200)
        self.assertEqual(r["role"],"SOURCE_SEPARATE_RESEARCH_ONLY")
        with self.assertRaises(ValueError):
            observed("SPY","ETFIQ_HISTORY",{self.calendar[0]:100},self.today,self.calendar,{})
    def test_independent_selection(self):
        raw={d:100 for d in self.calendar}
        a=observed("USO","ETFIQ_HISTORY",raw,self.today,self.calendar,{})
        b=observed("USO","USCF_CREATION",{self.calendar[-1]:-500},self.today,self.calendar,{})
        self.assertEqual(choose([a,b])["provider"],"ETFIQ_HISTORY")
        self.assertEqual(a["daily_flow_usd"],100)
        self.assertEqual(b["daily_flow_usd"],-500)
        self.assertTrue(all(h["action"].startswith("BEKLE") for h in a["horizons"].values()))
    def test_issuer_exact_first_seen(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"history/native_research/issuer_snapshots"
            p.mkdir(parents=True)
            entry=dict(status="OBSERVED",creation_status="OBSERVED",symbol="USO",
                upstream_id="USCF",shares_precision="exact_integer",source_date="2026-11-23",
                first_seen_at="2026-11-24T13:00:00+00:00",net_created_shares=600000,
                nav_usd=133.31,estimated_creation_usd=79986000)
            (p/"USO.json").write_text(json.dumps({"2026-11-23":entry}))
            r=issuer_history(Path(td),"USO",self.today,self.calendar,self.now)
            self.assertEqual(r["daily_flow_usd"],79986000)
            self.assertEqual(r["daily_count"],1)
            self.assertEqual(r["horizons"],{})
            entry["first_seen_at"]="2026-11-25T13:00:00+00:00"
            (p/"USO.json").write_text(json.dumps({"2026-11-23":entry}))
            with self.assertRaises(ValueError):issuer_history(Path(td),"USO",self.today,self.calendar,self.now)
    def test_outage_does_not_create_wait_sample(self):
        h=dict(action="ALIM ADAYI",early_methods={"flow":"ALIM ADAYI"},experiment_version="early-v1")
        row=dict(symbol="GLD",error="403",horizons={"1H":h})
        with patch("experiments.Path.exists",return_value=False):
            record([row])
        self.assertNotIn("experiment_version",h)
        self.assertNotIn("early_methods",h)
        self.assertTrue(h["action"].startswith("BEKLE"))
        h["experiment_version"]="early-v1"
        with patch("experiments.persist_selection",side_effect=lambda x,y:x):
            self.assertEqual(compare([(self.today,{"assets":[row]})],{},self.today),{})
    def test_daily_requires_previous_session(self):
        daily={"source_date":"2026-11-23","funds":{"SPY":{"status":"OBSERVED","flow_usd":0,
                     "start_aum_usd":1000,"start_aum_date":"2026-11-20"}}}
        self.assertEqual(etfiq_daily("SPY",self.today,self.calendar,daily)["daily_flow_usd"],0)
        daily["funds"]["SPY"]["start_aum_date"]="2026-11-19"
        with self.assertRaises(ValueError):etfiq_daily("SPY",self.today,self.calendar,daily)


class StaleReferenceTests(unittest.TestCase):
    def test_stale_reference_is_never_selected(self):
        calendar=[date(2026,11,d) for d in (13,16,17,18,19,20,23,24)]
        raw={d:0 for d in calendar[:-2]}
        r=observed('SPY','ETFIQ_HISTORY',raw,date(2026,11,25),calendar,{},retain_stale=True)
        self.assertEqual(r['status'],'STALE_REFERENCE')
        self.assertEqual(r['lag_sessions'],2)
        self.assertEqual(r['daily_flow_usd'],0)
        self.assertIsNone(choose([r]))
        self.assertTrue(r['action'].startswith('BEKLE'))
        with self.assertRaises(ValueError):
            observed('SPY','ETFIQ_HISTORY',raw,date(2026,11,25),calendar,{})
        for bad in (date(2026,11,26),date(2026,11,22)):
            with self.assertRaises(ValueError):
                observed('SPY','ETFIQ_HISTORY',{**raw,bad:20},date(2026,11,25),calendar,{},retain_stale=True)

    def test_collect_reports_reference_without_counting_it_fresh(self):
        import flow_continuity
        stale=dict(status='STALE_REFERENCE',stale=True,flow_asof='2026-11-20',daily_count=10,
                   provider='ETFIQ_HISTORY',symbol='SPY')
        with patch.object(flow_continuity,'etfiq_history',return_value=stale):
            r=collect(Path('.'),[dict(symbol='SPY',error='403')],date(2026,11,25),
                      [date(2026,11,24)],lambda url:'{}',datetime(2026,11,25,tzinfo=timezone.utc))
        self.assertEqual(r['alternative_count'],0)
        self.assertEqual(r['unavailable_count'],1)
        self.assertIsNone(r['assets']['SPY']['selected'])
        self.assertEqual(r['assets']['SPY']['stale_reference'],stale)
        self.assertFalse(r['assets']['SPY']['production_eligible'])

    def test_history_aum_is_used_only_at_exact_period_start(self):
        import flow_continuity
        calendar=[date(2026,11,d) for d in (13,16,17,18,19,20,23,24)]
        raw={d:1000000 for d in calendar}
        with patch('native_research.parse_history',return_value=(raw,{date(2026,11,17):100000000},{})):
            r=flow_continuity.etfiq_history('SPY',date(2026,11,25),calendar,lambda url:'{}')
        self.assertEqual(r['horizons']['1H']['flow_aum_pct'],5)
        with patch('native_research.parse_history',return_value=(raw,{date(2026,11,16):100000000},{})):
            r=flow_continuity.etfiq_history('SPY',date(2026,11,25),calendar,lambda url:'{}')
        self.assertNotIn('flow_aum_pct',r['horizons']['1H'])


class SessionCalendarTests(unittest.TestCase):
    def test_no_price_dependency_and_early_close(self):
        from flow_continuity import session_calendar,live
        today=date(2026,11,27)
        before=datetime(2026,11,27,17,59,tzinfo=timezone.utc)
        after=datetime(2026,11,27,18,1,tzinfo=timezone.utc)
        self.assertEqual(session_calendar(today,before)[-1],date(2026,11,25))
        self.assertEqual(session_calendar(today,after)[-1],today)
        self.assertNotIn(date(2026,11,26),session_calendar(today,after))
        with patch("evaluate_rotation.prices",side_effect=RuntimeError("HTTP 429")), \
             patch("flow_continuity.collect",return_value={"assets":{}}) as collect_mock:
            result=live(Path("."),[],today,lambda url:"{}",after)
        self.assertEqual(result["calendar_source"],"exchange_calendars XNYS")
        self.assertEqual(collect_mock.call_args.args[3][-1],today)

    def test_non_session_bounds_and_weekend(self):
        from flow_continuity import session_calendar
        today=date(2026,11,29)
        now=datetime(2026,11,29,14,tzinfo=timezone.utc)
        sessions=session_calendar(today,now)
        self.assertEqual(sessions[-1],date(2026,11,27))
        self.assertTrue(all(d.weekday()<5 for d in sessions))
        self.assertGreaterEqual(sessions[0],today-timedelta(days=25*366))

    def test_regular_close_boundary(self):
        from flow_continuity import session_calendar
        today=date(2026,11,25)
        self.assertEqual(session_calendar(today,datetime(2026,11,25,20,59,tzinfo=timezone.utc))[-1],
                         date(2026,11,24))
        self.assertEqual(session_calendar(today,datetime(2026,11,25,21,1,tzinfo=timezone.utc))[-1],today)


class HorizonRecoveryTests(unittest.TestCase):
    def test_daily_aum_same_source_exact_match_only(self):
        from flow_continuity import enrich_matching_daily
        today=date(2026,11,24)
        days=[date(2026,11,d) for d in (16,17,18,19,20,23)]
        daily=etfiq_daily("SPY",today,days,{"source_date":"2026-11-23","funds":{"SPY":{
            "status":"OBSERVED","flow_usd":-20,"start_aum_usd":1000,"start_aum_date":"2026-11-20"}}})
        self.assertEqual(daily["daily_observation"]["flow_aum_pct"],-2)
        history=observed("SPY","ETFIQ_HISTORY",{d:-20 for d in days},today,days,{})
        other=dict(history,provider="OTHER",daily_observation={})
        mismatch=dict(history,daily_flow_usd=-21,daily_observation={})
        enrich_matching_daily([daily,history,other,mismatch])
        self.assertEqual(history["daily_observation"]["flow_aum_pct"],-2)
        self.assertEqual(history["daily_observation"]["aum_asof"],"2026-11-20")
        self.assertNotIn("flow_aum_pct",other["daily_observation"])
        self.assertNotIn("flow_aum_pct",mismatch["daily_observation"])

    def test_short_history_still_attempts_independent_source(self):
        from flow_continuity import missing_horizons
        day=date(2026,11,23)
        days=[date(2026,11,d) for d in (16,17,18,19,20,23)]
        current=observed("QQQ","ETFIQ_HISTORY",{d:100 for d in days},day,days,{})
        alternate=dict(current,provider="PWD_DAILY_ROUNDED",
                       horizons={"1A":{"net_usd_m":123}})
        self.assertIn("1A",missing_horizons([current]))
        with patch("flow_continuity.etfiq_history",return_value=current), \
             patch("public_flow_source.collect",return_value=alternate) as fallback:
            result=collect(Path("."),[{"symbol":"QQQ","error":"403"}],day,days,
                           lambda _:"{}",datetime(2026,11,23,23,tzinfo=timezone.utc))
        fallback.assert_called_once()
        self.assertEqual(len(result["assets"]["QQQ"]["candidates"]),2)
        self.assertNotIn("1A",missing_horizons(result["assets"]["QQQ"]["candidates"]))


class BlockedPrimaryTests(unittest.TestCase):
    def test_share_estimate_is_separate_and_requires_adjacent_sessions(self):
        days=[date(2026,12,d) for d in (1,2,3)]
        today=date(2026,12,4);now=datetime(2026,12,4,22,tzinfo=timezone.utc)
        row=dict(status="OBSERVED",symbol="CPER",upstream_id="USCF",shares_precision="exact_integer",
                 shares=14_800_000,nav_usd=33.80,first_seen_at=now.isoformat(),source_sha256="a"*64)
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"history/native_research/issuer_snapshots"
            p.mkdir(parents=True)
            for previous,expected in ((days[1],0),(days[0],None)):
                a,b=str(previous),str(days[2])
                (p/"CPER.json").write_text(json.dumps({a:{**row,"source_date":a},b:{**row,"source_date":b}}))
                result=issuer_share_context(Path(td),"CPER",today,days,now)
                if expected is None:self.assertIsNone(result)
                else:
                    self.assertEqual(result["estimated_usd"],expected)
                    self.assertEqual(result["role"],"SHARES_NAV_ESTIMATE_ONLY")
                    self.assertNotIn("daily_flow_usd",result)

    def test_exact_issuer_reference_is_kept_but_never_selected_when_stale(self):
        calendar=[date(2026,11,30),date(2026,12,1),date(2026,12,2),date(2026,12,3)]
        today=date(2026,12,4)
        now=datetime(2026,12,4,8,tzinfo=timezone.utc)
        record=dict(status="OBSERVED",creation_status="OBSERVED",symbol="CPER",upstream_id="USCF",
            shares_precision="exact_integer",source_date="2026-11-30",
            first_seen_at="2026-12-01T04:00:00+00:00",net_created_shares=50000,
            nav_usd=32.92,estimated_creation_usd=1646000)
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"history/native_research/issuer_snapshots"
            p.mkdir(parents=True)
            (p/"CPER.json").write_text(json.dumps({"2026-11-30":record}))
            r=issuer_history(Path(td),"CPER",today,calendar,now)
        self.assertEqual(r["status"],"STALE_REFERENCE")
        self.assertEqual(r["flow_asof"],"2026-11-30")
        self.assertEqual(r["daily_flow_usd"],1646000)
        self.assertEqual(r["horizons"],{})
        self.assertIsNone(choose([r]))

    def test_quality_keeps_distinct_http_failure_and_alternative_status(self):
        from validation import flow_quality
        checks=[dict(asset="CPER",source_error="HTTP Error 403: Forbidden",cached=False,stale=False),
                dict(asset="SPY",source_error="HTTP Error 403: Forbidden",cached=False,stale=False),
                dict(asset="GLD",source_error=None,cached=False,stale=False)]
        alternate={"assets":{"CPER":{"selected":None,"stale_reference":{"provider":"USCF_CREATION","flow_asof":"2026-11-30"}},
                             "SPY":{"selected":{"provider":"PWD_DAILY_ROUNDED","flow_asof":"2026-12-02"}}}}
        out=flow_quality(checks,alternate)
        self.assertEqual(out["primary_blocked_count"],2)
        self.assertEqual(out["primary_blocked_assets"]["CPER"]["causes"],["PRIMARY_HTTP_403"])
        self.assertIsNone(out["primary_blocked_assets"]["CPER"]["research_only_provider"])
        self.assertEqual(out["primary_blocked_assets"]["CPER"]["last_stale_date"],"2026-11-30")
        self.assertEqual(out["primary_blocked_assets"]["SPY"]["research_only_provider"],"PWD_DAILY_ROUNDED")



class FirstSeenArchiveTests(unittest.TestCase):
    def test_exact_capture_history_never_revises_or_bridges(self):
        import hashlib
        from flow_continuity import etfiq_first_seen_archive,etfiq_first_seen_history
        from secondary_sources import ETFIQ_URL
        days=[date(2026,12,d) for d in (1,2,3,4,7,8,9)]
        now=datetime(2026,12,10,20,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);folder=root/"history/secondary_flow";folder.mkdir(parents=True)
            def capture(day,prev,flow,clock,tamper=False):
                obj={"source":"ETFIQ (etfiq.com)","source_url":ETFIQ_URL,"source_date":str(day),
                     "funds":{"CPER":{"status":"OBSERVED","flow_usd":flow,"start_aum_usd":1000,
                                      "start_aum_date":str(prev)}}}
                h=hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
                p=folder/f"{day}-{h[:16]}.json"
                obj.update(captured_at_utc=clock.isoformat(),content_sha256=h)
                if tamper:obj["funds"]["CPER"]["flow_usd"]=999
                p.write_text(json.dumps(obj))
            for i,d in enumerate(days[1:],1):
                capture(d,days[i-1],10,datetime(d.year,d.month,d.day,23,tzinfo=timezone.utc))
            capture(days[-1],days[-2],500,now)
            capture(days[-2],days[-3],800,now,tamper=True)
            rec=etfiq_first_seen_archive(root,now.date(),days,now)
            r=etfiq_first_seen_history("CPER",rec,now.date(),days)
            self.assertEqual(r["daily_count"],6)
            self.assertEqual(r["daily_flow_usd"],10)
            self.assertFalse(r["provenance"]["independent_corroboration"])
            self.assertEqual(r["role"],"SOURCE_SEPARATE_RESEARCH_ONLY")
            rec["CPER"]=[x for x in rec["CPER"] if x[0]!=days[3]]
            with self.assertRaises(ValueError):
                etfiq_first_seen_history("CPER",rec,now.date(),days)
