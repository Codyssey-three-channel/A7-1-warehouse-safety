import csv
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "synth"))
import eval_manifest  # noqa: E402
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


def square(x, y, half=20):
    return [[x - half, y - half], [x + half, y - half], [x + half, y + half], [x - half, y + half]]


class JudgeTest(unittest.TestCase):
    """구역 판정용 평가 사진: 배치와 정답."""

    def test_every_item_gets_every_case(self) -> None:
        place, met = plan.PLACES["synthetic_eval"][0], set()
        for index in range(plan.JUDGE_LAYOUTS):
            out = plan.judge_layout(place, index, 1)
            mine = [i for i in out.items if i.label]
            self.assertEqual(len(mine), plan.JUDGE_CASES[out.tags[0]])
            self.assertEqual(len(out.items) - len(mine), 1)
            met.add((mine[0].label, out.tags[0]))
        self.assertEqual(len(met), plan.JUDGE_LAYOUTS)

    def test_a_wrong_spot_is_not_accepted(self) -> None:
        edge = plan.ZONE[0] * 100
        self.assertEqual(plan.judge_problem("inside", [square(0, 0)]), "")
        self.assertEqual(plan.judge_problem("line", [square(edge, 0)]), "")
        self.assertEqual(plan.judge_problem("near", [square(edge + 40, 0)]), "")  # 선에서 20cm
        self.assertEqual(plan.judge_problem("far", [square(edge + 90, 0)]), "")  # 선에서 70cm
        for case, spots in (("inside", [square(edge, 0)]), ("near", [square(edge + 90, 0)]), ("far", [square(edge + 40, 0)]), ("two", [square(0, 0), square(10, 0)])):
            self.assertTrue(plan.judge_problem(case, spots), case)

    def truth(self, items, seen):
        zones = eval_manifest.zones_for({"zone_px": [], "items": [{"item": n, "label": label, "points_cm": p} for n, (label, p) in enumerate(items)]}, set(seen))
        return {(z["rule_type"], z["target_classes"][0], z["expected_verdict"]) for z in zones}

    def test_truth_comes_from_the_floor(self) -> None:
        edge = plan.ZONE[0] * 100
        inside = self.truth([("jerrycan", square(0, 0))], [0])
        self.assertLessEqual({("KEEP_OUT", "jerrycan", "VIOLATION_CANDIDATE"), ("KEEP_IN", "jerrycan", "NORMAL"), ("ABSENCE_WATCH", "jerrycan", "NORMAL"),
                              ("KEEP_IN", "hand_cart", "WRONG_ITEM"), ("ABSENCE_WATCH", "hand_cart", "ABSENCE_CANDIDATE"), ("KEEP_OUT", "hand_cart", "NORMAL")}, inside)
        near = self.truth([("jerrycan", square(edge + 40, 0))], [0])  # 밖이지만 안전 거리 50cm 안
        self.assertLessEqual({("KEEP_OUT", "jerrycan", "VIOLATION_CANDIDATE"), ("KEEP_IN", "jerrycan", "VIOLATION_CANDIDATE"), ("ABSENCE_WATCH", "jerrycan", "ABSENCE_CANDIDATE")}, near)
        self.assertIn(("KEEP_OUT", "jerrycan", "NORMAL"), self.truth([("jerrycan", square(edge + 90, 0))], [0]))
        line = self.truth([("jerrycan", square(edge, 0))], [0])
        self.assertIn(("KEEP_IN", "jerrycan", "BOUNDARY"), line)
        self.assertFalse([t for t in line if t[:2] == ("ABSENCE_WATCH", "jerrycan")])  # 걸친 것은 있는지 묻지 않는다
        self.assertIn(("ABSENCE_WATCH", "jerrycan", "OVER_QUANTITY"), self.truth([("jerrycan", square(-40, 0)), ("jerrycan", square(40, 0))], [0, 1]))

    def test_any_item_counts_things_without_a_label(self) -> None:
        def ask(items, seen):
            floor = {"zone_px": [], "items": [{"item": n, "label": label, "points_cm": p} for n, (label, p) in enumerate(items)]}
            return [z["expected_verdict"] for z in eval_manifest.any_item_zone(floor, set(seen))]

        far = plan.ZONE[0] * 100 + 90
        self.assertEqual(ask([(None, square(0, 0))], []), ["VIOLATION_CANDIDATE"])
        self.assertEqual(ask([("jerrycan", square(0, 0))], [0]), ["VIOLATION_CANDIDATE"])
        self.assertEqual(ask([("jerrycan", square(0, 0))], []), [])  # 안 보이는 물건뿐이면 묻지 않는다
        self.assertEqual(ask([("jerrycan", square(far, 0))], [0]), ["NORMAL"])

    def test_empty_floor_photo_is_attached(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder, empty = Path(tmp), Path(tmp, "reference")
            empty.mkdir()
            for light in plan.LIGHTS:
                (empty / plan.reference_name("e1", light, 2)).write_bytes(b"x")
            name = "syn_judg_e1_00_2.jpg"
            corners = [[100, 100], [300, 100], [320, 300], [80, 300]]
            (folder / "photos.csv").write_text(f"image,light\n{name},night\n", encoding="utf-8")
            (folder / "photos.jsonl").write_text('{"split": "synthetic_eval"}\n', encoding="utf-8")
            (folder / "boxes.jsonl").write_text(json.dumps({"image": name, "item": 0}) + "\n" + json.dumps({"image": "old.jpg"}) + "\n", encoding="utf-8")
            (folder / "floor.jsonl").write_text(json.dumps({"image": name, "place": "e1", "layout": "0", "labels": ["judge"], "zone_px": corners, "items": [{"item": 0, "label": "jerrycan", "points_cm": square(0, 0)}]}) + "\n", encoding="utf-8")
            day, same = (eval_manifest.build(folder, folder, empty, light)[0]["reference"] for light in ("day", "same"))
            self.assertEqual((day, same), ("reference/empty_e1_day_2.jpg", "reference/empty_e1_night_2.jpg"))
            rows = eval_manifest.build(folder, folder, empty, "day", eval_manifest.any_item_zone)
            self.assertEqual([(Path(r["image"]).name, r["zones"][0]["expected_verdict"]) for r in rows],
                             [(name, "VIOLATION_CANDIDATE"), ("empty_e1_night_2.jpg", "NORMAL"), ("empty_e1_backlight_2.jpg", "NORMAL")])
            rows = eval_manifest.build(folder, folder, empty, ["day", "night"], eval_manifest.any_item_zone)
            both = ["reference/empty_e1_day_2.jpg", "reference/empty_e1_night_2.jpg"]
            self.assertEqual([(Path(r["image"]).name, r["reference"]) for r in rows], [(name, both), ("empty_e1_backlight_2.jpg", both)])

    def test_hidden_item_is_not_asked(self) -> None:
        hidden = self.truth([("jerrycan", square(0, 0))], [])
        self.assertFalse([t for t in hidden if t[1] == "jerrycan"])
        self.assertFalse([t for t in hidden if t[2] == "WRONG_ITEM"])


if __name__ == "__main__":
    unittest.main()
