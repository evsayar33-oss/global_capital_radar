import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone
from research_export import export, digest

class ResearchExportTests(unittest.TestCase):
    def test_exact_data_separate_clocks_and_missing_sources(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"history"
            (root/"rotation").mkdir(parents=True)
            data={"seen_at":"2026-01-02T03:00:00+00:00","assets":[{"symbol":"SPY"}]}
            (root/"rotation/latest.json").write_text(json.dumps(data))
            (root/"2026-01-01.json").write_text(json.dumps({"as_of":"2026-01-01T04:00:00+00:00","indicators":[]}))
            native=root/"native_research/native_inputs"
            native.mkdir(parents=True)
            (native/"20260102T020000000000Z-a.json").write_text('{"BTC":{"status":"OBSERVED"}}')
            out=export(d,"a"*40,datetime(2026,1,2,4,tzinfo=timezone.utc))
            self.assertEqual(out["sources"]["rotation"]["sha256"],digest(data))
            self.assertEqual(out["sources"]["macro"]["observed_at"],"2026-01-01T04:00:00+00:00")
            self.assertIn("native",out["sources"])
            self.assertIn("adaptive",out["unavailable"])
            future=export(d,"a"*40,datetime(2026,1,1,5,tzinfo=timezone.utc))
            self.assertNotIn("rotation",future["sources"])
            self.assertIn("rotation",future["unavailable"])
    def test_invalid_commit(self):
        with self.assertRaises(ValueError):
            export(".", "main")
