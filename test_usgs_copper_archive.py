import unittest
from datetime import date
from calendar import month_name
from usgs_copper_archive import parse_table,period,PREFIX
class USGSCopper(unittest.TestCase):
    def test_exact_comex_column_date_and_reconciliation(self):
        header="Table 10. Copper stocks in the United States at end of period. Data are in metric tons, copper content.\n"
        header+="Refineries Wire-rod mills Brass mills Other COMEX2 LME3 Total refined\n"
        raw=header+"\n".join(f"{month_name[m]} 10 20 30 40 50 {m*100} 10 {m*100+150}" for m in range(1,7))
        rows=parse_table(raw,date(2025,6,30))
        self.assertEqual(rows[-1]["comex_total_stocks_metric_tonnes"],600)
        self.assertEqual(rows[-1]["lme_us_total_stocks_metric_tonnes"],10)
        self.assertEqual(period(PREFIX+"mis-20250709-coppe.pdf"),date(2025,9,30))
        with self.assertRaises(ValueError):parse_table(raw.replace("COMEX2","LME2"),date(2025,6,30))
        with self.assertRaises(ValueError):parse_table(raw.replace("June","July"),date(2025,6,30))
