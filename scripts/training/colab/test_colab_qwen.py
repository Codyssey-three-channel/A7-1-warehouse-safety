"""코랩 학습 도우미: 저장과 되찾기, 설정 고르기."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import colab_qwen as cq  # noqa: E402


class KeeperTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.drive, self.out = self.base / "drive", self.base / "run"

    def write(self, text: str, n: int) -> None:
        (self.out / "best").mkdir(parents=True, exist_ok=True)
        for name in ("resume.pt", "train_log.json", "best/adapter_model.safetensors"):
            (self.out / name).write_text(text, encoding="utf-8")
        os.utime(self.out / "resume.pt", ns=(n, n))

    def fresh(self) -> cq.Keeper:
        """코랩이 끊긴 뒤 새 컴퓨터에서 시작한 것과 같다."""
        self.out = self.base / f"new{len(list(self.base.iterdir()))}"
        return cq.Keeper(self.drive, self.out)

    def test_newest_copy_comes_back(self) -> None:
        keeper = cq.Keeper(self.drive, self.out)
        for n, text in enumerate(("하나", "둘", "셋"), 1):
            self.write(text, n)
            self.assertTrue(keeper.save())
        self.assertIsNone(keeper.save())  # 바뀐 것이 없으면 적지 않는다
        self.assertEqual({p.name for p in self.drive.iterdir()}, {"a", "b"})
        self.assertIn("드라이브", self.fresh().restore())
        for name in ("resume.pt", "train_log.json", "best/adapter_model.safetensors"):
            self.assertEqual((self.out / name).read_text(encoding="utf-8"), "셋")

    def test_broken_copy_falls_back_to_the_other(self) -> None:
        keeper = cq.Keeper(self.drive, self.out)
        self.write("하나", 1)
        keeper.save()
        self.write("둘", 2)
        slot = keeper.save()
        (self.drive / slot / "resume.pt").write_text("반만", encoding="utf-8")
        self.fresh().restore()
        self.assertEqual((self.out / "resume.pt").read_text(encoding="utf-8"), "하나")

    def test_cut_while_saving_keeps_the_older_copy(self) -> None:
        keeper = cq.Keeper(self.drive, self.out)
        for n, text in enumerate(("하나", "둘"), 1):
            self.write(text, n)
            keeper.save()
        self.write("셋", 3)
        with mock.patch.object(cq, "copy_over", side_effect=OSError("끊김")):
            keeper.try_save()
        self.fresh().restore()
        self.assertEqual((self.out / "resume.pt").read_text(encoding="utf-8"), "둘")

    def test_nothing_saved(self) -> None:
        self.assertIsNone(cq.Keeper(self.drive, self.out).restore())


class DataCheckTests(unittest.TestCase):
    def test_data_must_match_the_record_made_with_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cq, "DATA", Path(tmp)):
            with self.assertRaises(SystemExit):  # 아직 만들지 않았다
                cq.check_data()
            files = {}
            for name in ("train", "val"):
                (Path(tmp) / f"{name}.jsonl").write_text(f"{name}\n", encoding="utf-8")
                files[name] = {"sha256": cq.sha256(Path(tmp) / f"{name}.jsonl")}
            (Path(tmp) / "manifest.json").write_text(json.dumps({"files": files}), encoding="utf-8")
            cq.check_data()
            (Path(tmp) / "val.jsonl").write_text("바뀜\n", encoding="utf-8")
            with self.assertRaises(SystemExit):
                cq.check_data()


class StepTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.drive = self.base / "drive"
        data, runs = self.base / "data", self.base / "runs"
        data.mkdir()
        (data / "train.jsonl").write_text("{}\n" * 17, encoding="utf-8")
        for p in (mock.patch.object(cq, "DATA", data), mock.patch.object(cq, "RUNS", runs), mock.patch.object(cq, "check_data"), mock.patch.object(cq, "drop_fast"), mock.patch.object(cq, "add_fast")):
            p.start()
            self.addCleanup(p.stop)
        self.runs = runs

    def fake(self, results: dict[int, list[float] | None], slow: dict[int, list[float] | None] | None = None):
        def run(step: str, _flag: str, bits: int) -> int:
            losses = (slow or results)[bits] if cq.drop_fast.called else results[bits]
            if losses is None:
                return 1
            (self.runs / "qwen4b_try").mkdir(parents=True, exist_ok=True)
            (self.runs / "qwen4b_try/train_log.json").write_text(json.dumps({"losses": losses, "accum": 8, "sec_per_step": 36, "device": ["T4"]}))
            return 0
        return mock.patch.object(cq, "run_qwen", side_effect=run)

    def picked(self) -> dict:
        return json.loads((self.drive / "setting.json").read_text(encoding="utf-8"))

    def test_first_setting_that_learns_is_kept(self) -> None:
        with self.fake({16: [1.0] * 5 + [0.5] * 5, 4: None}) as run:
            self.assertEqual(cq.trial(self.drive), 0)
            self.assertEqual((self.picked()["bits"], self.picked()["hours"]), (16, 0.1))
            cq.trial(self.drive)
            self.assertEqual(run.call_count, 1)  # 다음 접속에서는 다시 고르지 않는다

    def test_overflow_or_out_of_memory_moves_to_four_bits(self) -> None:
        for bad in ([float("nan")] * 10, None):
            with self.subTest(bad=bad), self.fake({16: bad, 4: [1.0] * 5 + [0.5] * 5}):
                (self.drive / "setting.json").unlink(missing_ok=True)
                self.assertEqual(cq.trial(self.drive), 0)
                self.assertEqual(self.picked()["bits"], 4)

    def test_fast_package_is_dropped_when_it_does_not_work(self) -> None:
        with self.fake({16: None, 4: None}, slow={16: None, 4: [1.0] * 5 + [0.5] * 5}):
            self.assertEqual(cq.trial(self.drive), 0)
        self.assertEqual((self.picked()["bits"], self.picked()["fast"]), (4, False))
        cq.drop_fast.assert_called_once()

    def test_fast_package_comes_back_on_the_next_try(self) -> None:
        with self.fake({16: [1.0] * 5 + [0.5] * 5}):
            cq.trial(self.drive)
        cq.add_fast.assert_called_once()

    def test_neither_works(self) -> None:
        with self.fake({16: None, 4: [0.5] * 5 + [1.0] * 5}):
            self.assertEqual(cq.trial(self.drive), 1)
        self.assertFalse((self.drive / "setting.json").exists())

    def test_pack_refuses_unfinished_training(self) -> None:
        out = self.runs / "qwen4b_v1"
        (out / "best").mkdir(parents=True)
        (out / "best/adapter_model.safetensors").write_text("x")
        self.drive.mkdir()
        (out / "train_log.json").write_text(json.dumps({"losses": [1], "total_steps": 2}))
        with self.assertRaises(SystemExit):
            cq.pack(self.drive)
        (out / "train_log.json").write_text(json.dumps({"losses": [1, 1], "total_steps": 2}))
        cq.pack(self.drive)
        with zipfile.ZipFile(self.drive / "qwen4b_v7_result.zip") as z:
            self.assertEqual(set(z.namelist()), {"train_log.json", "best/adapter_model.safetensors"})


if __name__ == "__main__":
    unittest.main()
