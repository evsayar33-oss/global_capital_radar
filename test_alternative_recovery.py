"""Check independent-lane recovery without marking the primary source green."""
import unittest
from pathlib import Path
import tempfile
import json
from datetime import datetime, timezone
from unittest.mock import patch
import evaluate_rotation as ev

class AlternativeRecoveryTests(unittest.TestCase):
    def test_workflow_attempts_alternative_when_full_evaluation_fails(self):
        source=Path(".github/workflows/radar.yml").read_text()
        block=source.split("- id: alternative_evaluation",1)[1].split("- id: validation",1)[0]
        self.assertIn("steps.evaluation.outcome == 'failure'",block)
        self.assertIn("--alternative-only",block)
        self.assertIn("steps.evaluation.outcome == 'failure'",source.split("- name: Report each research and publication outcome",1)[1])

    def test_alternative_recovery_preserves_primary_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);folder=root/"history";(folder/"rotation").mkdir(parents=True)
            now=datetime(2026,12,14,15,tzinfo=timezone.utc)
            (folder/"rotation/latest.json").write_text(json.dumps({"seen_at":now.isoformat()}))
            primary={"evaluated_at":"previous","primary_failed":True,"official_accept":False}
            (folder/"adaptive_results.json").write_text(json.dumps(primary))
            with patch("alternative_forward.pending_inputs",return_value=[(now.date(),"SPY")]), patch("alternative_forward.current_provider_rows",return_value={}), patch("adaptive_evaluation.update_alternative",return_value={}):
                self.assertEqual(ev.alternative_only(root=root,now=now,price_loader=lambda *a:{}),1)
            out=json.loads((folder/"adaptive_results.json").read_text())
            self.assertTrue(all(out[k]==v for k,v in primary.items()))
            self.assertEqual(out["alternative_price_errors"],{"SGOV":"NO_PRICE_BARS","SPY":"NO_PRICE_BARS"})

if __name__=="__main__":unittest.main()
