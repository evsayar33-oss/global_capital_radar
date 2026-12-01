import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from evaluate_rotation import alternative_only

class AlternativePollTests(unittest.TestCase):
    def test_hourly_poll_preserves_primary_and_replay_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); history=root/"history"; (history/"rotation").mkdir(parents=True)
            now=datetime(2026,12,1,18,tzinfo=timezone.utc)
            (history/"rotation/latest.json").write_text(json.dumps({"seen_at":now.isoformat(),"assets":[]}))
            original={"evaluated_at":"original","prospective":{"primary":1},"exploratory_current_vintage":{"replay":2},"promotion":"SHADOW_ONLY_NO_PRODUCTION_CHANGE"}
            (history/"adaptive_results.json").write_text(json.dumps(original))
            with patch("adaptive_evaluation.update_alternative",return_value={"native":{"track":{"research_only":True}}}) as advance:
                self.assertEqual(alternative_only(root=root,now=now),0)
                advance.assert_called_once()
            result=json.loads((history/"adaptive_results.json").read_text())
            self.assertEqual({k:result[k] for k in original},original)
            self.assertEqual(result["alternative_evaluated_at"],now.isoformat())
            self.assertTrue(result["alternative_source_prospective"]["native"]["track"]["research_only"])
