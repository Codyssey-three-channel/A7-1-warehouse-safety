import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from score_detectors import conf_for_extras, count_errors, match, miss_difference, per_object, to_markdown, total
from to_coco import convert

BOX = [0, 0, 10, 10]


def f(cls, score, box=BOX):
    return {"cls": cls, "score": score, "box": box}


class ScoreTests(unittest.TestCase):
    def test_one_truth_matches_only_one_detection(self):
        missed, extra = match([(0, BOX)], [f(0, 0.9), f(0, 0.8)])
        self.assertEqual((sum(missed.values()), extra[0]), (0, 1))

    def test_wrong_class_is_both_missed_and_extra(self):
        missed, extra = match([(0, BOX)], [f(1, 0.9)])
        self.assertEqual((missed[0], extra[1]), (1, 1))

    def test_equal_extras_ignores_score_scale(self):
        """점수를 절반으로 낮춘 같은 모델은 같은 성적이어야 한다."""
        far = [50, 50, 60, 60]
        truth = [[(0, BOX)], [(0, BOX)]]
        a = [[f(0, 0.8), f(0, 0.6, far)], [f(0, 0.4)]]
        b = [[f(0, 0.4), f(0, 0.3, far)], [f(0, 0.2)]]
        self.assertEqual(total(count_errors(truth, b, 0.5), 0), 2)
        conf = conf_for_extras(truth, b, total(count_errors(truth, a, 0.7), 1))
        self.assertEqual(conf, 0.31)
        self.assertEqual(total(count_errors(truth, b, conf), 0), total(count_errors(truth, a, 0.7), 0))

    def test_difference_from_one_clip_is_not_conclusive(self):
        clips = ["a"] * 20 + ["b", "c", "d", "e"]
        d, lo, _ = miss_difference(clips, [0] * 24, [1] * 20 + [0] * 4)
        self.assertEqual((d, lo), (20, 0))

    def test_single_model_report_shows_each_object(self):
        errors = count_errors([[(0, BOX)], [(0, BOX)]], [[f(0, 0.9)], [f(1, 0.9)]], 0.5)
        table = per_object(["box", "cart", "can"], {"box": 2, "cart": 0, "can": 0}, errors)
        self.assertEqual(table["box"], {"objects": 2, "missed": 1, "extra": 0})
        model = {"name": "m", "conf": 0.5, "map50": 0.5, "map50_95": 0.5, "missed": 1, "extra": 1, "ms": 1,
                 "per_object": table, "per_class": {"box": 0.5, "cart": None, "can": None}}
        text = to_markdown({"photos": 2, "clips": 2, "models": [model]})
        self.assertIn("| m | box | 2 | 1 | 50.0% | 0 | 50.0% |", text)
        self.assertIn("| m | cart | 0 | 재지 못함 | - | 1 | - |", text)


class CocoTests(unittest.TestCase):
    def make(self, root: Path) -> Path:
        from PIL import Image

        for split in ("train", "val"):
            (root / split / "images").mkdir(parents=True)
            (root / split / "labels").mkdir()
            Image.new("RGB", (200, 100)).save(root / split / "images" / f"{split}1.jpg")
            (root / split / "labels" / f"{split}1.txt").write_text("1 0.5 0.5 0.2 0.4\n")
        (root / "dataset.yaml").write_text("train: train/images\nval: val/images\nnames: [person, box, jerrycan]\n")
        return root / "dataset.yaml"

    def test_boxes_and_zero_count_class_are_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = convert(self.make(Path(tmp) / "d"), Path(tmp) / "out")
            self.assertEqual(summary["train"]["objects"], {"person": 0, "box": 1, "jerrycan": 0})
            coco = json.loads((Path(tmp) / "out/valid/_annotations.coco.json").read_text())
            for got, want in zip(coco["annotations"][0]["bbox"], [80, 30, 40, 40]):
                self.assertAlmostEqual(got, want)
            self.assertTrue(Path(coco["images"][0]["file_name"]).is_file())

    def test_same_photo_in_both_splits_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = self.make(Path(tmp) / "d")
            data.write_text("train: train/images\nval: train/images\nnames: [person, box, jerrycan]\n")
            with self.assertRaises(ValueError):
                convert(data, Path(tmp) / "out")


if __name__ == "__main__":
    unittest.main()
