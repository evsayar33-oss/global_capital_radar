import unittest,json
from datetime import date,datetime,timezone
from macro_recovery import alfred_csv,contract_pair,contract_closes,wti_pair,treasury_auction,issuer_revision,first_creation,treasury_real_yield,parse_usl_pair
class MacroRecoveryTests(unittest.TestCase):
    def test_actual_vintage_header(self):
        data="observation_date,DFII10_20261123\n2026-11-19,2.88\n2026-11-20,2.77\n2026-11-21,\n"
        r=alfred_csv("DFII10",date(2026,11,23),lambda _:data)
        self.assertEqual(r["observations"][-1]["value"],2.77)
        self.assertFalse(r["publication_intraday_verified"])
        for bad in (data.replace("20261123","20261124"),data+"2026-11-24,2.6\n"):
            with self.assertRaises(ValueError):alfred_csv("DFII10",date(2026,11,23),lambda _:bad)
    def test_vintage_bounded_retry(self):
        from urllib.parse import urlsplit,parse_qs
        from urllib.error import HTTPError
        calls=[]
        def reader(url):
            calls.append(parse_qs(urlsplit(url).query))
            if len(calls)==1:raise TimeoutError("transient")
            return "observation_date,DFII10_20261123\n2026-11-20,2.77\n"
        r=alfred_csv("DFII10",date(2026,11,23),reader)
        self.assertEqual(len(calls),2)
        self.assertEqual(calls[0]["cosd"],["2026-10-23"])
        self.assertEqual(calls[1]["cosd"],["2026-11-09"])
        self.assertEqual(r["requested_window_days"],14)
        denied=[]
        def blocked(url):
            denied.append(url)
            raise HTTPError(url,403,"Forbidden",None,None)
        with self.assertRaises(HTTPError):alfred_csv("DFII10",date(2026,11,23),blocked)
        self.assertEqual(len(denied),1)
    def test_contract_pair(self):
        self.assertEqual(contract_pair(date(2026,11,23)),[(2027,1),(2027,2)])
        self.assertEqual(contract_pair(date(2026,12,2)),[(2027,1),(2027,2)])
        with self.assertRaises(ValueError):contract_pair(date(2026,11,20))
        def reader(url):
            jan="CLF27.NYM" in url;sym="CLF27.NYM" if jan else "CLG27.NYM"
            # Observed Yahoo contract close values on Nov 23; current day excluded.
            return json.dumps({"chart":{"error":None,"result":[{
                "meta":{"symbol":sym,"instrumentType":"FUTURE","currency":"USD","exchangeName":"NYM",
                        "longName":"Crude Oil Jan 27" if jan else "Crude Oil Feb 27"},
                "timestamp":[1795410000,1795496400],
                "indicators":{"quote":[{"close":[80.17 if jan else 79.07,999]}]}}]}})
        r=wti_pair(datetime(2026,11,24,14,tzinfo=timezone.utc),reader)
        self.assertAlmostEqual(r["front_minus_next_usd_per_barrel"],1.10)
        self.assertFalse(r["official_settlement_verified"])
        self.assertFalse(r["production_proxy_allowed"])
    def test_auction_context(self):
        r={"securityType":"Bill","securityTerm":"13-Week","cashManagementBill":"No",
           "competitiveAuctionCloseDate":"2026-11-23T00:00:00","cusip":"912797WC7",
           "issueDate":"2026-11-27T00:00:00","maturityDate":"2027-02-25T00:00:00",
           "highRate":"4.180","bidToCoverRatio":"2.74"}
        v=treasury_auction(date(2026,11,24),lambda _:json.dumps([r]))
        self.assertAlmostEqual(v["implied_final_settlement_index"],95.82)
        self.assertFalse(v["actual_tbf3_settlement_verified"])
        self.assertFalse(v["cot_verified"])
        with self.assertRaises(ValueError):treasury_auction(date(2026,11,23),lambda _:json.dumps([r]))
    def test_late_creation_and_revisions(self):
        hist={};base=dict(status="OBSERVED",source_date="2026-11-23",
            source_sha256="same",creation_status="UNAVAILABLE",shares=100,nav_usd=10)
        a=datetime(2026,11,24,13,tzinfo=timezone.utc);b=datetime(2026,11,24,14,tzinfo=timezone.utc)
        issuer_revision(hist,base,a)
        self.assertIsNone(first_creation(hist["2026-11-23"]))
        obs=dict(base,creation_status="OBSERVED",net_created_shares=5,estimated_creation_usd=50,creation_source_sha256="a")
        issuer_revision(hist,obs,b)
        issuer_revision(hist,dict(obs,net_created_shares=6,estimated_creation_usd=60,creation_source_sha256="b"),b)
        self.assertEqual(first_creation(hist["2026-11-23"])["estimated_creation_usd"],50)
        self.assertEqual(first_creation(hist["2026-11-23"])["first_seen_at"],b.isoformat())
        self.assertEqual(len(hist["2026-11-23"]["revisions"]),2)

    def test_real_treasury_current_not_vintage(self):
        data="Date,5 YR,7 YR,10 YR,20 YR,30 YR\n11/23/2026,2.59,2.68,2.79,3.04,3.17\n11/20/2026,2.53,2.64,2.77,3.03,3.17\n"
        r=treasury_real_yield(date(2026,11,24),lambda _:data)
        self.assertEqual(r["real_yield_10y_pct"],2.79)
        self.assertFalse(r["historical_vintage_verified"])
        with self.assertRaises(ValueError):treasury_real_yield(date(2026,11,24),lambda _:data.replace("10 YR","10Y"))
    def test_real_usl_pair(self):
        # Reduced real USCF holdings rows observed on 2026-11-24.
        html="""<h1>United States 12 Month Oil Fund, LP</h1><h2>Holdings</h2>
        <p>As of 11/23/2026, subject to change</p><table>
        <tr><th>Security</th><th>Quantity</th><th>Price</th><th>Market Value</th><th>Ticker</th></tr>
        <tr><td>WTI CRUDE FUTURE Jan27</td><td>48</td><td>80.1700</td><td>$3,848,160.00</td><td>CLF7</td></tr>
        <tr><td>WTI CRUDE FUTURE Feb27</td><td>47</td><td>79.0700</td><td>$3,716,290.00</td><td>CLG7</td></tr>
        </table>"""
        d=date(2026,11,24)
        r=parse_usl_pair(html,d)
        self.assertAlmostEqual(r["front_minus_next_usd_per_barrel"],1.10)
        self.assertEqual(r["status"],"OBSERVED_ISSUER_VALUATION_PAIR")
        self.assertFalse(r["official_settlement_verified"])
        for bad in (html.replace("CLG7","CLH7"),html.replace("3,716,290","3,716,291"),
                    html.replace("11/23/2026","11/24/2026"),html.replace("Feb27","Mar27")):
            with self.assertRaises(ValueError):parse_usl_pair(bad,d)

class CashAndStocksTests(unittest.TestCase):
    def test_spot_identity_and_five_observations(self):
        from macro_recovery import fred_wti_spot as wti_spot
        from datetime import timedelta
        today=date(2026,12,8)
        raw="observation_date,DCOILWTICO\n"+"".join(f"{today-timedelta(days=7-i)},{60+i}\n" for i in range(6))
        r=wti_spot(today,lambda _:raw)
        self.assertEqual(r["change_5_observations_usd"],5)
        self.assertFalse(r["official_futures_settlement_verified"])
        with self.assertRaises(ValueError):wti_spot(today,lambda _:raw.replace("DCOILWTICO","CL"))
        with self.assertRaises(ValueError):wti_spot(today,lambda _:raw+"2026-12-08,80\n")
    def test_crude_stock_exact_weekly_changes(self):
        from macro_recovery import crude_stocks
        raw="<h1>Weekly U.S. Ending Stocks excluding SPR of Crude Oil (Thousand Barrels)</h1><table>"
        raw+="<tr><td>2026-Nov</td><td>11/06</td><td>410,000</td><td>11/13</td><td>411,000</td><td>11/20</td><td>413,000</td><td>11/27</td><td>414,000</td></tr>"
        raw+="<tr><td>2026-Dec</td><td>12/04</td><td>415,000</td></tr></table>"
        r=crude_stocks(date(2026,12,8),lambda _:raw)
        self.assertEqual(r["change_4_weeks_thousand_barrels"],5000)
        self.assertEqual(r["change_1_week_thousand_barrels"],1000)
        self.assertFalse(r["production_proxy_allowed"])
        with self.assertRaises(ValueError):crude_stocks(date(2026,12,8),lambda _:raw.replace("11/20","11/19"))
    def test_secondary_curve_not_tbf3_future(self):
        from macro_recovery import tbill_cash_curve
        raw="Date,4 WEEKS BANK DISCOUNT,13 WEEKS BANK DISCOUNT,26 WEEKS BANK DISCOUNT\n12/07/2026,3.6,3.7,3.9\n12/08/2026,4,4,4\n"
        r=tbill_cash_curve(date(2026,12,8),lambda _:raw)
        self.assertAlmostEqual(r["spread_13w_minus_4w_bps"],10)
        self.assertEqual(r["source_date"],"2026-12-07")
        self.assertFalse(r["actual_tbf3_settlement_verified"])
        with self.assertRaises(ValueError):tbill_cash_curve(date(2026,12,8),lambda _:raw.replace("13 WEEKS BANK DISCOUNT","13 WEEKS COUPON EQUIVALENT"))

    def test_eia_direct_spot_transport_fallback(self):
        from macro_recovery import wti_spot
        raw="<h1>Cushing, OK WTI Spot Price FOB (Dollars per Barrel)</h1><table>"
        raw+="<tr><td>2026 Nov-30 to Dec- 4</td>"+"".join(f"<td>{v}</td>" for v in (60,61,62,63,64))+"</tr>"
        raw+="<tr><td>2026 Dec- 7 to Dec-11</td><td>65</td><td></td><td></td><td></td><td></td></tr></table>"
        r=wti_spot(date(2026,12,8),lambda _:raw)
        self.assertEqual(r["source"],"US EIA RWTCD")
        self.assertEqual(r["change_5_observations_usd"],5)
