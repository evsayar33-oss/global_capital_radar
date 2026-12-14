"""Veri kapsamı ve gerçekleşmiş doğrulama durumunu kaydeder."""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def flow_quality(checks, continuity):
    """Report primary blockers separately from research-only fallbacks."""
    blocked={}
    for row in checks:
        error=row["source_error"]
        http=re.search(r"\bHTTP (?:Error\s+)?([1-5]\d\d)\b",str(error or ""))
        causes=[]
        poll = row.get("primary_poll") or {}
        if poll.get("status") == "DEFERRED_ACCESS_DENIED":
            causes.append(f"PRIMARY_POLL_DEFERRED_HTTP_{poll['http_status']}")
        elif poll.get("status") == "ACCESS_DENIED":
            causes.append(f"PRIMARY_HTTP_{poll['http_status']}")
        elif error:
            causes.append("PRIMARY_HTTP_"+http[1] if http else "PRIMARY_SOURCE_ERROR")
        if row["cached"]:
            causes.append("PRIMARY_CACHED")
        if row["stale"]:
            causes.append("PRIMARY_STALE")
        if not causes:
            continue
        alternate=continuity.get("assets",{}).get(row["asset"],{})
        research=alternate.get("selected") or {}
        stale=alternate.get("stale_reference") or {}
        blocked[row["asset"]]={"causes":causes,
            "research_only_provider":research.get("provider"),"research_only_date":research.get("flow_asof"),
            "last_stale_provider":stale.get("provider"),"last_stale_date":stale.get("flow_asof"),
            "issuer_share_context":alternate.get("issuer_share_context")}
    return {"primary_blocked_count":len(blocked),"primary_blocked_assets":blocked}


def main():
    report=json.loads((ROOT/"history/rotation/latest.json").read_text())
    checks=[]
    for row in report["assets"]:
        checks.append({"asset":row["symbol"],"flow_date":row.get("flow_asof"),
                       "source_error":row.get("error"),"cached":row.get("cached_source",False),
                       "primary_poll":row.get("primary_poll"),
                       "stale":row.get("stale",False),
                       "missing_horizons":[k for k in ("1H","1A","3A","1Y") if row.get("horizons",{}).get(k,{}).get("reference_count",0)<5],
                       "cot_date":row.get("cot_asof")})
    gaps=["SGOV TBF3 doğrulanmış fiyat ve pozisyon serisi","Bakır depo stokları","Petrol vade farkı","Kripto vadeli primi","Gerçek komisyon ve kayma kalibrasyonu"]
    # Separate observed context from still-unverified production integrations.
    # A cash auction is not a futures settlement; a quoted spread is not a fill.
    native_path=ROOT/"history/native_research/results.json"
    try:
        native=json.loads(native_path.read_text())
    except (OSError,ValueError):
        native={}
    native_status=native.get("native_status",{})
    native_context={
        "evaluated_at":native.get("evaluated_at"),
        "status":native_status,
        "errors":native.get("native_errors",{}),
        "scope":"RESEARCH_ONLY_NOT_PRODUCTION_CONFIRMATION",
    }
    continuity=report.get("continuity",{})
    payload={"continuity_status":continuity.get("status","UNAVAILABLE"),"alternative_count":continuity.get("alternative_count",0),"alternative_unavailable":continuity.get("unavailable_count"),"checked_at":datetime.now(timezone.utc).isoformat(),"assets":checks,"open_integrations":gaps,"native_context":native_context,"primary_source_poll":report.get("primary_source_poll"),
             "telegram":"Teslimat yalnız API yanıtı başarılıysa kaydedilir",
             "selection":"30 bağımsız örnek öncesi yöntem seçilmez"}
    from source_agreement import diagnostics
    payload["publisher_agreement"]=diagnostics(report)
    payload["flow_quality"]=flow_quality(checks,continuity)
    print("PRIMARY_FLOW_QUALITY "+json.dumps(payload["flow_quality"],ensure_ascii=False),flush=True)
    (ROOT/"history/validation.json").write_text(json.dumps(payload,ensure_ascii=False,indent=2))
    report_old = report["seen_at"][:10] != datetime.now(timezone.utc).date().isoformat()
    return int(report_old or any(c["source_error"] or c["stale"] or c["cached"] for c in checks))


if __name__=="__main__":
    raise SystemExit(main())
