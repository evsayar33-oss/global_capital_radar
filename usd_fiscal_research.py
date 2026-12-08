"""First-observed USD fiscal/stablecoin research; no trade direction or acceptance."""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics
from urllib.parse import urlencode

SCHEMA = "GCR.usd-fiscal-stablecoin.v1"
ROOT = Path("history/usd_fiscal_stablecoin")
STABLE = "https://stablecoins.llama.fi/stablecoincharts/all"
DEBT = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v2/accounting/od/debt_to_penny"
# FRED current vintages, not historical publication-time backtests.
FRED = {"DGS3MO": 7, "DFF": 7, "DGS10": 7, "DFII10": 7, "T10YIE": 7,
        "DTWEXBGS": 10, "CPIAUCSL": 75, "FYGFGDQ188S": 200,
        "SP500": 7, "NASDAQCOM": 7, "CBBTCUSD": 3, "DCOILWTICO": 10,
        "DEXJPUS": 10, "DEXUSEU": 10, "VIXCLS": 7, "WALCL": 14,
        "WTREGEN": 14, "RRPONTSYD": 7}
ETF={"GLD":7,"SLV":7,"CPER":7,"SGOV":7,"TLT":7,"USO":7,"TUR":7}
# Level changes for rate spreads; percentage changes for market price levels.
TARGETS = {"bill_policy_spread_bp": "difference", "DGS10": "difference",
           "DFII10": "difference", "term_10y_3m_bp": "difference",
           "DTWEXBGS": "percent", "SP500": "percent", "NASDAQCOM": "percent",
           "CBBTCUSD": "percent", "DCOILWTICO": "percent",
           "DEXJPUS": "percent", "DEXUSEU": "percent",
           **{k:"percent" for k in ETF}}
FEATURES = ("flow_7d", "flow_30d", "flow_90d", "flow_7d_z", "flow_7d_robust_z",
            "flow_7d_pct", "flow_30d_pct", "flow_90d_pct", "public_debt_growth_30d_pct",
            "public_debt_real_growth_yoy_approx_pct", "supply_change_vs_public_debt_pct",
            "usd_domestic_purchasing_power_yoy_pct", "real_yield_10y", "real_yield_change_7d", "term_spread_change_7d", "breakeven_change_7d", "net_liquidity_28d_pct")
HORIZONS = (7, 14, 30, 90)
PROVENANCE = {
    "law": "https://www.govinfo.gov/content/pkg/PLAW-119publ27/html/PLAW-119publ27.htm",
    "research": "https://www.bis.org/publications/working-paper-1270-stablecoins-and-safe-asset-prices",
    "treasury": "https://home.treasury.gov/news/press-releases/sb0121",
    "stablecoin_source": "https://api-docs.defillama.com/",
    "debt_source": "https://fiscaldata.treasury.gov/datasets/debt-to-the-penny/",
}

def canonical(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()

def digest(x):
    return hashlib.sha256(canonical(x)).hexdigest()

def number(x):
    if isinstance(x, bool): raise ValueError("boolean is not numeric")
    n = float(x)
    if not math.isfinite(n): raise ValueError("nonfinite")
    return n

def insert(rows, d, x, cutoff, positive=False):
    if d > cutoff: return  # exclude unfinished/current date
    n = number(x)
    if (positive and n <= 0) or d in rows: raise ValueError("invalid or duplicate observation")
    rows[d] = n

def stable_rows(raw, cutoff):
    data = json.loads(raw)
    if not isinstance(data, list): raise ValueError("stablecoin schema")
    out = {}
    for r in data:
        d = datetime.fromtimestamp(int(r["date"]), timezone.utc).date()
        if "peggedUSD" not in r.get("totalCirculating", {}): continue
        insert(out, d, r["totalCirculating"]["peggedUSD"], cutoff, True)
    if not out: raise ValueError("stablecoin empty")
    return out

def debt_rows(raw, cutoff):
    data = json.loads(raw)["data"]
    gross, public = {}, {}
    for r in data:
        d = date.fromisoformat(r["record_date"])
        a, b = number(r["tot_pub_debt_out_amt"]), number(r["debt_held_public_amt"])
        if b > a: raise ValueError("public debt exceeds gross")
        insert(gross, d, a, cutoff, True); insert(public, d, b, cutoff, True)
    if not gross: raise ValueError("debt empty")
    return gross, public

def point(rows, target, tolerance=0):
    d = max((x for x in rows if target-timedelta(days=tolerance) <= x <= target), default=None)
    return None if d is None else {"date": d.isoformat(), "value": rows[d]}

def fresh(rows, cutoff, max_age):
    return point(rows, cutoff, max_age)

def quarter_end(start):
    # FRED labels quarterly observations by the first day of the quarter.
    # Freshness is the age of the completed quarter, not of that label.
    if start.day != 1 or start.month not in (1, 4, 7, 10):
        raise ValueError("invalid quarterly FRED observation label")
    year, month = divmod(start.year * 12 + start.month - 1 + 3, 12)
    return date(year, month + 1, 1) - timedelta(days=1)

def market_point(key, rows, cutoff, max_age):
    if key != "FYGFGDQ188S":
        return fresh(rows, cutoff, max_age)
    eligible = [(d, quarter_end(d), v) for d, v in rows.items()]
    eligible = [(d, end, v) for d, end, v in eligible
                if 0 <= (cutoff - end).days <= max_age]
    if not eligible:
        return None
    d, end, v = max(eligible, key=lambda x: x[0])
    return {"date": d.isoformat(), "period_end": end.isoformat(), "value": v,
            "freshness_basis": "COMPLETED_QUARTER_END"}

def delta(a, b, mode="difference"):
    if a is None or b is None: return None
    if mode == "percent":
        return None if b == 0 else 100*(a/b-1)
    return a-b

def prior_point(rows, p, days, tolerance):
    if not p: return None
    return point(rows, date.fromisoformat(p["date"])-timedelta(days=days), tolerance)

def stable_features(rows, cutoff):
    p = fresh(rows, cutoff, 2)
    if not p: return {}, {}
    inputs={"current":p}; features={}
    for n in (7,30,90):
        prev=prior_point(rows,p,n,0)
        if prev:
            inputs[str(n)]=prev
            features[f"flow_{n}d"]=p["value"]-prev["value"]
            features[f"flow_{n}d_pct"]=delta(p["value"],prev["value"],"percent")
    # Nonoverlapping previous weekly increments, excluding current week.
    anchor=date.fromisoformat(p["date"]); sample=[]
    for i in range(1,27):
        a,b=rows.get(anchor-timedelta(days=7*i)),rows.get(anchor-timedelta(days=7*(i+1)))
        if a is not None and b is not None: sample.append(a-b)
    inputs["prior_weekly_changes"]=sample
    x=features.get("flow_7d")
    if x is not None and len(sample)>=12:
        sd=statistics.stdev(sample); med=statistics.median(sample)
        mad=statistics.median(abs(v-med) for v in sample)
        if sd>0: features["flow_7d_z"]=(x-statistics.mean(sample))/sd
        if mad>0: features["flow_7d_robust_z"]=(x-med)/(1.4826*mad)
    return features, inputs

def series_receipt(rows, meta):
    return {"source": meta, "series_samples":len(rows),
            "normalized_series_sha256":digest([[d.isoformat(),rows[d]] for d in sorted(rows)])}

def assemble(now, data, provenance, errors):
    cutoff=now.date()-timedelta(days=1)
    stable=data.get("stable",{})
    features,stable_inputs=stable_features(stable,cutoff)
    values={}; inputs={}
    for key,age in {**FRED,**ETF,"gross_debt":7,"public_debt":7}.items():
        rows=data.get(key,{})
        p=market_point(key,rows,cutoff,age)
        if p:
            old=prior_point(rows,p,7,4) if age<=14 else None
            values[key]={**p,"baseline_7d":old}
            inputs[key]=p
    def matched(a,b):
        aa,bb=data.get(a,{}),data.get(b,{})
        rows={d:(aa[d]-bb[d])*100 for d in aa.keys() & bb.keys() if d<=cutoff}
        p=fresh(rows,cutoff,7)
        if p:
            d=date.fromisoformat(p["date"])
            return {**p,"baseline_7d":prior_point(rows,p,7,4),
                    "components":{a:aa[d],b:bb[d]}}
    for name,a,b in (("bill_policy_spread_bp","DGS3MO","DFF"),("term_10y_3m_bp","DGS10","DGS3MO")):
        v=matched(a,b)
        if v: values[name]=v
    fiscal={}
    for key in ("public_debt","gross_debt"):
        if key in values:
            p=values[key]
            for n in (30,365):
                old=prior_point(data[key],p,n,7)
                if old:
                    fiscal[key+f"_growth_{n}d_pct"]=delta(p["value"],old["value"],"percent")
                    inputs[key+f"_prior_{n}d"]=old
    if "CPIAUCSL" in values:
        p=values["CPIAUCSL"]; d=date.fromisoformat(p["date"])
        old=data["CPIAUCSL"].get(date(d.year-1,d.month,1))
        if old is not None and old>0:
            fiscal["cpi_yoy_pct"]=delta(p["value"],old,"percent"); inputs["cpi_prior_year"]=old
            fiscal["usd_domestic_purchasing_power_yoy_pct"]=100*(old/p["value"]-1)
    if "public_debt_growth_365d_pct" in fiscal and "cpi_yoy_pct" in fiscal:
        fiscal["public_debt_real_growth_yoy_approx_pct"]=100*((1+fiscal["public_debt_growth_365d_pct"]/100)/(1+fiscal["cpi_yoy_pct"]/100)-1)
    # Sensitivity, not observed reserve demand. Aggregate supply includes non-fiat-backed tokens.
    scenarios=[]
    if "flow_30d" in features:
        for reserve_share in (0,.5,1):
            for substitution_share in (0,.5,1):
                scenarios.append({"reserve_share_assumption":reserve_share,"substitution_share_assumption":substitution_share,
                                  "hypothetical_net_bill_demand_usd":features["flow_30d"]*reserve_share*(1-substitution_share)})
    if "flow_30d" in features and "public_debt" in values:
        fiscal["supply_change_vs_public_debt_pct"]=100*features["flow_30d"]/values["public_debt"]["value"]
    # Fed balance sheet minus TGA minus overnight reverse repo, same date;
    # all in USD millions, explicitly a proxy rather than a money-supply measure.
    a,b,c=(data.get(k,{}) for k in ("WALCL","WTREGEN","RRPONTSYD"))
    liquidity={d:a[d]-b[d]-1000*c[d] for d in a.keys() & b.keys() & c.keys()}
    lp=fresh(liquidity,cutoff,14)
    if lp:
        d=date.fromisoformat(lp["date"])
        values["fed_net_liquidity_proxy_musd"]={**lp,"components":{"WALCL":a[d],"WTREGEN":b[d],"RRPONTSYD":c[d]}}
        old=prior_point(liquidity,lp,28,7)
        if old and old["value"]>0:
            fiscal["net_liquidity_28d_pct"]=delta(lp["value"],old["value"],"percent")
            inputs["net_liquidity_prior_28d"]=old
    # Also test fiscal pressure, inflation erosion and real yield as separate factors.
    features.update({k:v for k,v in fiscal.items() if k in FEATURES})
    if "DFII10" in values: features["real_yield_10y"]=values["DFII10"]["value"]
    for key,name in (("DFII10","real_yield_change_7d"),("term_10y_3m_bp","term_spread_change_7d"),("T10YIE","breakeven_change_7d")):
        v=values.get(key,{})
        if v.get("baseline_7d"):features[name]=v["value"]-v["baseline_7d"]["value"]
    missing=[k for k in (*FRED,*ETF) if k not in values]+[k for k in ("gross_debt","public_debt","bill_policy_spread_bp","term_10y_3m_bp") if k not in values]
    if "flow_7d" not in features: missing.append("stablecoin_current_or_7d_history")
    row={"schema":SCHEMA,"observed_at":now.isoformat(),"status":"PARTIAL" if missing or errors else "OBSERVED",
         "research_only":True,"trade_authorized":False,"paper_approved":False,
         "historical_vintage_verified":False,"stablecoin_supply_proxy_not_issuer_reserves":True,
         "features":features,"stablecoin_inputs":stable_inputs,"market_values":values,
         "fiscal_context":fiscal,"calculation_inputs":inputs,"scenario_not_forecast":scenarios,
         "missing":sorted(set(missing)),"source_errors":errors,"source_receipts":provenance}
    return {**row,"sha256":digest(row)}

def collect(now, reader, fred_reader, price_reader=None):
    cutoff=now.date()-timedelta(days=1)
    data={}; provenance={}; errors={}
    def one(name):
        if name=="stable":
            raw=reader(STABLE); rows=stable_rows(raw,cutoff)
            return {"stable":rows},{"stable":series_receipt(rows,{"source":"DefiLlama","url":STABLE,
                  "basis":"reported USD-pegged units, not verified fiat reserves"})}
        if name=="debt":
            url=DEBT+"?"+urlencode({"fields":"record_date,tot_pub_debt_out_amt,debt_held_public_amt",
              "filter":"record_date:gte:"+str(cutoff-timedelta(days=400)), "sort":"-record_date","page[size]":500})
            gross,public=debt_rows(reader(url),cutoff)
            return {"gross_debt":gross,"public_debt":public},{k:series_receipt(v,{"source":"US Treasury Fiscal Data","url":DEBT}) for k,v in (("gross_debt",gross),("public_debt",public))}
        if name in ETF:
            bars=price_reader(name,cutoff-timedelta(days=35),now.date())
            rows={}
            for d,bar in bars.items():
                if bar:insert(rows,d,bar[1],cutoff,True)
            if not rows:raise ValueError("no ETF marks")
            return {name:rows},{name:series_receipt(rows,{"source":"Yahoo Finance via existing GCR adjusted-close reader","symbol":name,"basis":"ETF proxy, not underlying spot index; current adjustment vintage"})}
        from macro_sources import H10, fresh_series
        primary_error = None
        try:
            rows,meta=fred_reader(name)
            valid={}
            for d,v in rows.items(): insert(valid,d,v,cutoff)
            if not valid: raise ValueError("no finite completed observations")
            if name == "FYGFGDQ188S":
                # Reject invalid labels at the source boundary. No partial
                # quarter may enter a completed-period research snapshot.
                valid = {d:v for d,v in valid.items() if quarter_end(d)<=cutoff}
                if not valid: raise ValueError("no completed quarterly observations")
            if name in H10 and fresh(valid,cutoff,FRED[name]) is None:
                raise ValueError("FRED exchange rate stale")
        except Exception as exc:
            if name not in H10:
                raise
            primary_error = type(exc).__name__
            rows,meta=fresh_series(name,now.date(),reader,FRED[name])
            valid={}
            for d,v in rows.items(): insert(valid,d,v,cutoff,True)
            if not valid or fresh(valid,cutoff,FRED[name]) is None:
                raise ValueError("H10 completed exchange rate unavailable")
        # Allowlist source metadata; never persist authenticated URLs or exceptions.
        provenance={"source":meta.get("source","FRED"),"series":name,
                    "url":"https://fred.stlouisfed.org/series/"+name,"basis":"current vintage"}
        if primary_error is not None:
            provenance.update(url=meta["source_urls"][0], source_urls=meta["source_urls"],
                              source_sha256=meta["source_sha256"],
                              source_series=meta["source_series"], basis=meta["observation_basis"],
                              historical_vintage_verified=False,primary_error=primary_error)
        return {name:valid},{name:series_receipt(valid,provenance)}
    def safe(name):
        try:return name,one(name),None
        except Exception as exc:return name,None,type(exc).__name__
    with ThreadPoolExecutor(max_workers=8) as pool:
        for name,result,error in pool.map(safe, ["stable","debt",*FRED,*(ETF if price_reader else ())]):
            if error: errors[name]=error
            else:
                d,p=result;data.update(d);provenance.update(p)
    return assemble(now,data,provenance,errors)

def validate(row):
    if row.get("schema")!=SCHEMA or row.get("research_only") is not True or row.get("trade_authorized") is not False or row.get("paper_approved") is not False:
        raise ValueError("research boundary")
    if digest({k:v for k,v in row.items() if k!="sha256"})!=row.get("sha256"):
        raise ValueError("snapshot digest mismatch")
    t=datetime.fromisoformat(row["observed_at"])
    if t.utcoffset()!=timedelta(0): raise ValueError("UTC required")
    cutoff=(t.date()-timedelta(days=1)).isoformat()
    if any(v["date"]>cutoff for v in row["market_values"].values()):raise ValueError("future market date")
    q=row["market_values"].get("FYGFGDQ188S", {})
    if "period_end" in q and (q["period_end"] != quarter_end(date.fromisoformat(q["date"])).isoformat()
                              or q["period_end"] > cutoff):
        raise ValueError("invalid or future quarter end")
    if row["stablecoin_inputs"].get("current",{}).get("date","")>cutoff:raise ValueError("future supply date")
    return t

def sign(x):
    return (x>0)-(x<0)

def evaluate(events):
    # One first valid frozen snapshot/day. No backfill or revised target
    # replacement; use first later *observed* exact target-date-or-later mark.
    from bisect import bisect_left
    ordered=[(validate(r),r) for r in sorted(events,key=lambda x:x["observed_at"])]
    clocks=[t.date() for t,_ in ordered]
    tracks=[]; pending_tracks=0
    for f in FEATURES:
        for target,mode in TARGETS.items():
            for h in HORIZONS:
                matched=[];last_end=None;pending=0;expired=0;seen=set()
                for t,r in ordered:
                    x=r["features"].get(f);p=r["market_values"].get(target)
                    if x is None or not p or not p.get("baseline_7d") or x==0:continue
                    if t.date() in seen or (last_end and t<=last_end): continue
                    seen.add(t.date())
                    due=t.date()+timedelta(days=h)
                    future=next(((u,q["market_values"][target]) for u,q in ordered[bisect_left(clocks,due):bisect_left(clocks,due+timedelta(days=8))]
                         if due<=u.date()<=due+timedelta(days=7) and target in q["market_values"]
                         and q["market_values"][target]["date"]>=due.isoformat()
                         and q["market_values"][target]["date"]>p["date"]),None)
                    if not future:
                        if ordered[-1][0].date()>due+timedelta(days=7):expired+=1
                        else:pending+=1
                        continue
                    u,q=future
                    actual=delta(q["value"],p["value"],mode)
                    baseline=delta(p["value"],p["baseline_7d"]["value"],mode)
                    if actual is None or baseline is None:continue
                    last_end=u
                    matched.append((x,actual,baseline))
                n=len(matched)
                if pending:pending_tracks+=2
                if not n and not expired:continue
                # Both polarities preserved: one is never selected on the same OOS data.
                for direction in (1,-1):
                    hit=sum(sign(x)*direction==sign(y) for x,y,_ in matched)
                    base=sum(sign(b)==sign(y) for _,y,b in matched)
                    tracks.append({"feature":f,"target":target,"horizon_days":h,"polarity":direction,
                                   "nonoverlap_matched_n":n,"pending_n":pending,"expired_unpriced_n":expired,
                                   "directional_hits":hit,"momentum_hits":base,
                                   "mean_signed_response":sum(sign(x)*direction*y for x,y,_ in matched)/n if n else None,
                                   "status":"INSUFFICIENT_SAMPLE" if n<30 else "REVIEW_ONLY_NO_ACCEPT"})
    return {"schema":SCHEMA,"research_only":True,"trade_authorized":False,
            "paper_approved":False,"first_observed_days":len(set(clocks)),
            "registered_tracks":len(FEATURES)*len(TARGETS)*len(HORIZONS)*2,
            "pending_tracks":pending_tracks,
            "method":"Nonoverlap prospective directional comparison, no statistical or live approval",
            "tracks":tracks,"event_count":len(ordered),
            "event_set_sha256":digest(sorted((r["observed_at"],r["sha256"]) for _,r in ordered))}

def atomic(path,obj):
    tmp=path.with_suffix(".tmp"); tmp.write_bytes(canonical(obj)+b"\n");tmp.replace(path)

def persist(root,row):
    validate(row);root.mkdir(parents=True,exist_ok=True)
    folder=root/"events";folder.mkdir(exist_ok=True)
    # one first observation per UTC day; if its data is incomplete, a later
    # materially different complete/partial input is kept as a new variant.
    stamp=row["observed_at"][:10]
    fingerprint=digest({k:row[k] for k in ("features","market_values","fiscal_context","missing","source_errors")})[:16]
    event=folder/f"{stamp}-{fingerprint}.json"
    if not event.exists():
        atomic(event,row)
    else:
        row=json.loads(event.read_bytes());validate(row)
    events=[json.loads(p.read_bytes()) for p in sorted(folder.glob("*.json"))]
    for e in events: validate(e)
    atomic(root/"latest.json",row)
    result=evaluate(events)
    result["latest_event_sha256"]=row["sha256"]
    result["sha256"]=digest(result)
    atomic(root/"summary.json",result)
    return result

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path, default=ROOT)
    parser.add_argument("--require-core",action="store_true",help="read-only smoke fails if essential current sources missing")
    args=parser.parse_args()
    from radar import read,fred_with_source
    from evaluate_rotation import prices
    row=collect(datetime.now(timezone.utc),read,fred_with_source,prices)
    result=persist(args.out,row)
    print("USD_FISCAL_RESEARCH",row["status"],"missing",row["missing"],
          "first_observed_days",result["first_observed_days"],"no_trade_authority")
    if args.require_core and ("flow_7d" not in row["features"] or any(k not in row["market_values"] for k in ("public_debt","bill_policy_spread_bp","DTWEXBGS"))):
        raise SystemExit("USD_FISCAL_CORE_SOURCE_UNVERIFIED")
    # Partial provider data explicitly persisted and not treated as an
    # observation of zero or a successful validation.

if __name__=="__main__":main()
