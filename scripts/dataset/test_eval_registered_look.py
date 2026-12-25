"""등록한 모습 재기 도구의 나누기와 세기."""

import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_registered_look import layout_of, outline, split, summarize  # noqa: E402


class EvalRegisteredLook(unittest.TestCase):
    def test_photos_of_one_layout_stay_on_one_side(self):
        rows = [{"image": f"syn_e{i}_{shot}.jpg"} for i in range(40) for shot in range(4)]
        sides = [{layout_of(r["image"]) for r in split(rows, half)} for half in ("tune", "report")]
        self.assertTrue(sides[0] and sides[1])
        self.assertFalse(sides[0] & sides[1])
        self.assertEqual(len(sides[0] | sides[1]), 40)

    def test_outline_stays_inside_the_box(self):
        points = outline({"x_px": 100, "y_px": 50, "w_px": 80, "h_px": 40})
        self.assertTrue(all(100 < x < 180 and 50 < y < 90 for x, y in points))

    def test_summary_counts_by_case_and_item(self):
        rows = [{"label": "jerrycan", "case": "헛것", "found": f} for f in (True, False)] + [{"label": "hand_cart", "case": "헛것", "found": False}]
        self.assertEqual(summarize(rows), ["헛것: 전체 1/3, jerrycan 1/2, hand_cart 0/1"])


if __name__ == "__main__":
    unittest.main()
