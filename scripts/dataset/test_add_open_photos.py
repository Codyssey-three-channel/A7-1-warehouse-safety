import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import yaml

from scripts.dataset import add_open_photos

NAMES = ["person", "cardboard_box", "wood_crate", "fire_extinguisher", "jerrycan", "hand_cart"]


class AddOpenPhotosTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base, self.photos = self.root / "base", self.root / "photos"
        self.base.mkdir()
        (self.base / "train.txt").write_text("/w/a.jpg\n/w/b.jpg\n", encoding="utf-8")
        (self.base / "val.txt").write_text("/w/v.jpg\n", encoding="utf-8")
        (self.base / "dataset.yaml").write_text(yaml.safe_dump({"names": dict(enumerate(NAMES))}), encoding="utf-8")
        rows = []
        for split, file in (("train", "t.jpg"), ("val", "o.jpg")):
            for part in ("images", "labels"):
                (self.photos / split / part).mkdir(parents=True)
            (self.photos / split / "images" / file).write_bytes(file.encode())
            (self.photos / split / "labels" / file.replace("jpg", "txt")).write_text("4 .5 .5 .1 .1\n", encoding="utf-8")
            rows.append({"split": split, "file": file, "sha256": hashlib.sha256(file.encode()).hexdigest()})
        (self.photos / "photos.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        (self.photos / "data.yaml").write_text(yaml.safe_dump({"names": NAMES}), encoding="utf-8")

    def run_it(self, *extra: str) -> Path:
        out = self.root / "out"
        add_open_photos.main(["--base", str(self.base), "--photos", str(self.photos), "--output", str(out), *extra])
        return out

    def test_adds_to_train_only_and_keeps_warehouse_val(self) -> None:
        out = self.run_it("--repeat", "3")
        train = (out / "train.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(train[:2], ["/w/a.jpg", "/w/b.jpg"])
        self.assertEqual([Path(p).name for p in train[2:]], ["t.jpg"] * 3)
        self.assertEqual((out / "val.txt").read_text(encoding="utf-8"), "/w/v.jpg\n")
        self.assertNotIn("o.jpg", "".join(train))
        self.assertEqual(yaml.safe_load((out / "open_val.yaml").read_text(encoding="utf-8"))["val"], "open_val.txt")

    def test_stops_on_changed_photo_missing_label_or_other_order(self) -> None:
        photo = self.photos / "train/images/t.jpg"
        photo.write_bytes(b"changed")
        self.assertRaises(ValueError, self.run_it)
        photo.write_bytes(b"t.jpg")
        label = self.photos / "train/labels/t.txt"
        text = label.read_text(encoding="utf-8")
        label.unlink()
        self.assertRaises(ValueError, self.run_it)
        label.write_text(text, encoding="utf-8")
        (self.photos / "data.yaml").write_text(yaml.safe_dump({"names": NAMES[::-1]}), encoding="utf-8")
        self.assertRaises(ValueError, self.run_it)

    def make_synthetic(self, split: str = "train") -> Path:
        folder = self.root / f"syn_{split}"
        for part in ("images", "labels"):
            (folder / split / part).mkdir(parents=True)
        (folder / split / "images/s.jpg").write_bytes(b"s")
        (folder / split / "labels/s.txt").write_text("4 .5 .5 .1 .1\n", encoding="utf-8")
        (folder / "photos.jsonl").write_text(json.dumps({"split": split, "file": "s.jpg", "sha256": hashlib.sha256(b"s").hexdigest()}) + "\n", encoding="utf-8")
        (folder / "data.yaml").write_text(yaml.safe_dump({"names": NAMES}), encoding="utf-8")
        return folder

    def test_synthetic_goes_to_train_and_stops_over_the_limit(self) -> None:
        folder = str(self.make_synthetic())
        self.assertRaises(ValueError, self.run_it, "--repeat", "3", "--synthetic", folder, "--synthetic-repeat", "3")  # 3 / 8
        out = self.run_it("--repeat", "3", "--synthetic", folder, "--synthetic-repeat", "2")  # 2 / 7
        names = [Path(p).name for p in (out / "train.txt").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(names.count("s.jpg"), 2)
        self.assertNotIn("s.jpg", (out / "open_val.txt").read_text(encoding="utf-8"))

    def test_synthetic_eval_never_enters_training(self) -> None:
        self.assertRaises(ValueError, self.run_it, "--synthetic", str(self.make_synthetic("synthetic_eval")))


if __name__ == "__main__":
    unittest.main()
