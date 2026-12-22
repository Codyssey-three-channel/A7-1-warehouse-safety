"""평가 도구(합성 장면, 정답 사실, 채점, 폴더 읽기)의 시험."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta

import cv2
import numpy as np
import pytest

from zonecheck.core.types import Expected, Importance, Observation, Value, Zone, ZoneKind
from zonecheck.evalkit import synthetic as S
from zonecheck.evalkit.dataset import (
    ObjectFact,
    Photo,
    Scene,
    TruthCriteria,
    ZoneTruth,
    expected_value,
    load_scene,
    load_scenes,
)
from zonecheck.evalkit.scoring import score, wilson

SMALL = (320, 180)


# ---------------------------------------------------------------- 가짜 부품 (약속만 지킨다)


class Constant:
    """구역 종류마다 늘 같은 값을 답한다."""

    version = "test"

    def __init__(self, by_kind: dict[ZoneKind, Value], name: str = "constant"):
        self.by_kind, self.name = by_kind, name

    def fit(self, references):
        assert references and all(not r.flags.writeable for r in references)

    def inspect(self, image, captured_at, zones):
        return [Observation(z.id, captured_at, self.by_kind[z.kind], judge=self.name) for z in zones]


class Oracle:
    """정답을 그대로 베낀다. 사진의 화소로 정답을 찾는다."""

    name, version = "oracle", "test"

    def __init__(self, scenes):
        self.answers = {}
        for s in scenes:
            for p in s.photos:
                self.answers[_key(p.image)] = {z.id: s.expected(p, z.id) or Value.NORMAL for z in s.zones}

    def fit(self, references):
        pass

    def inspect(self, image, captured_at, zones):
        a = self.answers[_key(image)]
        return [Observation(z.id, captured_at, a[z.id]) for z in zones]


def _key(img: np.ndarray) -> str:
    return hashlib.sha1(np.ascontiguousarray(img).tobytes()).hexdigest()


NORMAL = {ZoneKind.KEEP_CLEAR: Value.NORMAL, ZoneKind.HOME: Value.NORMAL}
ALARM = {ZoneKind.KEEP_CLEAR: Value.OBJECT_PRESENT, ZoneKind.HOME: Value.EMPTY_HOME}
UNSEEN = {ZoneKind.KEEP_CLEAR: Value.UNSEEN, ZoneKind.HOME: Value.UNSEEN}


@pytest.fixture(scope="module")
def scenes():
    # 계획표가 한 바퀴 도는 8장이라 장면마다 질문 1–3의 양성과 음성이 모두 들어간다
    return S.make_scenes("practice", 3, size=SMALL, photos=8, references=2)


# ---------------------------------------------------------------- 시드와 결정성


def test_same_seed_same_pixels_and_truth():
    a = S.make_scene(10_000, size=SMALL, photos=3, references=1)
    b = S.make_scene(10_000, size=SMALL, photos=3, references=1)
    assert np.array_equal(a.reference, b.reference)
    for p, q in zip(a.photos, b.photos):
        assert np.array_equal(p.image, q.image)
        assert p.truth == q.truth and p.tags == q.tags and p.captured_at == q.captured_at
    assert a.zones == b.zones and a.meta == b.meta
    c = S.make_scene(10_001, size=SMALL, photos=3, references=1)
    assert not np.array_equal(a.reference, c.reference)


def test_practice_and_evaluation_seeds_do_not_overlap():
    assert not set(S.PRACTICE_SEEDS) & set(S.EVALUATION_SEEDS)
    assert not S.PROTOTYPE_SEEDS & (set(S.PRACTICE_SEEDS) | set(S.EVALUATION_SEEDS))
    assert S.split_of(S.PRACTICE_SEEDS[0]) == "practice"
    assert S.split_of(S.EVALUATION_SEEDS[-1]) == "evaluation"
    with pytest.raises(ValueError):
        S.split_of(1)
    with pytest.raises(ValueError):
        S.make_scene(2026, size=SMALL, photos=1)


def test_split_picks_its_own_seeds():
    ev = S.make_scenes("evaluation", 1, start=5, size=SMALL, photos=1, references=1)[0]
    assert ev.meta["seed"] == S.EVALUATION_SEEDS[5] and ev.meta["split"] == "evaluation"
    assert ev.scene_id == f"syn-{S.EVALUATION_SEEDS[5]}"


# ---------------------------------------------------------------- 장면의 모양


@pytest.mark.parametrize("seed", [*range(10_000, 10_008), *range(20_000, 20_008)])
def test_projected_zones_are_inside_the_photo(seed):
    lay = S.make_layout(seed)
    w, h = lay.camera.size
    kinds = {z.zone.kind for z in lay.zones}
    assert kinds == {ZoneKind.KEEP_CLEAR, ZoneKind.HOME}  # 비워 둘 곳과 지정석이 한 화면에
    for spec in lay.zones:
        pts = np.array(spec.zone.polygon)
        assert pts.shape == (4, 2)
        assert (pts[:, 0] > 0).all() and (pts[:, 0] < w).all()
        assert (pts[:, 1] > 0).all() and (pts[:, 1] < h).all()


def test_photo_format_and_reference_is_empty(scenes):
    s = scenes[0]
    assert s.reference.dtype == np.uint8 and s.reference.shape == (SMALL[1], SMALL[0], 3)
    assert len(s.references) == 2 and len(s.photos) == 8
    assert all(p.image.shape == s.reference.shape for p in s.photos)
    assert s.zone("seat").expected == Expected(item="cart", min_count=1, max_count=1)
    times = [p.captured_at for p in s.photos]
    assert times == sorted(times) and len(set(times)) == len(times)


def test_cameras_vary():
    cams = {S.make_layout(seed, SMALL).camera.height // 1 for seed in range(10_000, 10_004)}
    assert len(cams) >= 3


# ---------------------------------------------------------------- 정답 사실


def _layout_and_rect(zone_id: str, seed: int = 10_005):
    lay = S.make_layout(seed, SMALL)
    return lay, lay.spec(zone_id).rect, lay.spec(zone_id).zone


def _render(lay, boxes):
    return S.render(lay, boxes, S.Conditions(noise=0.0, jpeg_quality=None), np.random.default_rng(0))


def test_box_inside_aisle_overlaps_floor():
    lay, r, zone = _layout_and_rect("aisle")
    box = S.Box(x=(r[0] + r[2]) / 2, y=(r[1] + r[3]) / 2, w=0.4, l=0.4, h=0.5)
    _, truth = _render(lay, [box])
    t = truth["aisle"]
    (o,) = t.objects
    assert o.inside_ratio == pytest.approx(1.0) and o.zone_ratio > 0
    assert o.intrusion_m > 0.15 and o.outside_m == 0 and not o.crosses_line
    assert o.screen_cover > 0 and o.visible_ratio == pytest.approx(1.0)
    assert t.floor_occupied and t.screen_only_cover == 0
    assert expected_value(zone, t) is Value.OBJECT_PRESENT


def test_tall_box_in_front_covers_only_on_screen():
    lay, r, zone = _layout_and_rect("aisle")
    box = S.Box(x=(r[0] + r[2]) / 2, y=r[1] - 0.1 - 0.3, w=0.6, l=0.6, h=1.6)  # 바닥면은 선 앞 10cm에서 끝난다
    _, truth = _render(lay, [box])
    t = truth["aisle"]
    (o,) = t.objects
    assert o.inside_ratio == 0 and o.intrusion_m == 0 and o.gap_m == pytest.approx(0.1, abs=1e-6)
    assert o.screen_cover > 0 and t.screen_only_cover > 0 and t.screen_only
    assert not t.floor_occupied
    v = expected_value(zone, t)
    assert v is (Value.UNSEEN if t.screen_only_cover >= 0.5 else Value.NORMAL)


def test_box_across_the_line():
    lay, r, zone = _layout_and_rect("aisle")
    box = S.Box(x=(r[0] + r[2]) / 2, y=r[3] - 0.1 + 0.2, w=0.4, l=0.4, h=0.4)  # 먼 쪽 선을 10cm 넘어 들어옴
    _, truth = _render(lay, [box])
    (o,) = truth["aisle"].objects
    assert o.crosses_line and o.intrusion_m == pytest.approx(0.1, abs=1e-3)
    assert 0 < o.inside_ratio < 1
    assert expected_value(zone, truth["aisle"]) is Value.OBJECT_PRESENT
    # 들어온 깊이가 마진 근처면 애매해서 뺀다
    assert expected_value(zone, truth["aisle"], TruthCriteria(margin_m=0.1)) is None


def test_seat_values_from_facts():
    lay, r, zone = _layout_and_rect("seat")
    cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
    cart = S.Box(x=cx, y=cy, w=0.6, l=0.6, h=0.5, item="cart")
    _, inside = _render(lay, [cart])
    over = S.Box(x=r[2] + 0.2 - 0.3, y=cy, w=0.6, l=0.6, h=0.5, item="cart")  # 오른쪽 선을 20cm 넘음
    _, crossing = _render(lay, [over])
    _, empty = _render(lay, [])
    assert expected_value(zone, inside["seat"]) is Value.NORMAL
    assert crossing["seat"].objects[0].outside_m == pytest.approx(0.2, abs=1e-6)
    assert expected_value(zone, crossing["seat"]) is Value.OVER_LINE
    assert expected_value(zone, empty["seat"]) is Value.EMPTY_HOME
    other = S.Box(x=cx, y=cy, w=0.5, l=0.5, h=0.4, item="box")
    _, wrong = _render(lay, [other])
    assert expected_value(zone, wrong["seat"]) is Value.WRONG_ITEM


def test_criteria_change_without_relabeling():
    zone = _zone("a", ZoneKind.KEEP_CLEAR)
    t = ZoneTruth("a", (ObjectFact(inside_ratio=0.2, intrusion_m=0.12),))
    assert expected_value(zone, t) is Value.OBJECT_PRESENT
    assert expected_value(zone, t, TruthCriteria(margin_m=0.2)) is Value.NORMAL
    hidden = ZoneTruth("a", screen_only_cover=0.6)
    assert expected_value(zone, hidden) is Value.UNSEEN
    assert expected_value(zone, hidden, TruthCriteria(unseen_cover=0.8)) is Value.NORMAL


def test_generated_scenes_contain_the_planned_changes(scenes):
    tags = {t for s in scenes for p in s.photos for z in p.truth.values() for t in z.tags + p.tags}
    for t in (S.T_INSIDE, S.T_COVER_NEAR, S.T_SEAT_OVER, S.T_SCREEN_ONLY, S.T_FLOOR_HIT, S.T_LIGHT_GAIN, S.T_LIGHT_SIDE, S.T_SHAKE):
        assert t in tags
    # 화면에서만 가린 구역은 바닥 겹침 없이 가림만 있다
    for s in scenes:
        for p in s.photos:
            for z in p.truth.values():
                for o in z.objects:
                    if o.role == S.T_COVER_NEAR and o.screen_cover:
                        assert not o.on_floor


def test_floor_like_colors_exist():
    colors = set()
    for seed in range(10_000, 10_006):
        s = S.make_scene(seed, size=(160, 90), photos=8, references=1)
        colors |= {o.floor_like for p in s.photos for z in p.truth.values() for o in z.objects}
    assert True in colors


# ---------------------------------------------------------------- 채점


def test_always_normal_misses_everything(scenes):
    r = score(Constant(NORMAL), scenes)
    for q in (1, 2, 3):
        p = r.questions[q].photo
        assert p["miss"].n > 0 and p["false_alarm"].n > 0
        assert p["miss"].rate == 1.0 and p["false_alarm"].rate == 0.0
        assert p["abstain"].k == 0


def test_always_alarm_is_the_opposite(scenes):
    r = score(Constant(ALARM), scenes)
    for q in (1, 2):
        p = r.questions[q].photo
        assert p["miss"].rate == 0.0 and p["false_alarm"].rate == 1.0
    r3 = score(Constant({ZoneKind.KEEP_CLEAR: Value.OBJECT_PRESENT, ZoneKind.HOME: Value.OVER_LINE}), scenes)
    p = r3.questions[3].photo
    assert p["miss"].rate == 0.0 and p["false_alarm"].rate == 1.0
    assert "찍는 것보다 못함" in r3.questions[3].status


def test_oracle_is_perfect(scenes):
    r = score(Oracle(scenes), scenes)
    for q in (1, 2, 3):
        res = r.questions[q]
        assert res.photo["miss"].k == 0 and res.photo["false_alarm"].k == 0 and res.photo["abstain"].k == 0
        assert res.photo["unseen_hit"].k == res.photo["unseen_hit"].n
        assert res.scene["miss"].k == 0 and res.scene["false_alarm"].k == 0
        assert not res.enough and res.status.startswith("판정 보류")  # 3장면은 50장면에 못 미친다
    assert r.failures() == []


def test_always_unseen_is_all_abstain(scenes):
    r = score(Constant(UNSEEN), scenes)
    p = r.questions[1].photo
    assert p["abstain"].rate == 1.0 and p["miss"].n == 0 and p["false_alarm"].n == 0
    assert p["unseen_hit"].k == p["unseen_hit"].n


def _zone(zid, kind, polygon=((0, 0), (8, 0), (8, 8), (0, 8))):
    return Zone(zid, zid, kind, Importance.NORMAL, tuple(map(tuple, polygon)), timedelta(minutes=5), timedelta(minutes=30),
                Expected("cart", 1, 1) if kind is ZoneKind.HOME else None)


PRESENT = ZoneTruth("a", (ObjectFact(inside_ratio=1.0, intrusion_m=0.3),))
EMPTY = ZoneTruth("a")
HIDDEN = ZoneTruth("a", unseen=True)
EDGE = ZoneTruth("a", (ObjectFact(inside_ratio=0.1, intrusion_m=0.05),))  # 마진 경계: 애매함


class Scripted:
    """사진의 첫 화소 값으로 미리 정한 답을 낸다."""

    name = "scripted"

    def __init__(self, answers):
        self.answers = answers

    def fit(self, references):
        pass

    def inspect(self, image, captured_at, zones):
        return [Observation(z.id, captured_at, self.answers[int(image[0, 0, 0])]) for z in zones]


def _micro():
    zone = _zone("a", ZoneKind.KEEP_CLEAR)
    t0 = datetime(2026, 1, 5, 9)

    def photo(i, truth):
        return Photo(t0 + timedelta(minutes=i), np.full((8, 8, 3), i, np.uint8), {"a": truth}, name=str(i))

    a = Scene("A", (zone,), [np.zeros((8, 8, 3), np.uint8)],
              [photo(1, PRESENT), photo(2, EMPTY), photo(3, PRESENT), photo(4, HIDDEN)])
    b = Scene("B", (zone,), [np.zeros((8, 8, 3), np.uint8)],
              [photo(5, PRESENT), photo(6, EMPTY), photo(7, HIDDEN), photo(8, EDGE)])
    answers = {1: Value.UNSEEN, 2: Value.NORMAL, 3: Value.OBJECT_PRESENT, 4: Value.UNSEEN,
               5: Value.NORMAL, 6: Value.OBJECT_PRESENT, 7: Value.NORMAL, 8: Value.NORMAL}
    return [a, b], Scripted(answers)


def test_abstain_and_unseen_counting():
    scenes, insp = _micro()
    r = score(insp, scenes, questions=(1,))
    q = r.questions[1]
    p = q.photo
    assert (p["miss"].k, p["miss"].n) == (1, 2)  # 1번 사진의 포기는 놓침 계산에서 빠진다
    assert (p["false_alarm"].k, p["false_alarm"].n) == (1, 2)
    assert (p["abstain"].k, p["abstain"].n) == (1, 5)
    assert (p["unseen_hit"].k, p["unseen_hit"].n) == (1, 2)
    assert q.skipped == 1 and q.positives == 3 and q.negatives == 2 and q.unseen_truth == 2
    s = q.scene
    assert (s["miss"].k, s["miss"].n) == (1, 2)
    assert (s["false_alarm"].k, s["false_alarm"].n) == (1, 2)
    assert (s["abstain"].k, s["abstain"].n) == (1, 2)
    assert (s["unseen_hit"].k, s["unseen_hit"].n) == (1, 2)
    assert {row.photo for row in r.failures()} == {"1", "5", "6", "7"}


def _cart(n=1, **kw):
    return tuple(ObjectFact(item="cart", inside_ratio=1.0, **kw) for _ in range(n))


# 이름 → 지정석(대차 1개)의 정답 사실. 기대 값은 _home_value가 낸다
SEAT_TRUTHS = {
    "normal": ZoneTruth("s", _cart()),
    "over": ZoneTruth("s", _cart(crosses_line=True)),
    "empty": ZoneTruth("s"),
    "wrong": ZoneTruth("s", (ObjectFact(item="box", inside_ratio=1.0),)),
    "many": ZoneTruth("s", _cart(2)),
    "hidden": ZoneTruth("s", unseen=True),
    "half": ZoneTruth("s", (ObjectFact(item="cart", inside_ratio=0.3),)),  # 반쯤 걸침: 애매함
}


def _score_seat(*pairs, zone=None, source="synthetic", meta=None):
    """(정답 이름, 부품의 값) 줄을 사진 한 장씩으로 만들어 채점한다."""
    zone = zone or _zone("s", ZoneKind.HOME)
    t0 = datetime(2026, 1, 5, 9)
    photos = [Photo(t0 + timedelta(minutes=i), np.full((8, 8, 3), i, np.uint8), {"s": SEAT_TRUTHS[name]}, name=f"{i}-{name}")
              for i, (name, _) in enumerate(pairs)]
    scene = Scene("S", (zone,), [np.zeros((8, 8, 3), np.uint8)], photos, source=source, meta=meta or {})
    return score(Scripted({i: value for i, (_, value) in enumerate(pairs)}), [scene])


def _kn(rate):
    return rate.k, rate.n


def test_wrong_item_question():
    r = _score_seat(
        ("wrong", Value.WRONG_ITEM), ("wrong", Value.NORMAL), ("wrong", Value.EMPTY_HOME), ("wrong", Value.UNSEEN),
        ("normal", Value.NORMAL), ("normal", Value.WRONG_ITEM), ("over", Value.OVER_LINE), ("many", Value.COUNT_MISMATCH),
        ("empty", Value.WRONG_ITEM), ("half", Value.WRONG_ITEM), ("hidden", Value.UNSEEN), ("hidden", Value.WRONG_ITEM),
    )
    q = r.questions[4]
    assert _kn(q.photo["miss"]) == (2, 3)  # '정상'과 '자리 비움'. 포기는 뺀다
    assert _kn(q.photo["false_alarm"]) == (1, 4)  # 등록한 물건이 있는 자리: 정상 2, 선 걸침, 수량 다름
    assert _kn(q.photo["abstain"]) == (1, 8)
    assert _kn(q.photo["unseen_hit"]) == (1, 2)
    assert q.positives == 4 and q.negatives == 4 and q.skipped == 1
    assert not any(row.question == 4 and row.photo.endswith("empty") for row in r.rows)  # 빈 자리는 대상이 아니다


def test_count_question():
    r = _score_seat(
        ("many", Value.COUNT_MISMATCH), ("many", Value.NORMAL), ("many", Value.OVER_LINE), ("many", Value.UNSEEN),
        ("normal", Value.NORMAL), ("normal", Value.COUNT_MISMATCH), ("over", Value.OVER_LINE),
        ("empty", Value.COUNT_MISMATCH), ("wrong", Value.COUNT_MISMATCH), ("half", Value.COUNT_MISMATCH), ("hidden", Value.NO_PHOTO),
    )
    q = r.questions[5]
    assert _kn(q.photo["miss"]) == (2, 3)
    assert _kn(q.photo["false_alarm"]) == (1, 3)
    assert _kn(q.photo["abstain"]) == (1, 7)
    assert _kn(q.photo["unseen_hit"]) == (1, 1)
    assert q.positives == 4 and q.negatives == 3 and q.skipped == 1
    assert {row.photo.split("-")[1] for row in r.rows if row.question == 5} == {"many", "normal", "over", "half", "hidden"}


def test_count_below_minimum_is_a_mismatch():
    zone = Zone("s", "s", ZoneKind.HOME, Importance.NORMAL, ((0, 0), (8, 0), (8, 8), (0, 8)),
                timedelta(minutes=5), timedelta(minutes=30), Expected("cart", 2, 3))
    r = _score_seat(("normal", Value.NORMAL), ("many", Value.NORMAL), zone=zone)  # 1개는 모자라고 2개는 맞다
    assert _kn(r.questions[5].photo["miss"]) == (1, 1) and _kn(r.questions[5].photo["false_alarm"]) == (0, 1)


def test_seat_questions_skip_keep_clear_zones():
    scenes, insp = _micro()
    r = score(insp, scenes)
    assert set(r.questions) == {1, 2, 3, 4, 5}
    assert r.questions[4].scenes == 0 and r.questions[5].scenes == 0


def test_generated_data_reports_numbers_only():
    pairs = [("wrong", Value.WRONG_ITEM), ("normal", Value.NORMAL)]
    r = _score_seat(*pairs, source="generated", meta={"truth_status": "draft"})
    assert r.questions[4].status == "판정 보류(생성 이미지는 숫자만 적음)"
    assert "목표 달성" not in r.to_text() and "초안" in r.to_text() and r.data["draft_scenes"] == 1
    plain = _score_seat(*pairs)
    assert "목표 달성" in plain.questions[4].status and "초안" not in plain.to_text()


def test_missing_observation_counts_as_abstain():
    scenes, _ = _micro()

    class Silent:
        def fit(self, references):
            pass

        def inspect(self, image, captured_at, zones):
            return []

    r = score(Silent(), scenes, questions=(1,))
    assert r.missing_observations == 8
    assert r.questions[1].photo["abstain"].rate == 1.0


def test_wilson_known_values():
    lo, hi = wilson(5, 10)
    assert lo == pytest.approx(0.2366, abs=1e-4) and hi == pytest.approx(0.7634, abs=1e-4)
    lo, hi = wilson(0, 10)
    assert lo == 0.0 and hi == pytest.approx(0.2775, abs=1e-4)
    lo, hi = wilson(10, 10)
    assert lo == pytest.approx(0.7225, abs=1e-4) and hi == 1.0
    assert wilson(0, 0) == (0.0, 1.0)


def test_report_outputs(scenes):
    r = score(Constant(NORMAL), scenes)
    d = r.to_dict(with_rows=True)
    json.dumps(d, ensure_ascii=False)  # JSON으로 저장할 수 있다
    assert d["data"] == {"scenes": 3, "photos": 24, "sources": {"synthetic": 3}}
    assert d["timing"]["photos"] == 24 and d["timing"]["mean_s"] >= 0
    text = r.to_text()
    assert "놓침" in text and "변화의 종류별" in text and S.T_INSIDE in text
    assert S.T_LIGHT_ONLY in r.by_tag or S.T_NOTHING in r.by_tag
    inside = r.by_tag[S.T_INSIDE][1]
    assert inside["miss"].n > 0 and inside["miss"].rate == 1.0


# ---------------------------------------------------------------- 폴더에서 읽기


def test_folder_round_trip(tmp_path):
    s = S.make_scene(10_002, size=(160, 90), photos=3, references=2, write_to=tmp_path / "scene")
    back = load_scene(tmp_path / "scene")
    assert back.scene_id == s.scene_id and back.source == "synthetic" and back.meta == s.meta
    assert back.zones == s.zones
    assert all(np.array_equal(a, b) for a, b in zip(s.references, back.references))
    for p, q in zip(s.photos, back.photos):
        assert np.array_equal(p.image, q.image)
        assert p.truth == q.truth and p.tags == q.tags and p.captured_at == q.captured_at
    assert [x.scene_id for x in load_scenes(tmp_path)] == [s.scene_id]


def test_folder_with_hand_labels(tmp_path):
    folder = tmp_path / "생성-01"  # 한글 경로도 읽는다
    folder.mkdir()
    before = np.full((40, 60, 3), 120, np.uint8)
    after = before.copy()
    after[10:20, 10:20] = 30
    cv2.imencode(".png", before)[1].tofile(str(folder / "before.png"))
    cv2.imencode(".png", after)[1].tofile(str(folder / "after.png"))
    doc = {
        "scene_id": "gen-01",
        "source": "generated",
        "zones": [
            {"id": "aisle", "name": "통로", "kind": "keep_clear", "polygon": [[5, 5], [30, 5], [30, 35], [5, 35]]},
            {"id": "seat", "name": "대차 자리", "kind": "home", "polygon": [[35, 5], [55, 5], [55, 35], [35, 35]],
             "expected": {"item": "cart", "min_count": 1}},
        ],
        "references": ["before.png"],
        "photos": [
            {"file": "after.png", "truth": {
                "aisle": {"objects": [{"item": "box", "inside_ratio": 1.0}]},
                "seat": {"objects": [{"item": "cart", "inside_ratio": 0.8, "crosses_line": True}]},
            }},
        ],
    }
    (folder / "scene.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    s = load_scene(folder)
    assert s.source == "generated" and np.array_equal(s.photos[0].image, after)
    assert s.zone("aisle").grace == timedelta(minutes=30)  # 빠진 값은 ZONE_DEFAULTS로 채운다
    p = s.photos[0]
    assert s.expected(p, "aisle") is Value.OBJECT_PRESENT
    assert s.expected(p, "seat") is Value.OVER_LINE
    r = score(Oracle([s]), [s])
    assert r.questions[1].photo["miss"].k == 0 and r.data["sources"] == {"generated": 1}


def test_folder_rejects_unknown_zone_in_truth(tmp_path):
    img = np.zeros((10, 10, 3), np.uint8)
    cv2.imencode(".png", img)[1].tofile(str(tmp_path / "b.png"))
    doc = {"zones": [{"id": "a", "kind": "keep_clear", "polygon": [[0, 0], [5, 0], [5, 5]]}],
           "references": ["b.png"], "photos": [{"file": "b.png", "truth": {"zz": {"objects": []}}}]}
    (tmp_path / "scene.json").write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ValueError):
        load_scene(tmp_path)
