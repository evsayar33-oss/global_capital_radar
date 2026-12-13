import json,tempfile,unittest
from pathlib import Path
from rotation_storage import read_snapshot,read_bytes,snapshots,write_snapshot

class RotationStorageTests(unittest.TestCase):
    def test_lossless_history_and_legacy_order(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);legacy=root/"20261201.json";legacy.write_text('{"legacy":true}')
            old=legacy.read_bytes();p=root/"20261202.json"
            raw=json.dumps({"assets":[{"symbol":"GLD","source":"same source","net":[1,2,3]}]*1000},indent=2).encode()
            self.assertLess(write_snapshot(p,raw),len(raw)*.75)
            packed=p.with_suffix(".json.gz")
            self.assertEqual(read_bytes(packed),raw)
            self.assertEqual(read_snapshot(packed),json.loads(raw))
            self.assertEqual(snapshots(root),[legacy,packed])
            self.assertEqual(snapshots(root,reverse=True),[packed,legacy])
            self.assertEqual(legacy.read_bytes(),old)
            with self.assertRaises(ValueError):write_snapshot(p,raw)
            packed.with_suffix(".gz.sha256").write_text("0"*64)
            with self.assertRaises(ValueError):read_snapshot(packed)
    def test_no_overwrite_and_small_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"20261203.json"
            write_snapshot(p,b'{"a":1}')
            self.assertEqual(read_snapshot(p),{"a":1})
            with self.assertRaises(ValueError):write_snapshot(p,b'{"a":2}')

if __name__=="__main__":unittest.main()
