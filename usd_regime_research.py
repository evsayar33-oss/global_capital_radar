"""Independent research-only extension, preserving V1 histories and gates."""
from datetime import datetime,date,timedelta,timezone
from pathlib import Path
from statistics import mean,stdev
from bisect import bisect_left
import argparse,hashlib,json,math,random,itertools
import usd_regime_sources as s

ROOT=Path(__file__).resolve().parent/'history/usd_fiscal_stablecoin/regime_v2'
V1=ROOT.parent
SCHEMA='GCR.usd-regime.v2'
HORIZONS=(7,14,30,90)
TARGETS={'bill_policy_spread_bp':'diff','DGS10':'diff','DFII10':'diff','term_10y_3m_bp':'diff','DTWEXBGS':'pct','SP500':'pct','NASDAQCOM':'pct','CBBTCUSD':'pct','DCOILWTICO':'pct','DEXJPUS':'pct','DEXUSEU':'pct','GLD':'pct','SLV':'pct','CPER':'pct','SGOV':'pct','TLT':'pct','USO':'pct','TUR':'pct'}
FACTORS={
 'nominal_usd_7d_pct':'DTWEXBGS','real_usd_3m_pct':'RTWEXBGS','real_usd_12m_pct':'RTWEXBGS',
 'cpi_yoy_pct':'CPI','usd_purchasing_power_yoy_pct':'CPI','public_debt_gdp_pct':'debt_gdp','nominal_gdp_yoy_pct':'GDP',
 'interest_receipts_pct':'fiscal','primary_balance_gdp_pct':'fiscal','effective_interest_pct':'fiscal','r_minus_g_pp':'fiscal',
 'repo_policy_bp':'repo','tgcr_policy_bp':'repo','bgcr_policy_bp':'repo','sofr_volume_z':'repo','funding_stress_z':'repo','swap_lines_usd_m':'SWPT',
 'term_premium_pct':'THREEFYTP10','real_yield_pct':'DFII10','term_curve_bp':'rates','inflation_expectation_pct':'T10YIE',
 'foreign_official_tic_usd':'tic','foreign_private_tic_usd':'tic','cofer_usd_share_change_pp':'cofer',
 'marketable_refi_365d_pct':'mspd','net_bill_stock_change_usd':'mspd','auction_bid_to_cover':'auctions','auction_indirect_share_pct':'auctions','auction_direct_share_pct':'auctions',
 'tether_bill_est_usd':'tether','tether_repo_est_usd':'tether','circle_direct_treasury_usd':'circle','circle_lookthrough_ust_usd':'circle_matched','circle_lookthrough_repo_usd':'circle_matched',
 'issuer_direct_ust_delta_usd':'issuer_delta','token_hhi':'stable_tokens','usdt_depeg_bp':'stable_tokens','usdc_depeg_bp':'stable_tokens','stablecoin_supply_change_7d_pct':'v1','redemption_proxy_7d_pct':'v1',
 'dollarization_divergence_z':'divergence','bill_absorption_pct':'absorption', 'fx_jpy_7d_pct':'DEXJPUS','fx_eur_7d_pct':'DEXUSEU',
}
REGIMES={
 'USD_EXTERNAL_FX':['nominal_usd_7d_pct','real_usd_3m_pct','real_usd_12m_pct','fx_jpy_7d_pct','fx_eur_7d_pct'],
 'USD_DOMESTIC_REAL_VALUE':['cpi_yoy_pct','usd_purchasing_power_yoy_pct'],
 'USD_OFFICIAL_RESERVE_DEMAND':['foreign_official_tic_usd','cofer_usd_share_change_pp'],
 'USD_PRIVATE_GLOBAL_DEMAND':['foreign_private_tic_usd','dollarization_divergence_z'],
 'USD_STABLECOIN_DEMAND':['stablecoin_supply_change_7d_pct','redemption_proxy_7d_pct','token_hhi','usdt_depeg_bp','usdc_depeg_bp','tether_bill_est_usd','tether_repo_est_usd','circle_direct_treasury_usd','circle_lookthrough_ust_usd','circle_lookthrough_repo_usd','issuer_direct_ust_delta_usd'],
 'UST_SHORT_END_DEMAND':['auction_bid_to_cover','auction_indirect_share_pct','auction_direct_share_pct','net_bill_stock_change_usd','bill_absorption_pct'],
 'UST_DURATION_RISK':['term_premium_pct','real_yield_pct','term_curve_bp','inflation_expectation_pct','marketable_refi_365d_pct'],
 'USD_FUNDING_STRESS':['repo_policy_bp','tgcr_policy_bp','bgcr_policy_bp','sofr_volume_z','funding_stress_z','swap_lines_usd_m'],
 'US_FISCAL_SUSTAINABILITY':['public_debt_gdp_pct','nominal_gdp_yoy_pct','interest_receipts_pct','primary_balance_gdp_pct','effective_interest_pct','r_minus_g_pp']}

def sha(x):return s.sha(x)
def sealed(x):return {**x,'sha256':sha(x)}
def verify(x):
    if x.get('schema')!=SCHEMA or x.get('research_only') is not True or x.get('trade_authorized') is not False or x.get('paper_approved') is not False or x.get('sha256')!=sha({k:v for k,v in x.items() if k!='sha256'}):raise ValueError('invalid regime evidence')
    return x

def pct(a,b):return 100*(a/b-1) if b>0 else None

def z(current,prior):
    if len(prior)<30:return None
    sd=stdev(prior)
    return (current-mean(prior))/sd if sd>0 else None

def base():return {'schema':SCHEMA,'research_only':True,'trade_authorized':False,'paper_approved':False,'causality':'ASSOCIATION_ONLY'}

def debt_path(d,i,g,pb,sf,years=(1,3,5,10)):
    if d<0 or g<=-100 or i<=-100:raise ValueError('invalid scenario')
    out={};v=d
    for y in range(1,max(years)+1):
        v=(1+i/100)/(1+g/100)*v-pb+sf
        if y in years:out[str(y)]=v
    return out

def source_event(*records):
    # Period identity, not sample days or revised repeated copies of the same release.
    return sha(sorted((r['name'],r['period_end']) for r in records))

def previous_quarter(d):
    return s.month_end(date(d.year-(d.month==3),d.month-3 if d.month>3 else 12,1))
def quarter_end(d):return d.month in (3,6,9,12) and d==s.month_end(d)

def fiscal_bill_stock(events,sources,period):
    # First-observed exact monthly totals, never use today's stock for a past quarter.
    for e in [*events,{'sources':sources,'sha256':None}]:
        r=e.get('sources',{}).get('mspd')
        if not r:continue
        for x in [*r['values'].get('quarterly_bill_totals',[]),*r['values']['monthly_totals']]:
            if x['date']==period:return {'value':x['bills_usd'],'period':period,'source_sha256':x.get('source_sha256',r['source_sha256']),
                 'source_url':x.get('source_url',r.get('source_url')),'event_sha256':e.get('sha256')}
    return None

def quarterly_divergence(events,sources):
    stable={};cofer={}
    for e in [*events,{'sources':sources,'sha256':None}]:
        for name,store in [('stable_tokens',stable),('cofer',cofer)]:
            r=e.get('sources',{}).get(name)
            if not r or r['status']!='OBSERVED':continue
            d=s.day(r['period_end'])
            if not quarter_end(d) or (name=='stable_tokens' and s.day(r['first_seen_at'])!=d):continue
            v=r['values']
            value=sum(x['units'] for x in v['tokens']) if name=='stable_tokens' else v['usd_share_pct']-v['previous_share_pct']
            if name=='stable_tokens' and value<=0:continue
            store.setdefault(d,{'value':value,'source_sha256':r['source_sha256'],'event_sha256':e.get('sha256')})
    pairs=[]
    for d,c in sorted(cofer.items()):
        p=previous_quarter(d)
        if d in stable and p in stable:
            a,b=stable[d],stable[p];pairs.append({'period':str(d),'prior_period':str(p),'current_supply':a['value'],'prior_supply':b['value'],'stable_growth_pct':pct(a['value'],b['value']),'cofer_share_change_pp':c['value'],'source_sha256s':[a['source_sha256'],b['source_sha256'],c['source_sha256']],'event_sha256s':[a['event_sha256'],b['event_sha256'],c['event_sha256']]})
    if len(pairs)<9:return None
    cur=pairs[-1];past=pairs[:-1];a=[x['stable_growth_pct'] for x in past];b=[x['cofer_share_change_pp'] for x in past]
    if min(stdev(a),stdev(b))<=0:return None
    v=(cur['stable_growth_pct']-mean(a))/stdev(a)-(cur['cofer_share_change_pp']-mean(b))/stdev(b)
    return v,{'current':cur,'prior_pairs':past,'basis':'exact quarterly first-observed token snapshots vs COFER USD share changes, prior 8+ paired quarters; descriptive z spread'}

def reserve_divergence_proxy(now,cofer,cohort,features,inputs):
    """Separate, same-quarter direction comparison; not the native supply z-score."""
    if not cofer or not cohort or 'issuer_direct_ust_delta_usd' not in features:return None
    d=cofer['period_end'];proof=inputs['issuer_direct_ust_delta_usd']
    if (d!=cohort['period'] or d!=proof.get('current_period')
            or not quarter_end(s.day(d)) or str(previous_quarter(s.day(d)))!=proof.get('prior_period')
            or datetime.fromisoformat(cofer['first_seen_at'])>now):return None
    a,b=proof['current'],proof['prior']
    v=cofer['values'];c,p=v['usd_share_pct'],v['previous_share_pct']
    if not all(type(x) in (float,int) and math.isfinite(x) for x in (a,b,c,p)):return None
    if a<0 or b<=0 or not 0<c<=100 or not 0<p<=100:return None
    growth=pct(a,b);share_change=pct(c,p)
    return {'schema':'GCR.reserve_divergence_proxy.v1','research_only':True,
            'trade_authorized':False,'paper_approved':False,'period':d,
            'prior_period':proof['prior_period'],'observed_at':now.isoformat(),
            'value_pct':growth-share_change,'issuer_treasury_growth_pct':growth,
            'cofer_share_relative_growth_pct':share_change,'issuer_inputs':proof,
            'cofer_source_sha256':cofer['source_sha256'],'event_key':sha(['reserve_divergence_proxy.v1',d]),
            'basis':'same-quarter change in disclosed two-issuer Treasury reserve proxy minus relative change in official USD reserve share; not stablecoin supply, native divergence z-score, actual flow, or causal estimate'}

def assemble(now,sources,histories,errors,v1=None,prior_events=()):
    # Preserve only valid source receipts, explicit stale and absence.
    features={};inputs={}; event_keys={}; missing=[]
    def add(k,value,records=(),inp=None,event=None):
        if value is None or not math.isfinite(value):return
        features[k]=value;inputs[k]=inp;event_keys[k]=event or source_event(*records)
    def get(k):
        x=sources.get(k)
        if x and x.get('status')=='OBSERVED' and s.day(x['period_end'])<=now.date() and (now.date()-s.day(x['period_end'])).days<=x['max_age_days'] and datetime.fromisoformat(x['first_seen_at'])<=now:return x
    def series(k):
        x=get(k);return x['values']['value'] if x else None
    def raw(k):return get(k)['values'] if get(k) else None
    def daily_change(k,feature):
        r=get(k);h=histories.get(k,{})
        if r and h:
            d=max(h);a=h[d]; old=max((x for x in h if d-timedelta(days=11)<=x<=d-timedelta(days=7)),default=None)
            if old:add(feature,pct(a,h[old]),[r],{'current':a,'prior':h[old],'date':str(d),'prior_date':str(old)})
    for key,feat in [('DTWEXBGS','nominal_usd_7d_pct'),('DEXJPUS','fx_jpy_7d_pct'),('DEXUSEU','fx_eur_7d_pct')]:daily_change(key,feat)
    # Distinct official ECB reference-rate observations are a research-only alternative to stale H10.
    eu,ej=get('ECB_USD_EUR'),get('ECB_JPY_EUR');ue=histories.get('ECB_USD_EUR',{});je=histories.get('ECB_JPY_EUR',{})
    if 'fx_eur_7d_pct' not in features and eu and ue:
        d=max(ue);p=max((x for x in ue if d-timedelta(days=11)<=x<=d-timedelta(days=7)),default=None)
        if p:add('fx_eur_7d_pct',pct(ue[d],ue[p]),[eu],{'current':ue[d],'prior':ue[p],'date':str(d),'prior_date':str(p),'basis':'ECB USD/EUR reference rate, research alternative'},event=sha(['ECB_USD_EUR',str(d)]))
    if 'fx_jpy_7d_pct' not in features and eu and ej and ue.keys()&je.keys():
        days=ue.keys()&je.keys();d=max(days);p=max((x for x in days if d-timedelta(days=11)<=x<=d-timedelta(days=7)),default=None)
        if p:add('fx_jpy_7d_pct',pct(je[d]/ue[d],je[p]/ue[p]),[eu,ej],{'current':je[d]/ue[d],'prior':je[p]/ue[p],'date':str(d),'prior_date':str(p),'basis':'ECB matched same-date JPY/EUR divided by USD/EUR, research alternative','jpy_eur_current':je[d],'usd_eur_current':ue[d],'jpy_eur_prior':je[p],'usd_eur_prior':ue[p]},event=sha(['ECB_JPY_USD',str(d)]))
    for k,n,f in [('RTWEXBGS',3,'real_usd_3m_pct'),('RTWEXBGS',12,'real_usd_12m_pct'),('GDP',12,'nominal_gdp_yoy_pct')]:
        r=get(k);v=raw(k)
        if r and v.get(f'prior_{n}m'):
            p=v[f'prior_{n}m']['value'];add(f,pct(v['value'],p),[r],{'current':v['value'],'prior':p})
    # Exact same calendar month YoY. If most recent month lacks prior-year data,
    # retain newest *matched* pair (max 120 days) and explicitly identify its dates.
    cp=[]
    for k in ('CPIAUCSL','CPIAUCNS'):
        h=histories.get(k,{})
        if not get(k):continue
        for d in sorted(h,reverse=True):
            prev=date(d.year-1,d.month,1)
            if prev in h and h[prev]>0 and (now.date()-s.month_end(d)).days<=120:
                cp.append((d,k,h[d],h[prev],prev));break
    if cp:
        d,k,a,b,p=max(cp,key=lambda x:(x[0],x[1]=='CPIAUCSL'));inp={'series':k,'date':str(d),'prior_date':str(p),'current':a,'prior':b,'latest_series_date':raw(k)['series_date'],'exact_same_month':True}
        e=sha(['CPI',str(d)]);add('cpi_yoy_pct',pct(a,b),inp=inp,event=e);add('usd_purchasing_power_yoy_pct',pct(b,a),inp=inp,event=e)
    # Quarterly same-period official public debt and nominal GDP; never divide a daily debt by stale GDP without annotation.
    gd,db=get('GDP'),get('FYGFDPUN')
    if gd and db and gd['period_end']==db['period_end'] and series('GDP')>0:
        a=series('FYGFDPUN');b=series('GDP');add('public_debt_gdp_pct',100*a/(b*1000),[gd,db],{'debt_musd':a,'gdp_busd_saar':b})
    elif get('FYGFGDQ188S'):add('public_debt_gdp_pct',series('FYGFGDQ188S'),[get('FYGFGDQ188S')],{'official_series':'FYGFGDQ188S'})
    # OMB annual fallback is explicitly annual, never a monthly MTS masquerade.
    fr,fs,fi=(get(k) for k in ('FYFR','FYFSD','FYOINT'))
    if fr and fs and fi and len({x['period_end'] for x in (fr,fs,fi)})==1 and series('FYFR')>0:
        rev,bal,interest=(series(k) for k in ('FYFR','FYFSD','FYOINT'));add('interest_receipts_pct',100*interest/rev,[fr,fi],{'interest':interest,'receipts':rev,'basis':'OMB annual net interest/receipts'})
    if all(get(k) for k in ('FYFSGDA188S','FYOIGDA188S')):
        a,b=get('FYFSGDA188S'),get('FYOIGDA188S')
        if a['period_end']==b['period_end']:add('primary_balance_gdp_pct',series('FYFSGDA188S')+series('FYOIGDA188S'),[a,b],{'balance_gdp_pct':series('FYFSGDA188S'),'interest_gdp_pct':series('FYOIGDA188S')})
    # Use most recent exactly matched full fiscal year, never a partial current Q3.
    if fi and get('FYGFDPUN'):
        h={s.period_end(k,'quarterly'):v for k,v in histories.get('FYGFDPUN',{}).items()};annual={s.period_end(k,'annual'):v for k,v in histories.get('FYOINT',{}).items()}
        for q,a in sorted(annual.items(),reverse=True):
            prior=date(q.year-1,9,30)
            if (now.date()-q).days<=520 and q in h and prior in h and h[q]+h[prior]>0:
                b=(h[q]+h[prior])/2;add('effective_interest_pct',100*a/b,[fi,get('FYGFDPUN')],{'interest_musd':a,'mean_fy_boundary_debt_musd':b,'fiscal_year_end':str(q),'prior_fiscal_year_end':str(prior),'basis':'most recent matched annual net interest / avg public debt'},event=sha(['effective_interest',str(q)]));break
    if 'effective_interest_pct' in features and 'nominal_gdp_yoy_pct' in features:
        add('r_minus_g_pp',features['effective_interest_pct']-features['nominal_gdp_yoy_pct'],inp={'effective_interest_pct':features['effective_interest_pct'],'nominal_gdp_yoy_pct':features['nominal_gdp_yoy_pct']},event=sha([event_keys['effective_interest_pct'],event_keys['nominal_gdp_yoy_pct']]))
    if get('mts'):
        rows=raw('mts')['months'];rev=sum(x['receipts_usd'] for x in rows);interest=sum(x['net_interest_usd'] for x in rows) if all(x['net_interest_usd'] is not None for x in rows) else None;outlays=sum(x['outlays_usd'] for x in rows)
        if rev>0 and interest is not None:
            add('interest_receipts_pct',100*interest/rev,[get('mts')],{'interest':interest,'receipts':rev,'basis':'MTS trailing 12 complete months'})
        # Fiscal budget and quarterly annualized GDP are distinct periods; require matching quarter-end.
        if interest is not None and get('GDP') and get('GDP')['period_end']==get('mts')['period_end'] and series('GDP')>0:
            add('primary_balance_gdp_pct',100*(rev-outlays+interest)/(series('GDP')*1e9),[get('mts'),get('GDP')],{'receipts_usd':rev,'outlays_usd':outlays,'interest_usd':interest,'gdp_usd_saar':series('GDP')*1e9,'basis':'trailing 12m balance / same-end GDP SAAR proxy'})
    # Same-date funding spreads. Normalize with prior 252 observations only.
    spread_rows={}
    for k,f in [('SOFR','repo_policy_bp'),('TGCRRATE','tgcr_policy_bp'),('BGCRRATE','bgcr_policy_bp')]:
        a,b=histories.get(k,{}),histories.get('EFFR',{}); rr=get(k);ff=get('EFFR'); h={d:100*(a[d]-b[d]) for d in a.keys() & b.keys()};
        if rr and ff and h:
            d=max(h)
            if (now.date()-d).days<=8:
                add(f,h[d],[rr,ff],{'date':str(d),'rate':a[d],'policy':b[d]},event=sha([k,str(d)]));spread_rows[k]=h
    vol=histories.get('SOFRVOL',{})
    if get('SOFRVOL') and vol:
        dates=sorted(vol);d=dates[-1];previous=[vol[x] for x in dates[-253:-1]];v=z(vol[d],previous)
        if v is not None:add('sofr_volume_z',v,[get('SOFRVOL')],{'current':vol[d],'prior_mean':mean(previous),'prior_sd':stdev(previous),'n':len(previous)})
    if all(k in spread_rows for k in ('SOFR','TGCRRATE')) and get('SOFRVOL'):
        a,b=spread_rows['SOFR'],spread_rows['TGCRRATE'];ds=sorted(vol);diff={ds[i]:vol[ds[i]]-vol[ds[i-1]] for i in range(1,len(ds))};dates=sorted(a.keys()&b.keys()&diff.keys())
        if len(dates)>30 and (now.date()-dates[-1]).days<=8:
            d=dates[-1]; components=[]
            for h in (a,b,diff):
                prev=[h[x] for x in dates[-253:-1]];v=z(h[d],prev)
                if v is not None:components.append({'current':h[d],'mean':mean(prev),'sd':stdev(prev),'z':v,'n':len(prev)})
            if len(components)==3:add('funding_stress_z',sum(x['z'] for x in components),inp={'date':str(d),'components':components},event=sha(['repo',str(d)]))
    for k,f in [('SWPT','swap_lines_usd_m'),('THREEFYTP10','term_premium_pct'),('DFII10','real_yield_pct'),('T10YIE','inflation_expectation_pct')]:
        if get(k):add(f,series(k),[get(k)],{'series':k,'value':series(k)})
    a,b=histories.get('DGS10',{}),histories.get('DGS3MO',{});ds=a.keys()&b.keys()
    if get('DGS10') and get('DGS3MO') and ds:
        d=max(ds)
        if (now.date()-d).days<=8:add('term_curve_bp',100*(a[d]-b[d]),inp={'long':a[d],'short':b[d],'date':str(d)},event=sha(['curve',str(d)]))
    for k,f,v in [('tic','foreign_official_tic_usd','official_net_usd'),('tic','foreign_private_tic_usd','private_net_usd')]:
        if get(k):add(f,raw(k)[v],[get(k)],{'source':k,'field':v,'value':raw(k)[v]})
    if get('cofer'):
        c=raw('cofer');add('cofer_usd_share_change_pp',c['usd_share_pct']-c['previous_share_pct'],[get('cofer')],{'current':c['usd_share_pct'],'prior':c['previous_share_pct']})
    if get('mspd'):
        m=raw('mspd');
        if m.get('constituent_reconciled') is True:
            a=m['constituent_principal_usd'];b=m['maturity_buckets_usd']['365'];add('marketable_refi_365d_pct',100*b/a,[get('mspd')],{'maturing':b,'total':a})
        if len(m['monthly_totals'])==2:
            a,b=[x['bills_usd'] for x in m['monthly_totals']];add('net_bill_stock_change_usd',a-b,[get('mspd')],{'current':a,'prior':b})
    if get('auctions'):
        # Latest completed auctions, not a mixture of rates and maturities as a causal signal.
        rows=raw('auctions')['rows'];d=max(x['date'] for x in rows);rows=[x for x in rows if x['date']==d];a=sum(x['accepted'] for x in rows);c=sum(x['competitive'] for x in rows);t=sum(x['tendered'] for x in rows);i=sum(x['indirect'] for x in rows);di=sum(x['direct'] for x in rows)
        add('auction_bid_to_cover',t/a,[get('auctions')],{'tendered':t,'accepted':a,'date':d});add('auction_indirect_share_pct',100*i/c,[get('auctions')],{'indirect':i,'competitive':c,'date':d});add('auction_direct_share_pct',100*di/c,[get('auctions')],{'direct':di,'competitive':c,'date':d})
    if get('tether'):
        t=raw('tether');a=t['assets_usd']*t['cash_bucket_pct']/100;add('tether_bill_est_usd',a*t['bill_of_cash_pct']/100,[get('tether')],t);add('tether_repo_est_usd',a*(t['overnight_repo_of_cash_pct']+t['term_repo_of_cash_pct'])/100,[get('tether')],t)
    if get('circle'):
        c=raw('circle');add('circle_direct_treasury_usd',c['direct_treasury_usd'],[get('circle')],{'value':c['direct_treasury_usd']})
        m=get('circle_mmf')
        if m and m['period_end']!=get('circle')['period_end']:
            m=next((x for x in m.get('matched_period_receipts',[]) if x['period_end']==get('circle')['period_end'] and x['status']=='OBSERVED'),None)
        if m and m['period_end']==get('circle')['period_end']:
            f=m['values'];nav=f['nav_usd'];mass=c['mmf_usd']
            if 0<nav and 0<=mass<=nav*1.03 and f['treasury_usd']+f['treasury_repo_usd']<=nav*1.005:
                add('circle_lookthrough_ust_usd',c['direct_treasury_usd']+mass*f['treasury_usd']/nav,[get('circle'),m],{'direct':c['direct_treasury_usd'],'mmf':mass,'ust':f['treasury_usd'],'nav':nav});add('circle_lookthrough_repo_usd',mass*f['treasury_repo_usd']/nav,[get('circle'),m],{'mmf':mass,'repo':f['treasury_repo_usd'],'nav':nav})
    # Only same-period matched issuer cohorts; same quarter and same set of issuers.
    if 'tether_bill_est_usd' in features and 'circle_lookthrough_ust_usd' in features and get('tether')['period_end']==get('circle')['period_end']:
        cur=features['tether_bill_est_usd']+features['circle_lookthrough_ust_usd'];period=get('tether')['period_end']
        cohort={'period':period,'total':cur,'issuers':['tether','circle'],'basis':'Tether disclosed direct bills (exact when BDO table available) + Circle same-period look-through'}
        if quarter_end(s.day(period)):
            prior_period=str(previous_quarter(s.day(period)))
            prior=next((x for x in prior_events if x.get('issuer_cohort',{}).get('period')==prior_period
                        and 'total' in x['issuer_cohort'] and x['issuer_cohort'].get('issuers',cohort['issuers'])==cohort['issuers']),None)
            proof={}
            if prior:
                total=prior['issuer_cohort']['total'];proof={'prior_event_sha256':prior.get('sha256')}
            elif prior_period=='2026-06-30' and (reviewed:=s.reviewed_june_cohort(now)):
                t,c,f=(reviewed[k]['values'] for k in ('tether','circle','circle_mmf'))
                total=t['direct_bill_usd']+c['direct_treasury_usd']+c['mmf_usd']*f['treasury_usd']/f['nav_usd']
                proof={'prior_source_receipts':reviewed}
            else:
                total=None
            if total is not None:
                add('issuer_direct_ust_delta_usd',cur-total,inp={'current':cur,'prior':total,'current_period':period,'prior_period':prior_period,**proof},event=sha(['issuer',period]))
                a,b=fiscal_bill_stock(prior_events,sources,period),fiscal_bill_stock(prior_events,sources,prior_period)
                if a and b and a['value']>b['value']:
                    add('bill_absorption_pct',100*(cur-total)/(a['value']-b['value']),inp={'issuer_delta_usd':cur-total,'bill_current':a,'bill_prior':b,'basis':'matched-quarter issuer reserve balance change / positive bill stock change; not proven net new demand'},event=sha(['absorption',period]))
    else:cohort={}
    if get('stable_tokens'):
        tok=raw('stable_tokens')['tokens'];total=sum(x['units'] for x in tok);shares=[x['units']/total for x in tok];add('token_hhi',sum(y*y for y in shares),[get('stable_tokens')],{'units':[x['units'] for x in tok],'basis':'token concentration, not independently grouped issuer HHI'})
        for sym,f in [('USDT','usdt_depeg_bp'),('USDC','usdc_depeg_bp')]:
            p=[x['price_usd'] for x in tok if x['symbol']==sym and x['price_usd'] is not None]
            if len(p)==1:add(f,10000*(p[0]-1),[get('stable_tokens')],{'price':p[0]})
    marks={};v1sha=None
    if v1 and v1.get('research_only') is True and v1.get('trade_authorized') is False and v1.get('sha256')==sha({k:v for k,v in v1.items() if k!='sha256'}) and datetime.fromisoformat(v1['observed_at'])<=now and now-datetime.fromisoformat(v1['observed_at'])<=timedelta(days=2):
        v1sha=v1['sha256'];marks={k:v for k,v in v1['market_values'].items() if k in TARGETS};f=v1['features'];x=f.get('flow_7d_pct')
        if x is not None:
            event=sha(['v1',v1['stablecoin_inputs']['current']['date']]);add('stablecoin_supply_change_7d_pct',x,inp={'value':x,'v1_sha256':v1sha},event=event);add('redemption_proxy_7d_pct',max(0,-x),inp={'supply_change_pct':x,'not_actual_redemptions':True},event=event)
    # Divergence is quarterly same-period and uses one release per quarter. No daily replication.
    # Require >= 8 unique quarter-aligned paired observations before calculating; first-observed only.
    if get('cofer'):
        q=quarterly_divergence(prior_events,sources)
        if q and q[1]['current']['period']==get('cofer')['period_end']:
            add('dollarization_divergence_z',q[0],inp=q[1],event=sha(['divergence',q[1]['current']['period']]))
    alternative=reserve_divergence_proxy(now,get('cofer'),cohort,features,inputs)
    sensitivity=[]
    if 'public_debt_gdp_pct' in features:
        d=features['public_debt_gdp_pct'];
        for i,g,pb in itertools.product((2.,4.,6.,8.),(2.,4.,6.),(-4.,-2.,0.,2.)):
            sensitivity.append({'i_pct':i,'g_pct':g,'primary_balance_gdp_pct':pb,'stock_flow_gdp_pct':0.,'debt_gdp_pct':debt_path(d,i,g,pb,0.)})
    regimes={k:{'available':{f:features[f] for f in fs if f in features},'missing':[f for f in fs if f not in features],'classification':'MULTI_AXIS_ASSOCIATION_ONLY'} for k,fs in REGIMES.items()}
    missing=sorted(set(FACTORS)-features.keys()); unresolved={'cross_currency_basis':None,'auction_tail':None,'treasury_only_official_private_tic':None,'issuer_actual_redemptions':None,'issuer_grouped_hhi':None,'cofer_quarterly_divergence':features.get('dollarization_divergence_z'),'bill_absorption_same_period':features.get('bill_absorption_pct'),'regulatory_effective_date_verified':None,'acm_specific_model':None,'msp_actual_refi_yield':None}
    return sealed(base()|{'observed_at':now.isoformat(),'status':'PARTIAL' if missing or errors else 'OBSERVED','sources':sources,'source_errors':errors,'features':features,'formula_inputs':inputs,'event_keys':event_keys,'missing_features':missing,'unresolved':unresolved,'regimes':regimes,'scenario_not_forecast':sensitivity,'issuer_cohort':cohort,'reserve_divergence_proxy':alternative,'substitution_bounds_usd':sorted([0,features['issuer_direct_ust_delta_usd']]) if 'issuer_direct_ust_delta_usd' in features else None,'v1_event_sha256':v1sha,'market_values':marks,'regulatory_context':{'law':'https://www.govinfo.gov/content/pkg/PLAW-119publ27/html/PLAW-119publ27.htm','enacted':'2025-07-18','statutory_18_month_date':'2027-01-18','actual_effective_date':None,'rule':'earlier of 18 months after enactment and 120 days after final implementing regulations; no assumed post regime','did_status':'NOT_IDENTIFIED_NO_CAUSAL_CLAIM'}})

def sign(x):return (x>0)-(x<0)
def response(a,b,mode):return b-a if mode=='diff' else pct(b,a)

def bh(pvalues,m):
    # Full registered family (missing p = 1). No post-selection family shrinkage.
    values=sorted(pvalues.items(),key=lambda x:x[1]);out={};last=1.
    for i,(k,p) in reversed(list(enumerate(values,1))):
        last=min(last,p*m/i,1.);out[k]=last
    return out

def block_p(xs,seed=1):
    if len(xs)<30:return None
    # Preregistered sqrt(n) moving-block bootstrap on paired directional excess hits.
    n=len(xs);obs=mean(xs);block=max(2,int(math.sqrt(n)));center=[x-obs for x in xs];rng=random.Random(seed);hits=0
    for _ in range(499):
        seq=[]
        while len(seq)<n:
            j=rng.randrange(n);seq.extend(center[(j+k)%n] for k in range(block))
        hits+=mean(seq[:n])>=obs
    return (hits+1)/500

def pbo_matrix(matrix):
    # Each candidate series maps an identical (entry,exit) nonoverlap interval to excess hit.
    if len(matrix)<4:return None
    keys=sorted(set.intersection(*(set(xs) for xs in matrix.values())))
    if len(keys)<32:return None
    n=(len(keys)//8)*8;keys=keys[:n];size=n//8
    if any(keys[i][0]<=keys[i-1][1] for i in range(1,len(keys))):return None
    blocks={k:[mean(xs[j] for j in keys[i:i+size]) for i in range(0,n,size)] for k,xs in matrix.items()}
    losses=0;total=0
    for a in itertools.combinations(range(8),4):
        b=set(range(8))-set(a);train={k:mean(v[i] for i in a) for k,v in blocks.items()};top=max(train.values());winners=[k for k,v in train.items() if v==top]
        if len(winners)!=1:continue # no arbitrary tie winner
        test={k:mean(v[i] for i in b) for k,v in blocks.items()};w=test[winners[0]];rank=(sum(v<w for v in test.values())+.5*sum(v==w for v in test.values()))/len(test)
        losses+=rank<.5;total+=1
    return {'pbo':losses/total,'splits':total,'synchronized_intervals':n,'candidates':len(matrix),'status':'DIAGNOSTIC_ONLY'} if total>=20 else None

def evaluate(events):
    events=sorted((verify(x) for x in events),key=lambda x:x['observed_at']); clocks=[s.day(x['observed_at']) for x in events];tracks=[];pvals={};pending=0;common={}
    for f,t,h in itertools.product(FACTORS,TARGETS,HORIZONS):
        seen=set();samples=[];last=None;unsettled=0;expired=0
        for idx,r in enumerate(events):
            d=clocks[idx];x=r['features'].get(f);p=r['market_values'].get(t);key=r['event_keys'].get(f)
            if x is None or not x or not p or not p.get('baseline_7d') or key is None or key in seen or (last and d<=last):continue
            seen.add(key);due=d+timedelta(days=h)
            future=next(((clocks[j],events[j]['market_values'][t]) for j in range(bisect_left(clocks,due),bisect_left(clocks,due+timedelta(days=8))) if t in events[j]['market_values'] and s.day(events[j]['market_values'][t]['date'])>=due),None)
            if not future:
                if clocks[-1]>due+timedelta(days=7):expired+=1
                else:unsettled+=1
                continue
            end,q=future;a=response(p['value'],q['value'],TARGETS[t]);b=response(p['baseline_7d']['value'],p['value'],TARGETS[t]);
            if a is None or b is None:continue
            last=end;samples.append((x,a,b,d.isoformat(),end.isoformat()))
        if unsettled:pending+=2
        if not samples and not expired:continue
        for direction in (1,-1):
            idx=f'{f}|{t}|{h}|{direction}';xs=[int(sign(x)*direction==sign(a))-int(sign(b)==sign(a)) for x,a,b,_,_ in samples];n=len(xs)
            if n>=32:common.setdefault((t,h),{})[idx]={(d,e):v for (_,_,_,d,e),v in zip(samples,xs)}
            # Fixed chronological split: first 60 train, next 30 validation, subsequent test.
            a=min(60,n);b=min(90,n);holdout=xs[b:];p=block_p(holdout,seed=int(hashlib.sha256(idx.encode()).hexdigest()[:8],16));
            if p is not None:pvals[idx]=p
            tracks.append({'id':idx,'independent_event_n':n,'pending_n':unsettled,'expired_n':expired,'train_n':a,'validation_n':b-a,'test_n':len(holdout),'test_excess_hit_rate':mean(holdout) if holdout else None,'test_block_p':p,'status':'REVIEW_ONLY' if p is not None else 'INSUFFICIENT_INDEPENDENT_EVENTS'})
    m=len(FACTORS)*len(TARGETS)*len(HORIZONS)*2;q=bh(pvals,m)
    pbo={f'{t}|{h}':pbo_matrix(m) for (t,h),m in common.items()}
    for row in tracks:
        row['bh_q']=q.get(row['id']);parts=row['id'].split('|');row['pbo_status']='DIAGNOSTIC_ONLY' if pbo.get('|'.join(parts[1:3])) else 'NOT_ESTIMABLE_NO_COMMON_PURGED_CANDIDATE_MATRIX';row['accept']=False
    return sealed(base()|{'registered_tracks':m,'pending_tracks':pending,'event_count':len(events),'event_set_sha256':sha(sorted((r['observed_at'],r['sha256']) for r in events)),'tracks':tracks,'method':'independent source-period events, nonoverlap, fixed chronological first 60 train / next 30 validation / subsequent test, moving-block test excess hit bootstrap, full-family BH; no selection/ACCEPT','pbo_diagnostics':{k:v for k,v in pbo.items() if v is not None},'pbo':'8-block CSCV on synchronized non-overlapping event intervals; no fake PBO','first_observed_days':len(set(clocks))})

def atomic(p,x):
    p.parent.mkdir(parents=True,exist_ok=True);t=p.with_suffix('.tmp');t.write_bytes(s.canonical(x)+b'\n');t.replace(p)
def run(root,now,reader=s.read,v1_path=None):
    root.mkdir(parents=True,exist_ok=True);folder=root/'events';folder.mkdir(exist_ok=True)
    events=sorted((verify(json.loads(x.read_bytes())) for x in sorted(folder.glob('*.json'))),key=lambda x:x['observed_at']);previous=events[-1] if events else None
    sources,histories,errors=s.collect(now,previous,reader)
    try:v1=json.loads((v1_path or V1/'latest.json').read_bytes())
    except (OSError,ValueError):v1=None
    row=assemble(now,sources,histories,errors,v1,events);p=folder/(now.date().isoformat()+'-'+sha({'features':row['features'],'event_keys':row['event_keys'],'marks':row['market_values'],'errors':errors,'source_periods':{k:(v['period_end'],v['values']) for k,v in sources.items()},**({'reserve_divergence_proxy_event':row['reserve_divergence_proxy']['event_key']} if row['reserve_divergence_proxy'] else {})})[:16]+'.json')
    if p.exists():row=verify(json.loads(p.read_bytes()))
    else:atomic(p,row);events.append(row)
    summary=evaluate(events);summary=sealed({k:v for k,v in summary.items() if k!='sha256'}|{'latest_event_sha256':row['sha256']})
    atomic(root/'latest.json',row);atomic(root/'summary.json',summary)
    return row,summary

def main():
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,default=ROOT);p.add_argument('--require-core',action='store_true');p.add_argument('--v1',type=Path);a=p.parse_args();row,summary=run(a.out,datetime.now(timezone.utc),v1_path=a.v1)
    print('USD_REGIME_V2',row['status'],'sources',len(row['sources']),'features',len(row['features']),'missing',row['missing_features'],'source_errors',row['source_errors'],'registered',summary['registered_tracks'],'pending',summary['pending_tracks'])
    mspd=row['sources'].get('mspd',{});fund=row['sources'].get('circle_mmf',{})
    print('USD_REGIME_SOURCE_CHECK',json.dumps({
        'treasury_period':mspd.get('period_end'),
        'matched_blank_reopenings':mspd.get('values',{}).get('matched_blank_reopenings'),
        'fund_period':fund.get('period_end'),'fund_source':fund.get('source_type'),
        'fund_periods_matched':[r['period_end'] for r in fund.get('matched_period_receipts',[])],
        'features':{k:row['features'].get(k) for k in ('marketable_refi_365d_pct','issuer_direct_ust_delta_usd',
                   'bill_absorption_pct','dollarization_divergence_z')},
    },sort_keys=True))
    if a.require_core and not {'real_usd_3m_pct','repo_policy_bp','term_premium_pct'}<=row['features'].keys():raise SystemExit('USD_REGIME_CORE_UNVERIFIED')
if __name__=='__main__':main()
