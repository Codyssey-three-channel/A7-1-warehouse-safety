from __future__ import annotations

import csv
import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dataset"))
import q40_boxes as qb  # noqa: E402
import q40_manifest as qm  # noqa: E402
from to_coco import build_coco, class_names, list_images  # noqa: E402
from validate_splits import clip_of  # noqa: E402

CART = {"cls": "hand_cart", "box": [20, 10, 60, 50]}


class Q40BoxesTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "q40"
        qm.template(self.root)
        for name in ("001.jpg", "002.jpg", "003.jpg"):
            Image.new("RGB", (200, 100)).save(self.root / name)
        rows = [["001.jpg", "장소1", "장면_1", "비상구 앞", "이탈", "이탈", ""],
                ["002.jpg", "장소1", "장면_1", "비상구 앞", "이탈", "이탈", ""],
                ["003.jpg", "장소1", "장면2", "비상구 앞", "정상", "정상", ""]]
        with (self.root / "labels.csv").open("w", encoding="utf-8-sig", newline="") as fh:
            csv.writer(fh).writerows([qm.COLUMNS, *rows])

    def save(self, **photos) -> None:
        entries = {f"{k[1:]}.jpg": {"done": True, "boxes": v} for k, v in photos.items()}
        (self.root / "boxes.json").write_text(json.dumps(entries), encoding="utf-8")

    def serve(self) -> int:
        server = qb.make_server(self.root, 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_port

    def call(self, port: int, method: str, path: str, body=None, host: str | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request(method, path, json.dumps(body) if body is not None else None, {"Host": host or f"127.0.0.1:{port}"})
        res = conn.getresponse()
        data = res.read()
        conn.close()
        return res.status, data

    def test_class_numbers_match_training_data(self) -> None:
        manifest = Path(__file__).resolve().parents[1] / "dataset/manifest.json"
        self.assertEqual(list(qb.CLASSES), json.loads(manifest.read_text(encoding="utf-8"))["canonical_classes"])

    def test_unfinished_photo_blocks_build(self) -> None:
        self.save(_001=[CART], _002=[CART])
        errors, _ = qb.build(self.root)
        self.assertEqual(errors, ["003.jpg: 아직 다 그리지 않았습니다"])
        self.assertFalse((self.root / "detection").exists())

    def test_built_data_is_readable_by_scorer(self) -> None:
        self.save(_001=[CART], _002=[CART], _003=[])
        errors, counts = qb.build(self.root)
        self.assertEqual((errors, counts["hand_cart"]), ([], 2))
        data = self.root / "detection/dataset.yaml"
        images = list_images(data, "test")
        self.assertEqual(len({clip_of(p.stem) for p in images}), 2)  # 001과 002는 같은 장면
        coco = build_coco(images, class_names(data))
        self.assertEqual(len(coco["images"]), 3)  # 물건이 없는 사진도 남는다
        for got, want in zip(coco["annotations"][0]["bbox"], [20, 10, 40, 40]):
            self.assertAlmostEqual(got, want, places=2)
        self.assertEqual(coco["annotations"][0]["category_id"], list(qb.CLASSES).index("hand_cart"))

    def test_verdict_without_object_is_reported(self) -> None:
        self.save(_001=[{**CART, "cls": "person"}], _002=[CART], _003=[])
        errors, _ = qb.build(self.root)
        self.assertEqual(len(errors), 1)
        self.assertIn("001.jpg", errors[0])

    def test_quantity_zone_needs_expected_count(self) -> None:
        spots = json.loads((self.root / "spots.json").read_text(encoding="utf-8"))
        spots["장소1"]["zones"]["비상구 앞"].update(rule_type="ABSENCE_WATCH", expected_qty=2)
        (self.root / "spots.json").write_text(json.dumps(spots), encoding="utf-8")
        self.save(_003=[CART])
        self.assertIn("적어도 2개", qb.disagreements(self.root, qb.load(self.root))[0])
        self.save(_003=[CART, CART])
        self.assertEqual(qb.disagreements(self.root, qb.load(self.root)), [])

    def test_server_saves_and_clips_to_photo(self) -> None:
        port = self.serve()
        body = {"done": True, "boxes": [{"cls": "hand_cart", "box": [150, 60, 260, 130]}]}
        self.assertEqual(self.call(port, "PUT", "/boxes/0", body)[0], 200)
        self.assertEqual(qb.load(self.root)["001.jpg"]["boxes"][0]["box"], [150, 60, 200, 100])
        state = json.loads(self.call(port, "GET", "/state")[1])
        self.assertEqual([p["done"] for p in state["photos"]], [True, False, False])
        self.assertNotIn("이탈", json.dumps(state, ensure_ascii=False))  # 그리는 사람에게 판정을 보이지 않는다

    def test_server_refuses_bad_input(self) -> None:
        port = self.serve()
        for box, cls in (([1, 1, 2, 2], "person"), ([300, 1, 400, 50], "person"), ([float("nan")] * 4, "person"), ([1, 1, 50, 50], "forklift")):
            self.assertEqual(self.call(port, "PUT", "/boxes/0", {"done": True, "boxes": [{"cls": cls, "box": box}]})[0], 400)
        for path in ("/photo/99", "/photo/../labels.csv", "/labels.csv", "/photo/-1"):
            self.assertEqual(self.call(port, "GET", path)[0], 404)
        self.assertEqual(self.call(port, "GET", "/state", host="evil.example")[0], 403)
        self.assertFalse((self.root / "boxes.json").exists())

    def test_turned_photo_is_fixed_and_original_kept(self) -> None:
        exif = Image.Exif()
        exif[0x0112] = 6
        Image.new("RGB", (200, 100)).save(self.root / "001.jpg", exif=exif)
        self.assertIn("회전 정보", qb.photo_problems(self.root)[0])
        self.assertTrue(any("회전 정보" in e for e in qm.build(self.root)[1]))
        self.assertEqual(qm.upright(self.root), 1)
        self.assertEqual(Image.open(self.root / "001.jpg").size, (100, 200))
        self.assertTrue((self.root / "원본/001.jpg").is_file())
        self.assertEqual((qb.photo_problems(self.root), qm.upright(self.root)), ([], 0))


if __name__ == "__main__":
    unittest.main()
