"""Prospective primary flow-method pair/triple experiments; no production votes.

Finite exact catalogue, independent rank rotation, exact reference outcomes
relative to SGOV, base and stress costs. Missing methods are not WAIT.
The original frozen selection and alternative-source cohorts are not modified.
"""
from datetime import date,timedelta
from itertools import combinations
from adaptive_flow import METHODS,BUY,REDUCE,WAIT,VERSION as SOURCE_VERSION
from horizons import PERIODS
from independent_forward import limit

VERSION="flow_synthesis_forward_v1"
RULES=tuple((g,mode) for size in (2,3) for g in combinations(METHODS,size)
            for mode in ("agree","majority","reverse_agree","opposed") if not (size==2 and mode=="majority"))
N=len(RULES)
SLOTS=12
COSTS=(.10,.30,.50)
DIRECTIONS={BUY:1,REDUCE:-1,WAIT:0}

def action(values,rule):
    group,mode=rule
    if not all(values.get(m) in DIRECTIONS for m in group):return None
    sides=[DIRECTIONS[values[m]] for m in group]
    if mode=="agree" or mode=="reverse_agree":
        v=sides[0] if all(a==sides[0] for a in sides) else 0
        if mode=="reverse_agree":v=-v
    elif mode=="majority":
        v=1 if sides.count(1)>len(sides)//2 else -1 if sides.count(-1)>len(sides)//2 else 0
    else:
        v=sides[0] if sides[0] and all(x==-sides[0] for x in sides[1:]) else 0
    return BUY if v>0 else REDUCE if v<0 else WAIT

def advance(state,reports,series,today,*,outcome,score):
    if state.get("schema")!=VERSION:raise ValueError("synthesis schema")
    tracks=state["tracks"]
    for key,t in tracks.items():
        sym,h=key.split("/")
        for rank,reg in list(t["pending"].items()):
            day=date.fromisoformat(reg["registered"])
            mark=outcome(series.get(sym,{}),series.get("SGOV",{}),day,h,today)
            if not mark and today<limit(day,h):continue
            row=t["stats"].setdefault(rank,[0,0,0,0.,0.,0.])
            if mark:
                _,excess=mark;row[0]+=1;row[1]+=reg["action"]!=WAIT
                for i,c in enumerate(COSTS,3):row[i]+=score(reg["action"],excess,c)
            elif today>=limit(day,h):row[2]+=1
            else:continue
            del t["pending"][rank]
    if reports:
        day,report=max(reports,key=lambda item:(item[0],item[1].get("seen_at","")))
        if today-timedelta(days=1)<=day<=today:
            for r in report.get("assets",[]):
                sym=r.get("symbol")
                if not sym or sym=="SGOV":continue
                for h in PERIODS:
                    track=tracks.setdefault(sym+"/"+h,{"cursor":0,"source":None,"visited":"0","pending":{},"stats":{},"blocked_checks":0})
                    hs=r.get("horizons",{}).get(h,{})
                    if any(r.get(k) for k in ("error","stale","cached_source")) or hs.get("adaptive_version")!=SOURCE_VERSION:continue
                    source=r.get("flow_asof");vals=hs.get("adaptive_methods") or {}
                    if not source or not vals:continue
                    if track["source"] is not None and str(source)<str(track["source"]):continue
                    if track["source"]!=source:track["source"]=source;track["visited"]="0"
                    snap=str(report.get("seen_at") or day)
                    if track.get("last_snapshot")==snap:continue
                    track["last_snapshot"]=snap
                    visited=int(track["visited"],16)
                    # Inspect a bounded next slice, not just ranks that previously won.
                    for _ in range(SLOTS):
                        p=track["cursor"];track["cursor"]=(p+1)%N
                        rank=str(p)
                        if visited&(1<<p) or rank in track["pending"]:continue
                        act=action(vals,RULES[p])
                        if act is None:track["blocked_checks"]+=1;continue
                        track["pending"][rank]={"registered":str(today),"source":source,"action":act}
                        visited|=1<<p
                    track["visited"]=format(visited,"x")
    return {"schema":VERSION,"planned_per_asset_horizon":N,
            "asset_horizons":len(tracks),"paper_approved":False,"live_allowed":False,
            "track_summary":{k:{"pending":len(t["pending"]),"settled_ranks":len(t["stats"]),
                "exact":sum(r[0] for r in t["stats"].values()),"active":sum(r[1] for r in t["stats"].values()),
                "missing":sum(r[2] for r in t["stats"].values()),"blocked_checks":t["blocked_checks"]}
                for k,t in tracks.items()}}
