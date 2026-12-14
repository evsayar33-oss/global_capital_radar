"""Observed alternative capital flows; isolated from primary strategy evidence.

A provider is never used to fill another provider's missing date. A daily
observation does not imply a valid weekly/monthly/yearly signal.
"""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date,datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from horizons import analyze, describe, robust_flow
from secondary_sources import number,parse_etfiq,ETFIQ_URL

WAIT="BEKLE · alternatif kaynak araştırma aşamasında"
NY=ZoneInfo("America/New_York")

def recent(day,today,calendar):
    return (0<=(today-day).days<=7 and day in calendar
            and sum(d>day for d in calendar)<=1)

def suffix(raw,calendar):
    if not raw:return {}
    days=[]
    for d in reversed([x for x in calendar if x<=max(raw)]):
        if d not in raw:break
        days.append(d)
    return {d:raw[d] for d in sorted(days)}

def observed(symbol,provider,raw,today,calendar,meta,aum=None,*,retain_stale=False,aum_history=None):
    if not raw:raise ValueError("no source-native observations")
    if max(raw)>today or max(raw) not in calendar:
        raise ValueError("source data future or off calendar")
    raw=suffix(raw,calendar)
    if not raw or not 0<=(today-max(raw)).days<=7 or max(raw) not in calendar:
        raise ValueError("source data stale, future or off calendar")
    stale=not recent(max(raw),today,calendar)
    if stale and not retain_stale:
        raise ValueError("source data stale, future or off calendar")
    if not all(number(v) for v in raw.values()):raise ValueError("nonfinite source flow")
    days=sorted(raw);end=days[-1]
    h=analyze(raw,days,1e-6) if len(days)>=5 else {}
    from flow_metrics import daily_window
    for key in ("1H","1A","3A","1Y"):
        extra=daily_window(raw,calendar,end,key)
        if extra:
            current=h.setdefault(key,dict(strength="Geçmiş yetersiz",magnitude_percentile=None,reference_count=0))
            old=current.get("net_usd_m")
            if old is None or abs(old-extra["net_usd_m"])<=0.001:
                current.update(extra)
    # Same frozen statistical formulas as the primary research method, but
    # computed exclusively from this provider's contiguous source-native flow
    # and same-provider AUM. Never fill a primary gap with another vintage.
    from adaptive_flow import features, candidates, VERSION, PERIODS
    import hashlib
    native_aum={d:v/1e6 for d,v in (aum_history or {}).items() if d<=end and number(v) and v>0}
    scaled={d:v/1e6 for d,v in raw.items()}
    source_digest=hashlib.sha256(json.dumps({"flows":[[str(d),raw[d]] for d in days],"aum":[[str(d),native_aum[d]] for d in sorted(native_aum)]},separators=(',',':'),allow_nan=False).encode()).hexdigest()
    for key,v in h.items():
        v["action"]=WAIT
        if stale or key not in PERIODS:continue
        f=features(scaled,days,native_aum,sorted(native_aum),end,key)
        if f:
            # The calendar-aligned raw sum must agree with the reported total.
            if number(v.get("net_usd_m")) and abs(f["raw"]-v["net_usd_m"])<=.001:
                from raw_flow_research import features as raw_features
                f["raw_only_v1"]=raw_features(scaled,days,end,key)
                v.update(adaptive_version=VERSION,adaptive_features=f,adaptive_methods=candidates(f),
                         adaptive_source_digest=source_digest,adaptive_scope="SOURCE_SEPARATE_RESEARCH_ONLY")

    daily_past=[raw[d] for d in days[-53:-1]]
    daily_strength,daily_rank=describe(raw[end],daily_past)
    return dict(daily_observation=dict(strength=daily_strength,magnitude_percentile=daily_rank,reference_count=len(daily_past),
                                       **robust_flow(raw[end],daily_past)),
                status="STALE_REFERENCE" if stale else "OBSERVED",symbol=symbol,provider=provider,
                stale=stale,lag_sessions=sum(d>end for d in calendar),
                flow_asof=str(end),daily_flow_usd=raw[end],daily_count=len(raw),
                coverage_start=str(days[0]),coverage_end=str(end),
                horizons=h,provenance=meta,start_aum_usd=aum,
                role="SOURCE_SEPARATE_RESEARCH_ONLY",action="BEKLE · alternatif veri eski" if stale else WAIT)

def etfiq_history(symbol,today,calendar,reader):
    # Local import avoids a rotation/native_research import cycle.
    from native_research import parse_history,FLOW_URL
    p=json.loads(reader(FLOW_URL+symbol.lower()+".json"))
    raw,aum,meta=parse_history(p,symbol,today,calendar)
    result=observed(symbol,"ETFIQ_HISTORY",raw,today,calendar,meta,retain_stale=True,aum_history=aum)
    from horizons import boundary
    for key,h in result["horizons"].items():
        target=boundary(max(raw),key,1)
        previous=[d for d in calendar if d<=target]
        start=max(previous) if previous else None
        if start in aum and h.get("net_usd_m") is not None:
            h["flow_aum_pct"]=100*h["net_usd_m"]*1e6/aum[start]
            h["aum_asof"]=str(start)
        if result["stale"]:
            h["action"]="BEKLE · alternatif veri eski"
    return result

def etfiq_daily(symbol,today,calendar,daily):
    r=daily["funds"][symbol];d=date.fromisoformat(daily["source_date"])
    if r.get("status")!="OBSERVED":raise ValueError("daily fund unavailable")
    prior=[x for x in calendar if x<d]
    if not prior or str(max(prior))!=r.get("start_aum_date"):
        raise ValueError("daily beginning AUM date not previous session")
    result=observed(symbol,"ETFIQ_DAILY",{d:r["flow_usd"]},today,calendar,
                    dict(source="ETFIQ (etfiq.com)",source_url=ETFIQ_URL,units="USD",
                         historical_publication_time_verified=False),r["start_aum_usd"],retain_stale=True)
    result["daily_observation"].update(flow_aum_pct=100*r["flow_usd"]/r["start_aum_usd"],aum_asof=r["start_aum_date"])
    return result

def etfiq_first_seen_archive(root, today, calendar, now):
    """Recover only actual previously captured same-publisher daily observations.
    Never backdate a signal or splice the publisher's retrospective history.
    """
    import hashlib
    import re
    from collections import defaultdict
    folder=root/"history/secondary_flow"
    if not folder.is_dir():return {}
    # Bound scan to the newest 512 immutable captures; missing sessions remain gaps.
    files=sorted(folder.glob("*.json"))[-512:]
    rows=defaultdict(list)
    for path in files:
        try:
            if path.stat().st_size>256*1024:continue
            record=json.loads(path.read_text())
            captured=datetime.fromisoformat(record["captured_at_utc"])
            day=date.fromisoformat(record["source_date"])
            raw={k:v for k,v in record.items() if k not in ("captured_at_utc","content_sha256")}
            digest=hashlib.sha256(json.dumps(raw,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
            if (record["content_sha256"]!=digest or path.name!=f"{day}-{digest[:16]}.json"
                    or record.get("source_url")!=ETFIQ_URL or record.get("source")!="ETFIQ (etfiq.com)"
                    or captured.tzinfo is None or captured>now or captured.astimezone(NY).date()<day
                    or day>today or day not in calendar):continue
            previous=max((d for d in calendar if d<day),default=None)
            if previous is None:continue
            for symbol,fund in record["funds"].items():
                if (fund.get("status")=="OBSERVED" and number(fund.get("flow_usd"))
                        and number(fund.get("start_aum_usd")) and fund["start_aum_usd"]>0
                        and fund.get("start_aum_date")==str(previous)):
                    rows[symbol].append((day,captured,digest,fund["flow_usd"],previous,fund["start_aum_usd"]))
        except (OSError,ValueError,TypeError,KeyError,AttributeError):continue
    return dict(rows)


def etfiq_first_seen_history(symbol, records, today, calendar):
    first={}
    for day,clock,digest,flow,previous,aum in sorted(records.get(symbol,[])):
        # Earliest captured observation wins; later source revisions are not
        # retroactively substituted into the first-seen research lane.
        if day not in first:first[day]=(clock,digest,flow,previous,aum)
    raw={day:v[2] for day,v in first.items()}
    contiguous=suffix(raw,calendar)
    if len(contiguous)<5:raise ValueError("first-seen contiguous history incomplete")
    end=max(contiguous)
    # AUM is the actual previous-session value observed with this capture.
    aum={first[d][3]:first[d][4] for d in contiguous}
    result=observed(symbol,"ETFIQ_FIRST_SEEN_DAILY",contiguous,today,calendar,
                    dict(source="ETFIQ (etfiq.com)",source_url=ETFIQ_URL,units="USD",
                         first_seen_archive_only=True,independent_corroboration=False,
                         historical_publication_time_verified=False,
                         latest_captured_at=first[end][0].isoformat(),
                         capture_digests=[first[d][1] for d in sorted(contiguous)]),
                    retain_stale=True,aum_history=aum)
    return result


def issuer_history(root,symbol,today,calendar,now):
    # Use only first-observed dated issuer evidence, not retrospective revised values.
    path=root/"history/native_research/issuer_snapshots"/(symbol+".json")
    hist=json.loads(path.read_text())
    raw={}; provenance={}
    from macro_recovery import first_creation
    for ds,entry in hist.items():
        r=first_creation(entry)
        if r is None:continue
        d=date.fromisoformat(ds)
        if d>today or d not in calendar:continue
        if (r.get("status")!="OBSERVED" or r.get("creation_status")!="OBSERVED"
            or r.get("symbol")!=symbol or r.get("upstream_id")!="USCF"
            or r.get("source_date")!=ds or r.get("shares_precision")!="exact_integer"):
            continue
        seen=datetime.fromisoformat(r["first_seen_at"])
        if seen.tzinfo is None or seen>now or seen.astimezone(NY).date()<d:
            raise ValueError("issuer first-seen timestamp invalid")
        shares=r.get("net_created_shares");nav=r.get("nav_usd")
        if type(shares) is not int or not number(nav) or nav<=0:
            continue
        estimate=shares*nav
        if not number(r.get("estimated_creation_usd")) or abs(estimate-r["estimated_creation_usd"])>.01:
            continue
        raw[d]=estimate
        provenance[d]=dict(first_seen_at=r["first_seen_at"],source_url=r.get("source_url"),
                           creation_source_url=r.get("creation_source_url"),source_sha256=r.get("source_sha256"),
                           creation_source_sha256=r.get("creation_source_sha256"))
    if not raw:raise ValueError("no verified issuer creation history")
    return observed(symbol,"USCF_CREATION",raw,today,calendar,
                    dict(provenance[max(raw)],source="USCF",units="USD",
                         estimate_basis="published net created shares times same-date rounded NAV",
                         publication_intraday_verified=False),retain_stale=True)

def issuer_share_context(root,symbol,today,calendar,now):
    """Keep a dated shares/NAV estimate outside the ETF cash-flow inputs."""
    from source_recovery import estimate_adjacent
    path=root/"history/native_research/issuer_snapshots"/(symbol+".json")
    try:
        history=json.loads(path.read_text())
        valid={}
        for ds,row in history.items():
            day=date.fromisoformat(ds)
            if (day not in calendar or day>today or row.get("source_date")!=ds or row.get("symbol")!=symbol
                    or row.get("upstream_id")!="USCF" or not row.get("source_sha256")
                    or not number(row.get("shares")) or row["shares"]<=0
                    or not number(row.get("nav_usd")) or row["nav_usd"]<=0):
                continue
            seen=datetime.fromisoformat(row["first_seen_at"])
            if seen.tzinfo is not None and seen<=now and seen.astimezone(NY).date()>=day:
                valid[day]=row
        if len(valid)<2:return None
        previous,current=sorted(valid)[-2:]
        a,b=valid[previous],valid[current]
        value=estimate_adjacent(a,b,calendar)
        if value is None:return None
        return dict(role="SHARES_NAV_ESTIMATE_ONLY",asof=str(current),previous_date=str(previous),
                    fresh=recent(current,today,calendar),share_change=b["shares"]-a["shares"],
                    estimated_usd=value,source_sha256s=[a["source_sha256"],b["source_sha256"]])
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return None

def enrich_matching_daily(candidates):
    """Same ETFIQ publisher, exact day and flow; no cross-provider stitching."""
    daily=next((x for x in candidates if x.get("provider")=="ETFIQ_DAILY"),None)
    if not daily:
        return
    d=daily.get("daily_observation") or {}
    if not number(d.get("flow_aum_pct")) or not d.get("aum_asof"):
        return
    for h in candidates:
        if (h.get("provider")=="ETFIQ_HISTORY" and h.get("flow_asof")==daily.get("flow_asof")
            and h.get("daily_flow_usd")==daily.get("daily_flow_usd")):
            h.setdefault("daily_observation",{}).update(flow_aum_pct=d["flow_aum_pct"],aum_asof=d["aum_asof"])


def missing_horizons(candidates):
    return {key for key in ("1H","1A","3A","1Y")
            if not any(x.get("status")=="OBSERVED" and not x.get("stale")
                       and number((x.get("horizons") or {}).get(key,{}).get("net_usd_m"))
                       for x in candidates)}


def choose(candidates):
    # Prefer the most recent observed source; at the same date prefer a
    # complete source-native history, then exact published issuer creation.
    # The non-selected observations are retained for comparison, not merged.
    order={"ETFIQ_HISTORY":1,"ETFIQ_DAILY":0,"ETFIQ_FIRST_SEEN_DAILY":0,"USCF_CREATION":2,"PWD_DAILY_ROUNDED":-1,"FARSIDE_DAILY":0,"ISHARES_HISTORY":3,"SPDR_GOLD_HISTORY":3,"STATE_STREET_HISTORY":3}
    candidates=[c for c in candidates if c.get("status")=="OBSERVED" and not c.get("stale")]
    return max(candidates,key=lambda x:(x["flow_asof"],x["daily_count"]>=5,
                                       order[x["provider"]])) if candidates else None

def collect(root,assets,today,calendar,reader,now,*,state_street_reader=None):
    symbols={a["symbol"] for a in assets}
    if not calendar or not 0<=(today-max(calendar)).days<=5:
        return dict(status="UNAVAILABLE",reason="US session calendar missing/stale",assets={})
    try:daily=parse_etfiq(json.loads(reader(ETFIQ_URL)),today,symbols)
    except Exception as exc:daily=None;daily_error=type(exc).__name__+": "+str(exc)
    first_seen=etfiq_first_seen_archive(root,today,calendar,now)
    def one(row):
        sym=row["symbol"]; candidates=[];errors={}
        def attempt(name,fn):
            try:candidates.append(fn())
            except Exception as exc:errors[name]=type(exc).__name__+": "+str(exc)
        attempt("ETFIQ_HISTORY",lambda:etfiq_history(sym,today,calendar,reader))
        if daily is None:errors["ETFIQ_DAILY"]=daily_error
        else:attempt("ETFIQ_DAILY",lambda:etfiq_daily(sym,today,calendar,daily))
        if sym in ("USO","CPER"):attempt("USCF_CREATION",lambda:issuer_history(root,sym,today,calendar,now))
        from issuer_flow_history import FUNDS, collect as issuer_collect
        if sym in FUNDS:
            attempt("ISHARES_HISTORY",lambda:issuer_collect(sym,today,calendar,reader))
        if sym=="GLD":
            from gold_flow_history import collect as gold_collect
            attempt("SPDR_GOLD_HISTORY",lambda:gold_collect(today,calendar))
        from state_street_flow_history import FUNDS as STATE_STREET_FUNDS, collect as state_street_collect
        if sym in STATE_STREET_FUNDS and state_street_reader is not None:
            attempt("STATE_STREET_HISTORY",lambda:state_street_collect(sym,today,calendar,state_street_reader))
        enrich_matching_daily(candidates)
        if sym in first_seen and (not choose(candidates) or missing_horizons(candidates)):
            attempt("ETFIQ_FIRST_SEEN_DAILY",lambda:etfiq_first_seen_history(sym,first_seen,today,calendar))
        if not choose(candidates) or missing_horizons(candidates):
            from public_flow_source import collect as public_collect
            attempt("PWD_DAILY_ROUNDED",lambda:public_collect(sym,today,calendar,reader))
        if sym in ("IBIT","ETHA") and (not choose(candidates) or missing_horizons(candidates)):
            from public_flow_source import farside
            attempt("FARSIDE_DAILY",lambda:farside(sym,today,calendar,reader))
        selected=choose(candidates)
        primary_ok=not any(row.get(k) for k in ("error","stale","cached_source")) and bool(row.get("flow_asof"))
        result=dict(status="PRIMARY_OBSERVED" if primary_ok else "ALTERNATIVE_OBSERVED" if selected else "UNAVAILABLE",
                        selected=selected,candidates=candidates,errors=errors,
                        stale_reference=max((c for c in candidates if c.get("stale")),key=lambda c:(c["flow_asof"],c["daily_count"]),default=None),
                        primary_usable=primary_ok,production_eligible=False)
        if not primary_ok and not selected and sym in ("USO","CPER"):
            result["issuer_share_context"]=issuer_share_context(root,sym,today,calendar,now)
        return sym,result
    with ThreadPoolExecutor(max_workers=4) as pool:
        result=dict(pool.map(one,assets))
    count=sum(x["status"]=="ALTERNATIVE_OBSERVED" for x in result.values())
    unavailable=sum(x["status"]=="UNAVAILABLE" for x in result.values())
    stale_count=sum(x["stale_reference"] is not None for x in result.values())
    return dict(status="DEGRADED_RESEARCH_AVAILABLE" if count else "UNAVAILABLE" if unavailable else "PRIMARY_OBSERVED",
                alternative_count=count,unavailable_count=unavailable,stale_reference_count=stale_count,assets=result,
                policy="NO_MIXING_NO_PRODUCTION_PROMOTION")

def session_calendar(today,now):
    # A trading calendar is not a price feed. Include only closed NYSE
    # sessions, including early closes, and never infer missing flow values.
    import exchange_calendars as xcals
    import pandas as pd
    if now.tzinfo is None or now.astimezone(NY).date()!=today:
        raise ValueError("invalid session clock")
    cal=xcals.get_calendar("XNYS",start=str(today-timedelta(days=25*366)),end=str(today+timedelta(days=7)))
    # Range endpoints can be holidays/weekends, or outside the first/last
    # actual session of a bounded calendar. Filter actual session labels.
    first=today-timedelta(days=25*366)
    schedule=cal.schedule
    closes=pd.to_datetime(schedule["close"],utc=True)
    return [label.date() for label,close in zip(schedule.index,closes,strict=True)
            if first<=label.date()<=today and close<=pd.Timestamp(now)]


def live(root,assets,today,reader,now):
    try:
        calendar=session_calendar(today,now)
        from state_street_flow_history import download
        report=collect(root,assets,today,calendar,reader,now,state_street_reader=download)
        report["calendar_source"]="exchange_calendars XNYS"
        return report
    except Exception as exc:
        return dict(status="UNAVAILABLE",reason=type(exc).__name__+": "+str(exc),assets={})


def main():
    from rotation import ASSETS
    from radar import read
    from pathlib import Path
    now=datetime.now(timezone.utc);today=now.astimezone(NY).date()
    # PR smoke simulates ETFdb outage, calls actual alternative endpoints.
    rows=[dict(symbol=s,error="simulated primary unavailable") for s,_,_ in ASSETS]
    report=live(Path(__file__).resolve().parent,rows,today,read,now)
    for sym,r in report.get("assets",{}).items():
        s=r["selected"]
        print("CONTINUITY_RESULT "+json.dumps(dict(symbol=sym,status=r["status"],
               provider=s["provider"] if s else None,date=s["flow_asof"] if s else None,
               daily_count=s["daily_count"] if s else 0,precision=s["provenance"].get("precision") if s else None,errors=r["errors"]),ensure_ascii=False),flush=True)
    full=sum(any(c["status"]=="OBSERVED" and c["daily_count"]>=5 for c in x["candidates"])
             for x in report.get("assets",{}).values())
    count=report.get("alternative_count",0)
    print("CONTINUITY_SUMMARY "+json.dumps(dict(alternatives=count,source_native_histories=full,
              policy=report.get("policy"),reason=report.get("reason"))),flush=True)
    # Regression floor, not proof of strategy validation.
    return 0 if count>=8 and full>=8 else 1

if __name__=="__main__":raise SystemExit(main())


