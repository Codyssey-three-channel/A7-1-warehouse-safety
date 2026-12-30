"""학습 사진 모두 받기: 필요한 폴더만 풀기, 깨진 사진 다시 풀기, 합치기."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import get_all_photos as g  # noqa: E402

NAMES = "names: [person, cardboard_box, wood_crate, fire_extinguisher, jerrycan, hand_cart]\n"


def photo_folder(name: str, splits: dict[str, int]) -> dict[str, bytes]:
    out, lines = {f"{name}/data.yaml": NAMES.encode()}, []
    for split, n in splits.items():
        for i in range(n):
            data = f"{name} {split} {i}".encode()
            out[f"{name}/{split}/images/{split}{i}.jpg"] = data
            out[f"{name}/{split}/labels/{split}{i}.txt"] = b"4 .5 .5 .1 .1\n"
            lines.append(json.dumps({"split": split, "file": f"{split}{i}.jpg", "sha256": hashlib.sha256(data).hexdigest()}))
    out[f"{name}/photos.jsonl"] = ("\n".join(lines) + "\n").encode()
    return out


class AllPhotosTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.disk = Path(tmp.name).resolve() / "외장 SSD"
        (self.disk / "downloads").mkdir(parents=True)
        home = mock.patch.object(g.Path, "home", return_value=Path(tmp.name) / "home")
        home.start()
        self.addCleanup(home.stop)
        self.models = {
            **photo_folder("photos-a", {"train": 2, "val": 1}),
            **photo_folder("synthetic-crate-train-1", {"train": 1}),
            **photo_folder("synthetic-crate-eval-1", {"synthetic_eval": 2}),
            **photo_folder("synthetic-jerrycan-pilot-1", {"train": 1}),
            "yolo/model.pt": b"w", f"{g.SORDI}/README.md": b"x",
        }
        self.zip(g.MODELS_ZIP, {f"A7-1-models-main/{k}": v for k, v in self.models.items()})
        self.zip(g.SORDI_ZIP, photo_folder(g.SORDI, {"train": 1}))

    def zip(self, name: str, files: dict[str, bytes]) -> None:
        with zipfile.ZipFile(self.disk / "downloads" / name, "w") as z:
            for path, data in files.items():
                z.writestr(path, data)

    def warehouse(self) -> Path:
        root, lines = self.disk / "filtered_dataset", []
        for split, n in (("train", 8), ("val", 2)):
            lines += [json.dumps({"sample_id": f"{split}{i}", "split": split, "source_path": "x/a.jpg"}) for i in range(n)]
        root.mkdir()
        (root / "manifest_records.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        g.aihub_disk.write_yaml(root)
        return root

    def test_only_photo_folders_are_unpacked(self) -> None:
        names = [f.name for f in g.team_photos(self.disk)]
        self.assertEqual(sorted(names), ["photos-a", "synthetic-crate-eval-1", "synthetic-crate-train-1", g.SORDI])
        self.assertFalse((self.disk / "team_photos/yolo").exists())

    def test_broken_photo_is_unpacked_again(self) -> None:
        g.team_photos(self.disk)
        broken = self.disk / "team_photos/photos-a/train/images/train0.jpg"
        broken.write_bytes(b"x")
        with contextlib.redirect_stdout(io.StringIO()):
            g.team_photos(self.disk)
        self.assertEqual(broken.read_bytes(), b"photos-a train 0")

    def test_folder_already_unpacked_by_the_browser_works(self) -> None:
        zipped = self.disk / "downloads" / g.MODELS_ZIP
        with zipfile.ZipFile(zipped) as z:
            z.extractall(self.disk / "downloads")
        zipped.unlink()
        self.assertIn("photos-a", [f.name for f in g.team_photos(self.disk)])

    def test_path_outside_the_folder_is_refused(self) -> None:
        self.zip(g.MODELS_ZIP, {"top/photos-a/../../../x.txt": b"x"})
        with self.assertRaises(SystemExit):
            g.team_photos(self.disk)

    def test_merge_leaves_evaluation_photos_out_and_can_run_again(self) -> None:
        folders, root = g.team_photos(self.disk), self.warehouse()
        for _ in range(2):
            with contextlib.redirect_stdout(io.StringIO()):
                g.merge(self.disk, root, folders, repeat=3)
        train = (self.disk / "all_photos/train.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(train), 8 + 2 * 3 + 2)
        self.assertFalse([x for x in train if "-eval-" in x])
        self.assertEqual(len((self.disk / "all_photos/val.txt").read_text(encoding="utf-8").splitlines()), 2)

    def with_split_dataset(self) -> None:
        whole = io.BytesIO()
        with zipfile.ZipFile(whole, "w") as z:
            for i in range(3):
                z.writestr(f"dataset/images/train/{i}.jpg", b"p" * 50)
        data, parts = whole.getvalue(), {}
        for i in range(3):
            parts[f"datasets/made-3class/dataset.zip.part{i:02}"] = data[i * len(data) // 3:(i + 1) * len(data) // 3]
        self.zip(g.MODELS_ZIP, {f"A7-1-models-main/{k}": v for k, v in {**self.models, **parts}.items()})

    def extras(self, adds: dict[str, str], **more) -> dict[str, int]:
        with contextlib.redirect_stdout(io.StringIO()):
            return g.extra_photos(self.disk, adds, scene04=False, **more)

    def test_split_dataset_and_own_photos_are_kept_out_of_training(self) -> None:
        self.with_split_dataset()
        own = self.disk.parent / "내 사진"
        own.mkdir()
        for name in ("a.JPG", "b.heic", "._a.JPG"):
            (own / name).write_bytes(b"x")
        self.assertEqual(self.extras({"mine": str(own)}), {"made-3class": 3, "mine": 2})
        self.assertFalse(list((self.disk / "extra_photos").glob("*.part")))
        names = [f.name for f in g.team_photos(self.disk)]
        self.assertFalse({"made-3class", "mine"} & set(names))
        self.assertEqual(self.extras({}), {"made-3class": 3, "mine": 2})  # 다시 해도 그대로다

    def test_dataset_added_to_the_repository_later_comes_with_refresh(self) -> None:
        self.assertEqual(self.extras({}), {})
        self.with_split_dataset()
        self.assertEqual(self.extras({}), {})
        self.assertEqual(self.extras({}, refresh=True), {"made-3class": 3})

    def test_split_dataset_in_a_folder_opened_by_the_browser(self) -> None:
        self.with_split_dataset()
        zipped = self.disk / "downloads" / g.MODELS_ZIP
        with zipfile.ZipFile(zipped) as z:
            z.extractall(self.disk / "downloads")
        zipped.unlink()
        self.assertEqual(self.extras({}), {"made-3class": 3})

    def test_kaggle_dataset_is_unpacked_and_the_zip_is_removed(self) -> None:
        self.zip("some-photos.zip", {"train/a.jpg": b"x", "train/a.txt": b"0"})
        self.assertEqual(self.extras({"roboflow": "kaggle:someone/some-photos"}), {"roboflow": 1})
        self.assertFalse((self.disk / "downloads/some-photos.zip").exists())

    def roboflow(self, answers, key="k-secret") -> list[str]:
        def curl(cmd, **kw):  # 링크를 받는 curl 흉내
            self.assertNotIn(key, " ".join(cmd))
            with zipfile.ZipFile(cmd[cmd.index("-o") + 1], "w") as z:
                z.writestr("train/images/a.jpg", b"x")
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.dict(g.os.environ, {"ROBOFLOW_API_KEY": key}), \
                mock.patch.object(g, "ROBOFLOW", {"roboflow-a": "w/a", "roboflow-b": "w/b"}), \
                mock.patch.object(g, "roboflow_api", side_effect=answers), mock.patch.object(g.subprocess, "run", side_effect=curl), \
                mock.patch.object(g.time, "sleep"):
            return g.roboflow_photos(self.disk / "extra_photos", self.disk / "downloads")

    def test_roboflow_takes_the_newest_version_and_one_failure_does_not_stop_the_rest(self) -> None:
        asked = []

        def answers(path, key):
            asked.append(path)
            if path == "w/a":
                raise OSError("없는 자료")
            if path == "w/b":
                return {"versions": [{"id": "w/b/9"}, {"id": "w/b/10"}]}
            return {"progress": 0.5} if len(asked) < 4 else {"export": {"link": "https://x/y"}}

        missed = self.roboflow(answers)
        self.assertEqual(asked, ["w/a", "w/b", "w/b/10/yolov8", "w/b/10/yolov8"])
        self.assertEqual(len(missed), 1)
        self.assertIn("roboflow-a", missed[0])
        self.assertIn("판: 10", (self.disk / "extra_photos/roboflow-b/SOURCE.txt").read_text(encoding="utf-8"))
        self.assertEqual(list((self.disk / "downloads").glob("roboflow*")), [])

    def test_roboflow_key_is_not_on_the_command_line_or_in_errors(self) -> None:
        reply = mock.Mock(stdout='{"error": {"message": "bad key k-secret"}}', stderr="")
        with mock.patch.object(g.subprocess, "run", return_value=reply) as run, self.assertRaises(OSError) as e:
            g.roboflow_api("w/a", "k-secret")
        self.assertNotIn("k-secret", " ".join(run.call_args.args[0]) + str(e.exception))

    def test_device_code_login_is_asked_only_when_not_logged_in(self) -> None:
        for logged_in, readable, asks, ready in ((True, True, 0, True), (True, False, 0, False), (False, False, 1, True)):
            state, logins = {"readable": readable}, []

            def gh(cmd, **kw):
                if cmd[:3] == ["gh", "auth", "login"]:
                    self.assertIn("--web", cmd)
                    self.assertNotIn("capture_output", kw)  # 코드가 화면에 보여야 한다
                    logins.append(cmd)
                    state["readable"] = True
                    return mock.Mock(returncode=0)
                return mock.Mock(returncode=0 if (logged_in if cmd[1] == "auth" else state["readable"]) else 1)

            with self.subTest(logged_in=logged_in, readable=readable), contextlib.redirect_stdout(io.StringIO()), \
                    mock.patch.object(g.shutil, "which", return_value="gh"), mock.patch.object(g.subprocess, "run", side_effect=gh):
                self.assertEqual(g.gh_ready(), ready)
                self.assertEqual(len(logins), asks)

    def test_extra_zip_with_a_path_outside_is_refused(self) -> None:
        self.zip("bad.zip", {"../x.jpg": b"x"})
        with self.assertRaises(SystemExit):
            self.extras({"bad": str(self.disk / "downloads/bad.zip")})
        self.assertFalse((self.disk / "extra_photos/bad").exists())

    def test_selection_zip_is_kept_on_the_disk(self) -> None:
        kit = self.disk / "kit.zip"
        with zipfile.ZipFile(kit, "w") as z:
            z.writestr("kit/dataset/integrity.json", "{}")
            z.writestr("kit/dataset/train/labels/a.txt", "")
            z.writestr("kit/other.txt", "x")
        folder = g.selection_folder(kit, self.disk)
        self.assertTrue((folder / "train/labels/a.txt").is_file())
        self.assertEqual(g.selection_folder(None, self.disk), folder)


if __name__ == "__main__":
    unittest.main()
