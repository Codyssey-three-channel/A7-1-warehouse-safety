import json

from zonecheck.evalkit import detscore


def write(scene, name, data):
    scene.mkdir(parents=True, exist_ok=True)
    (scene / name).write_text(json.dumps(data), encoding="utf-8")


def box(cls, xyxy, score=None):
    b = {"cls": cls, "xyxy": xyxy}
    if score is not None:
        b["score"] = score
    return b


def test_match_greedy_by_score():
    truth = [box("box", [0, 0, 10, 10]), box("box", [20, 0, 30, 10])]
    pred = [box("box", [0, 0, 10, 10], 0.9), box("box", [1, 0, 11, 10], 0.8), box("box", [50, 50, 60, 60], 0.7)]
    assert detscore.match(truth, pred) == (1, 1, 2)


def test_score_scenes_counts_only_confirmed(tmp_path):
    scene = tmp_path / "gen-10-ais"
    write(scene, "boxes.json", {"format": "zonecheck-boxes/1", "classes": detscore.CLASSES, "images": {
        "a.jpg": {"status": "confirmed", "boxes": [box("box", [0, 0, 10, 10]), box("drum", [20, 20, 30, 40])]},
        "b.jpg": {"status": "draft", "boxes": [box("box", [0, 0, 10, 10])]},
        "c.jpg": {"status": "confirmed", "boxes": []},
    }})
    write(scene, "pred.m_x.json", {"model": "m/x", "images": {
        "a.jpg": {"boxes": [box("box", [0, 0, 10, 10], 0.9), box("cart", [0, 0, 5, 5], 0.8),
                            box("drum", [20, 20, 30, 40], 0.1)]},
        "b.jpg": {"boxes": []},
    }})
    rep = detscore.score_scenes([scene], "m/x", threshold=0.3)
    d = rep.to_dict()
    assert rep.images == 1 and rep.missing_pred == ["gen-10-ais/c.jpg"]
    assert d["per_class"]["box"]["miss"]["k"] == 0 and d["per_class"]["box"]["count_correct"]["k"] == 1
    assert d["per_class"]["drum"]["miss"] == {"k": 1, "n": 1, "rate": 1.0, "ci95": [d["per_class"]["drum"]["miss"]["ci95"][0], 1.0]}
    assert d["per_class"]["cart"]["false_detection"]["k"] == 1 and d["per_class"]["cart"]["count_correct"]["k"] == 0
    assert d["all"]["count_correct"] == {**d["all"]["count_correct"], "k": 1, "n": 3}
    assert "전체" in rep.text()
