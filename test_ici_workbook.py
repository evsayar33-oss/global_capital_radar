import unittest
from datetime import date
from ici import parse_weekly_sheet
class Sheet:
    def __init__(self,rows):
        self.rows=rows;self.nrows=len(rows)
    def row_values(self,i):return self.rows[i]
class ICIWorkbookTests(unittest.TestCase):
    def rows(self):
        rows=[[""]*18 for _ in range(10)]
        rows[0][0]="Investment Company Institute"
        rows[1][0]="Long-Term Mutual Fund and Exchange-Traded Fund (ETF) Flows"
        rows[2][0]="Millions, U.S. dollars"
        rows[4][0]="Date";rows[4][9]="Hybrid";rows[4][11]="Bond";rows[4][17]="Commodity"
        rows[5][5]="Domestic";rows[5][7]="World";rows[5][11]="Total"
        rows[6][0]="Monthly fund flows";rows[7][0]="10/31/2026";rows[7][5]=100
        rows[8][0]="Estimated weekly fund flows";rows[9][0]="11/18/2026"
        for col,val in [(5,10),(7,-2),(9,-3),(11,4),(17,5)]:rows[9][col]=val
        return rows
    def test_only_real_weekly_values(self):
        data=parse_weekly_sheet(Sheet(self.rows()),date(2026,12,1))
        self.assertEqual(data["Domestic"],{date(2026,11,18):10})
        self.assertEqual(data["World"],{date(2026,11,18):-2})
    def test_reject_wrong_column_or_future(self):
        rows=self.rows();rows[5][5]="Other"
        with self.assertRaises(ValueError):parse_weekly_sheet(Sheet(rows),date(2026,12,1))
        with self.assertRaises(ValueError):parse_weekly_sheet(Sheet(self.rows()),date(2026,11,17))

    def test_outage_preserves_each_series_and_archived_value_only(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from radar import ici_observations, attach_last_verified, ICI_GROUPS
        day=date(2026,12,1)
        with patch("radar.read",side_effect=OSError("public page blocked")), \
             patch("radar.ici_workbook",side_effect=OSError("workbook blocked")):
            rows=ici_observations(day)
        self.assertEqual({r["id"] for r in rows},{"ICI_"+name for name in ICI_GROUPS})
        self.assertTrue(all(r["error"] and "public page blocked" in r["primary_error"]
                            and "workbook blocked" in r["alternative_error"]
                            and "value" not in r and "period" not in r for r in rows))
        with TemporaryDirectory() as tmp:
            history=Path(tmp)
            (history/"2026-11-22.json").write_text(json.dumps({
                "as_of":"2026-11-22T00:00:00+00:00",
                "indicators":[{"id":"ICI_Domestic","period":"2026-11-11","value":-12,
                               "stale":False,"source":"ICI_PUBLIC_WEEKLY_RELEASE"}]}))
            attach_last_verified(rows,history)
        self.assertEqual(rows[0]["last_verified"]["value"],-12)
        self.assertEqual(rows[0]["last_verified"]["period"],"2026-11-11")
        self.assertNotIn("value",rows[0])
        self.assertNotIn("last_verified",rows[1])
