"""Kaggle로 보내면 안 되는 사진이 묶이지 않는지, 묶은 것이 학습할 수 있는 모양인지 확인한다."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pack_for_kaggle as pk  # noqa: E402


class PackTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        self.records: list[dict] = []
        self.data.mkdir()
        (self.data / "dataset.yaml").write_text("path: /somewhere\ntrain: train/images\nval: val/images\ntest: test/images\nnc: 2\nnames:\n  0: person\n  1: cardboard_box\n")
        self.add("train", "a", color=10)
        self.add("val", "b", color=20)

    def add(self, split: str, name: str, *, color: int, record: bool = True, **fields) -> None:
        for sub in ("images", "labels"):
            (self.data / split / sub).mkdir(parents=True, exist_ok=True)
        path = self.data / split / "images" / f"{name}.png"
        Image.new("RGB", (1920, 1080), (color, 0, 0)).save(path)
        (self.data / split / "labels" / f"{name}.txt").write_text("1 0.5 0.5 0.2 0.2\n")
        if record:
            base = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "split": split, "origin": "public", "source_dataset": "roboflow_jerrycans"}
            self.records.append({**base, **fields})
        (self.data / "manifest_records.jsonl").write_text("\n".join(map(json.dumps, self.records)))

    def pack(self, **kw):
        return pk.pack(self.data, self.root / "out", kaggle_id="me/pack", title="t" * 8, **kw)

    def test_packs_small_images_labels_and_code(self) -> None:
        info = self.pack()
        out = self.root / "out"
        self.assertEqual(dict(info["images"]), {"train": 1, "val": 1})
        self.assertEqual(Image.open(out / "train/images/a.jpg").size, (640, 360))
        self.assertEqual((out / "val/labels/b.txt").read_text(), "1 0.5 0.5 0.2 0.2\n")
        self.assertTrue((out / "code/train_yolo.py").is_file())
        self.assertIn("  1: cardboard_box", info["classes_yaml"])
        self.assertNotIn("path:", info["classes_yaml"])
        self.assertNotIn("test:", info["classes_yaml"])

    def assert_refused(self, message: str, **kw) -> None:
        with self.assertRaisesRegex(pk.Refused, message):
            self.pack(**kw)
        self.assertFalse((self.root / "out").exists())

    def test_refuses_aihub_without_permission_document(self) -> None:
        self.add("train", "c", color=30, source_dataset="aihub_warehouse_510")
        self.assert_refused("AI-Hub")
        self.assert_refused("근거 문서", aihub_permission=self.root / "none.pdf")
        doc = self.root / "ok.txt"
        doc.write_text("답변")
        self.records[-1].update(source_dataset="mine", license="AI-Hub Domestic Approval Required")
        (self.data / "manifest_records.jsonl").write_text("\n".join(map(json.dumps, self.records)))
        self.assert_refused("AI-Hub")
        self.assertEqual(self.pack(aihub_permission=doc)["sources"]["mine"], 1)

    def test_refuses_own_photos_and_unknown_photos(self) -> None:
        self.add("train", "c", color=30, origin="real_capture")
        self.assert_refused("보낼 수 없는")
        self.records.pop()
        self.add("train", "c", color=30, record=False)
        self.assert_refused("출처를 알 수 없는")


if __name__ == "__main__":
    unittest.main()
