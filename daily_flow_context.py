"""Independent daily (not weekly or intraday) ETFIQ flow-context transforms."""
from datetime import date
from statistics import mean
from adaptive_flow import zscore,number

SCHEMA="ETFIQ_DAILY_FLOW_CONTEXT_V1"

def features(raw,days,aum,calendar,meta):
    if not days or days!=sorted(set(raw)) or meta.get("source")!="ETFIQ":
        raise ValueError("Daily ETF flow identity")
    end=days[-1]
    exact=[d for d in calendar if days[0]<=d<=end]
    if exact!=days:raise ValueError("Daily flow history has a calendar gap")
    values=[raw[d]/1e6 for d in days[-61:]]
    x=values[-1];past=values[:-1]
    if not all(number(v) for v in values):raise ValueError("Nonfinite daily flow")
    scale=sum(abs(v) for v in values[-20:])
    acceleration=x-values[-2] if len(values)>=2 else None
    delta=[b-a for a,b in zip(past,past[1:])]
    last5=values[-5:]
    persistence=(sum(1 for v in last5 if v>0)-sum(1 for v in last5 if v<0))/len(last5)
    previous=next((d for d in reversed(calendar) if d<end),None)
    basis=aum.get(previous)
    return {"schema":SCHEMA,"status":"OBSERVED","source":"ETFIQ","source_date":str(end),
            "source_digest":meta["source_digest"],"historical_publication_time_verified":False,
            "lookback_observed_sessions":len(past),"daily_flow_usd_m":x,
            "signed_raw_z":zscore(x,list(reversed(past))),
            "ewma_raw_z":zscore(x,list(reversed(past)),"ewma"),
            "acceleration_raw_robust_z":zscore(acceleration,delta,"robust"),
            "five_session_persistence":persistence if len(last5)==5 else None,
            "twenty_session_pressure_pct":100*sum(values[-20:])/scale if len(values)>=20 and scale>0 else None,
            "daily_flow_aum_pct":100*raw[end]/basis if number(basis) and basis>0 else None,
            "aum_asof":str(previous) if number(basis) and basis>0 else None,
            "research_only":True,"production_proxy_allowed":False}

def relative_ranks(rows):
    # Same source date and normalized comparable metric; never rank stale
    # funds against today's cash flow or use unnormalized dollar sizes.
    by={}
    for row in rows:
        f=row.get("daily_research_context",{})
        if f.get("status")=="OBSERVED" and number(f.get("signed_raw_z")):
            by.setdefault(f["source_date"],[]).append((row,f))
    for group in by.values():
        if len(group)<4:continue
        for _,r in group:
            x=r["signed_raw_z"];n=len(group)
            rank=(sum(v["signed_raw_z"]<x for _,v in group)+.5*sum(v["signed_raw_z"]==x for _,v in group))/n
            r["same_date_z_rank_signed"]=2*rank-1
            r["same_date_rank_count"]=n
