"""학습 없이 순서, 건너뛰기, 이어서 하기, 잘못 넣은 자료만 확인한다."""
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
import run_place_split as runner


class PlaceSplitRunnerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp, self.calls, self.stop_early = Path(tmp.name).resolve(), [], False
        self.counts = {"unseen": {"train": 1, "val": runner.UNSEEN_PHOTOS}, "places": {"train": runner.FULL_PHOTOS - 10, "val": 10}}
        (self.tmp / "data").mkdir()
        (self.tmp / "yolo.pt").touch()

    def fake(self, command, cwd):
        tool = Path(command[1]).stem
        out = Path(command[command.index("--output-dir" if tool == "train_yolo" else "--output") + 1])
        self.calls.append((tool, command))
        out.mkdir(exist_ok="--resume" in command)
        if tool == "clip_split":
            (out / "summary.json").write_text(json.dumps({k: {"photos": n} for k, n in self.counts[out.name].items()}))
        elif tool == "train_yolo":
            (out / "resume.pt").touch()
            (out / "train_manifest.json").write_text(json.dumps({"finished": not self.stop_early, "best_pt": str(out / "best.pt")}))
        else:
            (out / "scores.md").touch()
        return SimpleNamespace(returncode=0)

    def run_it(self, *extra):
        self.calls.clear()
        with mock.patch.object(runner.subprocess, "run", self.fake), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return runner.main(["--yolo", str(self.tmp / "yolo.pt"), "--runs", str(self.tmp / "runs"), *extra])

    def tools(self):
        return [t for t, _ in self.calls]

    def test_rescore_only_does_not_train(self):
        self.assertEqual(self.run_it("--filtered", str(self.tmp / "data")), 0)
        self.assertEqual(self.tools(), ["clip_split", "score_detectors"])
        self.assertEqual(self.run_it("--filtered", str(self.tmp / "data")), 0)
        self.assertEqual(self.tools(), [])

    def test_time_limit_is_not_finished_and_resumes(self):
        full = ("--full", str(self.tmp / "data"), "--max-hours", "8")
        self.stop_early = True
        self.assertEqual(self.run_it(*full), 4)
        self.assertEqual(self.tools(), ["clip_split", "train_yolo"])
        self.stop_early = False
        self.assertEqual(self.run_it(*full), 0)
        self.assertEqual(self.tools(), ["train_yolo", "score_detectors"])
        self.assertIn("--resume", self.calls[0][1])
        self.assertIn(f"yolo26s={self.tmp / 'runs/yolo26s/best.pt'}@0.25", self.calls[1][1])

    def test_filtered_folder_given_as_full_stops_before_training(self):
        self.counts["places"] = {"train": 12040, "val": 4840}
        self.assertEqual(self.run_it("--full", str(self.tmp / "data")), 3)
        self.assertNotIn("train_yolo", self.tools())

    def test_missing_folder(self):
        self.assertEqual(self.run_it("--full", str(self.tmp / "none")), 2)


if __name__ == "__main__":
    unittest.main()
