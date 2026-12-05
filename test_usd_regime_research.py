import json,unittest,tempfile
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
import usd_regime_sources as s
import usd_regime_research as u
T=datetime(2026,12,5,tzinfo=timezone.utc)
def rec(k,v,period='2026-11-30',age=160):return s.receipt(k,'https://example.test/official',period,v,b'fixture',T,age)
class Tests(unittest.TestCase):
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
 def test_missing_no_synthetic(self):
  a=u.assemble(T,{}, {},{'tether':'HTTPError'});self.assertFalse(a['features']);self.assertEqual(a['status'],'PARTIAL');self.assertIsNone(a['unresolved']['cross_currency_basis']);self.assertEqual(u.evaluate([a])['pending_tracks'],0)
if __name__=='__main__':unittest.main()
