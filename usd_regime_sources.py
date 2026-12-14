"""Bounded, first-observed, public official USD fiscal source adapters.
No protected source bypass, no fabricated release clock, no raw document archive.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from threading import Lock
from time import monotonic, sleep
from urllib.parse import urlencode, urljoin, urlparse
from urllib.request import urlopen, Request
from urllib.error import HTTPError
import csv, hashlib, io, json, math, os, re, statistics, shutil, subprocess, zipfile, xml.etree.ElementTree as ET

BASE='https://api.fiscaldata.treasury.gov/services/api/fiscal_service/'
TIC_INDEX='https://home.treasury.gov/data/treasury-international-capital-tic-system/tic-press-releases-by-topic'
TIC_SEED='https://home.treasury.gov/news/press-releases/sb0693'
COFER_SEED='https://data.imf.org/en/news/imf%20data%20brief%20september%2030'
TETHER='https://tether.to/en/transparency/?tab=reports'
TETHER_NEWS='https://tether.io/news/'
TETHER_Q3='https://tether.io/news/tether-generates-1-5-billion-in-q3-net-operating-profit-as-reserve-buffer-doubles-to-almost-8-billion/'
TETHER_PDF='https://assets.ctfassets.net/vyse88cgwfbl/7nQYtcoP9GxIUFSyro2dGK/8d0521470b9e99c8c0831019cabea4ee/ISAE_3000R_-_Opinion_Tether_International_Financial_Figure_30-09-2026.pdf'
LLAMA='https://stablecoins.llama.fi/stablecoins?includePrices=true'
SEC='https://www.sec.gov/Archives/edgar/data/'
SEC_CIRCLE='https://data.sec.gov/submissions/CIK0001876042.json'
SEC_FUND='https://data.sec.gov/submissions/CIK0000844779.json'
SEC_NMFP_INDEX='https://www.sec.gov/data-research/sec-markets-data/dera-form-n-mfp-data-sets'
CIRCLE_SEED='https://www.sec.gov/Archives/edgar/data/1876042/000187604226000311/crcl-20260930.htm'
# Issuer's Investor Relations filing page (FilingId=19901387) publishes the
# identical 10-Q as a public PDF, independently of SEC archive transport.
CIRCLE_IR_DETAIL='https://investor.circle.com/financials/sec-filings/sec-filings-details/default.aspx?FilingId=19901387'
CIRCLE_IR_PDF='https://d18rn0p25nwr6d.cloudfront.net/CIK-0001876042/b3ce97a8-6be6-4a55-bf46-b670adcb57f1.pdf'
CIRCLE_IR_PUBLISHED='2026-11-04'
FUND_SEEDS=[SEC+'844779/000119312526451092/primary_doc.xml',SEC+'844779/000119312526416631/primary_doc.xml']
# Official November 2026 filing; independently verify the actual XML, never
# assume its acceptance clock or copy data from an older quarter.
FUND_RECENT_SEEDS=[SEC+'844779/000119312526488688/primary_doc.xml']
# series -> period cadence, as-of max age (days), source unit
FRED={
 'CPIAUCSL':('monthly',100,'index'), 'CPIAUCNS':('monthly',100,'index'),
 'RTWEXBGS':('monthly',75,'index'), 'DTWEXBGS':('daily',10,'index'),
 'DEXJPUS':('daily',10,'JPY/USD'), 'DEXUSEU':('daily',10,'USD/EUR'),
 'GDP':('quarterly',210,'USD billion SAAR'), 'FYGFDPUN':('quarterly',210,'USD million'),
 'FYGFGDQ188S':('quarterly',210,'% GDP'), 'FYFR':('annual',520,'USD million FY'),
 'FYFSD':('annual',520,'USD million FY'), 'FYOINT':('annual',520,'USD million FY'),
 'FYFRGDA188S':('annual',520,'% GDP'), 'FYFSGDA188S':('annual',520,'% GDP'),
 'FYOIGDA188S':('annual',520,'% GDP'), 'SOFR':('daily',8,'%'),
 'EFFR':('daily',8,'%'), 'TGCRRATE':('daily',8,'%'), 'BGCRRATE':('daily',8,'%'),
 'SOFRVOL':('daily',8,'USD billion'), 'SWPT':('weekly',15,'USD million'),
 'THREEFYTP10':('daily',14,'% model estimate'), 'DGS10':('daily',8,'%'),
 'DGS3MO':('daily',8,'%'), 'DFII10':('daily',8,'%'), 'T10YIE':('daily',8,'%'),
}
LIMIT=12*1024*1024
SEC_LOCK=Lock()
SEC_LAST_START=0.0

def canonical(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def sha(x):return hashlib.sha256(x if isinstance(x,bytes) else canonical(x)).hexdigest()
def number(x):
    if x is None or isinstance(x,bool):raise ValueError('missing number')
    n=float(str(x).strip().replace(',','').replace('$','').replace('%',''))
    if not math.isfinite(n):raise ValueError('nonfinite')
    return n

def day(x):return date.fromisoformat(str(x)[:10])
def month_end(d):return date(d.year+(d.month==12),d.month%12+1,1)-timedelta(days=1)
def period_end(d,freq):
    if freq=='monthly':return month_end(d)
    if freq=='quarterly':return month_end(date(d.year,((d.month-1)//3+1)*3,1))
    if freq=='annual':return date(d.year,9,30) # OMB fiscal-year series
    return d

def read(url):
    global SEC_LAST_START
    # SEC identifies the public project; optional real contact provided via repository secret.
    agent='GlobalCapitalRadar research https://github.com/evsayar33-oss/global_capital_radar'
    if urlparse(url).hostname in ('data.sec.gov','www.sec.gov'):
        if contact:=os.getenv('SEC_CONTACT'):agent+=' '+contact
        with SEC_LOCK:
            sleep(max(0,SEC_LAST_START+.5-monotonic()))
            SEC_LAST_START=monotonic()
    limit=20*1024*1024 if nmfp_archive_url(url) else LIMIT
    with urlopen(Request(url,headers={'User-Agent':agent,'Accept-Encoding':'identity'}),timeout=18) as r:
        raw=r.read(limit+1)
    if len(raw)>limit:raise ValueError('bounded response exceeded')
    return raw

def data_json(raw):return json.loads(raw)
def receipt(name,url,period,values,raw,now,age,published_at=None,kind='official_observation'):
    p=day(period)
    if p>now.date() or (published_at and day(published_at)>now.date()):raise ValueError('future source')
    # Unknown publication time is never invented. Only first_seen_at authorizes prospective use.
    return dict(name=name,source_url=url,period_end=p.isoformat(),published_at=published_at,
                first_seen_at=now.isoformat(),ingested_at=now.isoformat(),source_sha256=sha(raw),
                values=values,source_type=kind,status='STALE' if (now.date()-p).days>age else 'OBSERVED',max_age_days=age,
                point_in_time_basis='FIRST_OBSERVED_NOT_HISTORICAL_BACKFILL')

def fred_series(key,now,r=read):
    freq,age,unit=FRED[key]; secret=os.getenv('FRED_API_KEY'); start=str(now.date()-timedelta(days=1900))
    url='https://fred.stlouisfed.org/series/'+key
    published=None; vintage='CURRENT_VINTAGE_FIRST_OBSERVED'
    if secret:
        # Yesterday's ALFRED real-time vintage prevents same-day timestamp ambiguity.
        v=str(now.date()-timedelta(days=1))
        query=urlencode(dict(series_id=key,api_key=secret,file_type='json',observation_start=start,realtime_start=v,realtime_end=v))
        try:
            raw=r('https://api.stlouisfed.org/fred/series/observations?'+query)
            obs=data_json(raw)['observations']; rows={day(o['date']):number(o['value']) for o in obs if o['value'] not in ('.','')}
            if not rows:raise ValueError('empty vintage')
            vintage='ALFRED_AS_OF_'+v
        except Exception:rows={}
    else:rows={}
    if not rows and key=='BGCRRATE':
        u='https://markets.newyorkfed.org/api/rates/secured/bgcr/last/260.json'
        try:
            raw=r(u);rows={day(x['effectiveDate']):number(x['percentRate']) for x in data_json(raw)['refRates']};url=u;vintage='NYFED_FIRST_OBSERVED'
        except Exception:rows={}
    if not rows:
        import csv,io
        raw=r('https://fred.stlouisfed.org/graph/fredgraph.csv?'+urlencode(dict(id=key,cosd=start)))
        table=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
        if key not in (table.fieldnames or []):raise ValueError('wrong FRED series')
        rows={day(x[table.fieldnames[0]]):number(x[key]) for x in table if x[key] not in ('','.')} 
    cutoff=now.date()-timedelta(days=1)
    rows={d:n for d,n in rows.items() if period_end(d,freq)<=cutoff}
    if not rows:raise ValueError('no completed observations')
    latest=max(rows); vals={'value':rows[latest],'series_date':latest.isoformat(),'unit':unit,'vintage':vintage}
    # Keep only useful exact prior values, never full daily series.
    if freq in ('monthly','quarterly'):
        for months in (1,3,12):
            y,m=divmod(latest.year*12+latest.month-1-months,12); old=date(y,m+1,latest.day)
            if old in rows:vals[f'prior_{months}m']={'date':old.isoformat(),'value':rows[old]}
    kind='model_estimate' if key=='THREEFYTP10' else 'official_observation'
    return receipt(key,url,period_end(latest,freq),vals,raw,now,age,published,kind),rows

ECB_FX={'ECB_USD_EUR':'USD','ECB_JPY_EUR':'JPY'}
def ecb_fx(key,now,r):
    import csv,io
    currency=ECB_FX[key];url='https://data-api.ecb.europa.eu/service/data/EXR/D.'+currency+'.EUR.SP00.A?format=csvdata&lastNObservations=30'
    raw=r(url);rows={}
    for x in csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))):
        if x.get('CURRENCY')!=currency or x.get('CURRENCY_DENOM')!='EUR' or x.get('FREQ')!='D':continue
        d=day(x['TIME_PERIOD']);n=number(x['OBS_VALUE'])
        if d<now.date() and n>0:rows[d]=n
    if not rows:raise ValueError('no completed ECB reference rate')
    latest=max(rows);return receipt(key,url,latest,{'value':rows[latest],'series_date':str(latest),'unit':currency+'/EUR','basis':'ECB reference rate, not FRED H10 observation'},raw,now,10),rows

def fiscal(path,params,r):
    url=BASE+path+'?'+urlencode(params);raw=r(url); obj=data_json(raw)
    rows=obj['data']; meta=obj.get('meta',{})
    if not isinstance(rows,list) or int(meta.get('total-pages',1))>1:raise ValueError('incomplete page')
    return url,raw,rows

def auctions(now,r):
    # The legacy endpoint can stop updating; prefer the published successor.
    start=str(now.date()-timedelta(days=35)); stop=str(now.date())
    errors=[]
    for path,col in [('v1/accounting/od/treasury_securities_auctions_v2','comp_auction_close_date'),('v1/accounting/od/auctions_query','auction_date')]:
        try:
            url,raw,rows=fiscal(path,{'filter':col+':gte:'+start+','+col+':lt:'+stop,'page[size]':500,'sort':'-'+col},r)
            out=auction_rows(rows,now,col)
            if out:return receipt('auctions',url,max(x['date'] for x in out),{'rows':out,'wi_yield':None,'auction_tail':None},raw,now,12)
        except Exception as e:errors.append(type(e).__name__)
    raise ValueError('no completed auction with required fields: '+','.join(errors))

def auction_rows(rows,now,col):
    def field(x,*keys):
        for k in keys:
            if x.get(k) not in (None,'null',''):return x[k]
        raise KeyError(keys[0])
    data=[]; keys=set()
    for x in rows:
        try:
            d=day(x[col]);typ=field(x,'security_type','security_desc','security_type_desc');term=field(x,'security_term','security_term_desc','security_term_cd','security_desc')
            if col=='comp_auction_close_date':
                # New schema: recognized/awarded inside the offering, not grand total incl outside allotments.
                # Require agreement with Treasury's published bid-to-cover ratio before interpreting the amounts.
                t=number(x['total_par_inside_recog']);a=number(x['total_par_inside_awarded']);btc=number(x['bid_to_cover_ratio'])
                if a<=0 or abs(t/a-btc)>.02:continue
                i=number(x['indir_bid_comp_par_awarded']);direct=number(x['dir_bid_comp_par_awarded']);primary=number(x['prim_deal_comp_par_awarded']);c=i+direct+primary
                if min(i,direct,primary)<0 or c>a*1.00001:continue
                basis='Treasury V2 inside par recognized / awarded, agrees with reported bid-to-cover; competitive awarded by bidder class'
            else:
                t=number(x['total_tendered']);a=number(x['total_accepted']);c=number(x['comp_accepted']);i=number(x['indirect_bidder_accepted']);direct=number(x['direct_bidder_accepted']);btc=None;basis='legacy total tendered/accepted and competitive accepted'
            if not (d<now.date() and t>=a>0 and c>0 and 0<=i<=c and 0<=direct<=c and i+direct<=c*1.00001):continue
            k=(str(d),x['cusip']);
            if k in keys:continue
            keys.add(k);data.append(dict(date=str(d),cusip=x['cusip'],security_type=typ,security_term=term,tendered=t,accepted=a,competitive=c,indirect=i,direct=direct,published_bid_to_cover=btc,basis=basis))
        except (KeyError,TypeError,ValueError,ZeroDivisionError):continue
    return data

def mspd_summary(d,r):
    u,b,rows=fiscal('v1/debt/mspd/mspd_table_1',{'filter':'record_date:eq:'+str(d),'page[size]':200},r)
    if any(x.get('record_date',str(d))!=str(d) for x in rows):raise ValueError('MSPD period mismatch')
    total=next(x for x in rows if x['security_type_desc'].strip().lower()=='total marketable')
    bill=next(x for x in rows if x['security_type_desc'].strip().lower()=='marketable' and x['security_class_desc'].strip().lower()=='bills')
    def amount(x):return number(x['total_mil_amt'] if 'total_mil_amt' in x else x['total_debt_amt'] if 'total_debt_amt' in x else number(x['debt_held_public_mil_amt'])+number(x['intragov_hold_mil_amt']))*1e6
    principal,bills=amount(total),amount(bill)
    if not 0<bills<=principal:raise ValueError('invalid MSPD totals')
    return {'date':str(d),'marketable_usd':principal,'bills_usd':bills},u,b

def mspd(now,r):
    end=month_end(now.date().replace(day=1)-timedelta(days=1)); prior=month_end(end.replace(day=1)-timedelta(days=1)); summaries=[]; raws=[];summary_url=None
    for d in (end,prior):
        try:
            row,u,b=mspd_summary(d,r)
            summaries.append(row);raws.append(b);summary_url=u if summary_url is None else summary_url
        except (KeyError,StopIteration,ValueError,OSError):continue
    if not summaries:raise ValueError('no exact monthly MSPD totals')
    d=day(summaries[0]['date'])
    quarter_start=date(d.year,(d.month-1)//3*3+1,1)
    quarter=month_end(quarter_start-timedelta(days=1)) if d.month%3 else d
    previous=month_end(date(quarter.year,(quarter.month-1)//3*3+1,1)-timedelta(days=1))
    quarterly=[]
    for q in (quarter,previous):
        try:
            row,u,b=mspd_summary(q,r)
            quarterly.append({**row,'source_url':u,'source_sha256':sha(b)})
            raws.append(b)
        except (KeyError,StopIteration,ValueError,OSError):continue
    default={'monthly_totals':summaries,'quarterly_bill_totals':quarterly,'constituent_count':0,'coverage_ratio':None,'constituent_reconciled':False,'constituent_principal_usd':None,'maturity_buckets_usd':None,'fixed_coupon_principal_usd':None,'fixed_coupon_sum_usd_pct':None,'fixed_coupon_due':None,'constituents_sha256':None}
    try:
        url,raw,rows=fiscal('v1/debt/mspd/mspd_table_3_market',{'filter':'record_date:eq:'+str(d),'page[size]':10000},r)
        seen={}; funded_issues={}; blank=[]
        buckets={str(n):0.0 for n in (30,90,365,1095,1825)}; principal=0.; fixed=0.; coupon_sum=0.; fixed_due={str(n):{'principal_usd':0.,'coupon_weighted_usd_pct':0.} for n in (365,1095)};count=0;bad=0;ambiguous=0
        for x in rows:
            cusip=x.get('cusip',x.get('security_class2_desc'))
            if not re.fullmatch(r'[A-Z0-9]{9}',str(cusip)):continue
            try:
                if x.get('record_date',str(d))!=str(d):raise ValueError('wrong period')
                m=day(x['maturity_date'])
                if m<=d:continue
                signature=(m,x.get('interest_rate_pct'),x.get('security_class1_desc'),x.get('security_type_desc'))
                if x['outstanding_amt'] in (None,'null',''):
                    blank.append((cusip,signature,day(x['issue_date'])))
                    continue
                a=number(x['outstanding_amt'])*1e6
                if a<=0:continue
            except (ValueError,KeyError,TypeError):bad+=1;continue
            ident=(str(m),a,x.get('interest_rate_pct'),x.get('security_class1_desc'))
            if cusip in seen:
                if seen[cusip]!=ident:ambiguous+=1
                continue
            seen[cusip]=ident;count+=1;principal+=a
            if x.get('issue_date') not in (None,'null',''):
                funded_issues[cusip]=(signature,day(x['issue_date']))
            for n in buckets:
                if (m-d).days<=int(n):buckets[n]+=a
            kind=str(x.get('security_class1_desc',x.get('security_class_desc',x.get('security_type_desc','')))).lower()
            if kind in ('notes','bonds','treasury notes','treasury bonds') and x.get('interest_rate_pct') not in (None,'null',''):
                rate=number(x['interest_rate_pct']);fixed+=a;coupon_sum+=a*rate
                for n,v in fixed_due.items():
                    if (m-d).days<=int(n):v['principal_usd']+=a;v['coupon_weighted_usd_pct']+=a*rate
        matched=sum(cusip in funded_issues and signature==funded_issues[cusip][0] and funded_issues[cusip][1]<issued<=d
                    for cusip,signature,issued in blank)
        bad+=len(blank)-matched
        total=summaries[0]['marketable_usd'];reconciled=count>=100 and .98<=principal/total<=1.02 and not ambiguous and not bad
        vals={**default,'constituent_count':count,'coverage_ratio':principal/total,'constituent_reconciled':reconciled,'constituent_principal_usd':principal if reconciled else None,'maturity_buckets_usd':buckets if reconciled else None,'fixed_coupon_principal_usd':fixed if reconciled else None,'fixed_coupon_sum_usd_pct':coupon_sum if reconciled else None,'fixed_coupon_due':fixed_due if reconciled else None,'constituents_sha256':sha(raw),'matched_blank_reopenings':matched,'malformed_security_rows':bad,'ambiguous_duplicate_cusips':ambiguous,'monthly_totals_source_url':summary_url}
        return receipt('mspd',url,str(d),vals,b''.join(raws)+raw,now,75)
    except Exception as e:
        # Keep valid official monthly totals even if the more granular maturity universe fails.
        return receipt('mspd',summary_url,str(d),{**default,'constituent_error':type(e).__name__},b''.join(raws),now,75)

def mts(now,r):
    url,raw,rows=fiscal('v1/accounting/mts/mts_table_3',{'filter':'record_date:gte:'+str(now.date()-timedelta(days=450)),'page[size]':5000,'sort':'-record_date'},r)
    groups={}
    for x in rows:
        d=day(x['record_date']); label=' '.join(str(x.get('classification_desc','')).lower().split());
        if label not in ('total receipts','total outlays','net interest','interest on treasury debt securities (gross)','interest'):continue
        val=x.get('current_month_rcpt_outly_amt')
        if val in (None,'null',''):continue
        g=groups.setdefault(d,{})
        if label in g:raise ValueError('duplicate monthly total')
        g[label]=number(val)  # MTS current_month_rcpt_outly_amt is USD, not millions
    complete=sorted((d,g) for d,g in groups.items() if d<now.date() and {'total receipts','total outlays'}<=g.keys() and g['total receipts']>0)
    if len(complete)<12:raise ValueError('MTS twelve complete monthly periods unavailable')
    recent=complete[-12:]; months=[d.year*12+d.month for d,_ in recent]
    if any(b-a!=1 for a,b in zip(months,months[1:])):raise ValueError('MTS month gap')
    return receipt('mts',url,recent[-1][0],{'months':[{'date':str(d),'receipts_usd':g['total receipts'],'outlays_usd':g['total outlays'],'net_interest_usd':g.get('net interest'),'gross_treasury_interest_usd':g.get('interest on treasury debt securities (gross)'),'interest_offset_row_usd':g.get('interest')} for d,g in recent]},raw,now,75)

class HTML(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.words=[];self.links=[];self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'):self.skip+=1
        if tag=='a':
            a=dict(attrs).get('href');
            if a:self.links.append(a)
    def handle_endtag(self,tag):
        if tag in ('script','style') and self.skip:self.skip-=1
    def handle_data(self,s):
        if not self.skip and s.strip():self.words.append(' '.join(s.split()))
def html(raw):
    h=HTML();h.feed(raw.decode('utf-8',errors='replace'));return h

def english_date(s):return datetime.strptime(s,'%B %d, %Y').date()
def tic_parse(raw,now,url):
    t=' '.join(html(raw).words); m=re.search(r'Treasury International Capital \(TIC\) data for ([A-Za-z]+) (20\d\d)',t,re.I)
    if not m:raise ValueError('TIC period missing')
    period=month_end(datetime.strptime(m.group(1)+' '+m.group(2),'%B %Y').date());
    p=re.search(r'net foreign private (inflows|outflows) (?:were|of) \$([\d,.]+) billion',t,re.I);o=re.search(r'net foreign official (inflows|outflows) (?:were|of) \$([\d,.]+) billion',t,re.I)
    if not p or not o:raise ValueError('TIC official/private labels missing')
    sign=lambda x:number(x.group(2))*1e9*(1 if x.group(1).lower()=='inflows' else -1)
    v={'official_net_usd':sign(o),'private_net_usd':sign(p),'measure':'total TIC flow, NOT Treasury-only','country_attribution':'custody_based','treasury_only_official_usd':None,'treasury_only_private_usd':None}
    return receipt('tic',url,period,v,raw,now,100)

def tic(now,r):
    # Index lists primary release URLs. Limit to latest candidates; explicit seed is a real known release.
    urls=[]
    try:
        h=html(r(TIC_INDEX)); urls=[urljoin(TIC_INDEX,x) for x in h.links if re.search(r'/news/press-releases/[a-z]+\d+/?$',x)]
    except Exception:pass
    out=[]
    for u in list(dict.fromkeys([TIC_SEED]+urls[:5])):
        if urlparse(u).hostname!='home.treasury.gov':continue
        try:out.append(tic_parse(r(u),now,u))
        except Exception:continue
    if not out:raise ValueError('no TIC release parsed')
    return max(out,key=lambda a:a['period_end'])

def cofer(now,r):
    # Discover IMF COFER news links, then use verified current starting release; stale if discovery fails.
    links=[]
    try:links=html(r('https://data.imf.org/en/news')).links
    except Exception:pass
    urls=[COFER_SEED]+[urljoin('https://data.imf.org',x) for x in links if ('cofer' in x.lower() or 'data%20brief' in x.lower())][:5]
    out=[]
    for u in dict.fromkeys(urls):
        try:
            if urlparse(u).hostname!='data.imf.org':continue
            raw=r(u);t=' '.join(html(raw).words)
            p=re.search(r'foreign exchange reserves (?:increased|decreased|rose|fell) to \$([\d.]+) trillion in (20\d\d)Q([1-4])',t,re.I)
            s=re.search(r"dollar[’']?s? share of global foreign exchange reserves (?:declined|increased|rose|fell) to ([\d.]+) percent, from ([\d.]+) percent",t,re.I)
            if not p or not s:continue
            d=month_end(date(int(p.group(2)),int(p.group(3))*3,1));val={'total_fx_reserves_usd':number(p.group(1))*1e12,'usd_share_pct':number(s.group(1)),'previous_share_pct':number(s.group(2)),'not_gold':True}
            out.append(receipt('cofer',u,d,val,raw,now,210))
        except Exception:continue
    if not out:raise ValueError('COFER release not parsed')
    return max(out,key=lambda x:x['period_end'])

def tether_exact(assets,liabilities,cash,bill,overnight,term):
    if not 0<liabilities<=assets or not 0<bill<=cash<=assets or min(overnight,term)<0 or bill+overnight+term>cash:raise ValueError('reserve weights invalid')
    return dict(assets_usd=assets,liabilities_usd=liabilities,cash_bucket_pct=100*cash/assets,bill_of_cash_pct=100*bill/cash,overnight_repo_of_cash_pct=100*overnight/cash,term_repo_of_cash_pct=100*term/cash,basis='exact USD from BDO reserve table; ratios derived; repo collateral not ownership',direct_bill_usd=bill,overnight_repo_usd=overnight,term_repo_usd=term,cash_bucket_usd=cash)

def tether_pdf(raw,now,u):
    if not shutil.which('pdftotext'):raise ValueError('pdftotext missing')
    t=subprocess.run(['pdftotext','-layout','-','-'],input=raw,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=12,check=True).stdout.decode()
    m=re.search(r'Reserves report as of\s+(\d{1,2} [A-Za-z]+ 20\d\d)',t,re.I);p=re.search(r'Authorized & approved on\s+(\d{1,2} [A-Za-z]+ 20\d\d)',t,re.I)
    if not m or not p:raise ValueError('issuer report date')
    def n(label):
        x=re.search(r'^\s*'+label+r'(?:[ \t]*\d{1,2})?[ \t]+([\d,]+)[ \t]*$',t,re.I|re.M)
        if not x:raise ValueError('issuer table row')
        return number(x.group(1))
    a=n(r'Total Assets \(1\+2\+3\+4\+5\+6\+7\)');l=re.search(r'liabilities of the Company amount to US\$\s*([\d,]+)',t,re.I)
    v=tether_exact(a,number(l.group(1)),n(r'Subtotal: (?:Cash & )?Cash Equivalent & Other Short-Term Deposits'),n(r'U\.S\. Treasury Bills'),n(r'Overnight Reverse Repurchase Agreements'),n(r'Term Reverse Repurchase Agreements'))
    return receipt('tether',u,datetime.strptime(m.group(1),'%d %B %Y').date(),v,raw,now,160,str(datetime.strptime(p.group(1),'%d %B %Y').date()),'issuer_BDO_attestation')

def tether(now,r):
    # First try official public attestations, never evade an access restriction.
    urls=[TETHER_PDF]
    try:
        index=html(r(TETHER_NEWS)); links=[urljoin(TETHER_NEWS,a) for a in index.links if any(k in a.lower() for k in ('reserve-buffer','attestation','operating-profit','reserves-report'))][:8]
        for u in dict.fromkeys(links):
            if urlparse(u).hostname!='tether.io':continue
            try:
                for a in html(r(u)).links:
                    if urlparse(a).hostname=='assets.ctfassets.net' and a.lower().endswith('.pdf') and ('opinion' in a.lower() or 'isae' in a.lower()):urls.insert(0,a)
            except Exception:continue
    except Exception:pass
    for u in dict.fromkeys(urls):
        try:return tether_pdf(r(u),now,u)
        except Exception:continue
    raw=r(TETHER); t=' '.join(html(raw).words)
    p=re.search(r'(?:Most recent Reserves report as of|Reserves as of) ([A-Za-z]+ \d{1,2}, 20\d\d)',t,re.I)
    a=re.search(r'Total Assets\s*\d*\s*\$([\d,.]+)',t,re.I);l=re.search(r'Total Liabilities\s*\d*\s*\$([\d,.]+)',t,re.I)
    pat=lambda label:re.search(r'([\d.]+)%\s*'+label,t,re.I)
    cash=pat(r'Cash\s*&\s*Cash Equivalents\s*&\s*Other Short-Term Deposits'); bill=pat(r'U\.S\. Treasury Bills'); overnight=pat(r'Overnight Reverse Repurchase Agreements'); term=pat(r'Term Reverse Repurchase Agreements')
    if not all((p,a,l,cash,bill,overnight,term)):raise ValueError('Tether disclosure structure missing')
    v=dict(assets_usd=number(a.group(1)),liabilities_usd=number(l.group(1)),cash_bucket_pct=number(cash.group(1)),bill_of_cash_pct=number(bill.group(1)),overnight_repo_of_cash_pct=number(overnight.group(1)),term_repo_of_cash_pct=number(term.group(1)),basis='issuer disclosed rounded percentages; repo collateral not ownership')
    if not 0<v['liabilities_usd']<=v['assets_usd'] or not 0<v['cash_bucket_pct']<=100 or sum(v[k] for k in ('bill_of_cash_pct','overnight_repo_of_cash_pct','term_repo_of_cash_pct'))>100.01:raise ValueError('reserve weights invalid')
    return receipt('tether',TETHER,english_date(p.group(1)),v,raw,now,160,kind='issuer_disclosure')

def sec_filings(url,cik,forms,r):
    obj=data_json(r(url))['filings']['recent']; out=[]
    for i,f in enumerate(obj['form']):
        if f in forms:
            acc=obj['accessionNumber'][i].replace('-','');doc=obj['primaryDocument'][i].split('/')[-1];out.append((SEC+str(cik)+'/'+acc+'/'+doc,obj['filingDate'][i],obj['reportDate'][i]))
    return out

def circle_ir_table(text,now):
    """Extract one report-period fair-value column from the issuer's 10-Q."""
    cover=text.split("\f",1)[0]
    if not re.search(r'FORM\s+10-Q',cover,re.I) or not re.search(r'CIRCLE INTERNET GROUP, INC\.',cover,re.I):
        raise ValueError('Circle IR report identity')
    m=re.search(r'For the quarterly period ended\s+([A-Za-z]+ \d{1,2},\s+20\d\d)',cover,re.I)
    if not m:raise ValueError('Circle IR report period')
    d=english_date(m.group(1))
    if d!=month_end(d) or d.month not in (3,6,9,12) or d>now.date():
        raise ValueError('Circle IR invalid report period')
    # Bind the exact heading, units, dates and three fair-value rows to one
    # section. A prior-period column or a yield must never become USD amounts.
    matches=[]
    for section in re.split(r'(?im)^\s*Composition of USDC Reserves\s*$',text)[1:]:
        block=section[:9000]
        header=re.search(r'(?im)^\s*\(in millions, except percentages\)\s+([A-Za-z]+ \d{1,2}, \d{4})[^\n]*\n\s*Asset Class\s+Fair Value\s+Average Yield\s+Average Yield\s+Fair Value\s+Average Yield\s+Average Yield\s*$',block)
        if not header or english_date(header.group(1))!=d:continue
        rows=block[header.end():].splitlines()
        values=[]
        for label in ('Cash',r'U\.S\. Treasury securities','Circle Reserve Fund'):
            hits=[re.match(r'^\s*'+label+r'\s+\$\s*([\d,]+|—|–)\s+',line) for line in rows[:8]]
            hits=[h for h in hits if h]
            if len(hits)!=1:break
            values.append(0.0 if hits[0].group(1) in ('—','–') else number(hits[0].group(1))*1e6)
        if len(values)==3 and min(values)>=0 and values[2]>0:matches.append(values)
    if len(matches)!=1:raise ValueError('Circle IR reserve table missing or ambiguous')
    cash,treasury,mmf=matches[0]
    return d,dict(cash_usd=cash,direct_treasury_usd=treasury,mmf_usd=mmf,
                  basis='issuer-published SEC 10-Q reserve asset class fair value, USD millions')

def circle_ir_pdf(raw,now,url=CIRCLE_IR_PDF,published=CIRCLE_IR_PUBLISHED):
    if not raw.startswith(b'%PDF-') or not shutil.which('pdftotext'):
        raise ValueError('Circle IR PDF transport or parser unavailable')
    text=subprocess.run(['pdftotext','-layout','-','-'],input=raw,stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,timeout=12,check=True).stdout.decode()
    d,values=circle_ir_table(text,now)
    if published and day(published)<d:raise ValueError('Circle IR publication predates quarter')
    row=receipt('circle',url,d,values,raw,now,160,published,'ISSUER_PUBLISHED_SEC_10Q')
    return {**row,'issuer_publication_url':CIRCLE_IR_DETAIL}

def circle(now,r):
    candidates=[]
    try:candidates=sec_filings(SEC_CIRCLE,1876042,('10-Q','10-K'),r)[:2]
    except Exception:pass
    candidates.append((CIRCLE_SEED,None,None)); out=[]
    for u,p,rd in dict.fromkeys(candidates):
        try:
            raw=r(u);t=' '.join(html(raw).words)
            m=re.search(r'For the quarterly period ended\s+([A-Za-z]+ \d{1,2},?\s+20\d\d)',t,re.I)
            d=day(rd) if rd else english_date(m.group(1));
            # SEC 10-Q asset-class table explicitly expressed in USD millions.
            if not re.search(r'\(in millions, except percentages\)',t,re.I):continue
            s=re.search(r'Asset Class\s+Fair Value[^\n]{0,300}?Cash\s+\$?\s*([\d,.]+)\s+.{0,220}?U\.S\. Treasury securities\s+\$?\s*([\d,.]+)\s+.{0,220}?Circle Reserve Fund\s+\$?\s*([\d,.]+)',t,re.I)
            if not s:continue
            v=dict(cash_usd=number(s.group(1))*1e6,direct_treasury_usd=number(s.group(2))*1e6,mmf_usd=number(s.group(3))*1e6,basis='SEC 10-Q reserve asset class fair value, USD millions')
            if min(v[k] for k in ('cash_usd','direct_treasury_usd','mmf_usd'))<0:continue
            out.append(receipt('circle',u,d,v,raw,now,160,p,'SEC_10Q'))
        except HTTPError as e:
            if e.code in (403,429):break
        except Exception:continue
    if not out:
        # An independently published, public issuer copy is not a bypass of
        # an SEC restriction. Its own hash and period are retained.
        return circle_ir_pdf(r(CIRCLE_IR_PDF),now)
    return max(out,key=lambda x:x['period_end'])

def strip_namespace(root):
    for el in root.iter():el.tag=el.tag.split('}')[-1]
    return root

def fund_parse(raw,now,u,published=None):
    root=strip_namespace(ET.fromstring(raw))
    if (root.findtext('.//seriesId')!='S000077205' or
            root.findtext('.//nameOfSeries')!='Circle Reserve Fund' or
            root.findtext('.//submissionType') not in ('N-MFP3','N-MFP3/A')):
        raise ValueError('wrong SEC fund filing or series')
    d=day(root.findtext('.//reportDate'))
    if d!=month_end(d):
        raise ValueError('invalid N-MFP reporting month')
    def exact(elem,path):
        fields=elem.findall(path)
        if len(fields)!=1 or fields[0].text is None: raise ValueError('missing or duplicate N-MFP field')
        return fields[0].text
    amounts={}; rows=root.findall('.//scheduleOfPortfolioSecuritiesInfo')
    # Only Schedule of Portfolio Securities top-level positions. Repo collateral
    # inside a position describes security, not another asset held by the fund.
    for el in rows:
        cat=' '.join(exact(el,'investmentCategory').lower().split())
        value=fund_usd(exact(el,'includingValueOfAnySponsorSupport'))
        amounts[cat]=amounts.get(cat,Decimal(0))+value
    nav=fund_usd(exact(root,'.//netAssetOfSeries')); reported=fund_usd(exact(root,'.//totalValuePortfolioSecurities'))
    cash=fund_usd(exact(root,'.//cash')); other=fund_usd(exact(root,'.//totalValueOtherAssets'))
    liabilities=fund_usd(exact(root,'.//totalValueLiabilities'))
    cost=fund_usd(exact(root,'.//amortizedCostPortfolioSecurities'))
    values=reconciled_fund(amounts,len(rows),nav,reported,cost,cash,other,liabilities)
    return receipt('circle_mmf',u,d,values,raw,now,75,published,'SEC_N-MFP')


def fund_usd(value):
    try: v=Decimal(value or '')
    except InvalidOperation as exc: raise ValueError('invalid N-MFP USD amount') from exc
    if not v.is_finite() or v<0: raise ValueError('invalid N-MFP USD amount')
    return v


def reconciled_fund(amounts,count,nav,reported,cost,cash,other,liabilities):
    total=sum(amounts.values(),Decimal(0))
    adjust=cash+other-liabilities
    nav_basis=next((k for k,v in (('market_value',reported),('amortized_cost',cost))
                    if abs(v+adjust-nav)<=Decimal('.01')),None)
    if count<5 or nav<=0 or abs(total-reported)>Decimal('.01') or nav_basis is None:
        raise ValueError('N-MFP holdings or NAV not reconciled')
    ust=amounts.get('u.s. treasury debt',Decimal(0))
    repo=amounts.get('u.s. treasury repurchase agreement, if collateralized only by u.s. treasuries (including strips) and cash',Decimal(0))
    if ust<=0 or ust+repo>nav*Decimal('1.005'):
        raise ValueError('N-MFP classification missing')
    return dict(nav_usd=float(nav),category_usd={k:float(v) for k,v in amounts.items()},
        holdings_count=count,treasury_usd=float(ust),treasury_repo_usd=float(repo),
        portfolio_usd=float(total),amortized_cost_usd=float(cost),nav_basis=nav_basis,
        cash_usd=float(cash),other_assets_usd=float(other),liabilities_usd=float(liabilities))

def nmfp_archive_url(url):
    return re.fullmatch(r'https://www\.sec\.gov/files/dera/data/form-n-mfp-data-sets/(\d{8})-(\d{8})_nmfp\.zip',url)

def fund_bulk_parse(raw,now,url):
    """Read only the three published N-MFP tables used for fund reconciliation."""
    def rows(archive,name):
        member=archive.getinfo(f'NMFP_{name}.tsv')
        if member.file_size>24*1024*1024 or archive.namelist().count(member.filename)!=1:
            raise ValueError('N-MFP table outside size or identity bounds')
        with archive.open(member) as stream:
            yield from csv.DictReader(io.TextIOWrapper(stream,encoding='utf-8-sig',newline=''),delimiter='\t')

    def sec_day(value):return datetime.strptime(value,'%d-%b-%Y').date()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        submissions={}
        for row in rows(archive,'SUBMISSION'):
            if (row['SERIESID']!='S000077205' or row['NAMEOFSERIES']!='Circle Reserve Fund'
                    or row['CIK']!='0000844779' or row['SUBMISSIONTYPE'] not in ('N-MFP3','N-MFP3/A')):
                continue
            accession=row['ACCESSION_NUMBER']
            period,published=sec_day(row['REPORTDATE']),sec_day(row['FILING_DATE'])
            if (not re.fullmatch(r'\d{10}-\d{2}-\d{6}',accession) or accession in submissions
                    or period!=month_end(period) or not period<published<=now.date()):
                raise ValueError('invalid N-MFP bulk filing identity or date')
            submissions[accession]=(period,published)
        if not submissions:return []
        totals={}
        for row in rows(archive,'SERIESLEVELINFO'):
            accession=row['ACCESSION_NUMBER']
            if accession not in submissions:continue
            if accession in totals:raise ValueError('duplicate N-MFP series totals')
            totals[accession]=[fund_usd(row[k]) for k in ('NETASSETOFSERIES','TOTALVALUEPORTFOLIOSECURITIES',
                'AMORTIZEDCOSTPORTFOLIOSECURITI','CASH','TOTALVALUEOTHERASSETS','TOTALVALUELIABILITIES')]
        amounts={key:{} for key in submissions}; ids={key:set() for key in submissions}
        for row in rows(archive,'SCHPORTFOLIOSECURITIES'):
            accession=row['ACCESSION_NUMBER']
            if accession not in submissions:continue
            ident=row['SECURITY_ID']
            if not ident or ident in ids[accession]:raise ValueError('missing or duplicate N-MFP security ID')
            ids[accession].add(ident)
            category=' '.join(row['INVESTMENTCATEGORY'].lower().split())
            book=amounts[accession]
            book[category]=book.get(category,Decimal(0))+fund_usd(row['INCLUDINGVALUEOFANYSPONSORSUPP'])
    results=[]
    for accession,(period,published) in submissions.items():
        values=reconciled_fund(amounts[accession],len(ids[accession]),*totals[accession])
        results.append(receipt('circle_mmf',url,period,{**values,'accession_number':accession},
                               raw,now,75,str(published),'SEC_N-MFP_BULK'))
    return results

def fund_bulk(now,r):
    index=html(r(SEC_NMFP_INDEX))
    archives={}
    for link in index.links:
        url=urljoin(SEC_NMFP_INDEX,link); match=nmfp_archive_url(url)
        if match:
            cutoff=datetime.strptime(match[2],'%Y%m%d').date()
            if cutoff<=now.date():archives[cutoff]=url
    recent=sorted(archives,reverse=True)
    selected=list(dict.fromkeys(recent[:2]+[d for d in recent if d.month in (1,4,7,10)][:2]))
    out={}
    for cutoff in selected:
        url=archives[cutoff]
        try:
            for row in fund_bulk_parse(r(url),now,url):
                old=out.get(row['period_end'])
                if old is None or row['published_at']>old['published_at']:out[row['period_end']]=row
        except HTTPError as exc:
            if exc.code in (401,403,429):break
        except (ValueError,TypeError,KeyError,OSError,zipfile.BadZipFile):
            continue
    return out

def fund(now,r):
    try:out=fund_bulk(now,r)
    except (ValueError,TypeError,KeyError,OSError):out={}
    # The bulk publication can lag individual filings. A valid older bulk
    # period is not proof the current completed month is unavailable. Keep
    # bulk matched-quarter evidence while checking the individual filings.
    expected=str(now.date().replace(day=1)-timedelta(days=1))
    if out and (max(out)>=expected or now.day<=10):
        latest=max(out)
        return {**out[latest],'matched_period_receipts':[x for d,x in sorted(out.items()) if d!=latest]}
    # Retrieve only known series filings; use SEC acceptance times when provided.
    candidates=[]; published={}
    try:
        index=data_json(r(SEC_FUND))['filings']['recent']
        for i,form in enumerate(index['form']):
            if form not in ('N-MFP3','N-MFP3/A') or index['primaryDocument'][i].split('/')[-1]!='primary_doc.xml': continue
            accession=index['accessionNumber'][i].replace('-','')
            if not re.fullmatch(r'[0-9]{18}',accession): continue
            url=SEC+'844779/'+accession+'/primary_doc.xml'
            ts=index.get('acceptanceDateTime',[])
            try:
                when=datetime.fromisoformat(ts[i].replace('Z','+00:00'))
                if when.tzinfo is None or when>now: continue
                published[url]=when.isoformat()
            except (IndexError,ValueError,TypeError): pass
            if len(candidates)<6: candidates.append(url)
    except Exception: pass
    for url in dict.fromkeys(FUND_RECENT_SEEDS+candidates+FUND_SEEDS):
        try:
            row=fund_parse(r(url),now,url,published.get(url))
            key=row['period_end']; old=out.get(key)
            if old is None or (row['published_at'] or '')>(old['published_at'] or ''): out[key]=row
        except HTTPError as e:
            if e.code in (403,429):break
        except (ValueError,ET.ParseError,TypeError,KeyError,OSError):continue
    if not out:raise ValueError('N-MFP actual fund holdings not verified')
    latest=max(out)
    return {**out[latest],'matched_period_receipts':[x for d,x in sorted(out.items()) if d!=latest]}

def stable_tokens(now,r):
    raw=r(LLAMA); obj=data_json(raw); vals=[]; seen=set()
    for x in obj['peggedAssets']:
        if x.get('pegType')!='peggedUSD':continue
        ident=str(x['id']); supply=number(x['circulating']['peggedUSD']);
        if ident in seen or supply<0:raise ValueError('duplicate/negative token')
        seen.add(ident);price=x.get('price');vals.append({'id':ident,'symbol':x['symbol'],'units':supply,'price_usd':number(price) if price is not None else None})
    if len(vals)<10 or sum(x['units'] for x in vals)<=0:raise ValueError('token universe incomplete')
    # Provider supplies a current snapshot, not a historically dated close or issuer classification.
    return receipt('stable_tokens',LLAMA,now.date(),{'tokens':vals},raw,now,2,kind='provider_snapshot_token_not_issuer')

def reviewed_excerpt(name,now):
    if name not in ('tether','circle','circle_mmf'):return None
    reviewed='2026-12-05'
    if now.date()<day(reviewed):return None
    if name=='circle_mmf':
        # The SEC archive can return 403 in GitHub Actions. This tiny reviewed
        # exact-period source is not live HTTP recovery, nor a historical observation.
        u=FUND_SEEDS[1]; pub='2026-10-07T18:13:37+00:00'
        raw_sha='73834e627364e8bfd770fc2060d56ccf657d3b18b2309887c7c25b50b9c54c0a'
        v=dict(nav_usd=62467425771.89,portfolio_usd=62015578415.09,
               amortized_cost_usd=62017092901.84,nav_basis='amortized_cost',
               cash_usd=1003847741.05,other_assets_usd=4089315.00,liabilities_usd=557604186.00,
               holdings_count=31,treasury_usd=25361578415.09,treasury_repo_usd=36654000000.00)
        evidence=dict(source_url=u,period_end='2026-09-30',published_at=pub,values=v,
                      reviewed_date=reviewed,raw_document_sha256=raw_sha,series='S000077205',
                      locator='N-MFP3 schedule of portfolio securities and series-level NAV, 16 Treasury and 15 Treasury repo positions')
        result=receipt(name,u,evidence['period_end'],v,canonical(evidence),now,75,pub,'PUBLIC_PRIMARY_EXCERPT_REVIEWED')
        result['source_hash_basis']='NORMALIZED_PUBLIC_EXCERPT_NOT_RAW_DOCUMENT';result['reviewed_evidence']=evidence
        return result
    if name=='tether':
        u=TETHER_PDF;pub='2026-10-30';v=tether_exact(191451091374,183496460904,139578392166,122839738995,9518706336,7177537907);loc='BDO Financial Figures and Reserves Report page 4; liability page 3'
    else:
        u=CIRCLE_SEED;pub=None;v=dict(cash_usd=9732000000,direct_treasury_usd=1758000000,mmf_usd=62467000000,basis='SEC 10-Q reserve asset class fair value, USD millions');loc='Form 10-Q Composition of USDC Reserves, page 59, September 30 2026 column'
    evidence={'source_url':u,'period_end':'2026-09-30','published_at':pub,'values':v,'locator':loc,'reviewed_date':reviewed}
    result=receipt(name,u,evidence['period_end'],v,canonical(evidence),now,160,pub,'PUBLIC_PRIMARY_EXCERPT_REVIEWED')
    result['source_hash_basis']='NORMALIZED_PUBLIC_EXCERPT_NOT_RAW_DOCUMENT';result['reviewed_evidence']=evidence
    return result

def reviewed_june_cohort(now):
    """Source receipts reviewed in December, for an as-of-today historical comparison."""
    reviewed='2026-12-05'
    if now.date()<day(reviewed):return {}
    period='2026-06-30'
    documents={
        'tether':(
            'https://assets.ctfassets.net/vyse88cgwfbl/2kYf7r64h3tzwiu6F0CbUB/2997abd2f11ecea74a21528048b50707/Opinion___Report_-_Tether_International_Financial_Figure_30-06-2026.pdf',
            'aa7322474c671beb4d02e2052dce36f4c0dc4482851021f782bf44ab7aba5ea1','2026-07-31',
            'BDO Reserves Report page 9',tether_exact(187751426411,183641897215,140642627095,114960963604,18625552412,6993428950)),
        'circle':(
            SEC+'1876042/000187604226000248/crcl-20260630.htm',
            '48b165dcb692c5acf2a3e68f8dc6abfdb1c16567fb5944669b957e6070f165da','2026-08-05',
            '10-Q Composition of USDC Reserves, June 30 2026 fair-value column has Cash and Circle Reserve Fund only',
            {'cash_usd':11_428_000_000,'direct_treasury_usd':0,'mmf_usd':61_917_000_000}),
        'circle_mmf':(
            'https://www.sec.gov/files/dera/data/form-n-mfp-data-sets/20260608-20260708_nmfp.zip',
            '0a4082c48eb5d1023bdf954e3500beb7c485f122d2303135b7d32b7b9fafd97e','2026-07-08',
            'SEC bulk N-MFP, series S000077205, accession 0001193125-26-298262, 21 reconciled positions',
            {'treasury_usd':8_524_064_231.51,'treasury_repo_usd':52_527_000_000,'nav_usd':61_917_347_897.01}),
    }
    out={}
    for name,(url,raw_hash,published,locator,values) in documents.items():
        evidence=dict(source_url=url,raw_document_sha256=raw_hash,period_end=period,
                      published_at=published,reviewed_date=reviewed,locator=locator,values=values)
        row=receipt(name,url,period,values,canonical(evidence),now,160,published,'PUBLIC_PRIMARY_EXCERPT_REVIEWED')
        out[name]={**row,'source_hash_basis':'NORMALIZED_PUBLIC_EXCERPT_NOT_RAW_DOCUMENT','reviewed_evidence':evidence}
    return out

SLOW={'mspd':7,'mts':7,'tic':7,'cofer':7,'tether':7,'circle':7,'circle_mmf':7}
ADAPTERS={'auctions':auctions,'mspd':mspd,'mts':mts,'tic':tic,'cofer':cofer,'tether':tether,'circle':circle,'circle_mmf':fund,'stable_tokens':stable_tokens}

def collect(now,previous=None,reader=read):
    prev=(previous or {}).get('sources',{});sources={}; histories={};errors={}
    def one(name):
        try:
            if name in FRED:
                x,h=fred_series(name,now,reader);return name,x,h,None
            if name in ECB_FX:
                x,h=ecb_fx(name,now,reader);return name,x,h,None
            old=prev.get(name)
            compatible=old and (name!='mspd' or 'quarterly_bill_totals' in old.get('values',{}))
            if name in SLOW and compatible and old.get('source_type')!='PUBLIC_PRIMARY_EXCERPT_REVIEWED' and old.get('status')=='OBSERVED' and (now.date()-day(old['first_seen_at'])).days<SLOW[name] and (now.date()-day(old['period_end'])).days<=old['max_age_days']:
                return name,old,None,None
            x=ADAPTERS[name](now,reader);return name,x,None,None
        except Exception as e:
            x=reviewed_excerpt(name,now)
            if x and old and old.get('source_sha256')==x['source_sha256']:
                x={**old,'status':x['status']}
            return name,x,None,type(e).__name__
    with ThreadPoolExecutor(max_workers=8) as pool:
        for name,x,h,err in pool.map(one,[*FRED,*ECB_FX,*ADAPTERS]):
            if err:errors[name]=err
            if x:sources[name]=x
            if h:histories[name]=h
    return sources,histories,errors

# Public parse diagnostics. These emit field/label names and tiny public excerpts only,
# never FRED keys, full documents, or private credentials.
def probe():
    now=datetime.now(timezone.utc);end=month_end(now.date().replace(day=1)-timedelta(days=1))
    tasks={
      'auctions':BASE+'v1/accounting/od/treasury_securities_auctions_v2?'+urlencode({'sort':'-comp_auction_close_date','page[size]':5}),
      'mspd1':BASE+'v1/debt/mspd/mspd_table_1?'+urlencode({'filter':'record_date:eq:'+str(end),'page[size]':100}),
      'mspd3':BASE+'v1/debt/mspd/mspd_table_3_market?'+urlencode({'filter':'record_date:eq:'+str(end),'page[size]':5}),
      'mts':BASE+'v1/accounting/mts/mts_table_3?'+urlencode({'sort':'-record_date','page[size]':200}),
      'tether':TETHER,'circle':CIRCLE_SEED,'mmf':FUND_SEEDS[1],
      'nyfed_bgcr':'https://markets.newyorkfed.org/api/rates/secured/bgcr/last/5.json'}
    def one(name,url):
        try:
            raw=read(url)
            if name in ('auctions','mspd1','mspd3','mts','nyfed_bgcr'):
                x=data_json(raw);rs=x.get('data',x.get('refRates',[]));
                if name=='mts':result=[{k:v for k,v in row.items() if k in ('classification_desc','current_month_rcpt_outly_amt','record_date')} for row in rs if any(t in str(row.get('classification_desc','')).lower() for t in ('interest','total','receipt','outlay'))][:30]
                elif name=='mspd1':result=rs[:10]
                else:result=rs[:1]
                return name,{'keys':list(rs[0]) if rs else [],'sample':result,'labels':x.get('meta',{}).get('labels',{})}
            if name=='mmf':
                root=strip_namespace(ET.fromstring(raw));return name,{'tags':sorted({e.tag for e in root.iter() if any(t in e.tag.lower() for t in ('asset','category','value','security','portfolio'))})[:100]}
            t=' '.join(html(raw).words);labels=('Total Assets','Cash & Cash Equivalents','U.S. Treasury Bills','Asset Class','Circle Reserve Fund');return name,{a:t[max(0,t.lower().find(a.lower())-50):t.lower().find(a.lower())+400] if a.lower() in t.lower() else None for a in labels}
        except HTTPError as e:return name,{'http':e.code}
        except Exception as e:return name,{'error':type(e).__name__}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for name,x in pool.map(lambda z:one(*z),tasks.items()):print('USD_SOURCE_PROBE',name,json.dumps(x,default=str)[:8000])
if __name__=='__main__':probe()
