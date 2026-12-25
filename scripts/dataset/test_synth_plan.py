import csv
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "synth"))
import plan  # noqa: E402

PAIRS = [["jerrycan", "fire_extinguisher"], ["wood_crate"], ["hand_cart"]]


def first_layout(place, split, labels, index):
    for attempt in range(60):
        try:
            return plan.layout(place, split, labels, index, attempt)
        except ValueError:
            continue
    raise AssertionError("놓지 못함")


class SynthPlanTest(unittest.TestCase):
    def test_places_and_cameras_follow_the_guide(self) -> None:
        for split, places in plan.PLACES.items():
            self.assertGreaterEqual(len(places), plan.NEED[split]["places"])
            self.assertEqual(len({p.floor for p in places}), len(places))
            for p in places:
                az = sorted(c[0] for c in p.cameras)
                self.assertGreaterEqual(min((b - a) % 360 for a, b in zip(az, az[1:] + az[:1])), 45)
                self.assertGreaterEqual(len({c[2] for c in p.cameras}), 2)
                self.assertGreaterEqual(len({c[3] for c in p.cameras}), 2)
                for a, dist, height, _ in p.cameras:  # 카메라가 방 안에 있다
                    self.assertLess(abs(dist * math.cos(math.radians(a))), p.size[0] / 2 - 0.2)
                    self.assertLess(abs(dist * math.sin(math.radians(a))), p.size[1] / 2 - 0.2)
                    self.assertTrue(2.2 <= height <= 3.5)
        train, held = plan.PLACES["train"], plan.PLACES["synthetic_eval"]
        self.assertFalse({p.floor for p in train} & {p.floor for p in held})

    def test_train_and_eval_shapes_do_not_overlap(self) -> None:
        for shapes in plan.SHAPES.values():
            self.assertFalse(set(shapes["train"]) & set(shapes["synthetic_eval"]))
            self.assertEqual((len(shapes["train"]), len(shapes["synthetic_eval"])), (4, 2))

    def test_every_layout_changes_two_things_and_meets_the_counts(self) -> None:
        for split, places in plan.PLACES.items():
            need = plan.NEED[split]
            tags = [t for i in range(need["layouts"]) for t in plan.tags_of(split, i)]
            for kind in ("empty", "occluded", "straddle", "cluster"):
                self.assertGreaterEqual(tags.count(kind), need[kind])
            for labels in PAIRS:
                for place in places:
                    made = [first_layout(place, split, labels, i) for i in range(need["layouts"])]
                    self.assertTrue(all(plan.changed(a, b) >= 2 for a, b in zip(made, made[1:])))
                    for m in made:
                        self.assertEqual("empty" in m.tags, not any(i.label in labels for i in m.items))
                        self.assertTrue(any(i.label is None for i in m.items))  # 헷갈리는 물건
                        solid = [(i, plan.radius(i.label, i.shape)) for i in m.items if i.label in labels] + [(i, plan.DECOY_RADIUS[i.shape]) for i in m.items if i.label is None]
                        for n, (a, ra) in enumerate(solid):
                            for b, rb in solid[n + 1:]:
                                self.assertGreaterEqual(math.hypot(a.x - b.x, a.y - b.y), ra + rb, f"{place.key} {m.index}: {a.shape}와 {b.shape}가 겹친다")
                        if "straddle" in m.tags:
                            self.assertTrue(any(i.label in labels and plan.straddles(i) for i in m.items))

    def test_check_reports_what_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with (root / "photos.csv").open("w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(plan.FIELDS)
                w.writerow(["a.jpg", "t1", "0", 40, 90, 2.3, "day", "x", "false", "false", "giyeop", "train", "true"])
            box = {"image": "a.jpg", "place": "t1", "layout": "0", "label": "jerrycan", "shape": "can_flat", "w_px": 8, "h_px": 30, "hidden": 0.1, "distance_m": 2, "view_deg": 0, "cluster": False}
            (root / "boxes.jsonl").write_text(json.dumps(box) + "\n", encoding="utf-8")
            _, bad = plan.check(root)
            text = "\n".join(bad)
            for word in ("장소가 1곳", "배치가 1번", "4방향", "조명", "다른 쪽", "12픽셀"):
                self.assertIn(word, text)


if __name__ == "__main__":
    unittest.main()
