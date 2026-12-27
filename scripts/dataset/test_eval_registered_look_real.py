"""실제 사진으로 재는 도구의 방향 계산과 모습 고르기."""

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_registered_look_real import band, pick_looks, summarize, view_angle  # noqa: E402


def seen_from(turn: float, roll: float = 0.0) -> dict:
    """물건을 세로축으로 turn도 돌려 놓고, 카메라를 roll도 기울여 본 것"""
    a, b = math.radians(turn), math.radians(roll)
    spin = [[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]]
    tilt = [[math.cos(b), -math.sin(b), 0], [math.sin(b), math.cos(b), 0], [0, 0, 1]]
    r = [sum(tilt[i][k] * spin[k][j] for k in range(3)) for i in range(3) for j in range(3)]
    return {"cam_R_m2c": r, "cam_t_m2c": [0, 0, 1000]}


class EvalRegisteredLookReal(unittest.TestCase):
    def test_angle_is_how_far_the_face_turned_away(self):
        self.assertAlmostEqual(view_angle(seen_from(0), seen_from(40)), 40, places=3)
        self.assertAlmostEqual(view_angle(seen_from(10), seen_from(10, roll=70)), 0, places=3)  # 사진 안에서 돈 것은 같은 면이다
        self.assertEqual([band(v) for v in (0, 15, 15.1, 60, 61)], ["0~15도", "0~15도", "15~30도", "45~60도", "60도 넘게"])

    def test_look_is_the_largest_clear_view_in_each_scene(self):
        def photo(scene, visible, pixels):
            return {"scene": scene, "path": Path(f"{scene}{pixels}"), "objects": [{"obj_id": 1, "visib_fract": visible, "px_count_visib": pixels}]}

        looks = pick_looks([photo("a", 0.95, 10), photo("a", 0.95, 30), photo("a", 0.5, 90), photo("b", 1.0, 20)])
        self.assertEqual([(o["scene"], o["px_count_visib"]) for o in looks[1]], [("a", 30), ("b", 20)])

    def test_summary_shows_looks_with_enough_features_apart(self):
        rows = [{"object": 1, "features": f, "case": "방향 차이 0~15도", "found": ok} for f, ok in ((10, False), (80, True))]
        self.assertEqual(summarize(rows, {1: "상자"}), ["방향 차이 0~15도: 1/2 (특징점 50개 이상인 모습 1/1)", "물건마다, 방향 차이 30도까지:", "  상자 1/2"])


if __name__ == "__main__":
    unittest.main()
