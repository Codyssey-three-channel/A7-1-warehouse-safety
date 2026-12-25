#!/usr/bin/env python3
"""python scripts/demo/test_demo_day.py"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo_day

VIDEOS = Path(__file__).resolve().parents[2] / "docs/assets/eval_videos"
START = 3600


class DemoDay(unittest.TestCase):
    def test_the_day_is_quiet_except_the_story_and_the_hold_after_it(self):
        look = [demo_day.story_second(at, START, 130) for at in (0, START - 30, START, START + 60, START + 300, START + 130 + demo_day.HOLD)]
        self.assertEqual(look, [0, 0, 0, 60, 129, 0])

    def test_counts_right_missed_wrong_and_late(self):
        truth = demo_day.load(VIDEOS, "uc01-1_exit_box")
        want = {"alerts": [{"at": START + 60}]}
        row = demo_day.compare(want, {"alerts": [{"at": 30}, {"at": START + 90}]}, truth, START)
        self.assertEqual((row["right"], row["missed"], row["wrong"], row["late_sec"]), (1, 0, 1, 30))
        row = demo_day.compare(want, {"alerts": []}, truth, START)
        self.assertEqual((row["right"], row["missed"], row["wrong"], row["late_sec"]), (0, 1, 0, None))

    def test_server_code_alerts_on_the_second_look_and_reminds_every_five_minutes(self):
        day, demo_day.DAY = demo_day.DAY, START + 700
        self.addCleanup(setattr, demo_day, "DAY", day)
        r = demo_day.run_camera((str(VIDEOS), "uc01-1_exit_box", "truth", START, None, "2026-12-24"))
        self.assertEqual([(a["at"], a["level"]) for a in r["alerts"]], [(START + 60, "PRIORITY")])
        self.assertGreaterEqual(r["again"], 2)


if __name__ == "__main__":
    unittest.main()
