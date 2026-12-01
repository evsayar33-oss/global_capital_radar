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
