"""Same-publisher fallback transports and independently observed ICI receipt."""
from datetime import date, datetime
from html.parser import HTMLParser
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen
import zipfile

ICI_PRIMARY = "https://www.ici.org/research/stats/combined_flows"
ICI_GLOBAL = "https://www.iciglobal.org/research/stats/combined_flows"
GROUPS = ("Domestic", "World", "Hybrid", "Bond", "Commodity")
WEO_PORTAL = "https://data.imf.org/Datasets/WEO"
# Official Data Portal's October 2026 link, verified against the dataset page.
WEO_OCT_2026 = "https://data.imf.org/-/media/iData/External-Storage/Documents/0FA3DC49A04D446E9D69DBEB29979E1C/en/WEOOct2026all.xlsx"
ROOT = Path(__file__).resolve().parent


def ici_global(today, reader):
    from ici import parse
    raw = reader(ICI_GLOBAL)
    plain = re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", raw))
    if ("Combined Estimated Long-Term Fund Flows and ETF Net Issuance" not in plain
            or "Millions of dollars" not in plain):
        raise ValueError("ICI Global publication identity or unit mismatch")
    rows = parse(raw)
    dates = set(rows["Domestic"])
    if set(rows) != set(GROUPS) or not dates or any(set(x) != dates for x in rows.values()):
        raise ValueError("ICI Global incomplete series")
    if max(dates) > today or (today-max(dates)).days > 17:
        raise ValueError("ICI Global future or stale publication")
    return rows, dict(source="ICI_GLOBAL_OFFICIAL_WEEKLY_RELEASE",source_url=ICI_GLOBAL,
                      source_sha256=hashlib.sha256(raw.encode()).hexdigest(),
                      upstream_id="ICI", observation_basis="CURRENT_PUBLISHED_ESTIMATE")


def receipt_paths(prefix,root):
    paths=list((root/"history/source_receipts").glob(prefix+"_*.json"))
    external=os.environ.get("GCR_RECEIPT_ROOT")
    if external:
        paths.extend(Path(external).glob(prefix+"_*.json"))
    # Select by immutable publication date, never by file-system mtime.
    return sorted(paths,key=lambda p:p.name,reverse=True)


def ici_receipt(today, root=ROOT):
    """Last verified publisher data, never a successful live poll or current signal."""
    result = {}
    for p in receipt_paths("ici",root):
        try:
            raw = p.read_bytes()
            data = json.loads(raw)
            seen = datetime.fromisoformat(data["observed_at"])
            published = date.fromisoformat(data["publication_date"])
            if p.name != f"ici_{published}.json":
                raise ValueError("receipt filename mismatch")
            if (seen.tzinfo is None or seen.date() > today or published > seen.date()
                or data["sources"] != [ICI_PRIMARY, ICI_GLOBAL]
                or data["units"] != "USD millions"
                or set(data["series"]) != set(GROUPS)):
                raise ValueError("receipt identity / chronology")
            ds = [date.fromisoformat(d) for d in data["dates"]]
            if (len(ds) != len(set(ds)) or not ds or ds != sorted(ds,reverse=True)
                    or max(ds) > published):
                raise ValueError("receipt observation dates")
            if len(data["total"]) != len(ds) or any(
                len(v)!=len(ds) or any(type(i) is not int for i in v)
                for v in data["series"].values()):
                raise ValueError("receipt row width or units")
            for i,total in enumerate(data["total"]):
                if type(total) is not int or abs(sum(data["series"][g][i] for g in GROUPS)-total)>3:
                    raise ValueError("receipt total reconciliation")
            for g, vals in data["series"].items():
                result[g] = (dict(zip(ds,vals)),dict(
                    source="ICI_OFFICIAL_PUBLICATION_VERIFIED_RECEIPT",
                    source_url=ICI_PRIMARY,alternate_source_url=ICI_GLOBAL,
                    observation_basis="OFFLINE_VERIFIED_PUBLICATION_NOT_LIVE_POLL",
                    publication_date=str(published), observed_at=seen.isoformat(),
                    receipt_sha256=hashlib.sha256(raw).hexdigest(),
                    upstream_id="ICI", research_only=True))
            return result
        except (OSError,ValueError,KeyError,TypeError):
            continue
    return result


def imf_receipt(today,root=ROOT):
    """Only dated, verified official published forecasts; not current API health."""
    for p in receipt_paths("imf",root):
        try:
            raw=p.read_bytes()
            data=json.loads(raw)
            seen=datetime.fromisoformat(data["observed_at"])
            d=date.fromisoformat(data["publication_date"])
            if (p.name!=f"imf_{d}.json" or seen.tzinfo is None or seen.date()>today
                    or d>seen.date() or data["series"]!="PCPIPCH/WEOWORLD"
                    or data["units"]!="annual percent change"):
                raise ValueError("WEO receipt identity/chronology")
            sources=data["sources"]
            if len(set(sources))<2 or any(urlsplit(u).scheme!="https" or
                    urlsplit(u).netloc not in ("www.imf.org","imf.org","data.imf.org") for u in sources):
                raise ValueError("WEO receipt publisher identity")
            forecasts=data["forecast"]
            if (set(forecasts)!={str(d.year),str(d.year+1)} or any(
                type(v) not in (int,float) or not math.isfinite(v) for v in forecasts.values())):
                raise ValueError("WEO receipt forecast identity")
            return dict(archive="WEO "+str(d),archived_forecast=forecasts,source=sources[0],
                        alternate_source_urls=sources[1:],observed_at=seen.isoformat(),
                        receipt_sha256=hashlib.sha256(raw).hexdigest(),
                        observation_basis="OFFLINE_VERIFIED_PUBLICATION_NOT_LIVE_POLL",
                        stale=(today-d).days>200 or not {str(today.year),str(today.year+1)}<=set(forecasts))
        except (OSError,ValueError,TypeError,KeyError):
            continue
    return {}


class Links(HTMLParser):
    def __init__(self):
        super().__init__(); self.hrefs=[]
    def handle_starttag(self,tag,attrs):
        if tag=="a":
            href=dict(attrs).get("href")
            if href:self.hrefs.append(href)


def weo_links(html,today):
    p=Links();p.feed(html)
    links={}
    for href in p.hrefs+[WEO_OCT_2026]:
        url=urljoin(WEO_PORTAL,href)
        parts=urlsplit(url)
        if parts.scheme!="https" or parts.netloc!="data.imf.org":
            continue
        m=re.search(r"/WEO(Apr|Oct)(\d{4})all\.xlsx$",parts.path,re.I)
        if not m:continue
        vintage=date(int(m[2]),4 if m[1].lower()=="apr" else 10,1)
        if 0<=(today-vintage).days<=200:
            links.setdefault(vintage,set()).add(url)
    if not links:raise ValueError("no recent official IMF WEO release file")
    vintage=max(links)
    if len(links[vintage])!=1:raise ValueError("ambiguous IMF workbook links")
    return vintage,next(iter(links[vintage]))


def weo_curve(raw,today):
    from openpyxl import load_workbook
    if len(raw)>50_000_000:raise ValueError("IMF workbook exceeds download bound")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if sum(f.file_size for f in z.infolist())>250_000_000:
            raise ValueError("IMF workbook exceeds expanded bound")
    book=load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
    try:
        # Country group aggregates, not individual countries or end-year inflation.
        sheet=book["Country Groups"]
        years={str(today.year),str(today.year+1)}
        indexes=None;matches=[]
        for row in sheet.iter_rows(values_only=True):
            labels=[str(v).strip() if v is not None else "" for v in row]
            if years<=set(labels) and all(labels.count(y)==1 for y in years):
                indexes={y:labels.index(y) for y in years};continue
            if indexes is None:continue
            low={x.lower() for x in labels}
            if not ({"world","weoworld"}&low):continue
            if not ({"pcpipch","inflation, average consumer prices",
                     "inflation rate, average consumer prices"}&low):continue
            if not ({"percent change","annual percent change","percent","%"}&low):
                continue
            values={y:float(row[i]) for y,i in indexes.items()}
            if not all(math.isfinite(v) for v in values.values()):
                raise ValueError("invalid WEO projection")
            matches.append(values)
        if len(matches)!=1:raise ValueError("missing or ambiguous world average CPI WEO series")
        return matches[0]
    finally:
        book.close()


def imf_workbook(today, reader, read_bytes=None):
    try:
        html=reader(WEO_PORTAL)
    except Exception:
        html="" # the verified current-vintage file is an independent public endpoint
    vintage,url=weo_links(html,today)
    if read_bytes is None:
        def read_bytes(u):
            with urlopen(Request(u,headers={"User-Agent":"global-capital-radar/1.0"}),timeout=30) as f:
                return f.read(50_000_001)
    raw=read_bytes(url)
    return dict(forecast=weo_curve(raw,today), source="IMF_OFFICIAL_DATA_PORTAL_WEO_WORKBOOK",
                source_url=url, vintage=vintage.strftime("%Y-%m"),
                source_sha256=hashlib.sha256(raw).hexdigest(),
                series="PCPIPCH/WEOWORLD", units="annual percent change",
                observation_basis="PUBLISHED_WEO_FORECAST_NOT_ACTUAL_INFLATION")


def probe():
    from radar import read
    today=datetime.now().astimezone().date()
    for name,fn in [("ICI_GLOBAL",lambda:ici_global(today,read)),
                    ("IMF_WORKBOOK",lambda:imf_workbook(today,read))]:
        try:
            v=fn()
            if isinstance(v,tuple):
                rows,meta=v;v=dict(meta,period=str(max(rows["Domestic"])),
                                   values={g:rows[g][max(rows[g])] for g in GROUPS})
            print(name+" OBSERVED "+json.dumps(v,sort_keys=True),flush=True)
        except Exception as exc:
            print(name+" UNAVAILABLE "+type(exc).__name__+": "+str(exc),flush=True)


if __name__=="__main__":
    probe()
