"""Cross-publisher flow comparisons, never certified independent upstream data.

Use two different publication channels, one issuer-derived. No stitched series,
no historical admission, no substitution into primary flow, no trade approval.
"""
import hashlib
import json
from datetime import date
from adaptive_flow import number, sign, action, WAIT, VERSION
from raw_flow_research import candidates, METHODS as RAW

PROVIDER="PUBLISHER_AGREEMENT_V1"
METHODS=("C01_same_direction_v1","C02_agreed_robust_anomaly_v1")
ISSUERS=("ISHARES_HISTORY","STATE_STREET_HISTORY","SPDR_GOLD_HISTORY","USCF_CREATION")
AGGREGATOR="ETFIQ_HISTORY"

def valid_candidate(c,symbol):
    if (c.get("symbol")!=symbol or c.get("status")!="OBSERVED" or c.get("stale")
            or c.get("provider") not in (*ISSUERS,AGGREGATOR)
            or c.get("provenance",{}).get("units")!="USD"):
        return False
    try:
        date.fromisoformat(c["flow_asof"])
    except (ValueError,TypeError,KeyError):
        return False
    return True

def pair(entry,symbol):
    by={}
    for c in entry.get("candidates",[]):
        if not valid_candidate(c,symbol):continue
        p=c["provider"]
        if p in by: # ambiguous duplicate provider is not evidence
            return None
        by[p]=c
    agg=by.get(AGGREGATOR)
    issuers=[by[p] for p in ISSUERS if p in by]
    if not agg or len(issuers)!=1:return None
    return agg,issuers[0]

def compare(a,b):
    if not number(a) or not number(b):return None
    return {"values_usd":[a,b],"sign_agreement":sign(a)==sign(b),
            "symmetric_relative_difference":abs(a-b)/max(abs(a)+abs(b),1e-12)*2}

def diagnostics(report):
    rows={}
    for sym,entry in report.get("continuity",{}).get("assets",{}).items():
        p=pair(entry,sym)
        row={"status":"NO_COMPARABLE_PUBLISHER_PAIR","independent_upstream_proven":False}
        if p:
            a,b=p
            row.update(providers=[a["provider"],b["provider"]],source_dates=[a["flow_asof"],b["flow_asof"]])
            if a["flow_asof"]!=b["flow_asof"]:row["status"]="DATE_MISMATCH"
            else:
                daily=compare(a.get("daily_flow_usd"),b.get("daily_flow_usd"))
                if daily is not None:
                    row.update(status="DIRECTION_AGREES" if daily["sign_agreement"] else "DIRECTION_CONFLICT",daily=daily)
        rows[sym]=row
    return {"schema":"GCR.publisher-agreement.v1","assets":rows,"research_only":True,
            "production_eligible":False,"independent_upstream_proven":False,
            "matched_assets":sum("daily" in v for v in rows.values()),
            "direction_conflicts":sum(v["status"]=="DIRECTION_CONFLICT" for v in rows.values())}

def forward_rows(report):
    out=[]
    for sym,entry in report.get("continuity",{}).get("assets",{}).items():
        p=pair(entry,sym)
        if not p:continue
        a,b=p
        if a["flow_asof"]!=b["flow_asof"]:continue
        row={"symbol":sym,"flow_asof":a["flow_asof"],"research_provider":PROVIDER,
             "research_scope":"CROSS_PUBLISHER_AGREEMENT_RESEARCH_ONLY","horizons":{}}
        for h,x in a.get("horizons",{}).items():
            y=b.get("horizons",{}).get(h,{})
            if any(v.get("adaptive_version")!=VERSION or not v.get("adaptive_source_digest") for v in (x,y)):continue
            if (not x.get("pressure_start") or x.get("pressure_start")!=y.get("pressure_start")
                    or x.get("pressure_end")!=a["flow_asof"] or y.get("pressure_end")!=a["flow_asof"]
                    or not x.get("directional_sessions") or x.get("directional_sessions")!=y.get("directional_sessions")):continue
            fx=x.get("adaptive_features",{});fy=y.get("adaptive_features",{})
            if fx.get("source_end")!=a["flow_asof"] or fy.get("source_end")!=a["flow_asof"]:continue
            v1=fx.get("raw");v2=fy.get("raw")
            cmp=compare(v1,v2)
            if cmp is None:continue
            # This rule tests agreement, not estimated aggregate dollars.
            direction=action(v1) if cmp["sign_agreement"] else WAIT
            r1=candidates(fx.get("raw_only_v1",{}))[RAW[0]]
            r2=candidates(fy.get("raw_only_v1",{}))[RAW[0]]
            robust=None if r1 is None or r2 is None else r1 if r1==r2 and cmp["sign_agreement"] else WAIT
            evidence={"providers":[a["provider"],b["provider"]],
                "source_digests":[x["adaptive_source_digest"],y["adaptive_source_digest"]],
                "start":x["pressure_start"],"end":a["flow_asof"],"sessions":x["directional_sessions"],
                "raw_values_usd_m":[v1,v2],"sign_agreement":cmp["sign_agreement"],
                "independent_upstream_proven":False}
            digest=hashlib.sha256(json.dumps(evidence,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
            row["horizons"][h]={"adaptive_version":VERSION,"adaptive_source_digest":digest,
                "adaptive_methods":dict(zip(METHODS,(direction,robust))),"agreement_evidence":evidence}
        if row["horizons"]:out.append(row)
    return out
