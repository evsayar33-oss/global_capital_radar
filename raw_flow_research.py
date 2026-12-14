"""Provider-native flow hypotheses without AUM; never production inputs."""
from adaptive_flow import windows, zscore, percentile, number, action, WAIT

METHODS=("R01_raw_robust_anomaly_v1","R02_raw_ewma_anomaly_v1","R03_raw_persistence_rank_v1")

def features(flows,days,end,key):
    # Reuse calendar-aligned nonoverlapping windows, with no synthetic AUM.
    w=windows(flows,days,{},[],end,key)
    if not w or w[0] is None:
        return {}
    raw,_,persistence,_=w[0]
    past=[x[0] for x in w[1:] if x is not None]
    return dict(raw=raw,robust=zscore(raw,past,"robust"),ewma=zscore(raw,past,"ewma"),
                rank=percentile(raw,past),persistence=persistence,reference_count=len(past))

def candidates(f):
    raw=f.get("raw")
    def anomaly(v):
        if not number(v) or not number(raw):return None
        return action(raw) if abs(v)>=1.5 and v*raw>0 else WAIT
    rank,p=f.get("rank"),f.get("persistence")
    persistent=None
    if number(raw) and number(rank) and number(p):
        persistent=action(raw) if rank>=75 and p>=.65 else WAIT
    return dict(zip(METHODS,(anomaly(f.get("robust")),anomaly(f.get("ewma")),persistent)))
