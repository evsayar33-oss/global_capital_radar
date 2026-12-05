import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.error import HTTPError

import rotation
from validation import flow_quality


NOW = datetime(2026, 12, 5, 14, tzinfo=timezone.utc)
ASSETS = rotation.ASSETS[:4]


class PrimaryPollTests(unittest.TestCase):
    def poll(self, previous, denied_symbols):
        live_calls = []

        def snapshot(asset, today, positions, *, deferred_http=None):
            symbol = asset[0]
            row = {"symbol": symbol}
            if deferred_http is not None:
                row["primary_poll"] = {"status": "DEFERRED_ACCESS_DENIED", "http_status": deferred_http}
            else:
                live_calls.append(symbol)
                if symbol in denied_symbols:
                    row["primary_poll"] = {"status": "ACCESS_DENIED", "http_status": 403}
            return row

        with patch.object(rotation, "snapshot", side_effect=snapshot):
            rows, state = rotation.primary_snapshots(ASSETS, NOW.date(), {}, NOW, previous)
        return rows, state, live_calls

    def test_repeated_denial_defers_remaining_funds_and_future_poll(self):
        rows, state, calls = self.poll({}, {"SPY", "QQQ"})
        self.assertEqual(calls, ["SPY", "QQQ"])
        self.assertEqual(rows[2]["primary_poll"]["status"], "DEFERRED_ACCESS_DENIED")
        self.assertEqual(state["status"], "ACCESS_DENIED")
        self.assertEqual(state["retry_at"], (NOW + timedelta(hours=2)).isoformat())

        rows, same, calls = self.poll(state, set())
        self.assertEqual(calls, [])
        self.assertEqual(state, same)
        self.assertTrue(all(r["primary_poll"]["status"] == "DEFERRED_ACCESS_DENIED" for r in rows))

    def test_expired_cooldown_and_single_denial_allow_other_funds(self):
        previous = {"status": "ACCESS_DENIED", "http_status": 403, "retry_at": NOW.isoformat()}
        rows, state, calls = self.poll(previous, {"SPY"})
        self.assertCountEqual(calls, ["SPY", "QQQ", "DIA", "IWM"])
        self.assertEqual(state["status"], "POLL_COMPLETED")
        self.assertNotIn("primary_poll", rows[1])

    def test_access_denial_and_deferral_remain_primary_blockers(self):
        err = HTTPError("https://etfdb.com/etf/SPY/", 403, "Forbidden", {}, None)
        with patch.object(rotation, "fund_history", side_effect=err) as fetch:
            denied = rotation.snapshot(ASSETS[0], NOW.date(), {})
            deferred = rotation.snapshot(ASSETS[1], NOW.date(), {}, deferred_http=403)
        fetch.assert_called_once()
        checks = [{"asset": row["symbol"], "source_error": row["error"], "cached": False,
                   "stale": False, "primary_poll": row["primary_poll"]} for row in (denied, deferred)]
        fallback = {"assets": {"QQQ": {"selected": {"provider": "ETFIQ_HISTORY"}}}}
        result = flow_quality(checks, fallback)
        self.assertEqual(result["primary_blocked_count"], 2)
        self.assertEqual(result["primary_blocked_assets"]["SPY"]["causes"], ["PRIMARY_HTTP_403"])
        self.assertEqual(result["primary_blocked_assets"]["QQQ"]["causes"], ["PRIMARY_POLL_DEFERRED_HTTP_403"])
        self.assertEqual(result["primary_blocked_assets"]["QQQ"]["research_only_provider"], "ETFIQ_HISTORY")


if __name__ == "__main__":
    unittest.main()
