from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import virtual_nvr as nvr


def run(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = nvr.main(list(args))
    return code, out.getvalue()


class VirtualNvrTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.photos = self.dir / "photos" / "val" / "images"
        self.photos.mkdir(parents=True)

    def add(self, *names: str) -> None:
        for name in names:
            (self.photos / name).write_bytes(b"x")

    def test_photos_are_in_shot_order_and_other_clips_are_left_out(self) -> None:
        scene = {"clip": "A_001", "from_frame": 5}
        self.add("A_001_0010.jpg", "A_001_0007.JPG", "A_001_0004.jpg", "A_0010_0008.jpg", "A_002_0008.jpg", "A_001_0008.txt")
        self.assertEqual([p.name for p in nvr.find_photos(self.dir, scene)], ["A_001_0007.JPG", "A_001_0010.jpg"])

    def test_collect_copies_only_needed_photos(self) -> None:
        clip = nvr.SCENES[1]["clip"]
        self.add(f"{clip}_0001.jpg", f"{clip}_0002.jpg", "other_0001.jpg")
        code, out = run("--photos", str(self.dir / "photos"), "--collect", str(self.dir / "out"))
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(p.name for p in (self.dir / "out").iterdir()), [f"{clip}_0001.jpg", f"{clip}_0002.jpg"])
        self.assertIn(nvr.SCENES[0]["clip"], out)  # 없는 촬영분의 이름을 알려 준다

    def test_no_photos_explains_what_is_missing(self) -> None:
        code, out = run("--photos", str(self.dir))
        self.assertEqual(code, 1)
        self.assertIn("docs/virtual_cctv.md", out)

    def test_only_picks_videos_by_the_start_of_their_name(self) -> None:
        for s in nvr.VIDEO_SCENES:
            if s["channel"] != "uc01-2":
                (self.dir / s["video"]).write_bytes(b"x")
        self.assertEqual(sorted(nvr.find_videos(self.dir, "UC01, 5s-1")), ["5s-1", "uc01-1", "uc01-3"])
        self.assertEqual(len(nvr.find_videos(self.dir, "")), len(nvr.VIDEO_SCENES) - 1)

    def test_no_videos_explains_where_to_look(self) -> None:
        code, out = run("--videos", str(self.dir))
        self.assertEqual(code, 1)
        self.assertIn("docs/eval_videos_3d.md", out)

    def test_video_channels_do_not_clash_with_photo_channels(self) -> None:
        channels = [s["channel"] for s in nvr.SCENES + nvr.VIDEO_SCENES]
        self.assertEqual(len(channels), len(set(channels)))

    def test_video_is_only_served_on_this_computer(self) -> None:
        config = nvr.server_config(8554, 8888)
        self.assertIn("rtspAddress: 127.0.0.1:8554", config)
        self.assertIn("hlsAddress: 127.0.0.1:8888", config)
        for name in ("rtmp", "webrtc", "srt"):
            self.assertIn(f"{name}: no", config)


if __name__ == "__main__":
    unittest.main()
