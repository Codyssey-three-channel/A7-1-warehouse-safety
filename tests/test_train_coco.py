import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "train"))
import coco  # noqa: E402


def write_png(path: Path, w: int = 64, h: int = 48) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", np.zeros((h, w, 3), np.uint8))
    buf.tofile(str(path))


def make_scene(root: Path, name: str, images: dict) -> Path:
    scene = root / name
    scene.mkdir(parents=True, exist_ok=True)
    for file in images:
        write_png(scene / file)
    data = {"format": "zonecheck-boxes/1", "classes": coco.CLASSES, "images": images}
    (scene / "boxes.json").write_text(json.dumps(data), encoding="utf-8")
    return scene


def test_scenes_only_confirmed_and_category_order(tmp_path):
    s = make_scene(tmp_path, "gen-10-ais", {
        "before.png": {"status": "confirmed", "boxes": [{"cls": "pallet", "xyxy": [1, 2, 11, 22]}]},
        "after-te1.png": {"status": "draft", "boxes": [{"cls": "box", "xyxy": [0, 0, 5, 5]}]},
    })
    v = make_scene(tmp_path, "gen-08-ais", {"before.png": {"status": "confirmed", "boxes": []}})
    out = tmp_path / "ds"
    summary = coco.scenes_to_coco({"train": [s], "valid": [v]}, out)
    assert summary["train"]["images"] == 1 and summary["train"]["not_confirmed_skipped"] == 1
    data = json.loads((out / "train" / coco.ANN).read_text(encoding="utf-8"))
    assert [c["name"] for c in data["categories"]] == coco.CLASSES
    assert [c["id"] for c in data["categories"]] == [0, 1, 2, 3]
    (a,) = data["annotations"]
    assert a["category_id"] == coco.CLASSES.index("pallet") and a["bbox"] == [1.0, 2.0, 10.0, 20.0]
    assert data["images"][0] == {"id": 0, "file_name": "gen-10-ais__before.png", "width": 64, "height": 48}
    assert (out / "train" / "gen-10-ais__before.png").exists()


@pytest.mark.parametrize("name", ["gen-03-ais", "gen-07-ais", "gen-09-ais", "gen-02-web"])
def test_scenes_refuse_evaluation_and_web(tmp_path, name):
    s = make_scene(tmp_path, name, {})
    with pytest.raises(ValueError):
        coco.scenes_to_coco({"train": [s]}, tmp_path / "ds")


def test_scenes_refuse_same_background_in_two_splits(tmp_path):
    s = make_scene(tmp_path, "gen-10-ais", {})
    with pytest.raises(ValueError):
        coco.scenes_to_coco({"train": [s], "valid": [s]}, tmp_path / "ds")


def make_mact0(raw: Path, stem: str, labels: dict, rows: list, annotated: bool = True) -> None:
    write_png(raw / "train" / "images" / f"{stem}.png", 100, 100)
    if not annotated:
        return
    ann = raw / "train" / "annotations"
    ann.mkdir(parents=True, exist_ok=True)
    (ann / f"{stem}_labels.json").write_text(json.dumps(labels), encoding="utf-8")
    dt = [("semanticId", "<u4"), ("x_min", "<i4"), ("y_min", "<i4"), ("x_max", "<i4"), ("y_max", "<i4"),
          ("occlusionRatio", "<f4")]
    np.save(ann / f"{stem}_bbox.npy", np.array(rows, dtype=dt))


def test_mact0_filters_and_maps(tmp_path):
    raw = tmp_path / "raw"
    labels = {"0": {"class": "data"}, "4": {"class": "box,data"}, "5": {"class": "barel,data"},
              "6": {"class": "data,pallet"}}
    make_mact0(raw, "warehouse_000001", labels, [
        (0, 0, 0, 99, 99, -1.0),     # 배경
        (4, 10, 10, 40, 40, 0.1),    # 상자: 남는다
        (4, 10, 10, 40, 40, 0.9),    # 많이 가려짐
        (4, 10, 10, 14, 40, 0.0),    # 너무 좁음
        (5, 50, 50, 90, 90, 0.0),    # barel: 넣지 않는다
        (6, 60, 70, 120, 95, 0.2),   # 팔레트: 오른쪽이 잘려 100에 맞춘다
    ])
    make_mact0(raw, "warehouse_000002", {}, [], annotated=False)
    out = tmp_path / "hf" / "train"
    summary = coco.mact0_to_coco(raw, "train", out)
    assert summary["images"] == 1 and summary["boxes"] == {"box": 1, "pallet": 1}
    assert summary["dropped"] == {"occluded_or_unknown": 1, "too_small": 1, "image_without_annotation": 1}
    data = json.loads((out / coco.ANN).read_text(encoding="utf-8"))
    pallet = [a for a in data["annotations"] if a["category_id"] == coco.CLASSES.index("pallet")][0]
    assert pallet["bbox"] == [60.0, 70.0, 40.0, 25.0]


def test_merge_needs_train_and_valid_and_renames(tmp_path):
    s = make_scene(tmp_path, "gen-10-ais", {"before.png": {"status": "confirmed", "boxes": []}})
    v = make_scene(tmp_path, "gen-11-ais", {"before.png": {"status": "confirmed", "boxes": []}})
    ours = tmp_path / "ours"
    coco.scenes_to_coco({"train": [s]}, ours)
    with pytest.raises(ValueError):
        coco.merge([ours], tmp_path / "m1")
    coco.scenes_to_coco({"train": [s], "valid": [v]}, ours)
    summary = coco.merge([ours], tmp_path / "m2")
    data = json.loads((tmp_path / "m2" / "valid" / coco.ANN).read_text(encoding="utf-8"))
    assert summary["valid"]["images"] == 1 and data["images"][0]["file_name"] == "ours__gen-11-ais__before.png"


def test_classes_match_label_store():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "label"))
    import boxes
    assert coco.CLASSES == boxes.CLASSES


def test_merge_repeats_only_train(tmp_path):
    s = make_scene(tmp_path, "gen-10-ais", {"before.png": {"status": "confirmed",
                                                         "boxes": [{"cls": "box", "xyxy": [0, 0, 9, 9]}]}})
    v = make_scene(tmp_path, "gen-11-ais", {"before.png": {"status": "confirmed", "boxes": []}})
    ours = tmp_path / "ours"
    coco.scenes_to_coco({"train": [s], "valid": [v]}, ours)
    summary = coco.merge([ours], tmp_path / "m", {"ours": 3})
    assert summary["train"]["images"] == 3 and summary["train"]["boxes"] == {"box": 3}
    assert summary["valid"]["images"] == 1
