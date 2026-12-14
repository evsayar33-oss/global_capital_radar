import csv,io,json,unittest,tempfile,zipfile
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from unittest.mock import patch
import usd_regime_sources as s
import usd_regime_research as u
T=datetime(2026,12,5,tzinfo=timezone.utc)
def rec(k,v,period='2026-11-30',age=160):return s.receipt(k,'https://example.test/official',period,v,b'fixture',T,age)
class Tests(unittest.TestCase):
 def test_separate_reserve_divergence_proxy(self):
  c=rec('cofer',{'usd_share_pct':55.,'previous_share_pct':56.},'2026-09-30')
  cohort={'period':'2026-09-30'}
  f={'issuer_direct_ust_delta_usd':10.}
  i={'issuer_direct_ust_delta_usd':{'current':110.,'prior':100.,'current_period':'2026-09-30','prior_period':'2026-06-30'}}
  x=u.reserve_divergence_proxy(T,c,cohort,f,i)
  self.assertAlmostEqual(x['value_pct'],10.-100*(55/56-1))
  self.assertFalse(x['trade_authorized']);self.assertFalse(x['paper_approved'])
  self.assertEqual(x['event_key'],u.reserve_divergence_proxy(T+timedelta(days=1),c,cohort,f,i)['event_key'])
  self.assertIsNone(u.reserve_divergence_proxy(T,c,{'period':'2026-06-30'},f,i))
  self.assertIsNone(u.reserve_divergence_proxy(T-timedelta(days=1),c,cohort,f,i))
  self.assertIsNone(u.reserve_divergence_proxy(T,c,cohort,{},{}))
  i['issuer_direct_ust_delta_usd']['prior_period']='2026-03-31'
  self.assertIsNone(u.reserve_divergence_proxy(T,c,cohort,f,i))
 def test_no_fake_publication_and_future(self):
  x=rec('x',{'value':1});self.assertIsNone(x['published_at']);self.assertEqual(x['first_seen_at'],T.isoformat())
  with self.assertRaises(ValueError):s.receipt('x','https://example.test','2026-12-06',{},b'x',T,4)
 def test_tic_sign_and_period(self):
  b=b'<p>Treasury International Capital (TIC) data for September 2026. net foreign private inflows were $267.0 billion, and net foreign official outflows were $6.0 billion.</p>'
  x=s.tic_parse(b,T,'https://home.treasury.gov/example');self.assertEqual(x['values']['official_net_usd'],-6e9);self.assertEqual(x['period_end'],'2026-09-30');self.assertIsNone(x['values']['treasury_only_official_usd'])
 def test_cpi_gap_and_scenario(self):
  d=date(2026,10,1);prior=date(2025,9,1);last=date(2026,9,1);src={'CPIAUCSL':rec('CPIAUCSL',{'value':337.,'series_date':str(d)},'2026-10-31'), 'FYGFGDQ188S':rec('FYGFGDQ188S',{'value':101},'2026-06-30',210)}
  row=u.assemble(T,src,{'CPIAUCSL':{d:337.,last:330.,prior:300.}},{})
  self.assertAlmostEqual(row['features']['cpi_yoy_pct'],10);self.assertEqual(row['formula_inputs']['cpi_yoy_pct']['date'],str(last));self.assertEqual(len(row['scenario_not_forecast']),48);self.assertFalse(row['trade_authorized']);u.verify(row)
  self.assertEqual(u.debt_path(100,4,4,0,0)['10'],100)
 def test_same_period_only_reserve(self):
  src={'circle':rec('circle',{'direct_treasury_usd':10,'mmf_usd':80},'2026-09-30'),'circle_mmf':rec('circle_mmf',{'nav_usd':100,'treasury_usd':30,'treasury_repo_usd':60},'2026-10-31')}
  a=u.assemble(T,src,{},{});self.assertNotIn('circle_lookthrough_ust_usd',a['features'])
  src['circle_mmf']=rec('circle_mmf',{'nav_usd':100,'treasury_usd':30,'treasury_repo_usd':60},'2026-09-30')
  a=u.assemble(T,src,{},{});self.assertEqual(a['features']['circle_lookthrough_ust_usd'],34);self.assertEqual(a['features']['circle_lookthrough_repo_usd'],48)
 def test_fdr_and_independence(self):
  self.assertEqual(u.bh({'a':.001},1000)['a'],1)
  self.assertIsNone(u.block_p([1]*29));self.assertLess(u.block_p([1]*40),.01)
  def r(t,p,event):
   return u.sealed(u.base()|{'observed_at':t.isoformat(),'features':{'cofer_usd_share_change_pp':1},'event_keys':{'cofer_usd_share_change_pp':event},'market_values':{'DTWEXBGS':{'date':str(t.date()-timedelta(days=1)),'value':p,'baseline_7d':{'value':100}}}})
  rows=[r(T,101,'one'),r(T+timedelta(days=8),105,'one'),r(T+timedelta(days=16),110,'one')];q=u.evaluate(rows);tr=[x for x in q['tracks'] if x['id']=='cofer_usd_share_change_pp|DTWEXBGS|7|1'][0];self.assertEqual(tr['independent_event_n'],1);self.assertFalse(tr['accept'])
 def test_reviewed_exact_reserves_and_provenance(self):
  x=s.reviewed_excerpt('tether',T);y=s.reviewed_excerpt('circle',T)
  self.assertEqual(x['source_sha256'],s.sha(x['reviewed_evidence']))
  self.assertEqual(x['source_hash_basis'],'NORMALIZED_PUBLIC_EXCERPT_NOT_RAW_DOCUMENT')
  r=u.assemble(T,{'tether':x,'circle':y},{},{'circle':'HTTPError'})
  self.assertAlmostEqual(r['features']['tether_bill_est_usd'],122839738995,places=3)
  self.assertAlmostEqual(r['features']['tether_repo_est_usd'],9518706336+7177537907,places=3)
  self.assertEqual(r['features']['circle_direct_treasury_usd'],1758000000)
  self.assertIn('tether_bill_est_usd',r['regimes']['USD_STABLECOIN_DEMAND']['available'])
  self.assertIn('circle_direct_treasury_usd',r['regimes']['USD_STABLECOIN_DEMAND']['available'])
  self.assertNotIn('circle_lookthrough_ust_usd',r['features'])
 def test_mts_missing_net_interest_does_not_infer(self):
  x=rec('mts',{'months':[{'receipts_usd':10,'outlays_usd':12,'net_interest_usd':None,'gross_treasury_interest_usd':3,'interest_offset_row_usd':-1}]})
  r=u.assemble(T,{'mts':x},{},{})
  self.assertNotIn('interest_receipts_pct',r['features'])
 def test_mspd_no_partial_denominator(self):
  x=rec('mspd',{'monthly_totals':[{'bills_usd':100},{'bills_usd':90}],'constituent_reconciled':False,'maturity_buckets_usd':None,'constituent_principal_usd':None})
  r=u.assemble(T,{'mspd':x},{},{})
  self.assertEqual(r['features']['net_bill_stock_change_usd'],10)
  self.assertNotIn('marketable_refi_365d_pct',r['features'])
 def test_new_auction_schema_and_official_ratio(self):
  x={'comp_auction_close_date':'2026-12-03','security_type':'Bill','security_desc':'13 Week','cusip':'912345678','total_par_inside_recog':'250','total_par_inside_awarded':'100','bid_to_cover_ratio':'2.50','indir_bid_comp_par_awarded':'60','dir_bid_comp_par_awarded':'10','prim_deal_comp_par_awarded':'20'}
  r=s.auction_rows([x],T,'comp_auction_close_date');self.assertEqual(r[0]['competitive'],90);self.assertEqual(r[0]['tendered']/r[0]['accepted'],2.5)
  x['bid_to_cover_ratio']='3';self.assertFalse(s.auction_rows([x],T,'comp_auction_close_date'))
 def test_mspd_table1_not_lost_on_constituent_error(self):
  def read(u):
   if 'mspd_table_3' in u:raise OSError()
   bill=20 if '2026-11-30' in u else 10
   return s.canonical({'data':[{'security_type_desc':'Marketable','security_class_desc':'Bills','total_mil_amt':bill},{'security_type_desc':'Total Marketable','security_class_desc':'_','total_mil_amt':100}],'meta':{'total-pages':1}})
  m=s.mspd(T,read);self.assertFalse(m['values']['constituent_reconciled']);r=u.assemble(T,{'mspd':m},{},{});self.assertEqual(r['features']['net_bill_stock_change_usd'],1e7)
 def test_mspd_reopening_requires_matching_funded_issue(self):
  funded=[dict(cusip=f'912{i:06d}',maturity_date='2027-01-10',outstanding_amt='1',
               issue_date='2025-01-01',interest_rate_pct='1',security_class1_desc='Notes') for i in range(100)]
  reopening={**funded[0],'issue_date':'2025-02-01','outstanding_amt':'null'}
  def read(url):
   data=[reopening,*funded] if 'mspd_table_3' in url else [
       {'security_type_desc':'Marketable','security_class_desc':'Bills','total_mil_amt':20},
       {'security_type_desc':'Total Marketable','security_class_desc':'_','total_mil_amt':100}]
   return s.canonical({'data':data,'meta':{'total-pages':1}})
  good=s.mspd(T,read)['values']
  self.assertTrue(good['constituent_reconciled'])
  self.assertEqual(good['matched_blank_reopenings'],1)
  self.assertEqual(good['maturity_buckets_usd']['365'],100e6)
  reopening['maturity_date']='2027-02-10'
  broken=s.mspd(T,read)['values']
  self.assertFalse(broken['constituent_reconciled'])
  self.assertEqual(broken['malformed_security_rows'],1)
 def test_exact_fy_prior_when_latest_not_matched(self):
  h={'FYOINT':{date(2026,9,30):12,date(2025,9,30):10},'FYGFDPUN':{date(2026,4,1):130,date(2025,7,1):110,date(2024,7,1):90}}
  src={'FYOINT':rec('FYOINT',{'value':12},'2026-09-30',520),'FYGFDPUN':rec('FYGFDPUN',{'value':130},'2026-06-30',210)}
  r=u.assemble(T,src,h,{});self.assertEqual(r['features']['effective_interest_pct'],10);self.assertEqual(r['formula_inputs']['effective_interest_pct']['fiscal_year_end'],'2025-09-30')
 def test_ecb_cross_exact_date(self):
  d=date(2026,12,4);p=date(2026,11,27);e=rec('ECB_USD_EUR',{'value':1.2},str(d),10);j=rec('ECB_JPY_EUR',{'value':180},str(d),10)
  r=u.assemble(T,{'ECB_USD_EUR':e,'ECB_JPY_EUR':j},{'ECB_USD_EUR':{d:1.2,p:1.1},'ECB_JPY_EUR':{d:180,p:165}},{})
  self.assertAlmostEqual(r['features']['fx_jpy_7d_pct'],0);self.assertIn('ECB',r['formula_inputs']['fx_jpy_7d_pct']['basis'])
 def test_consecutive_quarter_bill_absorption(self):
  t=s.reviewed_excerpt('tether',T);c=s.reviewed_excerpt('circle',T);m=rec('circle_mmf',{'nav_usd':100e9,'treasury_usd':30e9,'treasury_repo_usd':60e9},'2026-09-30')
  a=rec('mspd',{'monthly_totals':[{'date':'2026-09-30','bills_usd':800e9},{'date':'2026-06-30','bills_usd':700e9}],'constituent_reconciled':False},'2026-11-30')
  # Different month-end totals are kept separately; no maturity denominator needed.
  prev={'issuer_cohort':{'period':'2026-06-30','total':130e9},'sources':{}}
  r=u.assemble(T,{'tether':t,'circle':c,'circle_mmf':m,'mspd':a},{},{},prior_events=[prev])
  self.assertAlmostEqual(r['features']['bill_absorption_pct'],100*r['features']['issuer_direct_ust_delta_usd']/100e9)
  prev['issuer_cohort']['period']='2026-03-31'
  with patch.object(s,'reviewed_june_cohort',return_value={}):
   r=u.assemble(T,{'tether':t,'circle':c,'circle_mmf':m,'mspd':a},{},{},prior_events=[prev])
  self.assertNotIn('issuer_direct_ust_delta_usd',r['features'])
  self.assertNotIn('bill_absorption_pct',r['features'])
  r=u.assemble(T,{'tether':t,'circle':c,'circle_mmf':m,'mspd':a},{},{})
  proof=r['formula_inputs']['issuer_direct_ust_delta_usd']['prior_source_receipts']
  self.assertEqual({x['period_end'] for x in proof.values()},{'2026-06-30'})
  self.assertEqual({x['first_seen_at'] for x in proof.values()},{T.isoformat()})
 def test_quarterly_divergence_requires_prior_eight_exact_pairs(self):
  dates=[s.month_end(date(2024+n//4,3*(n%4+1),1)) for n in range(10)]
  events=[];supply=100.
  for i,d in enumerate(dates):
   t=datetime(d.year,d.month,d.day,tzinfo=timezone.utc);supply*=1.02+i*.003
   st=s.receipt('stable_tokens','https://example.test/official',d,{'tokens':[{'units':supply}]},b'fixture',t,2)
   c=s.receipt('cofer','https://example.test/official',d,{'usd_share_pct':56+i*.13,'previous_share_pct':56},b'fixture',t,210)
   events.append({'sources':{'stable_tokens':st,'cofer':c},'sha256':str(i)})
  self.assertIsNone(u.quarterly_divergence(events[:-2],{}))
  v,x=u.quarterly_divergence(events,{});self.assertEqual(len(x['prior_pairs']),8);self.assertEqual(x['current']['period'],str(dates[-1]))
  self.assertTrue(abs(v)<10)
 def test_missing_no_synthetic(self):
  a=u.assemble(T,{}, {},{'tether':'HTTPError'});self.assertFalse(a['features']);self.assertEqual(a['status'],'PARTIAL');self.assertIsNone(a['unresolved']['cross_currency_basis']);self.assertEqual(u.evaluate([a])['pending_tracks'],0)

class CirclePublisherTests(unittest.TestCase):
 def text(self):
  return """FORM 10-Q
For the quarterly period ended September 30, 2026
CIRCLE INTERNET GROUP, INC.
\f
Composition of USDC Reserves
Report table:
(in millions, except percentages) September 30, 2026 September 30, 2025
Asset Class Fair Value Average Yield Average Yield Fair Value Average Yield Average Yield
Cash $ 9,732 3.05 % 3.05 % $ 9,649 3.54 % 3.49 %
U.S. Treasury securities $ 1,758 3.76 % 3.76 % $ — — % — %
Circle Reserve Fund $ 62,467 3.62 % 3.59 % $ 64,165 4.24 % 4.25 %
"""
 def test_report_period_and_primary_column(self):
  d,v=s.circle_ir_table(self.text(),T)
  self.assertEqual(d,date(2026,9,30))
  self.assertEqual([v[k] for k in ('cash_usd','direct_treasury_usd','mmf_usd')],[9732e6,1758e6,62467e6])
  with self.assertRaises(ValueError):s.circle_ir_table(self.text().replace('September 30, 2026','September 30, 2025',1),T)
  with self.assertRaises(ValueError):s.circle_ir_table(self.text().replace('(in millions, except percentages)','(in thousands, except percentages)'),T)
  with self.assertRaises(ValueError):s.circle_ir_table(self.text().replace('CIRCLE INTERNET GROUP, INC.','OTHER INC.'),T)
 def test_actual_403_uses_public_issuer_pdf(self):
  from urllib.error import HTTPError
  def read(url):
   if url==s.CIRCLE_IR_PDF:return b'%PDF-fake-test-content'
   raise HTTPError(url,403,'blocked',None,None)
  from types import SimpleNamespace
  with patch.object(s.shutil,'which',return_value='pdftotext'),patch.object(s.subprocess,'run',return_value=SimpleNamespace(stdout=self.text().encode())):
   x=s.circle(T,read)
  self.assertEqual(x['source_type'],'ISSUER_PUBLISHED_SEC_10Q')
  self.assertEqual(x['published_at'],'2026-11-04')
  self.assertEqual(x['source_sha256'],s.sha(b'%PDF-fake-test-content'))
  self.assertEqual(x['values']['direct_treasury_usd'],1758e6)
 def test_bad_pdf_fails_closed(self):
  with self.assertRaises(ValueError):s.circle_ir_pdf(b'<html>blocked</html>',T)

class FundFilingTests(unittest.TestCase):
 def test_bulk_requires_reconciled_series_and_unique_holdings(self):
  acc='0001193125-26-298262'
  submission=['ACCESSION_NUMBER','SERIESID','NAMEOFSERIES','CIK','SUBMISSIONTYPE','REPORTDATE','FILING_DATE']
  amounts=['NETASSETOFSERIES','TOTALVALUEPORTFOLIOSECURITIES','AMORTIZEDCOSTPORTFOLIOSECURITI','CASH','TOTALVALUEOTHERASSETS','TOTALVALUELIABILITIES']
  fields=['ACCESSION_NUMBER','SECURITY_ID','INVESTMENTCATEGORY','INCLUDINGVALUEOFANYSPONSORSUPP']
  def archive(duplicate=False):
   raw=io.BytesIO()
   with zipfile.ZipFile(raw,'w') as z:
    for name,table in {
      'SUBMISSION':[submission,[acc,'S000077205','Circle Reserve Fund','0000844779','N-MFP3','30-JUN-2026','08-JUL-2026']],
      'SERIESLEVELINFO':[['ACCESSION_NUMBER',*amounts],[acc,104,100,100,3,2,1]],
      'SCHPORTFOLIOSECURITIES':[fields,*[[acc,0 if duplicate else i,'U.S. Treasury Debt',20] for i in range(5)]],
    }.items():
     stream=io.StringIO();csv.writer(stream,delimiter='\t').writerows(table)
     z.writestr('NMFP_'+name+'.tsv',stream.getvalue())
   return raw.getvalue()
  raw=archive()
  [row]=s.fund_bulk_parse(raw,T,s.SEC_NMFP_INDEX)
  self.assertEqual(row['source_sha256'],s.sha(raw))
  self.assertEqual(row['values']['treasury_usd'],100)
  self.assertEqual(row['period_end'],'2026-06-30')
  with self.assertRaisesRegex(ValueError,'duplicate N-MFP security ID'):
   s.fund_bulk_parse(archive(True),T,s.SEC_NMFP_INDEX)
 def test_nmfp_exact_positions_exclude_collateral_and_reconcile_amortized_nav(self):
  def holding(category,value):
   return f'<scheduleOfPortfolioSecuritiesInfo><investmentCategory>{category}</investmentCategory><includingValueOfAnySponsorSupport>{value}</includingValueOfAnySponsorSupport><collateralIssuers><valueOfCollateralToTheNearestCent>9000</valueOfCollateralToTheNearestCent></collateralIssuers></scheduleOfPortfolioSecuritiesInfo>'
  def xml(nav):
   t='U.S. Treasury Debt'
   r='U.S. Treasury Repurchase Agreement, if collateralized only by U.S. Treasuries (including Strips) and cash'
   return (f'<edgarSubmission xmlns="http://www.sec.gov/edgar/nmfp3"><submissionType>N-MFP3</submissionType><reportDate>2026-09-30</reportDate><seriesId>S000077205</seriesId><nameOfSeries>Circle Reserve Fund</nameOfSeries><seriesLevelInfo><cash>3.01</cash><totalValueOtherAssets>2.00</totalValueOtherAssets><totalValueLiabilities>1.00</totalValueLiabilities><netAssetOfSeries>{nav}</netAssetOfSeries><totalValuePortfolioSecurities>100.00</totalValuePortfolioSecurities><amortizedCostPortfolioSecurities>100.20</amortizedCostPortfolioSecurities></seriesLevelInfo>'
           +''.join(holding(x,20) for x in [t,t,r,r,r])+'</edgarSubmission>').encode()
  row=s.fund_parse(xml('104.21'),T,s.FUND_SEEDS[1],'2026-10-07T18:13:37+00:00')
  self.assertEqual(row['values']['treasury_usd'],40)
  self.assertEqual(row['values']['treasury_repo_usd'],60)
  self.assertEqual(row['values']['nav_basis'],'amortized_cost')
  self.assertEqual(row['first_seen_at'],T.isoformat())
  self.assertEqual(row['published_at'],'2026-10-07T18:13:37+00:00')
  with self.assertRaisesRegex(ValueError,'not reconciled'):s.fund_parse(xml('105.21'),T,s.FUND_SEEDS[1])
  with self.assertRaisesRegex(ValueError,'wrong SEC'):s.fund_parse(xml('104.21').replace(b'S000077205',b'S000000000'),T,s.FUND_SEEDS[1])

 def test_nmfp_new_individual_filing_does_not_discard_bulk_matched_quarter(self):
  from unittest.mock import patch
  from datetime import datetime,timezone
  now=datetime(2026,12,14,9,tzinfo=timezone.utc)
  old={'period_end':'2026-09-30','published_at':'2026-10-07','source_type':'SEC_N-MFP_BULK'}
  october={'period_end':'2026-10-31','published_at':'2026-11-06','source_type':'SEC_N-MFP_BULK'}
  november={'period_end':'2026-11-30','published_at':None,'source_type':'SEC_N-MFP'}
  visited=[]
  def read(url):
   visited.append(url)
   if url==s.SEC_FUND:raise ValueError('index unavailable')
   return url.encode()
  def parse(raw,when,url,published):
   if url==s.FUND_RECENT_SEEDS[0]:return november
   raise ValueError('not needed')
  with patch.object(s,'fund_bulk',return_value={old['period_end']:old,october['period_end']:october}),patch.object(s,'fund_parse',side_effect=parse):
   row=s.fund(now,read)
   self.assertEqual(row['period_end'],'2026-11-30')
   self.assertEqual(row['matched_period_receipts'],[old,october])
   self.assertIn(s.FUND_RECENT_SEEDS[0],visited)
  from urllib.error import HTTPError
  def denied(url):
   if url==s.SEC_FUND:raise ValueError('index unavailable')
   raise HTTPError(url,403,'denied',None,None)
  with patch.object(s,'fund_bulk',return_value={old['period_end']:old}),patch.object(s,'fund_parse') as parse:
   row=s.fund(now,denied)
   self.assertEqual(row['period_end'],'2026-09-30')
   parse.assert_not_called()

 def test_verified_fund_excerpt_on_sec_http_403_not_backfilled_or_extended(self):
  from unittest.mock import patch
  from urllib.error import HTTPError
  def denied(url):raise HTTPError(url,403,'access denied',None,None)
  with patch.object(s,'FRED',{}),patch.object(s,'ECB_FX',{}),patch.object(s,'ADAPTERS',{'circle':s.circle,'circle_mmf':s.fund}):
   src,_,errors=s.collect(T,reader=denied)
   self.assertEqual(set(errors),{'circle','circle_mmf'})
   other,_,_=s.collect(T+timedelta(days=1),{'sources':src},reader=denied)
   self.assertEqual(other['circle_mmf']['first_seen_at'],T.isoformat())
  evidence=src['circle_mmf']
  self.assertEqual(evidence['published_at'],'2026-10-07T18:13:37+00:00')
  self.assertEqual(evidence['source_type'],'PUBLIC_PRIMARY_EXCERPT_REVIEWED')
  self.assertNotEqual(evidence['source_sha256'],evidence['reviewed_evidence']['raw_document_sha256'])
  self.assertEqual(evidence['values']['treasury_usd']+evidence['values']['treasury_repo_usd'],evidence['values']['portfolio_usd'])
  report=u.assemble(T,src,{},errors)
  self.assertAlmostEqual(report['features']['circle_lookthrough_ust_usd'],27119405553.041634,places=2)
  self.assertAlmostEqual(report['features']['circle_lookthrough_repo_usd'],36653750169.905945,places=2)
  self.assertFalse(report['trade_authorized'])
  self.assertIsNone(s.reviewed_excerpt('circle_mmf',T-timedelta(days=1)))
  self.assertEqual(s.reviewed_excerpt('circle_mmf',T+timedelta(days=11))['status'],'STALE')

if __name__=='__main__':unittest.main()
