import io
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch
from openpyxl import Workbook
from state_street_flow_history import FUNDS, parse, collect
from flow_continuity import collect as collect_all


class StateStreetHistoryTests(unittest.TestCase):
    def setUp(self):
        self.days = [date(2026, 12, day) for day in (1, 2, 3, 4, 7)]
        self.rows = [(d.strftime('%d-%b-%Y'), 100, 1000 + i * 10, (1000 + i * 10) * 100)
                     for i, d in enumerate(self.days)]
        self.today = date(2026, 12, 8)

    def workbook(self, rows=None, symbol='SPY'):
        book = Workbook()
        sheet = book.active
        sheet.title = 'navhist'
        sheet.append(['Fund Name:', FUNDS[symbol]])
        sheet.append(['Ticker Symbol:', symbol])
        sheet.append([None])
        sheet.append(['Date', 'NAV', 'Shares Outstanding', 'Total Net Assets'])
        for row in self.rows if rows is None else rows:
            sheet.append(row)
        stream = io.BytesIO()
        book.save(stream)
        book.close()
        return stream.getvalue()

    def test_source_native_estimate_and_aum(self):
        result = collect('SPY', self.today, self.days, lambda _: self.workbook())
        self.assertEqual(result['daily_flow_usd'], 1000)
        self.assertEqual(result['daily_count'], 4)
        self.assertEqual(result['provider'], 'STATE_STREET_HISTORY')
        self.assertEqual(result['role'], 'SOURCE_SEPARATE_RESEARCH_ONLY')
        self.assertFalse(result['provenance']['historical_publication_time_verified'])
        self.assertAlmostEqual(result['daily_observation']['flow_aum_pct'], 1000 / 103000 * 100)

    def test_identity_duplicate_future_and_fractional_shares(self):
        for blob in (self.workbook(symbol='DIA'), self.workbook(self.rows + [self.rows[-1]]),
                     self.workbook(self.rows + [('09-Dec-2026', 100, 1000, 100000)]),
                     self.workbook(self.rows + [('08-Dec-2026', 100, 1000.5, 100050)])):
            with self.subTest():
                with self.assertRaises(ValueError):
                    parse(blob, 'SPY', self.today)

    def test_no_bridge_missing_or_inconsistent_rows(self):
        for rows in (self.rows[:2] + self.rows[3:],
                     self.rows[:2] + [('03-Dec-2026', 100, 1020, 50)] + self.rows[3:]):
            result = collect('SPY', self.today, self.days, lambda _: self.workbook(rows))
            self.assertEqual(result['daily_count'], 1)

    def test_split_discontinuity_is_not_flow(self):
        rows = self.rows[:3] + [('04-Dec-2026', 50, 2060, 103000),
                                ('07-Dec-2026', 50, 2080, 104000)]
        result = collect('SPY', self.today, self.days, lambda _: self.workbook(rows))
        self.assertEqual(result['daily_count'], 1)
        self.assertEqual(result['provenance']['skipped_discontinuities'], ['2026-12-04'])

    def test_outage_alternative_never_promoted_to_production(self):
        with patch('flow_continuity.etfiq_history', side_effect=ValueError('offline')), \
             patch('public_flow_source.collect', side_effect=ValueError('offline')):
            r = collect_all(Path('.'), [{'symbol':'SPY','error':'403'}], self.today, self.days,
                            lambda _: '{}', datetime(2026,12,8,12,tzinfo=timezone.utc),
                            state_street_reader=lambda _: self.workbook())
        asset = r['assets']['SPY']
        self.assertEqual(asset['status'], 'ALTERNATIVE_OBSERVED')
        self.assertFalse(asset['primary_usable'])
        self.assertFalse(asset['production_eligible'])
        self.assertEqual(asset['selected']['provider'], 'STATE_STREET_HISTORY')

    def test_disclosure_footer_cannot_hide_data_rows(self):
        footer = ('State Street Global Advisors (SSGA) is now State Street Investment Management.', None, None, None)
        self.assertEqual(len(parse(self.workbook(self.rows + [footer, ('Disclosure', None, None, None)]),
                                   'SPY', self.today)), len(self.rows))
        with self.assertRaises(ValueError):
            parse(self.workbook(self.rows + [footer, self.rows[-1]]), 'SPY', self.today)
