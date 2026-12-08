"""USGS Table 10 end-month COMEX total stocks, explicitly delayed and rounded."""
from datetime import date,datetime
from calendar import monthrange,month_name
from urllib.request import Request,urlopen
from html.parser import HTMLParser
from urllib.parse import urljoin,urlsplit
import hashlib,io,re

INDEX="https://www.usgs.gov/centers/national-minerals-information-center/copper-statistics-and-information"
PREFIX="https://d9-wret.s3.us-west-2.amazonaws.com/assets/palladium/production/s3fs-public/media/files/"
TITLE="Table 10. Copper stocks in the United States at end of period."

class Links(HTMLParser):
    def __init__(self,html):
        super().__init__();self.urls=[];self.feed(html)
    def handle_starttag(self,tag,attrs):
        if tag=="a":
            url=urljoin(INDEX,dict(attrs).get("href",""))
            if url.startswith(PREFIX) and re.fullmatch(r"mis-\d{6,8}-coppe\.pdf",url[len(PREFIX):],re.I):
                self.urls.append(url)

def period(url):
    m=re.fullmatch(r"mis-(\d{4})(\d{2})(\d{2})?-coppe\.pdf",url[len(PREFIX):],re.I)
    if not url.startswith(PREFIX) or not m:raise ValueError("Unverified USGS report URL")
    year=int(m[1]);month=int(m[3] or m[2])
    return date(year,month,monthrange(year,month)[1])

def parse_table(text,end):
    norm=" ".join(text.split())
    if TITLE not in norm or "metric tons, copper content" not in norm:
        raise ValueError("USGS Table 10 identity/unit")
    if not re.search(r"Refineries\s+Wire-rod mills\s+Brass mills\s+Other.*?COMEX\s*\d?\s+LME\s*\d?\s+Total refined",norm):
        raise ValueError("USGS Table 10 ordered column identity")
    month_re="|".join(month_name[1:])
    found=[]
    for line in text.splitlines():
        m=re.match(r"^\s*(?:20\d\d\s+)?("+month_re+r")\s+(.*)$",line)
        if not m:continue
        # Publication may append revision/estimate marks. Do not accept a
        # missing/estimated COMEX figure. Other columns may be marked "e".
        tokens=re.findall(r"(?:\d[\d,]*)(?:\s*[er])?",m[2])
        if len(tokens)!=8:continue
        vals=[]
        for token in tokens:
            vals.append(int(re.sub(r"[ ,er]","",token)))
        if "e" in tokens[5]:continue
        total=vals[-1]
        if abs(sum(vals[1:-1])-total)>max(10,.015*total):
            raise ValueError("USGS copper rounded total reconciliation")
        found.append((list(month_name).index(m[1]),vals[5],vals[6],total))
    if len(found)<6 or found[-1][0]!=end.month:
        raise ValueError("USGS copper monthly coverage")
    records=[]
    for i,(month,comex,lme,total) in enumerate(found):
        y,m=divmod(end.year*12+end.month-1-(len(found)-i-1),12);m+=1
        if month!=m:raise ValueError("USGS monthly sequence mismatch")
        d=date(y,m,monthrange(y,m)[1])
        records.append({"month_end":str(d),"comex_total_stocks_metric_tonnes":comex,
                        "lme_us_total_stocks_metric_tonnes":lme,"domestic_refined_stocks_metric_tonnes":total})
    return records

def collect(today,reader):
    from pypdf import PdfReader
    links=Links(reader(INDEX))
    choices=sorted({u for u in links.urls if period(u)<today},key=period,reverse=True)
    if not choices:raise ValueError("No published USGS copper report link")
    url=choices[0]
    with urlopen(Request(url,headers={"User-Agent":"global-capital-radar/2.1"}),timeout=25) as response:
        # Refuse off-origin redirects or unexpectedly large input.
        if not response.geturl().startswith(PREFIX):raise ValueError("USGS publication redirect")
        raw=response.read(12_000_001)
    if len(raw)>12_000_000 or not raw.startswith(b"%PDF"):raise ValueError("USGS PDF format")
    pdf=PdfReader(io.BytesIO(raw))
    end=period(url)
    first=" ".join(pdf.pages[0].extract_text().split())
    if not re.search(r"COPPER IN .{0,100}"+str(end.year),first,re.I) or month_name[end.month].lower() not in first.lower():
        raise ValueError("USGS report period identity")
    tables=[p.extract_text(extraction_mode="layout") for p in pdf.pages]
    table=[t for t in tables if TITLE in " ".join(t.split())]
    if len(table)!=1:raise ValueError("USGS Table 10 ambiguous")
    records=parse_table(table[0],end)
    x=records[-1];old=records[-2]
    return {"status":"OBSERVED_DELAYED_MONTHLY_ARCHIVE","source":"USGS Mineral Industry Surveys Table 10",
            "source_url":url,"source_sha256":hashlib.sha256(raw).hexdigest(),"source_date":str(end),
            "source_age_days":(today-end).days,"monthly_observations":records,
            "latest_comex_total_metric_tonnes":x["comex_total_stocks_metric_tonnes"],
            "change_1_month_metric_tonnes":x["comex_total_stocks_metric_tonnes"]-old["comex_total_stocks_metric_tonnes"],
            "rounded_to_three_significant_digits":True,"registered_eligible_breakdown_verified":False,
            "current_daily_stock_verified":False,"historical_vintage_verified":False,
            "role":"DELAYED_MONTHLY_TOTAL_COMEX_STOCKS_NOT_DAILY_EXCHANGE_REPORT","production_proxy_allowed":False}
