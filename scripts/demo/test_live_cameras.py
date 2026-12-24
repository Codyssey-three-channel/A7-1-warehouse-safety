from __future__ import annotations

import contextlib
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_cameras as live


def run(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            code = live.main(list(args))
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, out.getvalue()


class LiveCamerasTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        for patch in (mock.patch.object(live.shutil, "which", lambda name: f"/bin/{name}"), mock.patch.object(live, "port_is_open", lambda _: False), mock.patch.object(live, "SHOTS", Path(self._tmp.name))):
            patch.start()
            self.addCleanup(patch.stop)

    def test_webcam_is_opened_the_way_each_system_needs(self) -> None:
        self.assertEqual(live.webcam_input("1", "Darwin")[-1], "1:none")
        self.assertEqual(live.webcam_input("Integrated Camera", "Windows")[-1], "video=Integrated Camera")
        self.assertEqual(live.webcam_input("0", "Linux")[-1], "/dev/video0")
        with self.assertRaises(ValueError):
            live.webcam_input("0", "Windows")

    def test_address_problems_are_explained(self) -> None:
        self.assertIsNone(live.url_problem("rtsp://admin:pw123@192.168.0.7:8554/live"))
        for bad in ("http://192.168.0.7:8080/video", "192.168.0.7:8554", "rtsp://", "rtsp://admin:a#b@192.168.0.7:554/x"):
            self.assertIsNotNone(live.url_problem(bad), bad)

    def test_address_is_never_printed(self) -> None:
        secret = "rtsp://admin:topsecret@127.0.0.1:1/x"
        with mock.patch.object(live.getpass, "getpass", return_value=secret), mock.patch.object(live, "grab", return_value=(False, "영상을 읽지 못했습니다.")) as grab:
            code, out = run("--check", "--phone")
        self.assertEqual((code, grab.call_args.args[0]), (1, secret))
        self.assertIn("핸드폰", out)
        self.assertNotIn("topsecret", out)

    def test_one_camera_cannot_play_two_roles(self) -> None:
        code, out = run("--check", "--imac", "--notebook")
        self.assertEqual(code, 2)
        self.assertIn("노트북에서", out)

    def test_nothing_chosen_or_server_off_is_explained(self) -> None:
        self.assertIn("--phone", run()[1])
        code, out = run("--phone", "--server", "http://127.0.0.1:1")
        self.assertEqual(code, 1)
        self.assertIn("docs/live_cameras.md", out)

    def test_lost_connection_is_noticed(self) -> None:
        db = Path(self._tmp.name) / "o.db"
        self.assertFalse(live.last_shot_failed(db))
        with contextlib.closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("CREATE TABLE edge_outbox (captured_at TEXT, payload_json TEXT)")
            conn.execute("INSERT INTO edge_outbox VALUES ('1', ?)", (json.dumps({"source_resolution": "1x1"}),))
        self.assertFalse(live.last_shot_failed(db))
        with contextlib.closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("INSERT INTO edge_outbox VALUES ('2', ?)", (json.dumps({"is_available": False}),))
        self.assertTrue(live.last_shot_failed(db))


if __name__ == "__main__":
    unittest.main()
