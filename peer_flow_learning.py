"""Bounded reciprocal research loop from Temel Eaverse to GCR.

Peer performance is descriptive *development feedback*, not transferable alpha.
Only known source-agreement formula families may create local prospective
challengers. Source selection and admission are timestamped, no external code
is executed, and the original source and production ledgers stay unchanged.
"""
import base64,hashlib,json,re
from datetime import datetime,timezone
from urllib.request import Request,urlopen
from urllib.parse import urlsplit
from adaptive_flow import number,sign,action,WAIT,VERSION
from source_agreement import pair,forward_rows

PROVIDER="PEER_AGREEMENT_CHALLENGER_V1"
REPO="evsayar33-oss/temel_eaverse"
API=f"https://api.github.com/repos/{REPO}"
PATH="state/coverage_publisher_agreement_v1/report.json"
SCHEMA="CAPITAL_GCR_PUBLISHER_AGREEMENT_V1"
CATALOGUE_SHA="7efa87b0537d5e8e825400679b320795ea6c56adb0b256702348318fabfbfb39"
FAMILIES=("daily_direction","weekly_direction","weekly_raw_robust","weekly_raw_ewma","weekly_raw_persistence_rank")
NAMES=tuple(f"gcr_publisher_agreement_v1:{f}:{op}"+(":reverse" if rev else "")
            for f in FAMILIES for op in ("confirm","opposed") for rev in (False,True))
SPECS={
    "P01_robust_relaxed_v1":("weekly_raw_robust",1.0,None,1),
    "P02_robust_tight_v1":("weekly_raw_robust",2.0,None,1),
    "P03_robust_reverse_v1":("weekly_raw_robust",1.5,None,-1),
    "P04_ewma_relaxed_v1":("weekly_raw_ewma",1.0,None,1),
    "P05_ewma_tight_v1":("weekly_raw_ewma",2.0,None,1),
    "P06_ewma_reverse_v1":("weekly_raw_ewma",1.5,None,-1),
    "P07_persistence_relaxed_v1":("weekly_raw_persistence_rank",65,.60,1),
    "P08_persistence_tight_v1":("weekly_raw_persistence_rank",85,.75,1),
    "P09_persistence_reverse_v1":("weekly_raw_persistence_rank",75,.65,-1),
}
METHODS=tuple(SPECS)
SYMBOLS=frozenset(("SPY","QQQ","DIA","IWM","SHY","GLD","SLV","CPER","USO","IBIT","ETHA"))
MAX_BYTES=512*1024

def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def clock(x):
    try:
        v=datetime.fromisoformat(x.replace("Z","+00:00"))
        return v if v.utcoffset() is not None else None
    except (AttributeError,TypeError,ValueError):return None

def read(url,limit):
    with urlopen(Request(url,headers={"User-Agent":"GCR-peer-research/1.0","Accept":"application/vnd.github+json"}),timeout=12) as stream:
        final=urlsplit(stream.geturl())
        if final.scheme!="https" or final.hostname!="api.github.com":raise ValueError("unexpected source host")
        raw=stream.read(limit+1)
    if not raw or len(raw)>limit:raise ValueError("bounded source bytes")
    return json.loads(raw)

def eligible(report,now):
    if (report.get("schema")!=SCHEMA or report.get("catalogue_sha")!=CATALOGUE_SHA
            or tuple(report.get("methods",()))!=NAMES
            or any(report.get(k) is not False for k in ("paper_approved","live_allowed","selection_permitted"))):
        raise ValueError("peer catalogue/authority contract")
    ts=report.get("observed_at")
    if type(ts) is not int or not 0<=now.timestamp()-ts<=7*86400:raise ValueError("peer observation clock")
    out={}
    for sym in sorted(SYMBOLS):
        for h in ("1G","4S"):
            track=report.get("tracks",{}).get(sym+"/"+h)
            if not isinstance(track,dict):continue
            groups=track.get("groups",[])
            stats={};covered=0
            if len(groups)>len(NAMES):raise ValueError("peer partition size")
            for bits,n,bad,long_n,gross in groups:
                if not isinstance(bits,str) or not re.fullmatch(r"[a-f0-9]{1,5}",bits):raise ValueError("peer method mask")
                m=int(bits,16)
                if not m or covered&m or m>>len(NAMES):raise ValueError("peer overlapping partition")
                if any(type(x) is not int or x<0 for x in (n,bad,long_n)) or long_n>n or not number(gross):
                    raise ValueError("peer group statistics")
                covered|=m
                for i,name in enumerate(NAMES):
                    if m&(1<<i):stats[name]=(n,bad,long_n,gross)
            if covered!=(1<<len(NAMES))-1:raise ValueError("peer incomplete partition")
            for family in FAMILIES[2:]:
                key=sym+"/"+family
                if key in out:continue
                name=f"gcr_publisher_agreement_v1:{family}:confirm"
                n,bad,long_n,gross=stats[name]
                # Three actual priced risk exposures only trigger exploratory
                # mutations; they are not a statistical acceptance threshold.
                if long_n<3:continue
                out[key]={"symbol":sym,"peer_track":sym+"/"+h,"family":family,"peer_method":name,
                          "priced_windows":n,"risk_windows":long_n,"unpriceable_windows":bad,
                          "feedback":"POSITIVE_DESCRIPTIVE" if gross-long_n*.002>0 else "NONPOSITIVE_DESCRIPTIVE",
                          "group_digest":digest([n,bad,long_n,gross])}
    return list(out.values())

def fetch(now,reader=read):
    result={"schema":"GCR.peer-flow-feedback.v1","source_repo":REPO,"observed_at":now.isoformat(),
            "research_only":True,"trade_authorized":False,"status":"SOURCE_UNAVAILABLE","suggestions":[]}
    try:
        # Commit-list endpoints include unbounded diffs. Resolve a small ref
        # and a git commit object instead; never increase the report byte cap.
        ref=reader(API+"/git/ref/heads/main",32*1024)
        pin=ref["object"]["sha"]
        if ref["object"]["type"]!="commit" or not re.fullmatch(r"[a-f0-9]{40}",pin):
            raise ValueError("peer ref pin")
        head=reader(API+"/git/commits/"+pin,64*1024)
        published=clock(head["committer"]["date"])
        if head["sha"]!=pin or published is None or published>now:
            raise ValueError("peer commit clock/pin")
        item=reader(f"{API}/contents/{PATH}?ref={pin}",MAX_BYTES*2)
        if item.get("encoding")!="base64" or item.get("path")!=PATH or item.get("type")!="file":raise ValueError("peer file contract")
        raw=base64.b64decode(item["content"],validate=False)
        if not 0<len(raw)<=MAX_BYTES or len(raw)!=item.get("size"):raise ValueError("peer file size")
        blob=hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()
        if blob!=item.get("sha"):raise ValueError("peer blob hash")
        report=json.loads(raw)
        suggestions=eligible(report,now)
        if report["observed_at"]>published.timestamp():raise ValueError("peer report after commit")
        result.update(status="FEEDBACK_VERIFIED" if suggestions else "WAITING_LOCAL_OUTCOMES",
            proof={"commit":pin,"blob_sha":blob,"report_sha256":hashlib.sha256(raw).hexdigest(),
                   "report_observed_at":report["observed_at"],"commit_published_at":published.isoformat(),
                   "catalogue_sha":CATALOGUE_SHA,"source_path":PATH},
            suggestions=suggestions)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError) as exc:
        result["reason"]=type(exc).__name__+": "+str(exc)[:160]
    return result

def admit(state,feedback,today):
    old=state.get("peer_learning",{})
    admitted=old.get("admissions",{})
    if not isinstance(admitted,dict) or len(admitted)>len(SYMBOLS)*len(METHODS):raise ValueError("peer admission inventory")
    for key,v in admitted.items():
        sym,method=key.split("/")
        if sym not in SYMBOLS or method not in SPECS or v.get("method")!=method or v.get("symbol")!=sym:
            raise ValueError("peer admission identity")
        if v.get("sha256")!=digest({k:x for k,x in v.items() if k!="sha256"}):raise ValueError("peer admission hash")
    if feedback is None:return admitted
    if feedback.get("status")=="FEEDBACK_VERIFIED":
        proof=feedback["proof"]
        for row in feedback["suggestions"]:
            sym=row["symbol"];family=row["family"]
            if sym not in SYMBOLS or family not in FAMILIES[2:]:raise ValueError("unapproved peer family")
            verdict=row["feedback"]
            if verdict not in ("POSITIVE_DESCRIPTIVE","NONPOSITIVE_DESCRIPTIVE"):raise ValueError("peer verdict")
            for method,(f,_,_,reverse) in SPECS.items():
                if f!=family or ((reverse==-1)!=(verdict=="NONPOSITIVE_DESCRIPTIVE")):continue
                key=sym+"/"+method
                if key in admitted:continue
                v={"symbol":sym,"method":method,"registered_design_day":str(today),
                   "first_seen_utc":feedback["observed_at"],"source_proof":proof,"feedback":row,
                   "research_only":True,"trade_authorized":False}
                v["sha256"]=digest(v);admitted[key]=v
    state["peer_learning"]={"schema":"GCR.peer-flow-admissions.v1","last_source_status":feedback["status"],
        "last_observed_at":feedback.get("observed_at"),"last_source_proof":feedback.get("proof"),
        "last_source_reason":feedback.get("reason"),"admissions":admitted,
        "research_only":True,"trade_authorized":False}
    return admitted

def vote(f,spec):
    family,threshold,pmin,reverse=spec
    v=f.get("raw")
    if not number(v):return None
    if pmin is not None:
        rank,p=f.get("rank"),f.get("persistence")
        if not number(rank) or not number(p) or not 0<=rank<=100 or not 0<=p<=1:return None
        return reverse*sign(v) if rank>=threshold and p>=pmin else 0
    z=f.get("robust" if family=="weekly_raw_robust" else "ewma")
    if not number(z):return None
    return reverse*sign(v) if abs(z)>=threshold and z*v>0 else 0

def rows(report,admissions):
    out=[]
    for base in forward_rows(report):
        sym=base["symbol"];h=base.get("horizons",{}).get("1H")
        if not h or sym not in SYMBOLS:continue
        matched=pair(report["continuity"]["assets"][sym],sym)
        if not matched or any(v.get("stale") is not False for v in matched):continue
        fs=[v["horizons"]["1H"]["adaptive_features"] for v in matched]
        raw=[v.get("raw_only_v1",{}) for v in fs]
        if any(not number(f.get("raw")) or not number(z.get("raw")) or abs(f["raw"]-z["raw"])>1e-8 for f,z in zip(fs,raw,strict=True)):
            continue
        methods={};proof={}
        for m,spec in SPECS.items():
            adm=admissions.get(sym+"/"+m)
            if not adm:continue
            a,b=(vote(f,spec) for f in raw)
            if a is None or b is None:continue
            methods[m]=action(a) if a==b else WAIT
            proof[m]=adm
        if not methods:continue
        evidence={"native_agreement":h["agreement_evidence"],"peer_admissions":proof,
                  "local_raw_features":raw,"peer_results_used_as_execution_evidence":False,
                  "independent_upstream_proven":False}
        out.append({"symbol":sym,"flow_asof":base["flow_asof"],"research_provider":PROVIDER,
            "research_scope":"PEER_DESIGN_LOCAL_PROSPECTIVE_ONLY","horizons":{"1H":{
            "adaptive_version":VERSION,"adaptive_source_digest":digest(evidence),
            "adaptive_methods":methods,"agreement_evidence":evidence}}})
    return out

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument("--require-source",action="store_true")
    args=parser.parse_args();result=fetch(datetime.now(timezone.utc))
    print("GCR_PEER_FEEDBACK",json.dumps({k:v for k,v in result.items() if k!="suggestions"}),len(result["suggestions"]))
    if args.require_source and result["status"]=="SOURCE_UNAVAILABLE":raise SystemExit(1)
