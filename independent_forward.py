"""Independent research marks. No promotion, no historical reconstruction.

One pending observation per asset/horizon/method. Missing prices never reserve
some other method's window. Frozen paired promotion tests remain independent.
"""
from datetime import date, timedelta
from adaptive_flow import METHODS, BUY, REDUCE, WAIT, VERSION
from horizons import PERIODS
from radar import month

SCHEMA="global-independent-forward-v1"

def limit(day,key):
    entry=day+timedelta(days=5)
    target=entry+timedelta(days=7) if key=="1H" else month(entry,PERIODS[key])
    return target+timedelta(days=6)

def normal_cost_followthrough(exact, pending, *, score, summary):
    """Describe the existing forward track; 2× loss never controls capture."""
    if not exact:
        return None
    normal=summary([score(r["action"],r["excess_pp"],.10) for r in exact])
    if not normal.get("mean_pp") or normal["mean_pp"]<=0:
        return None
    out={"normal_cost_pp":.10,"normal_mean_net_excess_pp":normal["mean_pp"],
         "stress_cost_pp":.20,
         "stress_mean_net_excess_pp":summary([score(r["action"],r["excess_pp"],.20) for r in exact]).get("mean_pp"),
         "exact_windows":normal["n"],"research_only":True,"promotion_allowed":False,
         "independent_review":"NO_SEPARATE_VALIDATION_RECEIPT",
         "status":"WAITING_NEXT_FIRST_SEEN_OBSERVATION"}
    # The current mark already exists in this isolated ledger. Reference it;
    # do not register again under a second normal-cost method identity.
    if pending and pending.get("registered","")>exact[-1].get("end",""):
        out.update(status="FIRST_SEEN_OBSERVATION_REUSED",
                   observation_registered=pending["registered"],observation_source=pending["source"])
    return out


def advance(state,reports,series,today,*,outcome,score,summary,costs,methods=METHODS):
    if state.get("schema")!=SCHEMA:raise ValueError("independent forward schema")
    tracks=state["tracks"]
    # The catalog is not conditional on a successful provider response or a
    # computed method. Every known asset/horizon/method has a durable status.
    symbols=set(series)
    for _,report in reports:
        symbols.update(r["symbol"] for r in report.get("assets",[]) if r.get("symbol"))
        symbols.update(report.get("continuity",{}).get("assets",{}))
    for sym in sorted(symbols-{"SGOV"}):
        for h in PERIODS:
            for method in methods:
                tracks.setdefault("/".join((sym,h,method)),{"last_source":None,"pending":None,"completed":[],"waiting":"WAITING_DATA"})
    # Settle once per frozen mark; allow delay until the originally specified
    # window ends, then record unavailable evidence explicitly and move on.
    for key,track in tracks.items():
        sym,h,method=key.split("/")
        row=track.get("pending")
        if not row:continue
        day=date.fromisoformat(row["registered"])
        mark=outcome(series.get(sym,{}),series.get("SGOV",{}),day,h,today)
        if mark:
            end,excess=mark
            track["completed"].append({**row,"end":str(end),"excess_pp":excess,"status":"EXACT"})
        elif today>=limit(day,h):
            track["completed"].append({**row,"status":"MISSING_EXACT_WINDOW"})
        else:continue
        track["pending"]=None
    # Only an actual current snapshot, not an archived replay, can originate
    # a new observation. Start time is today, never pre-date registration.
    if reports:
        snapshot_day,report=max(reports,key=lambda item:(item[0],item[1].get("seen_at","")))
        if today-timedelta(days=1)<=snapshot_day<=today:
            for r in report.get("assets",[]):
                if r.get("symbol")=="SGOV" or any(r.get(k) for k in ("error","stale","cached_source")):continue
                for h,hs in r.get("horizons",{}).items():
                    if hs.get("adaptive_version")!=VERSION or h not in PERIODS:continue
                    source=r.get("flow_asof")
                    if not source:continue
                    for method in methods:
                        key="/".join((r["symbol"],h,method))
                        track=tracks.setdefault(key,{"last_source":None,"pending":None,"completed":[],"waiting":"WAITING_DATA"})
                        action=(hs.get("adaptive_methods") or {}).get(method)
                        if action not in (BUY,REDUCE,WAIT):
                            track["waiting"]="WAITING_DATA";continue
                        if track["pending"]:continue
                        # Do not resample a flow release, or reuse a historical
                        # date just because a method has become available.
                        if track["last_source"]==source:continue
                        last=track["completed"][-1] if track["completed"] else None
                        if last and last.get("end") and today<=date.fromisoformat(last["end"]):continue
                        track["pending"]={"registered":str(today),"source":source,"action":action}
                        if r.get("research_provider"):
                            track["pending"].update(provider=r["research_provider"],source_digest=hs.get("adaptive_source_digest"),
                                                    acquisition_seen_at=report.get("seen_at"),source_scope=r.get("research_scope","SOURCE_SEPARATE_RESEARCH_ONLY"))
                            if hs.get("agreement_evidence"):
                                track["pending"]["agreement_evidence"]=hs["agreement_evidence"]
                        track["last_source"]=source
                        track["waiting"]="OBSERVING"
    result={}
    for key,t in sorted(tracks.items()):
        exact=[r for r in t["completed"] if r["status"]=="EXACT"]
        result[key]={"registered":len(t["completed"])+int(t["pending"] is not None),"exact":len(exact),
                     "unresolved":sum(r["status"]!="EXACT" for r in t["completed"]),
                     "pending":t["pending"],"status":"OBSERVING" if t["pending"] else t["waiting"],
                     "cost_stress":{str(c):summary([score(r["action"],r["excess_pp"],c) for r in exact]) for c in costs},
                     "research_only":True,"promotion_allowed":False}
        followthrough=normal_cost_followthrough(exact,t["pending"],score=score,summary=summary)
        if followthrough is not None:
            result[key]["normal_cost_followthrough"]=followthrough
    return result
