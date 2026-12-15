"""文件受损时不能把旧模型、旧时钟和当前脚本混在一起。"""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import state_snapshot as snap


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.model = self.root / "形体.glb"
        self.model.write_bytes(b"solid-1")
        self.clock = self.root / "timing.json"
        self.clock.write_text("clock-1")

    def test_explicit_asset_missing(self):
        with self.assertRaises(ValueError):
            snap.save_snapshot(self.root, extra_files=["不存在.glb"])
        self.assertEqual(snap.list_snapshots(self.root), [])

    def test_corrupt_asset_no_partial_change(self):
        info = snap.save_snapshot(self.root, extra_files=[self.model.name])
        self.clock.write_text("clock-2")
        self.model.write_bytes(b"solid-2")
        (Path(info["snapshot_dir"]) / "files" / self.model.name).write_bytes(b"corrupt")
        for dry in (True, False):
            with self.assertRaises(RuntimeError):
                snap.rollback_snapshot(self.root, "latest", dry_run=dry)
            self.assertEqual(self.model.read_bytes(), b"solid-2")
            self.assertEqual(self.clock.read_text(), "clock-2")
            self.assertEqual(len(snap.list_snapshots(self.root)), 1)

    def test_missing_destination_can_be_restored(self):
        snap.save_snapshot(self.root, extra_files=[self.model.name])
        self.model.unlink()
        snap.rollback_snapshot(self.root, "latest")
        self.assertEqual(self.model.read_bytes(), b"solid-1")

    def test_explicit_large_asset_and_guard(self):
        self.model.write_bytes(b"x" * (snap.MAX_GLOB_FILE_BYTES + 1))
        snap.save_snapshot(self.root, label="before", extra_files=[self.model.name])
        self.clock.write_text("clock-2")
        self.model.write_bytes(b"solid-2")
        res = snap.rollback_snapshot(self.root, "before")
        self.assertEqual(self.model.stat().st_size, snap.MAX_GLOB_FILE_BYTES + 1)
        snap.rollback_snapshot(self.root, res["pre_rollback_backup"])
        self.assertEqual(self.clock.read_text(), "clock-2")
        self.assertEqual(self.model.read_bytes(), b"solid-2")


if __name__ == "__main__":
    unittest.main()
