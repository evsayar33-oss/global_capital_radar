"""Dondurulmuş vade kararlarının SGOV'a göre ileri testi."""
from datetime import date, timedelta
from bisect import bisect_left,bisect_right
from functools import lru_cache
from radar import month


def evaluate(reports, prices, today, *, model=None):
    results = []
    last_exit = {}
    cash=prices.get("SGOV",{})
    sessions=sorted(cash)
    @lru_cache(maxsize=4096)
    def interval(day,key):
        i=bisect_right(sessions,day)
        if i==len(sessions) or sessions[i]>day+timedelta(days=5):
            return None
        entry=sessions[i]
        target=entry+timedelta(weeks=1) if key=="1H" else month(entry,{"1A":1,"3A":3,"1Y":12}[key])
        j=bisect_left(sessions,target)
        if j==len(sessions) or sessions[j]>=today or (sessions[j]-target).days>5:
            return None
        return entry,sessions[j]
    for day, report in sorted(reports, key=lambda item: item[0]):
        for asset in report["assets"]:
            symbol = asset["symbol"]
            if symbol == "SGOV":
                continue
            bars = prices.get(symbol, {})
            for key, h in asset.get("horizons", {}).items():
                action = h.get("action") if model is None else h.get("models",{}).get(model,"BEKLE")
                confirmation=h.get("confirmation") if model is None else "YÖN UYUMLU"
                if action not in ("ALIM ADAYI","AZALTMA ADAYI") or confirmation != "YÖN UYUMLU":
                    continue
                if day <= last_exit.get((symbol,key), date.min):
                    continue
                window=interval(day,key)
                if window is None:
                    continue
                entry,end=window
                if not all(series.get(d) for series in (bars,cash) for d in (entry,end)):
                    continue
                excess = 100*(bars[end][1]/bars[entry][0]-cash[end][1]/cash[entry][0])
                signed = excess if action=="ALIM ADAYI" else -excess
                results.append((key,action,signed))
                last_exit[symbol,key] = end
    return results


def extend_report(lines, observations):
    lines += ["", "## Dört vadenin karar doğruluğu", "", "Alım için fonun SGOV’u geçmesi, azaltma için SGOV’un fonu geçmesi başarı sayılır. Ölçüm sonraki seans açılışından vade dolduktan sonraki ilk seans kapanışına kadardır. Sonuçlar brüttür. BEKLE kararları puanlanmaz.", "", "|Vade|Karar|Doğru / tamamlanan|Ortalama yönlü fark (puan)|","|---|---|---:|---:|"]
    for key in ("1H","1A","3A","1Y"):
        for action in ("ALIM ADAYI","AZALTMA ADAYI"):
            values = [v for k,a,v in observations if (k,a)==(key,action)]
            avg = f"{sum(values)/len(values):.2f}" if values else "—"
            lines.append(f"|{key}|{action}|{sum(v>0 for v in values)} / {len(values)}|{avg}|")
