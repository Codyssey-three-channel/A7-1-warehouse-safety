"""저장소 이미지 한 번에 받기: 분류·범위, 로컬 복사, zip 묶음, 원격 zip 풀기, 경로 탈출 차단."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import download_all_images as d  # noqa: E402


def entry(rel: str, data: bytes = b"x") -> d.ImageEntry:
    return d.ImageEntry(rel_path=rel, category=d.category_for(rel), opener=lambda: io.BytesIO(data), size=len(data))


class CategoryAndScopeTests(unittest.TestCase):
    def test_category_by_prefix(self) -> None:
        self.assertEqual(d.category_for("backend/app/demo_frames/a.jpg"), "demo_frames")
        self.assertEqual(d.category_for("backend/app/virtual_refs/a.jpg"), "virtual_refs")
        self.assertEqual(d.category_for("docs/assets/eval_videos/uc01.jpg"), "eval_videos")
        self.assertEqual(d.category_for("docs/assets/screens/scr-01.jpg"), "screens")
        self.assertEqual(d.category_for("docs/assets/glossary_answered.jpg"), "glossary")
        self.assertEqual(d.category_for("data/raw/x/a.jpg"), "local_data")
        self.assertEqual(d.category_for("frontend/src/logo.png"), "other")

    def test_training_scope_excludes_screen_captures(self) -> None:
        entries = [
            entry("backend/app/demo_frames/a.jpg"),
            entry("docs/assets/eval_videos/b.jpg"),
            entry("docs/assets/screens/scr-01.jpg"),
            entry("docs/assets/glossary_unknown.jpg"),
        ]
        cats, allow_local = d.selected_categories(["training"], False)
        got = [e.rel_path for e in d.filter_entries(entries, cats, [], allow_local)]
        self.assertEqual(got, ["backend/app/demo_frames/a.jpg", "docs/assets/eval_videos/b.jpg"])
        cats_all, allow_local = d.selected_categories(["all"], False)
        self.assertEqual(len(d.filter_entries(entries, cats_all, [], allow_local)), 4)

    def test_local_data_needs_the_flag_even_for_all(self) -> None:
        entries = [entry("backend/app/demo_frames/a.jpg"), entry("data/raw/aihub/b.jpg")]
        cats, allow_local = d.selected_categories(["all"], False)
        self.assertEqual([e.category for e in d.filter_entries(entries, cats, [], allow_local)], ["demo_frames"])
        cats, allow_local = d.selected_categories(["all"], True)
        self.assertEqual(len(d.filter_entries(entries, cats, [], allow_local)), 2)

    def test_include_prefix_adds_a_folder(self) -> None:
        entries = [entry("docs/assets/screens/scr-01.jpg"), entry("frontend/src/logo.png")]
        cats, allow_local = d.selected_categories(["training"], False)
        got = d.filter_entries(entries, cats, ["docs/assets/screens"], allow_local)
        self.assertEqual([e.rel_path for e in got], ["docs/assets/screens/scr-01.jpg"])

    def test_bad_scope_is_refused(self) -> None:
        with self.assertRaises(SystemExit):
            d.parse_scopes(["없는범위"])


class LocalCollectTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "repo"
        (self.root / "backend/app/demo_frames").mkdir(parents=True)
        (self.root / "docs/assets/screens").mkdir(parents=True)
        (self.root / "data/raw/aihub").mkdir(parents=True)
        (self.root / ".git").mkdir()
        (self.root / "backend/app/demo_frames/a.jpg").write_bytes(b"demo-a")
        (self.root / "docs/assets/screens/scr-01.jpg").write_bytes(b"screen")
        (self.root / "backend/app/demo_frames/notes.txt").write_text("사진 아님", encoding="utf-8")
        (self.root / "data/raw/aihub/big.jpg").write_bytes(b"aihub")

    def test_walk_fallback_collects_only_images(self) -> None:
        # .git 폴더만 있고 git 저장소는 아니라서 걷기 방식이어야 한다.
        found = d.collect_local(self.root, tracked_only=False, include_local_data=False, exclude=None)
        rels = [e.rel_path for e in found]
        self.assertIn("backend/app/demo_frames/a.jpg", rels)
        self.assertIn("docs/assets/screens/scr-01.jpg", rels)
        self.assertNotIn("backend/app/demo_frames/notes.txt", rels)
        self.assertNotIn("data/raw/aihub/big.jpg", rels)  # data/는 기본 제외

    def test_local_data_flag_adds_data_folder(self) -> None:
        found = d.collect_local(self.root, tracked_only=False, include_local_data=True, exclude=None)
        by_rel = {e.rel_path: e.category for e in found}
        self.assertEqual(by_rel.get("data/raw/aihub/big.jpg"), "local_data")

    def test_output_folder_is_not_collected_again(self) -> None:
        out = self.root / "downloaded_images"
        (out / "backend/app/demo_frames").mkdir(parents=True)
        (out / "backend/app/demo_frames/a.jpg").write_bytes("사본".encode())
        found = d.collect_local(self.root, tracked_only=False, include_local_data=False, exclude=out)
        a_entries = [e for e in found if e.rel_path.endswith("demo_frames/a.jpg")]
        self.assertEqual(len(a_entries), 1)
        with a_entries[0].opener() as f:
            self.assertEqual(f.read(), b"demo-a")


class WriteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def test_copy_preserves_paths_and_writes_manifest_hashes(self) -> None:
        out = self.base / "downloaded_images"
        entries = [entry("backend/app/demo_frames/a.jpg", b"aaa"), entry("docs/assets/screens/scr-01.jpg", b"bbb")]
        d.write_entries(entries, output=out, zip_path=None, force=False, source_meta={"mode": "local"}, scopes=["all"])
        self.assertEqual((out / "backend/app/demo_frames/a.jpg").read_bytes(), b"aaa")
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["image_count"], 2)
        self.assertEqual(manifest["groups"]["demo_frames"], {"count": 1, "bytes": 3})
        got = {f["path"]: f["sha256"] for f in manifest["files"]}
        self.assertEqual(got["backend/app/demo_frames/a.jpg"], hashlib.sha256(b"aaa").hexdigest())

    def test_rerun_skips_unchanged_and_restores_changed_output(self) -> None:
        out = self.base / "downloaded_images"
        d.write_entries([entry("a/b.jpg", b"good")], output=out, zip_path=None, force=False, source_meta={}, scopes=["all"])
        (out / "a/b.jpg").write_bytes(b"broken!")
        d.write_entries([entry("a/b.jpg", b"good")], output=out, zip_path=None, force=False, source_meta={}, scopes=["all"])
        self.assertEqual((out / "a/b.jpg").read_bytes(), b"good")  # 깨진 사본은 원본으로 되돌아온다
        manifest = d.write_entries([entry("a/b.jpg", b"good")], output=out, zip_path=None, force=False, source_meta={}, scopes=["all"])
        self.assertEqual(manifest["skipped_unchanged"], 1)  # 같은 파일은 건너뛴다

    def test_zip_only_bundle_contains_manifest(self) -> None:
        target = self.base / "training_images.zip"
        d.write_entries([entry("backend/app/demo_frames/a.jpg", b"aaa")], output=None, zip_path=target, force=False, source_meta={}, scopes=["all"])
        with zipfile.ZipFile(target) as z:
            self.assertEqual(z.read("backend/app/demo_frames/a.jpg"), b"aaa")
            manifest = json.loads(z.read("manifest.json"))
        self.assertEqual(manifest["image_count"], 1)

    def test_main_local_copy_end_to_end(self) -> None:
        root = self.base / "repo"
        (root / "backend/app/demo_frames").mkdir(parents=True)
        (root / "backend/app/demo_frames/a.jpg").write_bytes(b"real")
        out = self.base / "downloaded_images"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = d.main(["--source", "local", "--root", str(root), "--output", str(out), "--quiet"])
        self.assertEqual(rc, 0)
        self.assertEqual((out / "backend/app/demo_frames/a.jpg").read_bytes(), b"real")
        self.assertIn("이미지 1장", buf.getvalue())

    def test_main_refuses_existing_zip_without_force(self) -> None:
        target = self.base / "training_images.zip"
        target.write_bytes(b"old")
        rc = d.main(["--source", "local", "--root", str(self.base), "--zip", str(target), "--no-output"])
        self.assertEqual(rc, 2)
        self.assertEqual(target.read_bytes(), b"old")


class RemoteZipTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.zip_path = Path(self.tmp.name) / "repo-main.zip"
        with zipfile.ZipFile(self.zip_path, "w") as z:
            z.writestr("A7-1-warehouse-safety-main/backend/app/demo_frames/a.jpg", b"aaa")
            z.writestr("A7-1-warehouse-safety-main/docs/assets/eval_videos/thumb.jpg", b"thumb")
            z.writestr("A7-1-warehouse-safety-main/docs/assets/eval_videos/movie.mp4", b"movie")
            z.writestr("A7-1-warehouse-safety-main/README.md", "# 문서".encode())

    def test_archive_strips_top_folder_and_keeps_only_images(self) -> None:
        entries = d._entries_from_zip(self.zip_path)
        self.assertEqual(
            [e.rel_path for e in entries],
            ["backend/app/demo_frames/a.jpg", "docs/assets/eval_videos/thumb.jpg"],
        )
        with entries[0].opener() as f:
            self.assertEqual(f.read(), b"aaa")

    def test_zip_slip_path_is_refused(self) -> None:
        evil = Path(self.tmp.name) / "evil.zip"
        with zipfile.ZipFile(evil, "w") as z:
            z.writestr("repo-main/../outside.jpg", b"x")
            z.writestr("repo-main/ok.jpg", b"y")
        with self.assertRaises(ValueError):
            d._entries_from_zip(evil)

    def test_safe_rel_path_rejects_escape(self) -> None:
        for bad in ("../a.jpg", "/abs/a.jpg", "a\\b.jpg", "C:/a.jpg"):
            with self.assertRaises(ValueError):
                d.safe_rel_path(bad)


class RemoteRetryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def test_write_failure_falls_back_to_next_method(self) -> None:
        def blocked() -> io.BytesIO:
            raise urllib.error.URLError("raw 호스트 차단")

        bad = d.ImageEntry(rel_path="backend/app/demo_frames/a.jpg", category="demo_frames", opener=blocked, size=1)
        good = entry("backend/app/demo_frames/a.jpg", b"good")
        calls: list[str] = []

        def fake_collect(repo: str, ref: str, method: str, timeout: int):
            calls.append(method)
            if method == "api":
                return [bad], (lambda: None), "api"
            return [good], (lambda: None), "gh"

        out = self.base / "out"
        original = d.collect_remote
        d.collect_remote = fake_collect  # type: ignore[assignment]
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = d.main(["--repo", "owner/repo", "--output", str(out), "--quiet"])
        finally:
            d.collect_remote = original  # type: ignore[assignment]
        self.assertEqual(rc, 0)
        self.assertEqual(calls, ["api", "gh"])
        self.assertEqual((out / "backend/app/demo_frames/a.jpg").read_bytes(), b"good")
        self.assertEqual([p for p in out.rglob("*.part")], [])

    def test_mid_stream_failure_leaves_no_part_file(self) -> None:
        class Broken(io.BytesIO):
            def __init__(self) -> None:
                super().__init__(b"first-chunk")
                self.calls = 0

            def read(self, size: int = -1) -> bytes:  # type: ignore[override]
                self.calls += 1
                if self.calls > 1:
                    raise urllib.error.URLError("끊김")
                return super().read(size)

        bad = d.ImageEntry(rel_path="a/b.jpg", category="other", opener=lambda: Broken(), size=11)
        out = self.base / "out"
        with self.assertRaises(urllib.error.URLError):
            d.write_entries([bad], output=out, zip_path=None, force=False, source_meta={}, scopes=["all"])
        self.assertEqual([p for p in out.rglob("*") if p.is_file()], [])


class RealRepoSmokeTests(unittest.TestCase):
    def test_current_repo_images_are_classified(self) -> None:
        root = Path(__file__).resolve().parents[2]
        if not (root / "backend/app/demo_frames").is_dir():
            self.skipTest("저장소가 아니다")
        entries = d.collect_local(root, tracked_only=True, include_local_data=False, exclude=None)
        by_cat = {}
        for e in entries:
            by_cat[e.category] = by_cat.get(e.category, 0) + 1
        # 2026-12-30 기준: demo_frames 14 + virtual_refs 7 + eval_videos 17 + glossary 2 + screens 13 = 53.
        # 사진이 늘면 이 숫자와 아래 합계를 함께 고친다.
        self.assertEqual(by_cat, {"demo_frames": 14, "virtual_refs": 7, "eval_videos": 17, "glossary": 2, "screens": 13})
        self.assertEqual(len(entries), 53)


if __name__ == "__main__":
    unittest.main()
