"""GitHub에 저장본 올리고 되찾기. 폴더를 릴리스처럼 쓰는 가짜 gh로 시험한다."""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "qwen")]
import gh_keeper as k  # noqa: E402

FAKE = """#!{python}
import hashlib, json, os, shutil, sys
from pathlib import Path
root, a = Path(os.environ["FAKE_GH"]), sys.argv[1:]
def fail(text):
    sys.stderr.write(text); sys.exit(1)
if (root / "offline").exists(): fail("connection refused")
if a[:2] == ["release", "create"]:
    (root / a[2]).mkdir()
elif a[:2] == ["release", "upload"]:
    n = root / "next"; i = int(n.read_text()) if n.exists() else 1; n.write_text(str(i + 1))
    f = Path(a[3])
    if (root / "cut").exists() and f.name.endswith("_saved.json"): fail("cut")
    if (root / "cut_score").exists() and f.name.endswith("_score.json"): fail("cut")
    for old in (root / a[2]).glob(f"*@{{f.name}}"):
        if "--clobber" not in a: fail("already exists")
        old.unlink()
    shutil.copyfile(f, root / a[2] / f"{{i}}@{{f.name}}")
elif a[:3] == ["api", "-X", "DELETE"]:
    next(root.glob(f"*/{{a[3].split('/')[-1]}}@*")).unlink()
elif "/releases/tags/" in a[1]:
    d = root / a[1].split("/")[-1]
    if not d.is_dir(): fail("gh: Not Found (HTTP 404)")
    print(json.dumps({{"assets": [{{"id": int(p.name.split("@")[0]), "name": p.name.split("@")[1], "size": p.stat().st_size, "digest": "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest()}} for p in d.iterdir()]}}))
elif "/releases/assets/" in a[1]:
    sys.stdout.buffer.write(next(root.glob(f"*/{{a[1].split('/')[-1]}}@*")).read_bytes())
else:
    print(json.dumps({{"private": not (root / "public").exists(), "permissions": {{"push": True}}}}))
"""


def install_fake(folder: Path) -> dict[str, str]:
    (folder / "bin").mkdir(parents=True)
    (folder / "gh").mkdir()
    program = folder / "bin/gh"
    program.write_text(FAKE.format(python=sys.executable), encoding="utf-8")
    program.chmod(0o755)
    return {"PATH": f"{folder / 'bin'}{os.pathsep}{os.environ['PATH']}", "FAKE_GH": str(folder / "gh")}


@unittest.skipIf(os.name == "nt", "가짜 gh는 리눅스와 맥에서만 돈다")
class KeeperTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        for patch in (mock.patch.dict(os.environ, install_fake(self.tmp)), mock.patch.object(k.time, "sleep"), contextlib.redirect_stdout(io.StringIO())):
            patch.__enter__()
            self.addCleanup(patch.__exit__, None, None, None)
        self.remote = self.tmp / "gh"

    def keeper(self, name: str) -> k.GhKeeper:
        return k.GhKeeper("t", "제목", "설명", self.tmp / name, "run/last", ["run/last", "run/best/*"])

    def write(self, name: str, text: str) -> None:
        for file in ("run/last", "run/best/model"):
            path = self.tmp / name / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            os.utime(path, (1, 1))

    def names(self) -> list[str]:
        return sorted(p.name.split("@")[1] for p in (self.remote / "t").iterdir())

    def test_another_computer_continues_from_the_newest(self) -> None:
        first = self.keeper("a")
        for text in ("1", "2", "3"):
            self.write("a", text)
            first.save()
        self.assertIsNone(first.save())  # 바뀐 것이 없으면 올리지 않는다
        self.assertEqual({n[:5] for n in self.names()}, {"00002", "00003"})
        self.assertIn("3번", self.keeper("b").restore())
        self.assertEqual((self.tmp / "b/run/best/model").read_text(), "3")

    def test_scored_models_are_never_deleted(self) -> None:
        keeper = k.GhKeeper("t", "제목", "설명", self.tmp / "a", "run/last", ["run/last"], steps="run/steps")
        for step in ("00200", "00399", "00600"):
            folder = self.tmp / f"a/run/steps/{step}"
            folder.mkdir(parents=True)
            (folder / "adapter_model.safetensors").write_text(step, encoding="utf-8")
            if step == "00399":
                keeper.try_save()  # 점수를 아직 적지 않은 폴더는 올리지 않는다
                self.assertFalse([n for n in self.names() if "00399" in n])
            (folder / "score.json").write_text("{}", encoding="utf-8")
            self.write("a", step)
            self.assertTrue(keeper.try_save())
        steps = [n for n in self.names() if n.startswith("step")]
        self.assertEqual(steps, [f"step{s}_{f}" for s in ("00200", "00399", "00600") for f in ("adapter_model.safetensors", "score.json")])
        self.assertEqual({n[:5] for n in self.names() if not n.startswith("step")}, {"00002", "00003"})
        self.assertIn("3번", self.keeper("b").restore())  # 되찾을 때 섞이지 않는다

    def test_scored_model_cut_in_the_middle_is_sent_again(self) -> None:
        keeper = k.GhKeeper("t", "제목", "설명", self.tmp / "a", "run/last", ["run/last"], steps="run/steps")
        folder = self.tmp / "a/run/steps/00200"
        folder.mkdir(parents=True)
        for name in ("adapter_model.safetensors", "score.json"):
            (folder / name).write_text(name, encoding="utf-8")
        (self.remote / "cut_score").touch()
        self.assertFalse(keeper.try_save())
        (self.remote / "cut_score").unlink()
        self.assertTrue(keeper.try_save())
        self.assertEqual(self.names(), ["step00200_adapter_model.safetensors", "step00200_score.json"])

    def test_upload_cut_in_the_middle_is_not_used(self) -> None:
        self.write("a", "1")
        first = self.keeper("a")
        first.save()
        self.write("a", "2")
        (self.remote / "cut").touch()
        self.assertFalse(first.try_save())
        (self.remote / "cut").unlink()
        self.assertIn("1번", self.keeper("b").restore())
        self.assertTrue(first.try_save())
        self.assertIn("3번", self.keeper("c").restore())
        self.assertEqual({n[:5] for n in self.names()}, {"00001", "00003"})  # 반쯤 올라간 2번은 지운다

    def test_broken_set_falls_back_and_all_broken_stops(self) -> None:
        first = self.keeper("a")
        for text in ("1", "2"):
            self.write("a", text)
            first.save()
        for number, expect in (("00002", "1번"), ("00001", None)):
            next((self.remote / "t").glob(f"*@{number}_run__last")).write_text("x")
            if expect:
                self.assertIn(expect, self.keeper("b").restore())
            else:
                with self.assertRaises(SystemExit):
                    self.keeper("c").restore()

    def test_nothing_saved_and_public_repository(self) -> None:
        self.assertIsNone(self.keeper("a").restore())
        k.check_gh()
        (self.remote / "public").touch()
        with self.assertRaises(SystemExit):
            k.check_gh()

    def test_offline_does_not_look_like_a_fresh_start(self) -> None:
        (self.remote / "offline").touch()
        with self.assertRaises(RuntimeError):
            self.keeper("a").restore()

    def test_same_computer_uses_whichever_learned_more(self) -> None:
        def keeper(name: str, steps: int) -> k.GhKeeper:
            self.write(name, f"{name}{steps}")
            log = self.tmp / name / "run/train_log.json"
            log.write_text(json.dumps({"losses": [0.0] * steps}), encoding="utf-8")
            os.utime(log, (1, 1))
            return k.GhKeeper("t", "제목", "설명", self.tmp / name, "run/last", ["run/last", "run/train_log.json"])

        keeper("a", 240).save()
        self.assertIn("1번", keeper("behind", 100).restore())
        self.assertEqual((self.tmp / "behind/run/last").read_text(), "a240")
        self.assertEqual(keeper("ahead", 260).restore(), "이 컴퓨터")
        self.assertEqual((self.tmp / "ahead/run/last").read_text(), "ahead260")
        behind = keeper("offline", 100)
        (self.remote / "offline").touch()
        self.assertEqual(behind.restore(), "이 컴퓨터")

    def test_last_state_is_uploaded_when_training_ends(self) -> None:
        self.write("a", "1")
        self.assertEqual(self.keeper("a").run([sys.executable, "-c", "raise SystemExit(7)"], self.tmp), 7)
        self.assertIn("00001_saved.json", self.names())


class SameSetupTests(unittest.TestCase):
    def test_folder_and_dtype_may_change_but_data_may_not(self) -> None:
        from train_qwen_lora import same_setup

        old = {"model": "C:\\A7\\models\\Qwen3.5-4B", "dtype": "torch.bfloat16", "bits": 8, "data_sha256": {"train": "a"}}
        self.assertTrue(same_setup(old, old | {"model": "/content/a7/models/Qwen3.5-4B", "dtype": "torch.float16"}))
        self.assertFalse(same_setup(old, old | {"data_sha256": {"train": "b"}}))
        self.assertFalse(same_setup(old, old | {"bits": 16}))
        self.assertFalse(same_setup(old, old | {"start_sha256": "a"}))  # 다른 모델에서 시작한 저장본과 섞이지 않는다
        self.assertFalse(same_setup(old, old | {"model": "/content/Qwen3.5-9B"}))


class QwenTests(unittest.TestCase):
    def test_versions_are_kept_apart(self) -> None:
        for version in ("v7", "v8"):
            with self.subTest(version):
                self.check_version(version)

    def check_version(self, version: str) -> None:
        import gh_train

        import colab_qwen

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(gh_train, "RUNS", Path(tmp)), mock.patch.object(gh_train, "fetch", lambda what, target: target):
            work = Path(tmp) / f"qwen_{version}_work"
            work.mkdir()
            (work / "setting.json").write_text('{"bits": 16, "fast": true}', encoding="utf-8")
            seen = {}

            def run(keeper, command, cwd):
                seen.update(tag=keeper.tag, patterns=keeper.patterns, command=command)
                return 0

            with mock.patch.dict("os.environ"), mock.patch.multiple(colab_qwen, DATA=None, run_qwen=lambda *a: 0, check_data=lambda: None, trial=lambda *a: 0), \
                    mock.patch.object(k.GhKeeper, "run", run), mock.patch.object(k.GhKeeper, "restore", lambda keeper: None), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(gh_train.qwen(10, "v3", version=version), 0)
                self.assertEqual(colab_qwen.DATA.name, f"llm_qwen_{version}")
        self.assertEqual(seen["tag"], f"training-qwen4b-{version}")
        self.assertIn(str(Path(tmp) / f"qwen4b_{version}"), seen["command"])
        self.assertIn("--start", seen["command"])  # v3에서 이어 가르친다
        self.assertFalse([p for p in seen["patterns"] if version not in p])
        with self.assertRaises(SystemExit):
            gh_train.qwen(10, "v3", version="v6")


class YoloTests(unittest.TestCase):
    def test_saved_names_are_plain_letters_and_photos_stay_home(self) -> None:
        """릴리스는 한글 파일 이름을 바꿔 버려 되찾지 못한다. 사진과 zip은 올리지 않는다."""
        import gh_train

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(gh_train, "RUNS", Path(tmp)), mock.patch.object(gh_train, "yolo_pack", lambda base: base / "new_items.zip"):
            base = Path(tmp) / "yolo_new_items"
            for name in ("new_items.zip", "work/photos/a.jpg", "out/saved/last.pt", "out/saved/best.pt", "out/scores.md", "out/yolo26s_new_items_best.pt"):
                (base / name).parent.mkdir(parents=True, exist_ok=True)
                (base / name).write_bytes(b"x")
            seen = {}

            def run(keeper, command, cwd):
                seen["command"], seen["trigger"] = command, keeper.trigger
                seen["files"] = sorted(f.relative_to(base).as_posix() for p in keeper.patterns for f in base.glob(p))
                return 0

            with mock.patch.object(k.GhKeeper, "run", run), mock.patch.object(k.GhKeeper, "restore", lambda keeper: None), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(gh_train.yolo(10, 16, "cuda"), 0)
        self.assertEqual(seen["files"], ["out/saved/best.pt", "out/saved/last.pt", "out/scores.md", "out/yolo26s_new_items_best.pt"])
        self.assertTrue(all(f.isascii() for f in seen["files"]))
        self.assertEqual(seen["trigger"], base / "out/saved/last.pt")
        self.assertIn(str(base / "out"), seen["command"])

    def test_pack_module_is_really_importable(self) -> None:
        """yolo_pack 안의 import는 위 시험에서 가려진다. 새 파이썬에서 실제로 불러 본다."""
        with tempfile.TemporaryDirectory() as tmp:
            done = Path(tmp) / "new_items.zip"
            done.write_bytes(b"x")  # 이미 묶은 것이 있으면 받지 않고 돌아온다
            code = "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import gh_train; print(gh_train.yolo_pack(Path(sys.argv[2]))); print(sys.modules['pack_new_items'].__file__)"
            got = subprocess.run([sys.executable, "-c", code, str(HERE), tmp], cwd=tmp, capture_output=True, text=True)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(got.stdout.split(), [str(done), str(HERE / "colab/pack_new_items.py")])


if __name__ == "__main__":
    unittest.main()
