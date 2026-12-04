import io
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from openpyxl import Workbook
from source_continuity import ici_global, ici_receipt, imf_workbook, WEO_OCT_2026, weo_links
from radar import ici_observations

DAY=date(2026,12,2)
HTML="""<h2>Combined Estimated Long-Term Fund Flows and ETF Net Issuance</h2>
<p>Millions of dollars</p><table><tr><th></th><th>11/18/2026</th><th>11/11/2026</th></tr>
<tr><td>Domestic</td><td>38,230</td><td>31,506</td></tr>
<tr><td>World</td><td>17,614</td><td>5,515</td></tr>
<tr><td>Hybrid</td><td>-3,294</td><td>-4,147</td></tr>
<tr><td>Bond</td><td>-5,115</td><td>1,708</td></tr>
<tr><td>Commodity</td><td>289</td><td>-228</td></tr>
<tr><td>Total</td><td>47,725</td><td>34,355</td></tr></table>"""


class ProviderContinuityTests(unittest.TestCase):
    def test_exact_publisher_mirror(self):
        rows,meta=ici_global(DAY,lambda _:HTML)
        self.assertEqual(rows["Domestic"][date(2026,11,18)],38230)
        self.assertEqual(meta["upstream_id"],"ICI")
        with self.assertRaises(ValueError):ici_global(date(2026,12,7),lambda _:HTML)
        with self.assertRaises(ValueError):ici_global(DAY,lambda _:HTML.replace("Millions of dollars","Thousands of dollars"))
        def read(url):
            if "iciglobal.org" in url:return HTML
            raise OSError("primary unavailable")
        with patch("radar.read",side_effect=read),patch("radar.ici_workbook",side_effect=OSError("workbook unavailable")):
            resumed=ici_observations(DAY)
        self.assertEqual(len(resumed),5)
        self.assertTrue(all(r["source"]=="ICI_GLOBAL_OFFICIAL_WEEKLY_RELEASE" and not r["stale"] for r in resumed))

    def test_dual_outage_keeps_real_receipt_but_no_signal(self):
        with patch("radar.read",side_effect=OSError("blocked")),patch("radar.ici_workbook",side_effect=OSError("blocked")):
            rows=ici_observations(DAY)
        self.assertTrue(all("error" in r and "value" not in r and "last_verified" in r for r in rows))
        self.assertEqual(rows[0]["last_verified"]["value"],38230)
        self.assertEqual(rows[0]["last_verified"]["period"],"2026-11-18")
        self.assertTrue(rows[0]["last_verified"]["research_only"])
        self.assertFalse(ici_receipt(date(2026,12,1)))
        with patch("radar.read",side_effect=OSError("blocked")),patch("radar.ici_workbook",side_effect=OSError("blocked")):
            self.assertTrue(ici_observations(date(2026,12,10))[0]["last_verified"]["stale"])

    def workbook(self,identity="World",subject="Inflation, average consumer prices"):
        w=Workbook();s=w.active;s.title="Country Groups"
        s.append(["Country Group","Subject","Units",2025,2026,2027])
        s.append([identity,subject,"Percent change",4.2,4.7,4.1])
        s.append(["World","Inflation, end of period consumer prices","Percent change",1,2,3])
        b=io.BytesIO();w.save(b);return b.getvalue()

    def test_imf_workbook_validates_exact_world_series(self):
        expected={"2026":4.7,"2027":4.1}
        out=imf_workbook(DAY,lambda _:"",lambda _:self.workbook())
        self.assertEqual(out["forecast"],expected)
        self.assertEqual(out["source_url"],WEO_OCT_2026)
        with self.assertRaises(ValueError):imf_workbook(DAY,lambda _:"",lambda _:self.workbook("USA"))
        with self.assertRaises(ValueError):imf_workbook(DAY,lambda _:"",lambda _:self.workbook(subject="Inflation, end of period consumer prices"))
        with self.assertRaises(ValueError):weo_links("",date(2027,6,1))

    def test_latest_valid_portal_release(self):
        url="https://data.imf.org/download/WEOApr2027all.xlsx"
        self.assertEqual(weo_links(f'<a href="{url}">WEO</a>',date(2027,4,30)),(date(2027,4,1),url))
        self.assertEqual(weo_links(f'<a href="{url}">WEO</a>',DAY)[1],WEO_OCT_2026)

    def test_isolated_receipt_branch_data_only(self):
        import json
        import os
        from tempfile import TemporaryDirectory
        from source_continuity import ROOT,imf_receipt
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            record=json.loads((ROOT/"history/source_receipts/ici_2026-11-25.json").read_text())
            record["publication_date"]="2026-12-02"
            # Same fixture numbers under a new date solely to test selection.
            # Not persisted or used as source evidence.
            (root/"ici_2026-12-02.json").write_text(json.dumps(record))
            with patch.dict(os.environ,{"GCR_RECEIPT_ROOT":tmp}):
                receipt=ici_receipt(DAY)
                self.assertEqual(receipt["Domestic"][1]["publication_date"],"2026-12-02")
                self.assertEqual(imf_receipt(DAY)["archived_forecast"],{"2026":4.7,"2027":4.1})
                self.assertFalse(imf_receipt(date(2026,12,1)))
