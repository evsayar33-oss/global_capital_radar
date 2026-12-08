"""Official State Street share/NAV history; derived estimates, not cash flows."""
import hashlib
import io
import math
import zipfile
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from urllib.request import Request, urlopen

FUNDS = {
    'SPY': 'State Street® SPDR® S&P 500® ETF Trust',
    'DIA': 'State Street® SPDR® Dow Jones Industrial Average® ETF Trust',
}
LIMIT = 5_000_000


def url(symbol):
    if symbol not in FUNDS:
        raise ValueError('unsupported State Street fund')
    return f'https://www.ssga.com/library-content/products/fund-data/etfs/us/navhist-us-en-{symbol.lower()}.xlsx'


def download(address):
    request = Request(address, headers={'User-Agent': 'GlobalCapitalRadar/1.0 research'})
    with urlopen(request, timeout=25) as response:
        if not response.geturl().startswith('https://www.ssga.com/'):
            raise ValueError('unexpected issuer redirect')
        blob = response.read(LIMIT + 1)
    if len(blob) > LIMIT:
        raise ValueError('issuer download too large')
    return blob


def parse(blob, symbol, today):
    from openpyxl import load_workbook
    if len(blob) > LIMIT:
        raise ValueError('issuer workbook too large')
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        if sum(f.file_size for f in archive.infolist()) > 50_000_000:
            raise ValueError('issuer workbook expanded size too large')
    book = load_workbook(io.BytesIO(blob), read_only=True, data_only=True, keep_links=False)
    records, seen = {}, set()
    try:
        if book.sheetnames != ['navhist']:
            raise ValueError('issuer workbook sheet mismatch')
        sheet = book['navhist']
        rows = sheet.iter_rows(max_col=4, values_only=True)
        if next(rows)[:2] != ('Fund Name:', FUNDS[symbol]) or next(rows)[:2] != ('Ticker Symbol:', symbol):
            raise ValueError('issuer workbook identity mismatch')
        if any(v is not None for v in next(rows)) or next(rows) != ('Date', 'NAV', 'Shares Outstanding', 'Total Net Assets'):
            raise ValueError('issuer historical schema mismatch')
        footer = False
        for row in rows:
            if all(v is None for v in row):
                continue
            ds, nav, shares, assets = row
            # The publisher appends disclosures below the dated table.
            if (isinstance(ds, str) and ds.startswith('State Street Global Advisors (SSGA) is now State Street Investment Management.')
                    and all(v is None for v in row[1:]) and records):
                footer = True
            if footer:
                if any(v is not None for v in row[1:]):
                    raise ValueError('unexpected history data after disclosure footer')
                continue
            day = datetime.strptime(ds, '%d-%b-%Y').date()
            if day > today or day in seen:
                raise ValueError('issuer duplicate/future date')
            seen.add(day)
            if any(v in (None, '', '-', '--') for v in (nav, shares, assets)):
                continue
            if not all(type(v) in (float, int) and math.isfinite(v) and v > 0 for v in (nav, shares, assets)):
                raise ValueError('invalid issuer history values')
            if not float(shares).is_integer():
                raise ValueError('noninteger issuer shares')
            if not math.isclose(nav * shares, assets, rel_tol=0.005):
                # Inconsistent issuer row cannot supply an estimate or bridge a gap.
                continue
            records[day] = (nav, int(shares), assets)
    finally:
        book.close()
    if not records:
        raise ValueError('issuer history empty')
    return records


def collect(symbol, today, calendar, reader=download):
    from flow_continuity import observed
    from horizons import boundary
    blob = reader(url(symbol))
    records = parse(blob, symbol, today)
    raw, skipped, aum = {}, [], {}
    for previous, day in zip(calendar, calendar[1:]):
        if day not in records or previous not in records:
            continue
        nav, shares, assets = records[day]
        previous_nav, previous_shares, previous_assets = records[previous]
        if not 2 / 3 < nav / previous_nav < 1.5:
            skipped.append(str(day))
            continue
        raw[day] = (shares - previous_shares) * nav
        aum[previous] = previous_assets
        aum[day] = assets
    meta = dict(source='State Street official NAV history', source_url=url(symbol), units='USD',
                source_sha256=hashlib.sha256(blob).hexdigest(), precision='ISSUER_DERIVED_ESTIMATE',
                estimate_basis='change in official shares outstanding times same-day NAV',
                aum_basis='official reported total net assets', source_history_start=str(min(records)),
                source_history_end=str(max(records)), source_observations=len(records),
                skipped_discontinuities=skipped, historical_publication_time_verified=False,
                independent_corroboration=False)
    result = observed(symbol, 'STATE_STREET_HISTORY', raw, today, calendar, meta, aum_history=aum)
    end = max(raw)
    prior = [d for d in calendar if d < end]
    if prior and prior[-1] in aum:
        result['daily_observation'].update(flow_aum_pct=100 * raw[end] / aum[prior[-1]],
                                          aum_asof=str(prior[-1]), aum_basis=meta['aum_basis'])
    for key, horizon in result['horizons'].items():
        prior = [d for d in calendar if d <= boundary(end, key, 1)]
        start = prior[-1] if prior else None
        if start in aum and horizon.get('net_usd_m') is not None:
            horizon.update(flow_aum_pct=100 * horizon['net_usd_m'] * 1e6 / aum[start],
                           aum_asof=str(start), aum_basis=meta['aum_basis'])
    result['action'] = 'BEKLE · resmî pay/NAV kaynaklı akış tahmini'
    for horizon in result['horizons'].values():
        horizon['action'] = result['action']
    return result


def main():
    import json
    from flow_continuity import session_calendar
    now = datetime.now(timezone.utc)
    today = now.astimezone(ZoneInfo('America/New_York')).date()
    calendar = session_calendar(today, now)
    for symbol in FUNDS:
        result = collect(symbol, today, calendar)
        horizons = {k: v.get('net_usd_m') is not None for k, v in result['horizons'].items()}
        print('STATE_STREET_RESULT ' + json.dumps(dict(symbol=symbol, asof=result['flow_asof'],
              days=result['daily_count'], horizons=horizons, role=result['role'])), flush=True)
        if result['daily_count'] < 400 or not all(horizons.get(k) for k in ('1H', '1A', '3A', '1Y')):
            raise ValueError('issuer history coverage insufficient')


if __name__ == '__main__':
    main()
