"""학습 없이 순서, 건너뛰기, 이어서 하기만 확인한다."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_rfdetr_comparison as runner


class RunnerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp, self.calls, self.stop_in, self.photos = Path(tmp.name).resolve(), [], None, dict(runner.EXPECTED)
        (self.tmp / "data").mkdir()
        (self.tmp / "yolo.pt").write_bytes(b"x")

    def fake(self, command, cwd):
        tool, out = Path(command[1]).stem, Path(command[command.index("--output") + 1])
        self.calls.append((tool, "--resume" in command))
        out.mkdir(exist_ok="--resume" in command)
        if tool == "train_rfdetr":
            (out / "last.ckpt").touch()
        if tool == self.stop_in:
            return SimpleNamespace(returncode=1)
        p = self.photos
        summary = {"to_coco": {"train": {"photos": p["train"]}, "val": {"photos": p["val"]}}, "clip_split": {"val": {"photos": p["unseen"]}}}
        name = {"train_rfdetr": "train_manifest.json", "score_detectors": "scores.md"}.get(tool, "summary.json")
        (out / name).write_text(json.dumps(summary.get(tool, {})))
        return SimpleNamespace(returncode=0)

    def run_it(self, *extra):
        self.calls.clear()
        with mock.patch.object(runner.subprocess, "run", self.fake), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return runner.main(["--dataset", str(self.tmp / "data"), "--yolo", str(self.tmp / "yolo.pt"), "--runs", str(self.tmp / "runs"), *extra])

    def test_stopped_training_is_resumed_and_finished_steps_are_skipped(self):
        self.stop_in = "train_rfdetr"
        self.assertEqual(self.run_it(), 1)
        self.stop_in = None
        self.assertEqual(self.run_it(), 0)
        self.assertEqual(self.calls, [("train_rfdetr", True), ("score_detectors", False)])
        self.assertEqual(self.run_it(), 0)
        self.assertEqual(self.calls, [])

    def test_half_made_folder_is_kept_aside(self):
        self.stop_in = "score_detectors"
        self.run_it()
        self.stop_in = None
        self.assertEqual(self.run_it(), 0)
        self.assertTrue((self.tmp / "runs/score_stopped1").is_dir())

    def test_other_photos_stop_before_training(self):
        self.photos["train"] = 100
        self.assertEqual(self.run_it(), 3)
        self.assertNotIn("train_rfdetr", [c[0] for c in self.calls])
        self.assertEqual(self.run_it("--allow-other-photos"), 0)


if __name__ == "__main__":
    unittest.main()
