import json
import unittest
from datetime import datetime, timezone

from datetime import date, timedelta
from evaluate_rotation import measure
from rotation import classify, flows


class RotationTests(unittest.TestCase):
    def test_confirmation_and_conflict(self):
        self.assertEqual(classify({"1H":1,"1A":2}, .5), "ALIM ADAYI")
        self.assertEqual(classify({"1H":-2,"1A":-1}, -.5), "AZALTMA ADAYI")
        self.assertEqual(classify({"1H":1,"1A":2}, -.5), "GİRİŞ İZLE")
        self.assertEqual(classify({"1H":-1,"1A":2}, None), "BEKLE")
        self.assertEqual(classify({}, None), "VERİ EKSİK")

    def test_units_and_windows(self):
        rows = [[datetime(2026,11,d,tzinfo=timezone.utc).timestamp()*1000, 0.1] for d in [6,9,10,11,12,13]]
        page = "<div id='fund-flow-chart-container' data-series='"+json.dumps(rows)+"'></div><b>5 Day Net Flows:</b>500 M<"
        end = datetime(2026,11,13).date()
        self.assertEqual(flows(page,end), (end,{"1G":100,"1H":500},None))
        with self.assertRaises(ValueError):
            flows(page.replace("500 M", "32 M"),end)

    def test_forward_window(self):
        friday = date(2026,11,13)
        bars = {friday+timedelta(days=i): (100,100+i) for i in (0,3,4,5,6,7)}
        cash = {d:(1,1) for d in bars}
        outcome = measure(bars,cash,friday)
        self.assertEqual(outcome["excess_pp"],7)
        self.assertEqual(outcome["entry"],"2026-11-16")
        self.assertIsNone(measure({},cash,friday))


class ExactSessionFlowTests(unittest.TestCase):
    def page(self,days,amount="500 M"):
        values=[[datetime(d.year,d.month,d.day,tzinfo=timezone.utc).timestamp()*1000,.1] for d in days]
        return "<div id='fund-flow-chart-container' data-series='"+json.dumps(values)+"'></div><b>5 Day Net Flows:</b>"+amount+"<"

    def test_primary_missing_recent_session_cannot_set_units(self):
        dates=[date(2026,11,d) for d in (5,6,9,10,11,12,13)]
        with self.assertRaisesRegex(ValueError,"INCOMPLETE_FIVE_SESSION"):
            flows(self.page([d for d in dates if d.day!=11]),dates[-1],sessions=dates)

    def test_primary_missing_older_session_does_not_create_long_horizon(self):
        end=date(2026,11,13)
        sessions=[end-timedelta(days=i) for i in reversed(range(70)) if (end-timedelta(days=i)).weekday()<5]
        missing=end-timedelta(days=14)
        old=[d for d in sessions if d!=missing]
        _,value,_,h=flows(self.page(old),end,detailed=True,sessions=sessions)
        self.assertEqual(value["1H"],500)
        self.assertNotIn("1A",value)
        self.assertIsNone(h["1A"]["net_usd_m"])
        self.assertNotIn("1A",flows(self.page(old),end,sessions=sessions)[1])

    def test_primary_off_session_rejected(self):
        dates=[date(2026,11,d) for d in (5,6,9,10,11,12,13)]
        with self.assertRaisesRegex(ValueError,"OFF_SESSION"):
            flows(self.page([*dates,date(2026,11,14)]),date(2026,11,14),sessions=dates)
