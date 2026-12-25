from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_zone_judgment as ev  # noqa: E402
import q40_manifest as qm  # noqa: E402
import zone_scenes as zs  # noqa: E402


class Q40ManifestTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "q40"
        qm.template(self.root)
        photo = zs.render(zs.random_scene(1), noise_seed=1)
        for name in ("001.jpg", "002.jpg", "장소1_빈바닥.jpg"):
            (self.root / name).write_bytes(photo)

    def label(self, *rows) -> None:
        with (self.root / "labels.csv").open("w", encoding="utf-8-sig", newline="") as fh:
            csv.writer(fh).writerows([qm.COLUMNS, *rows])

    def test_unchecked_template_is_rejected(self) -> None:
        self.assertEqual(qm.main(["build", str(self.root)]), 1)
        self.assertFalse((self.root / "q40.jsonl").exists())
        with self.assertRaises(SystemExit):
            qm.template(self.root)

    def test_disagreement_needs_note(self) -> None:
        row = ["001.jpg", "장소1", "장면1", "비상구 앞", "이탈", "정상"]
        self.label([*row, ""])
        self.assertIn("함께 보고", qm.build(self.root)[1][0])
        self.label([*row, "안전 거리 밖으로 확인"])
        photos, errors, _ = qm.build(self.root)
        self.assertEqual((errors, photos[0]["zones"][0]["expected_verdict"]), ([], "NORMAL"))

    def test_counts_scenes_not_photos_and_feeds_evaluator(self) -> None:
        self.label(*[[n, "장소1", "장면1", "비상구 앞", "이탈", "이탈", ""] for n in ("001.jpg", "002.jpg")])
        self.assertEqual(len(qm.build(self.root)[2]["KEEP_OUT"]["위반"]), 1)
        self.assertEqual(qm.main(["build", str(self.root)]), 0)
        self.assertEqual(len((self.root / "q40.jsonl").read_text(encoding="utf-8").splitlines()), 2)
        from app.services import adapters

        class Empty:
            model_id, model_version = "fake", "1"

            def detect(self, image, conf, *, hint_detections=None):
                return []

        adapters.set_detector_adapter(Empty())
        try:
            _, seen, cannot_find = ev.look_at_photos(self.root / "q40.jsonl")
            pairs = [r[:3] for r in ev.judge_photos(seen, cannot_find)]
            self.assertEqual(pairs, [("KEEP_OUT", "VIOLATION_CANDIDATE", "NORMAL")] * 2)
            Empty.class_names = ["person"]
            self.assertEqual({r[2] for r in ev.judge_photos(*ev.look_at_photos(self.root / "q40.jsonl")[1:])}, {"UNVERIFIABLE"})
        finally:
            adapters.reset_adapters()


if __name__ == "__main__":
    unittest.main()
