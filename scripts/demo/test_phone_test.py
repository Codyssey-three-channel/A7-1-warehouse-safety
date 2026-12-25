from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import phone_test as p


class PhoneTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "t.db"
        with sqlite3.connect(self.db) as c:
            c.executescript("""
                CREATE TABLE inspections(camera_id, captured_at, is_available);
                CREATE TABLE zones(id, camera_id);
                CREATE TABLE events(id, zone_id, opened_at, alert_level, title);
                CREATE TABLE notification_deliveries(event_id, channel, status, error_message, sent_at);
                INSERT INTO zones VALUES ('z1','live-phone'),('z2','live-imac');
                INSERT INTO inspections VALUES ('live-phone','2026-12-25 01:00:00.000000',1),('live-phone','2026-12-25 01:00:10.000000',1),('live-phone','2026-12-25 01:00:20.000000',0),('live-imac','2026-12-25 01:00:00.000000',1);
                INSERT INTO events VALUES ('e1','z1','2026-12-25 01:00:10.000000','PRIORITY','물건 감지'),('e2','z2','2026-12-25 01:00:10.000000','PRIORITY','다른 카메라');
                INSERT INTO notification_deliveries VALUES ('e1','SSE','SENT',NULL,'1'),('e1','SMTP','SENT',NULL,'2'),('e1','SLACK','FAILED','거절됨','3'),('e1','SMTP','SENT',NULL,'4');
            """)

    def test_report_counts_only_the_phone(self) -> None:
        text = p.report(self.db)
        for word in ("사진 2장", "끊긴 점검 1번", "알림 1건", "[우선 확인] 물건 감지", "메일: 보냄", "메신저: 실패 (거절됨)"):
            self.assertIn(word, text)
        self.assertNotIn("다른 카메라", text)
        self.assertEqual(text.count("메일: 보냄"), 1)

    def test_report_leaves_out_older_tests(self) -> None:
        self.assertIn("한 장도", p.report(self.db, "2026-12-25 02:00:00"))

    def test_windows_gets_its_own_commands(self) -> None:
        with mock.patch.object(p, "WINDOWS", True), mock.patch.object(p.shutil, "which", return_value=None), mock.patch.object(p.subprocess, "run") as run:
            self.assertIn("winget install", "\n".join(p.problems()))
            p.stop(mock.Mock(pid=77))
        self.assertEqual(run.call_args.args[0], ["taskkill", "/T", "/F", "/PID", "77"])

    def test_missing_things_come_with_the_command(self) -> None:
        with mock.patch.object(p, "WEIGHTS", p.ROOT / "models" / "none.pt"), mock.patch.object(p.shutil, "which", return_value=None), mock.patch.object(p, "port_is_open", return_value=True):
            text = "\n".join(p.problems())
        for word in ("models/none.pt", "brew install node", "8000번", "5173번"):
            self.assertIn(word, text)


if __name__ == "__main__":
    unittest.main()
