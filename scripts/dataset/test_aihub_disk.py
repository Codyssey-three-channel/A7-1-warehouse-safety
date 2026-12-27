"""외장 디스크에 담기: 옮기기, 이어서 옮기기, 깨진 사진 찾기."""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import aihub_disk as disk  # noqa: E402

COUNTS = {"train": 2, "val": 1}


class DiskTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.old, self.new = Path(tmp.name) / "old", Path(tmp.name) / "외장 SSD" / "filtered_dataset"
        lines = []
        for split, stem in (("train", "a"), ("train", "b"), ("val", "c")):
            data = f"사진 {stem}".encode()
            for kind, name, body in (("images", f"{stem}.jpg", data), ("labels", f"{stem}.txt", b"0 .5 .5 .1 .1\n")):
                (self.old / split / kind).mkdir(parents=True, exist_ok=True)
                (self.old / split / kind / name).write_bytes(body)
            lines.append(json.dumps({"sample_id": stem, "split": split, "source_path": f"x/{stem}.JPG", "sha256": hashlib.sha256(data).hexdigest()}))
        (self.old / "manifest_records.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_copy_then_check_writes_the_current_path(self) -> None:
        disk.copy(self.old, self.new)
        disk.check(self.new, expected=COUNTS)
        import yaml

        self.assertEqual(yaml.safe_load((self.new / "dataset.yaml").read_text(encoding="utf-8"))["path"], self.new.as_posix())

    def test_stopped_copy_continues(self) -> None:
        disk.copy(self.old, self.new)
        (self.new / "manifest_records.jsonl").unlink()  # 끝에 적으므로 멈추면 없다
        (self.new / "train/images/b.jpg").unlink()
        with self.assertRaises(SystemExit):
            disk.check(self.new, expected=COUNTS)
        disk.copy(self.old, self.new)
        disk.check(self.new, expected=COUNTS)

    def test_broken_or_missing_photo_is_found(self) -> None:
        disk.copy(self.old, self.new)
        (self.new / "train/images/a.jpg").write_bytes("깨짐 a".encode())
        with self.assertRaisesRegex(SystemExit, "a.jpg"):
            disk.check(self.new, expected=COUNTS)
        (self.new / "val/images/c.jpg").unlink()
        with self.assertRaisesRegex(SystemExit, "c.jpg"):
            disk.check(self.new, quick=True, expected=COUNTS)

    def test_mac_leftovers_are_removed(self) -> None:
        disk.copy(self.old, self.new)
        junk = self.new / "train/images/._a.jpg"
        junk.write_bytes(b"x")
        disk.check(self.new, expected=COUNTS)
        self.assertFalse(junk.exists())

    def test_strange_name_is_refused(self) -> None:
        with self.assertRaises(SystemExit):
            disk.files(self.old, {"sample_id": "../x", "split": "train", "source_path": "x.jpg"})


if __name__ == "__main__":
    unittest.main()
