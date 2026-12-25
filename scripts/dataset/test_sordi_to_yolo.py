import json
import tempfile
import unittest
from pathlib import Path

from scripts.dataset import add_open_photos, sordi_to_yolo


def box(name, left=100, top=100, right=300, bottom=300):
    return {"Id": 1, "ObjectClassName": name, "ObjectClassId": 7, "Left": left, "Top": top, "Right": right, "Bottom": bottom}


class SordiTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root, self.out = Path(tmp.name) / "raw", Path(tmp.name) / "out"
        self.add("DR-1", "a", [box("fire_extinguisher"), box("fire_extinguisher_sign"), box("electrical_jack")])
        self.add("DR-2", "a", [box("jack", -40, 600, 200, 900), box("pallet")])  # 화면 밖으로 나간 네모
        self.add("DR-2", "b", [box("trolley"), box("dolly")])
        self.add("DR-2", "c", [box("fire_extinguisher", 10, 10, 15, 40)])
        self.add("DR-2", "d", [box("pallet")])

    def add(self, level, name, boxes):
        for kind, suffix, body in (("images", "jpg", f"{level}{name}".encode()), ("labels", "json", json.dumps(boxes).encode())):
            folder = self.root / level / kind
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{name}.{suffix}").write_bytes(body)

    def test_keeps_only_sure_photos_and_maps_names(self) -> None:
        sordi_to_yolo.main(["convert", str(self.root), "--output", str(self.out), "--limit", "10"])
        rows = {r["original"]: r for r in map(json.loads, (self.out / "photos.jsonl").read_text(encoding="utf-8").splitlines())}
        self.assertEqual(set(rows), {"DR-1/images/a.jpg", "DR-2/images/a.jpg"})  # 이름이 같아도 짝이 섞이지 않는다
        text = {k: (self.out / "train/labels" / r["file"]).with_suffix(".txt").read_text(encoding="utf-8").splitlines() for k, r in rows.items()}
        self.assertEqual([x.split()[0] for x in text["DR-1/images/a.jpg"]], ["3"])  # 표지와 전기 잭은 넣지 않는다
        self.assertEqual(text["DR-2/images/a.jpg"], [f"5 {100 / 1280:.6f} {660 / 720:.6f} {200 / 1280:.6f} {120 / 720:.6f}"])
        self.assertTrue(all(r["is_synthetic"] and r["split"] == "train" for r in rows.values()))
        self.assertEqual(len(add_open_photos.check_photos(self.out)["train"]), 2)  # 다음 단계가 그대로 읽는다

    def test_limit_and_wrong_folder(self) -> None:
        sordi_to_yolo.main(["convert", str(self.root), "--output", str(self.out), "--limit", "1"])
        self.assertEqual(len((self.out / "photos.jsonl").read_text(encoding="utf-8").splitlines()), 1)
        self.assertRaises(ValueError, sordi_to_yolo.pairs, self.root / "DR-1" / "images")


if __name__ == "__main__":
    unittest.main()
