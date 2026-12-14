"""Independent forward observations per actual alternative provider.

Never modify paired primary evidence or replace an unavailable provider input.
No historical publication-time assumption: only a newly acquired dated snapshot
with source-native features starts a future price observation.
"""
from datetime import date
from adaptive_flow import candidates,cross_scores,VERSION
from independent_forward import advance,SCHEMA
from raw_flow_research import METHODS as RAW_METHODS, candidates as raw_candidates
from adaptive_flow import METHODS
from source_agreement import PROVIDER as AGREEMENT_PROVIDER, METHODS as AGREEMENT_METHODS, forward_rows
import peer_flow_learning as peer

VERSION_ALT="alternative-provider-forward-v1"


def current_provider_rows(report):
    groups={}
    for sym,entry in report.get('continuity',{}).get('assets',{}).items():
        for c in entry.get('candidates',[]):
            provider=c.get('provider')
            if not provider or c.get('symbol')!=sym:continue
            row={'symbol':sym,'flow_asof':c.get('flow_asof'),'research_provider':provider,
                 'stale':c.get('stale') or c.get('status')!='OBSERVED','horizons':{}}
            for h,v in c.get('horizons',{}).items():
                f=v.get('adaptive_features')
                if (f and v.get('adaptive_version')==VERSION and v.get('adaptive_source_digest')
                    and f.get('source_end')==row['flow_asof']):
                    row['horizons'][h]=dict(v)
            groups.setdefault(provider,[]).append(row)
        # All attempted sources are still explicit even if the request failed.
        for provider in entry.get('errors',{}):
            if not any(r['symbol']==sym for r in groups.get(provider,[])):
                groups.setdefault(provider,[]).append({'symbol':sym,'error':'provider unavailable','horizons':{}})
    for provider,rows in groups.items():
        # Cross-asset rank uses only this provider, same date, >=6 peers.
        # No cross-provider normalization or synthetic values.
        cross=cross_scores(rows)
        for row in rows:
            for h,v in row['horizons'].items():
                v['adaptive_methods']=candidates(v['adaptive_features'],cross=cross.get((row['symbol'],h)))
                v['adaptive_methods'].update(raw_candidates(v['adaptive_features'].get('raw_only_v1',{})))
    agreed=forward_rows(report)
    if agreed:groups[AGREEMENT_PROVIDER]=agreed
    return groups


def pending_inputs(state):
    if state.get('schema')!=VERSION_ALT:raise ValueError('alternative provider ledger schema')
    return [(date.fromisoformat(t['pending']['registered']),key.split('/')[0])
            for p in state['providers'].values() for key,t in p['tracks'].items() if t.get('pending')]


def run(state,reports,series,today,*,outcome,score,summary,costs,peer_feedback=None):
    if state.get('schema')!=VERSION_ALT:raise ValueError('alternative provider ledger schema')
    reports=list(reports);providers=state['providers'];groups={};latest=None
    if reports:
        day,report=max(reports,key=lambda item:(item[0],item[1].get('seen_at','')))
        latest=(day,report);groups=current_provider_rows(report)
    admissions=peer.admit(state,peer_feedback,today)
    if admissions and latest:
        new=peer.rows(latest[1],admissions)
        if new:groups[peer.PROVIDER]=new
    results={}
    for provider in sorted(set(providers)|set(groups)):
        p=providers.setdefault(provider,{'schema':SCHEMA,'tracks':{}})
        rows=groups.get(provider,[])
        symbols={r['symbol'] for r in rows}|{k.split('/')[0] for k in p['tracks']}|{'SGOV'}
        marks={k:v for k,v in series.items() if k in symbols}
        snaps=[(latest[0],{'assets':rows,'seen_at':latest[1].get('seen_at','')})] if latest else []
        results[provider]=advance(p,snaps,marks,today,outcome=outcome,score=score,summary=summary,costs=costs,methods=peer.METHODS if provider==peer.PROVIDER else AGREEMENT_METHODS if provider==AGREEMENT_PROVIDER else METHODS+RAW_METHODS)
    return results
