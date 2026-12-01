"""ICI combined estimated long-term fund flows and ETF net issuance, USD millions."""
from datetime import datetime
from html.parser import HTMLParser


class TableRows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.cells = []
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.cells = []
        if tag in ("td", "th"):
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.cells.append("".join(self.cell).strip())
            self.cell = None
        if tag == "tr":
            self.rows.append(self.cells)


def parse(page):
    parser = TableRows()
    parser.feed(page)
    labels = {"Domestic", "World", "Hybrid", "Bond", "Commodity"}
    for n, header in enumerate(parser.rows):
        try:
            dates = [datetime.strptime(s, "%m/%d/%Y").date() for s in header[1:]]
        except ValueError:
            continue
        if not dates or len(set(dates)) != len(dates):
            continue
        data = {}
        for cells in parser.rows[n+1:]:
            if cells and cells[0] == "Total":
                break
            if cells and cells[0] in labels and len(cells) == len(header):
                data[cells[0]] = dict(zip(dates, [int(v.replace(",", "")) for v in cells[1:]]))
        if set(data) == labels:
            return data
    raise ValueError("ICI akış tablosu okunamadı")



def parse_weekly_sheet(sheet,today):
    """Only the estimated weekly block; never mix actual monthly flows."""
    import math
    rows=[sheet.row_values(i) for i in range(sheet.nrows)]
    if ("Investment Company Institute" not in rows[0][0]
        or "Long-Term Mutual Fund and Exchange-Traded Fund (ETF) Flows" not in rows[1][0]
        or "Millions, U.S. dollars" not in rows[2][0]):
        raise ValueError("Unexpected ICI workbook identity or units")
    headers={"Domestic":5,"World":7,"Hybrid":9,"Bond":11,"Commodity":17}
    if (rows[4][0]!="Date" or rows[4][9:12:2]!=["Hybrid","Bond"]
        or rows[4][17]!="Commodity" or rows[5][5:8:2]!=["Domestic","World"]
        or rows[5][11]!="Total"):
        raise ValueError("Unexpected ICI weekly column identities")
    begin=next(i for i,row in enumerate(rows) if row[0]=="Estimated weekly fund flows")
    result={label:{} for label in headers}
    for row in rows[begin+1:]:
        if not str(row[0]).strip():
            break
        day=datetime.strptime(str(row[0]).strip(),"%m/%d/%Y").date()
        if day>today or day in result["Domestic"]:
            raise ValueError("Future or duplicate ICI weekly date")
        for label,col in headers.items():
            value=float(row[col])
            if not math.isfinite(value) or not value.is_integer():
                raise ValueError("Invalid USD million observation")
            result[label][day]=int(value)
    if not result["Domestic"]:
        raise ValueError("No ICI weekly observations")
    return result


def workbook(today,*,read_bytes=None):
    """Same publisher's publicly linked annual summary workbook."""
    import hashlib
    import xlrd
    from urllib.request import Request,urlopen
    url=f"https://www.ici.org/combined_flows_data_{today.year}.xls"
    if read_bytes is None:
        def read_bytes(u):
            with urlopen(Request(u,headers={"User-Agent":"global-capital-radar/1.0"}),timeout=15) as response:
                return response.read(2_000_001)
    raw=read_bytes(url)
    if len(raw)>2_000_000 or not raw.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
        raise ValueError("Invalid ICI public workbook")
    book=xlrd.open_workbook(file_contents=raw)
    data=parse_weekly_sheet(book.sheet_by_name("Weekly MF & ETF Public Report"),today)
    return data,{"source":"ICI_PUBLIC_WEEKLY_WORKBOOK","source_url":url,
                 "source_sha256":hashlib.sha256(raw).hexdigest(),
                 "source_status":"DIRECT_SOURCE_OBSERVED"}
