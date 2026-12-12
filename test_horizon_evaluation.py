import unittest
from datetime import date
from horizon_evaluation import evaluate

class EvaluationTest(unittest.TestCase):
    def test_mature_only_direction_and_overlap(self):
        day,entry,end = (date(2026,11,n) for n in (1,2,9))
        h=dict(action="AZALTMA ADAYI",confirmation="YÖN UYUMLU")
        report={"assets":[dict(symbol="GLD",horizons={"1H":h,"1A":h})]}
        prices={"SGOV":{entry:(1,1),end:(1,1)},"GLD":{entry:(1,1),end:(1,.9)}}
        result=evaluate([(day,report)]*2,prices,date(2026,11,10))
        self.assertEqual(len(result),1)
        self.assertAlmostEqual(result[0][2],10)


class SharedEvaluationTests(unittest.TestCase):
    def test_model_overlay_and_index_match_original_session_selection(self):
        import copy
        from datetime import date,timedelta
        from horizon_evaluation import evaluate
        start=date(2025,1,1)
        dates=[start+timedelta(days=i) for i in range(60) if (start+timedelta(days=i)).weekday()<5]
        cash={d:(100.,100.) for d in reversed(dates)}
        prices={"SGOV":cash,"X":{d:(100.,101.) for d in dates},"Y":{d:(100.,99.) for d in dates}}
        reports=[(start+timedelta(days=i),{"assets":[{"symbol":sym,"horizons":{
            "1H":{"action":"BEKLE","confirmation":"TEYİTSİZ","models":{"price_only":"ALIM ADAYI","price_flow":"AZALTMA ADAYI"}},
            "1A":{"action":"ALIM ADAYI","confirmation":"YÖN UYUMLU","models":{"price_only":"ALIM ADAYI"}}}}
            for sym in ("X","Y")]}) for i in (0,1,8,15)]
        frozen=copy.deepcopy(reports)
        def original(rows):
            from radar import month
            result=[];last={}
            for day,report in sorted(rows,key=lambda x:x[0]):
                for asset in report["assets"]:
                    sym=asset["symbol"]
                    for key,h in asset["horizons"].items():
                        action=h.get("action")
                        if action not in ("ALIM ADAYI","AZALTMA ADAYI") or h.get("confirmation")!="YÖN UYUMLU":continue
                        if day<=last.get((sym,key),date.min):continue
                        entries=[d for d in cash if day<d<=day+timedelta(days=5)]
                        if not entries:continue
                        entry=min(entries);target=entry+timedelta(weeks=1) if key=="1H" else month(entry,1)
                        exits=[d for d in cash if target<=d<start+timedelta(days=60) and (d-target).days<=5]
                        if not exits:continue
                        end=min(exits)
                        if not all(series.get(d) for series in (prices[sym],cash) for d in (entry,end)):continue
                        excess=100*(prices[sym][end][1]/prices[sym][entry][0]-cash[end][1]/cash[entry][0])
                        result.append((key,action,excess if action=="ALIM ADAYI" else -excess));last[sym,key]=end
            return result
        today=start+timedelta(days=60)
        self.assertEqual(evaluate(reports,prices,today),original(reports))
        for model in ("price_only","price_flow"):
            trial=copy.deepcopy(reports)
            for _,report in trial:
                for asset in report["assets"]:
                    for h in asset["horizons"].values():
                        h["action"]=h.get("models",{}).get(model,"BEKLE");h["confirmation"]="YÖN UYUMLU"
            self.assertEqual(evaluate(reports,prices,today,model=model),original(trial))
        self.assertEqual(reports,frozen)
