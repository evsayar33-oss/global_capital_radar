"""Beş seanslık ileri test. Her varlığın çakışmayan gözlemlerini kullanır."""
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from radar import read

ROOT = Path(__file__).resolve().parent
NY = ZoneInfo("America/New_York")


def prices(symbol, start, today):
    query = urlencode({"period1":int(datetime.combine(start, datetime.min.time(), NY).timestamp()),
                       "period2":int(datetime.combine(today, datetime.min.time(), NY).timestamp()),
                       "interval":"1d"})
    chart = json.loads(read(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?{query}"))["chart"]["result"][0]
    if chart["meta"]["symbol"] != symbol:
        raise ValueError("Fiyat sembolü eşleşmedi")
    quote = chart["indicators"]["quote"][0]
    adjusted = chart["indicators"]["adjclose"][0]["adjclose"]
    bars = {}
    for ts, op, cl, adj in zip(chart["timestamp"], quote["open"], quote["close"], adjusted, strict=True):
        d = datetime.fromtimestamp(ts,NY).date()
        if None in (op, cl, adj) or min(op, cl, adj) <= 0:
            bars[d] = None
        else:
            bars[d] = (op*adj/cl, adj)
    return bars


def load_prices(symbols,start,today,price_loader=prices):
    """Stop same-provider requests on explicit access denial/rate limit.

    Unrequested symbols are not missing price observations. They remain
    pending and are reported separately from the actual HTTP failure.
    """
    from urllib.error import HTTPError
    series,errors={},{}
    blocked=None
    for sym in sorted(set(symbols)):
        if blocked is not None:
            errors[sym]=f"NOT_REQUESTED_PROVIDER_HTTP_{blocked}"
            continue
        try:
            series[sym]=price_loader(sym,start,today)
            if not series[sym]:errors[sym]="NO_PRICE_BARS"
        except Exception as exc:
            errors[sym]=str(exc)
            if isinstance(exc,HTTPError) and exc.code in (403,429):
                blocked=exc.code
    return series,errors


def measure(bars, cash, signal_day):
    dates = sorted(d for d in cash if d > signal_day)[:5]
    if len(dates) < 5 or any(not bars.get(d) or not cash[d] for d in dates):
        return None
    first, last = dates[0], dates[-1]
    if (first-signal_day).days > 5 or (last-first).days > 9:
        return None
    def change(series):
        return 100*(series[last][1]/series[first][0]-1)
    return dict(entry=str(first), exit=str(last), return_pct=round(change(bars),4),
                cash_return_pct=round(change(cash),4), excess_pp=round(change(bars)-change(cash),4))


def alternative_only(*,root=ROOT,now=None,price_loader=prices):
    """Poll-hour research: settle pending native tracks and register new releases.
    Never overwrite primary evaluation timestamps or replay/promotion results.
    """
    import alternative_forward
    from adaptive_evaluation import update_alternative, atomic
    now=now or datetime.now(timezone.utc)
    today=now.astimezone(NY).date()
    latest=root/"history/rotation/latest.json"
    report=json.loads(latest.read_text())
    seen=datetime.fromisoformat(report["seen_at"])
    if seen.tzinfo is None or seen>now:
        raise ValueError("Invalid source acquisition timestamp")
    day=seen.astimezone(NY).date()
    path=root/"history/adaptive_alternative_forward.json"
    state=json.loads(path.read_text()) if path.exists() else {"schema":alternative_forward.VERSION_ALT,"providers":{}}
    inputs=alternative_forward.pending_inputs(state)
    if today-timedelta(days=1)<=day<=today:
        inputs.extend((day,r["symbol"]) for rows in alternative_forward.current_provider_rows(report).values()
                      for r in rows if r.get("horizons") and not r.get("stale"))
    series,errors={},{}
    if inputs:
        start=min(d for d,_ in inputs)
        series,errors=load_prices({"SGOV"}|{s for _,s in inputs},start,today,price_loader)
    from peer_flow_learning import fetch
    feedback=fetch(now) if Path(root).resolve()==ROOT else None
    results=update_alternative([(day,report)],series,today,root=root,peer_feedback=feedback)
    result_path=root/"history/adaptive_results.json"
    existing=json.loads(result_path.read_text()) if result_path.exists() else {}
    existing.update(alternative_source_prospective=results,alternative_evaluated_at=now.isoformat(),
                    alternative_price_errors=errors)
    atomic(result_path,existing)
    print("Provider-native research:",len(results),"providers;",sum(len(r) for r in results.values()),"tracks; price errors:",errors)
    return int(bool(errors))


def main():
    folder = ROOT/"history"/"rotation"
    ledger = folder/"outcomes.json"
    results = json.loads(ledger.read_text()) if ledger.exists() else {}
    now = datetime.now(timezone.utc)
    today = now.astimezone(NY).date()
    from horizon_evaluation import evaluate, extend_report
    reports = []
    adaptive_reports = []
    independent_reports = []
    invalid = []
    pending = []
    from rotation_storage import snapshots,read_snapshot
    for path in snapshots(folder):
        try:
            report = read_snapshot(path)
        except (ValueError,OSError) as exc:
            invalid.append(path.name)
            print(f"Invalid historical observation excluded: {path.name}: {exc}")
            continue
        day = datetime.fromisoformat(report["seen_at"]).astimezone(NY).date()
        independent_reports.append((day,report))
        if any(h.get("adaptive_version") for a in report["assets"] for h in a.get("horizons",{}).values()):
            adaptive_reports.append((day,report))
        if (today-day).days >= 8 and (any(a.get("horizons",{}).get("1H",{}).get("early_methods") for a in report["assets"]) or any(h.get("action") in ("ALIM ADAYI","AZALTMA ADAYI") for a in report["assets"] for h in a.get("horizons",{}).values())):
            reports.append((day,report))
        if (today-day).days < 8:
            continue
        for r in report["assets"]:
            key = r["symbol"]+"/"+str(day)
            if key not in results and r["status"] in ("ALIM ADAYI","AZALTMA ADAYI","BEKLE","GİRİŞ İZLE","ÇIKIŞ İZLE"):
                pending.append((day,key,r))
    errors = {}
    series = {}
    replay_path=ROOT/"history/adaptive_replay.json"
    replay=json.loads(replay_path.read_text()) if replay_path.exists() else []
    import alternative_forward
    alternative_path=ROOT/"history/adaptive_alternative_forward.json"
    alternative=json.loads(alternative_path.read_text()) if alternative_path.exists() else {"schema":alternative_forward.VERSION_ALT,"providers":{}}
    alt_inputs=alternative_forward.pending_inputs(alternative)
    if independent_reports:
        latest_day,latest_report=max(independent_reports,key=lambda x:(x[0],x[1].get("seen_at","")))
        alt_inputs.extend((latest_day,r["symbol"]) for rows in alternative_forward.current_provider_rows(latest_report).values() for r in rows if r.get("horizons"))
    starts=[d for d,_ in alt_inputs]+[d for d,_,_ in pending]+[d for d,_ in reports]+[d for d,_ in adaptive_reports]+[date.fromisoformat(x["assumed_signal_day"]) for x in replay]
    if starts:
        start=min(starts)
        series,errors=load_prices({"SGOV"} | {s for _,s in alt_inputs} | {r["symbol"] for _,_,r in pending} | {a["symbol"] for _,report in reports+adaptive_reports for a in report["assets"]} | {x["symbol"] for x in replay},start,today,prices)
        for day,key,r in pending:
            sym = r["symbol"]
            if any(v["symbol"]==sym and v["decision_day"] <= str(day) <= v["exit"] for v in results.values()):
                continue
            outcome = measure(series.get(sym,{}),series.get("SGOV",{}),day)
            if outcome:
                results[key] = dict(symbol=sym,status=r["status"],decision_day=str(day),**outcome)
    temp = ledger.with_suffix(".tmp")
    temp.write_text(json.dumps(results,indent=2,ensure_ascii=False))
    temp.replace(ledger)
    lines = ["# Beş seanslık ileri test", "", "İlk sonraki seansın açılışından beşinci seansın kapanışına. Aynı varlığın örtüşen gözlemleri alınmaz. Fark kısa vadeli bono fonu SGOV getirisinin üzerindedir. Tutarlar brüt getiridir.", ""]
    if not results:
        lines.append("Henüz sonuçlanmış gözlem yok.")
    else:
        lines += ["|Etiket|Gözlem|Ortalama fon getirisi %|SGOV üzerinde ortalama fark (puan)|","|---|---:|---:|---:|"]
        for status in sorted({v["status"] for v in results.values()}):
            group = [v for v in results.values() if v["status"]==status]
            lines.append(f"|{status}|{len(group)}|{sum(v['return_pct'] for v in group)/len(group):.2f}|{sum(v['excess_pp'] for v in group)/len(group):.2f}|")
    extend_report(lines,evaluate(reports,series,today))
    for model in ("price_only","price_flow"):
        lines += ["", "### Araştırma modeli " + model]
        extend_report(lines,evaluate(reports,series,today,model=model))
    from experiments import compare
    selection = compare(reports,series,today)
    lines += ["", "## Öncü yöntem seçimi", "", json.dumps(selection,ensure_ascii=False)]
    if errors:
        lines.append("Fiyat kaynağı erişim sorunu: "+", ".join(errors))
    (ROOT/"FORWARD.md").write_text("\n".join(lines)+"\n")
    from adaptive_evaluation import run as run_adaptive
    from peer_flow_learning import fetch
    run_adaptive(adaptive_reports,series,today,replay,errors,root=ROOT,independent_reports=independent_reports,peer_feedback=fetch(now))
    return int(bool(errors or invalid))


if __name__ == "__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--alternative-only",action="store_true")
    args=parser.parse_args()
    raise SystemExit(alternative_only() if args.alternative_only else main())
