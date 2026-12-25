"""구역 판정 평가 도구의 정답 계산과 집계 검증."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

import eval_zone_judgment as ev  # noqa: E402
import zone_scenes as zs  # noqa: E402


def box(x: float, y: float, cls: str = "hand_cart") -> zs.Box:
    return zs.Box(cls, x, y, 40, 40, 40, (200, 100, 50))


class VideoGateTests(unittest.TestCase):
    def test_counts_a_change_that_the_gate_skipped(self):
        import cv2

        img = zs.render(zs.random_scene(1), noise_seed=1)
        img = cv2.imdecode(np.frombuffer(img, np.uint8), cv2.IMREAD_COLOR)
        obj = {"class_name": "jerrycan", "bbox_xyxy": [10, 10, 40, 40]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "v.mp4"
            out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 4, (img.shape[1], img.shape[0]))
            for _ in range(16):
                out.write(img)
            out.release()
            # 화면은 그대로인데 정답만 3초에 바뀐다: 게이트가 볼 수 없는 변화
            path.with_suffix(".json").write_text(json.dumps({"seconds": 4, "fps": 4, "objects_every_sec": [{"objects": [obj] if s == 3 else []} for s in range(4)]}))
            self.assertEqual(ev._gate_video((path, False)), {"video": "v", "photos": 4, "skipped": 3, "changes": 1, "missed": 1})


class TruthTests(unittest.TestCase):
    def test_keep_in(self):
        z = zs.ZoneSpec("KEEP_IN", (0, 300, 200, 500), "hand_cart", 15, 35)
        self.assertEqual(zs.truth(z, [box(100, 400)]), "NORMAL")
        self.assertEqual(zs.truth(z, [box(200, 400)]), "BOUNDARY")
        self.assertEqual(zs.truth(z, [box(100, 400), box(260, 400)]), "VIOLATION_CANDIDATE")

    def test_keep_out_uses_margin_from_footprint_edge(self):
        z = zs.ZoneSpec("KEEP_OUT", (0, 300, 200, 500), "hand_cart", 50, 10)
        self.assertEqual(zs.truth(z, [box(265, 400)]), "VIOLATION_CANDIDATE")  # 45cm
        self.assertEqual(zs.truth(z, [box(275, 400)]), "NORMAL")  # 55cm
        self.assertEqual(zs.truth(z, [box(100, 400, "person")]), "NORMAL")  # 대상이 아닌 클래스

    def test_absence(self):
        z = zs.ZoneSpec("ABSENCE_WATCH", (0, 300, 200, 500), "hand_cart", 10, 15, expected_qty=2)
        self.assertEqual(zs.truth(z, [box(50, 400), box(150, 400)]), "NORMAL")
        self.assertEqual(zs.truth(z, [box(50, 400), box(300, 400)]), "ABSENCE_CANDIDATE")


class EvalTests(unittest.TestCase):
    def test_boundary_is_not_an_alarm(self):
        s = ev.summarize([
            ("KEEP_IN", "VIOLATION_CANDIDATE", "BOUNDARY"),
            ("KEEP_IN", "VIOLATION_CANDIDATE", "VIOLATION_CANDIDATE"),
            ("KEEP_IN", "BOUNDARY", "VIOLATION_CANDIDATE"),
            ("KEEP_IN", "NORMAL", "BOUNDARY"),
        ])["KEEP_IN"]
        self.assertEqual((s["missed"], s["should_alarm"], s["false_alarm"], s["should_not_alarm"]), (1, 2, 1, 2))

    def test_clear_cases_are_judged_correctly_through_projection(self):
        scene = zs.random_scene(1)
        x1, y1, x2, y2 = scene.zones[0].rect
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        scene.boxes = [box(cx, cy, "cardboard_box")]
        self.assertEqual(ev.judge(scene, zs.visible_boxes(scene))[0], "VIOLATION_CANDIDATE")
        scene.boxes = []
        self.assertEqual(ev.judge(scene, zs.visible_boxes(scene))[0], "NORMAL")

    def test_occluded_object_is_not_visible(self):
        scene = zs.random_scene(1)
        front = zs.Box("hand_cart", 0, 400, 150, 60, 200, (0, 0, 200))
        scene.boxes = [front, zs.Box("cardboard_box", 0, 480, 30, 30, 30, (200, 0, 0))]
        self.assertEqual([d["class_name"] for d in zs.visible_boxes(scene)], ["hand_cart"])

    def test_gate_sequence_skips_static_frames(self):
        r = ev._gate_sequence(("고정(잡음만)", 1, 5, 0.0, 6))
        self.assertEqual((r["frames"], r["skipped"]), (5, 4))
        self.assertEqual(r.get("wrong_verdict", 0), 0)

    def test_photos_uses_inspector_and_counts_unseen_as_missed(self):
        from app.services import adapters

        class Fake:
            model_id, model_version = "fake", "1"

            def detect(self, image, conf, *, hint_detections=None):
                return [{"class_name": "jerrycan", "confidence": 0.9, "bbox_xyxy": [500, 300, 560, 400], "mask_polygon": None}]

        zone = {
            "rule_type": "KEEP_OUT", "polygon": [[400, 250], [700, 250], [700, 600], [400, 600]], "target_classes": ["jerrycan"],
            "safety_margin_cm": 0, "boundary_tolerance_cm": 10, "expected_verdict": "VIOLATION_CANDIDATE",
        }
        adapters.set_detector_adapter(Fake())
        try:
            with tempfile.TemporaryDirectory() as d:
                scene = zs.random_scene(1)
                (Path(d) / "a.jpg").write_bytes(zs.render(scene, noise_seed=1))
                (Path(d) / "dark.jpg").write_bytes(zs.render(scene, noise_seed=1, gain=0.02))
                m = Path(d) / "m.jsonl"
                m.write_text("\n".join(json.dumps({"image": n, "zones": [zone]}) for n in ("a.jpg", "dark.jpg")), encoding="utf-8")
                model, seen, cannot_find = ev.look_at_photos(m)
                pairs = [r[:3] for r in ev.judge_photos(seen, cannot_find)]
        finally:
            adapters.reset_adapters()
        self.assertTrue(model.startswith("fake 1"))
        self.assertEqual([v for _, _, v in pairs], ["VIOLATION_CANDIDATE", "UNVERIFIABLE"])
        self.assertEqual(ev.summarize(pairs)["KEEP_OUT"]["missed"], 1)

    def test_true_boxes_and_tolerance(self):
        """왼쪽으로 5cm쯤 나간 물건은 폭이 10cm면 정상, 0cm면 걸침이다. 정답 네모는 탐지기 없이 읽는다."""
        zone = {
            "rule_type": "KEEP_IN", "polygon": [[100, 100], [300, 100], [300, 300], [100, 300]], "target_classes": ["jerrycan"],
            "safety_margin_cm": 0, "boundary_tolerance_cm": 10, "expected_verdict": "BOUNDARY",
        }
        with tempfile.TemporaryDirectory() as d:
            m, b = Path(d) / "m.jsonl", Path(d) / "boxes.jsonl"
            m.write_text(json.dumps({"image": "images/a.jpg", "homography": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "zones": [zone]}), encoding="utf-8")
            b.write_text(json.dumps({"image": "a.jpg", "label": "jerrycan", "x_px": 95, "y_px": 150, "w_px": 60, "h_px": 60}), encoding="utf-8")
            seen = ev.true_boxes(m, b)
        self.assertEqual([ev.judge_photos(seen, tolerance_cm=cm)[0] for cm in (None, 0)], [("KEEP_IN", "BOUNDARY", v, "jerrycan") for v in ("NORMAL", "BOUNDARY")])

    def test_confidence_sweep_leaves_out_unlearned_items(self):
        """신뢰도 0.3짜리 네모는 0.2에서만 보인다. 모델이 배우지 않은 물건의 구역은 세지 않는다."""
        zone = {"rule_type": "KEEP_OUT", "polygon": [[100, 100], [300, 100], [300, 300], [100, 300]], "safety_margin_cm": 0, "boundary_tolerance_cm": 10, "expected_verdict": "VIOLATION_CANDIDATE"}
        row = {"image": "a.jpg", "zones": [{**zone, "target_classes": ["cardboard_box"]}, {**zone, "target_classes": ["jerrycan"]}]}
        box = {"class_name": "cardboard_box", "confidence": 0.3, "bbox_xyxy": [150, 150, 210, 210], "mask_polygon": None}
        got = ev.sweep_confidence([(row, [box])], lambda spec: set(spec.target_classes) & {"jerrycan"}, [0.2, 0.4])
        self.assertEqual({k: (v["missed"], v["should_alarm"], v["error"]) for k, v in got.items()}, {"0.2": (0, 1, 0.0), "0.4": (1, 1, 1.0)})
        self.assertEqual(got["0.4"]["keep_out_missed"], {"cardboard_box": [1, 1]})

    def test_photos_refuses_mock_detector(self):
        from app.core.config import get_settings

        old = os.environ.get("DETECTOR_BACKEND")
        os.environ["DETECTOR_BACKEND"] = "mock"
        get_settings.cache_clear()
        try:
            with tempfile.TemporaryDirectory() as d:
                m = Path(d) / "m.jsonl"
                m.write_text(json.dumps({"image": "a.jpg", "zones": []}), encoding="utf-8")
                with self.assertRaises(SystemExit):
                    ev.look_at_photos(m)
        finally:
            os.environ.pop("DETECTOR_BACKEND")
            if old is not None:
                os.environ["DETECTOR_BACKEND"] = old
            get_settings.cache_clear()


if __name__ == "__main__":
    unittest.main()
