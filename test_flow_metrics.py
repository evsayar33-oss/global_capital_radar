import unittest
from datetime import date,timedelta
from pathlib import Path
from flow_metrics import pressure,daily_window
from dashboard_data import monthly_reference_rows

class FlowMetricsTests(unittest.TestCase):
    def test_pressure_and_zero(self):
        self.assertEqual(pressure([100,-25,25]),66.6667)
        self.assertEqual(pressure([-100,-1]),-100)
        self.assertEqual(pressure([1,-1]),0)
        self.assertIsNone(pressure([0,0]))
        self.assertIsNone(pressure([1,float("nan")]))

    def test_complete_window_no_gap(self):
        end=date(2026,11,23)
        sessions=[end-timedelta(days=i) for i in range(10,-1,-1) if (end-timedelta(days=i)).weekday()<5]
        raw={x:1e6 for x in sessions if x>date(2026,11,16)}
        result=daily_window(raw,sessions,end,"1H")
        self.assertEqual(result["net_usd_m"],5)
        self.assertEqual(result["directional_pressure_pct"],100)
        self.assertEqual(result["directional_sessions"],5)
        del raw[date(2026,11,19)]
        self.assertEqual(daily_window(raw,sessions,end,"1H"),{})

    def test_real_archives_dated_separate(self):
        root=Path(__file__).parent/"history"
        clock="2026-11-25T19:17:25+00:00"
        for key in ("1A","3A","1Y"):
            rows=monthly_reference_rows(root,key,clock)
            self.assertEqual({r["Fon"] for r in rows},{"QQQ","CPER","USO"})
            for r in rows:
                self.assertLess(r["Dönem sonu"],clock[:10])
                self.assertEqual(r["Durum"],"ARŞİV · güncel hareketli vade değil")
        self.assertEqual(monthly_reference_rows(root,"1H",clock),[])
        self.assertEqual(monthly_reference_rows(root,"1Y","2020-01-01T00:00:00+00:00"),[])

    def test_robust_flow_is_signed_and_requires_nonzero_mad(self):
        from horizons import robust_flow
        past=list(range(-5,5))
        self.assertGreater(robust_flow(20,past)["robust_z_signed"],2)
        self.assertLess(robust_flow(-20,past)["robust_z_signed"],-2)
        self.assertIsNone(robust_flow(20,[1]*20)["robust_z_signed"])
        self.assertIsNone(robust_flow(20,past[:9])["robust_z_signed"])
        self.assertIsNone(robust_flow(float("nan"),past)["robust_z_signed"])

    def test_current_period_excluded_from_references(self):
        from horizons import analyze
        end=date(2026,11,23)
        data={end-timedelta(days=i): float((i//7)%7+1) for i in range(365)}
        old=analyze(data,sorted(data),1)["1H"]
        for i in range(7):data[end-timedelta(days=i)]=500
        new=analyze(data,sorted(data),1)["1H"]
        self.assertEqual(old["robust_z_reference_count"],new["robust_z_reference_count"])
        self.assertGreater(new["robust_z_signed"],old["robust_z_signed"])
