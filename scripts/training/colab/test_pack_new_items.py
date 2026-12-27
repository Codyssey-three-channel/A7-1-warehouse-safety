"""새 물건 사진 묶기: 장수, 평가용이 학습에 섞이지 않기."""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import colab_yolo  # noqa: E402
import pack_new_items as pack  # noqa: E402


class PackTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.models, self.sordi = self.base / "models", self.base / "synthetic-sordi"
        for name in pack.OPEN:
            self.make(self.models / name, {"train": 2, "val": 1})
        for name in pack.MADE:
            self.make(self.models / name, {"train": 1})
        self.make(self.sordi, {"train": 1})
        for name in pack.EVALS.values():
            self.make(self.models / name, {"synthetic_eval": 2})
        (self.models / pack.WEIGHTS).parent.mkdir()
        (self.models / pack.WEIGHTS).write_bytes(b"w")

    def make(self, folder: Path, counts: dict[str, int]) -> None:
        lines = []
        for split, n in counts.items():
            for i in range(n):
                name, data = f"{split}{i}.jpg", f"{folder.name}{split}{i}".encode()
                for kind, file, body in (("images", name, data), ("labels", f"{split}{i}.txt", b"4 .5 .5 .1 .1\n")):
                    (folder / split / kind).mkdir(parents=True, exist_ok=True)
                    (folder / split / kind / file).write_bytes(body)
                lines.append(json.dumps({"split": split, "file": name, "sha256": hashlib.sha256(data).hexdigest()}))
        (folder / "photos.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_open_photos_count_three_times_and_lists_do_not_overlap(self) -> None:
        out = self.base / "new_items.zip"
        pack.main(["--models", str(self.models), "--sordi", str(self.sordi), "--output", str(out)])
        info = colab_yolo.unpack(out, self.base / "work")
        self.assertEqual(info["counts"], {"train": 6 * 3 + 4, "open_val": 3, "judge": 2, "crate": 2, "cart": 2})
        self.assertAlmostEqual(info["synthetic_share"], 4 / 22, places=3)
        with zipfile.ZipFile(out) as z:
            lists = {n: set(z.read(f"{n}.txt").decode().split()) for n in info["counts"]}
            names = set(z.namelist())
        for name, lines in lists.items():
            for line in lines:
                self.assertIn(line[2:], names)
                self.assertIn(line[2:].replace("/images/", "/labels/").replace(".jpg", ".txt"), names)
            if name != "train":
                self.assertFalse(lines & lists["train"])

    def test_evaluation_photos_in_a_training_folder_stop_the_pack(self) -> None:
        self.make(self.models / pack.MADE[0], {"synthetic_eval": 1})
        with self.assertRaises(ValueError):
            pack.collect(self.models, self.sordi)

    def test_changed_photo_stops_the_pack(self) -> None:
        (self.sordi / "train/images/train0.jpg").write_bytes(b"x")
        with self.assertRaises(ValueError):
            pack.collect(self.models, self.sordi)


if __name__ == "__main__":
    unittest.main()
