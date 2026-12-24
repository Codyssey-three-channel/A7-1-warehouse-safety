"""학습과 검증이 같은 촬영분을 나눠 갖지 않는지 확인한다."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clip_split
from validate_splits import run_validation

ROWS = [("train", "G01", "001", "0001"), ("val", "G01", "001", "0009"), ("val", "G01", "002", "0001"), ("train", "G02", "001", "0001")]


class ClipSplitTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        records = []
        for split, place, clip, frame in ROWS:
            sid = f"L-210101_{place}_L_UC-20_{clip}_{frame}"
            labels = self.data / split / "labels"
            labels.mkdir(parents=True, exist_ok=True)
            (labels / f"{sid}.txt").write_text("0 0.5 0.5 0.1 0.1\n")
            records.append({"sample_id": sid, "split": split, "source_dataset": "aihub_warehouse_510", "source_path": f"a.zip/{sid}.jpg", "capture_group": f"aihub_{place}"})
        (self.data / "manifest_records.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
        (self.data / "dataset.yaml").write_text("names: [person]\n")

    def run_split(self, *extra):
        out = self.root / "out"
        clip_split.main(["--dataset", str(self.data), "--output", str(out), *extra])
        return [(out / f"{s}.txt").read_text().splitlines() for s in ("train", "val")], json.loads((out / "summary.json").read_text())

    def test_only_unseen_clips_are_left_for_scoring(self):
        (train, val), summary = self.run_split()
        self.assertEqual(len(train), 2)
        self.assertEqual([Path(p).stem for p in val], ["L-210101_G01_L_UC-20_002_0001"])
        self.assertEqual(summary["val"]["objects"]["person"], {"count": 1, "clips": 1})

    def test_held_out_place_never_appears_in_training(self):
        (train, val), _ = self.run_split("--holdout-places", "G01")
        self.assertEqual(len(val), 3)
        self.assertTrue(all("_G02_" in p for p in train))

    def test_unknown_place_is_refused(self):
        with self.assertRaises(ValueError):
            self.run_split("--holdout-places", "G99")

    def test_validation_warns_about_shared_clips(self):
        warnings = run_validation(self.data, num_classes=1)["warnings"]
        self.assertTrue(any("2장 중 1장" in w for w in warnings))


if __name__ == "__main__":
    unittest.main()
