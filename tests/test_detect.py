"""물건 탐지로 지정석의 종류와 개수를 보는 판정(질문 4·5). 탐지 결과는 손으로 적은 가짜다. ref: D-08의 결정 4번"""
import json
from datetime import datetime, timedelta

import cv2
import numpy as np
import pytest

from zonecheck.core.types import Expected, Importance, UnseenReason, Value, Zone, ZoneKind
from zonecheck.evalkit.__main__ import stored_predictions
from zonecheck.judge.aligned import AlignedFilter
from zonecheck.judge.base import Change, Question, Verdict
from zonecheck.judge.detect import DETECTIONS_FORMAT, Detection, DetectionJudge, StoredDetector, kind_of, photo_key
from zonecheck.judge.inspector import BasicInspector
from zonecheck.service.runner import build_inspector
from zonecheck.service.settings import ServiceSettings

AT = datetime(2026, 12, 22, 9, 0)
SEAT = ((100.0, 100.0), (200.0, 100.0), (200.0, 200.0), (100.0, 200.0))
PHOTO = np.zeros((300, 400, 3), np.uint8)


def seat(expected=Expected("대차", 1, 1), kind=ZoneKind.HOME, importance=Importance.NORMAL) -> Zone:
    return Zone("z", "자리", kind, importance, SEAT, timedelta(minutes=5), timedelta(minutes=30), expected, True)


def item(kind: str, x=150.0, foot=190.0, score=0.8) -> Detection:
    """바닥 중심이 (x, foot) 언저리인 30×40 물건."""
    return Detection(kind, (x - 15, foot - 40, x + 15, foot), score)


def stored(*found: Detection, photo=PHOTO) -> DetectionJudge:
    return DetectionJudge(StoredDetector("fake", {photo_key(photo): found}))


class FixedFilter:
    name, version = "fixed", "1"

    def __init__(self, changed=True):
        self.changed = changed

    def fit(self, references):
        pass

    def check(self, image, zone):
        return Change(True, self.changed, 0.4)


class FixedFloor:
    """바닥 기준 판정의 답을 정해 둔 가짜."""

    name, version = "floor", "1"
    answers = frozenset({Question.FLOOR_INSIDE, Question.SEAT_EMPTY})

    def __init__(self, empty=Value.NORMAL, inside=Value.NORMAL, branch="not_floor", similarity=0.1):
        self.empty, self.inside = empty, inside
        self.seat = {"branch": branch, "floor_similarity": similarity, "note": "바닥 기준"}

    def judge(self, reference, image, zone, change, question):
        if question is Question.SEAT_EMPTY:
            return Verdict(self.empty, None, 0.9, dict(self.seat))
        reason = UnseenReason.UNDECIDED if self.inside is Value.UNSEEN else None
        return Verdict(self.inside, reason, 0.9, {"note": "바닥 기준"})


def look(items, floor=None, changed=True, zone=None, photo=PHOTO):
    inspector = BasicInspector(FixedFilter(changed), floor or FixedFloor(), items)
    inspector.fit([PHOTO])
    return inspector.inspect(photo, AT, [zone or seat()])[0]


@pytest.mark.parametrize(
    "name, kind",
    [("대차", "cart"), ("통", "drum"), ("드럼통", "drum"), ("종이 상자", "box"), ("Pallet", "pallet"), ("소화기", None), ("통로", None)],
)
def test_registered_names_map_to_detector_kinds(name, kind):
    assert kind_of(name) == kind


def test_registered_item_in_its_seat_is_normal():
    assert look(stored(item("cart"))).value is Value.NORMAL


def test_another_kind_in_the_seat_is_wrong_item():
    got = look(stored(item("box")))
    assert got.value is Value.WRONG_ITEM
    assert got.evidence["judge"]["note"] == "미리 계산한 탐지 결과: 상자 1개 (등록한 것은 대차)"


@pytest.mark.parametrize(
    "low, high, n, value",
    [
        (1, 1, 2, Value.COUNT_MISMATCH),
        (2, 3, 1, Value.COUNT_MISMATCH),
        (2, 3, 2, Value.NORMAL),
        (None, 1, 2, Value.COUNT_MISMATCH),
        (2, None, 5, Value.NORMAL),
        (None, None, 3, Value.NORMAL),
    ],
)
def test_count_is_compared_with_the_registered_range(low, high, n, value):
    found = [item("drum", x=115 + 15 * i) for i in range(n)]
    assert look(stored(*found), zone=seat(Expected("통", low, high))).value is value


def test_items_standing_outside_or_with_low_score_are_not_counted():
    found = [item("cart"), item("cart", x=260), item("cart", foot=240), item("cart", x=130, score=0.2)]
    assert look(stored(*found)).value is Value.NORMAL


def test_nothing_found_reads_as_empty_only_when_the_spot_looks_like_the_floor():
    assert look(stored(), FixedFloor(similarity=0.75)).value is Value.EMPTY_HOME
    assert look(stored(), FixedFloor(similarity=0.3)).value is Value.WRONG_ITEM
    # 다른 종류를 찾았으면 바닥과 닮았어도 다른 물건이다(바닥과 색이 비슷한 상자)
    assert look(stored(item("box")), FixedFloor(similarity=0.75)).value is Value.WRONG_ITEM


@pytest.mark.parametrize(
    "floor, changed, value",
    [
        (FixedFloor(empty=Value.EMPTY_HOME), True, Value.EMPTY_HOME),
        (FixedFloor(inside=Value.UNSEEN), True, Value.UNSEEN),
        (FixedFloor(branch="item_unchanged"), True, Value.NORMAL),  # 탐지가 놓쳐도 물건은 그대로 있다
        (FixedFloor(branch="unchanged"), False, Value.NORMAL),
    ],
)
def test_floor_answers_that_the_detector_does_not_overrule(floor, changed, value):
    got = look(stored(item("box")), floor, changed)
    assert got.value is value and "answered" not in got.evidence["judge"]


@pytest.mark.parametrize("zone", [seat(None), seat(Expected("소화기", 1, 1))])
def test_seats_without_a_detectable_kind_keep_the_floor_answer(zone):
    got = look(stored(item("box")), zone=zone)
    assert got.value is Value.NORMAL and got.evidence["judge"]["note"] == "바닥 기준"


def test_photo_without_a_stored_result_keeps_the_floor_answer():
    other = np.full_like(PHOTO, 9)
    got = look(stored(item("box")), photo=other)
    assert got.value is Value.NORMAL and got.evidence["judge"]["note"] == "바닥 기준"
    assert got.evidence["items"]["answered"] is False


AFTER = np.full_like(PHOTO, 9)


def over_line(before, now, photo=AFTER, change=None, zone=None):
    """바닥 기준이 '선 걸침'이라고 한 자리. before와 now는 기준 사진과 지금 사진에서 찾은 물건이다."""
    items = DetectionJudge(StoredDetector("fake", {photo_key(PHOTO): before, photo_key(AFTER): now}))
    return look(items, FixedFloor(inside=Value.OVER_LINE), photo=photo, zone=zone)


def test_item_still_in_its_place_is_only_hidden_by_something_in_front():
    got = over_line([item("cart")], [item("cart"), item("pallet", x=170, foot=260)])
    assert got.value is Value.NORMAL and got.evidence["judge"]["place"] == "same"


def test_item_moved_within_the_seat_stays_over_line():
    assert over_line([item("cart", foot=170)], [item("cart", foot=198)]).value is Value.OVER_LINE


def test_item_standing_just_outside_leaves_the_seat_empty():
    moved = item("cart", foot=222)  # 화면에서는 칸에 겹치지만 바닥 가운데는 칸 밖이다
    got = over_line([item("cart", foot=170)], [moved])
    assert got.value is Value.EMPTY_HOME and got.evidence["judge"]["place"] == "outside"
    assert over_line([item("cart", foot=170)], [moved, item("box")]).value is Value.WRONG_ITEM


def test_neighbour_in_its_own_place_is_not_taken_for_the_missing_item():
    neighbour = item("cart", foot=222)
    assert over_line([item("cart", foot=170), neighbour], [neighbour]).value is Value.OVER_LINE


def test_over_line_stays_without_evidence():
    assert over_line([item("cart")], []).value is Value.OVER_LINE  # 탐지가 놓쳤다
    assert over_line([], [item("cart")]).value is Value.OVER_LINE  # 기준 사진에서 찾지 못했다
    assert over_line([item("cart")], [item("cart")], photo=np.full_like(PHOTO, 5)).value is Value.OVER_LINE  # 저장된 결과가 없다


def test_place_follows_the_shake_correction():
    shifted = Change(True, True, 0.4, warp=np.array([[1, 0, 60.0], [0, 1, 0]]))
    judge = DetectionJudge(StoredDetector("fake", {photo_key(PHOTO): [item("cart")], photo_key(AFTER): [item("cart", x=210)]}))
    assert judge.place(PHOTO, AFTER, seat(), shifted).value == "same"


def test_detections_follow_the_shake_correction():
    """사진이 흔들려 밀렸으면 받은 사진에서 찾은 물건을 밀린 만큼 되돌려 구역과 견준다."""
    shifted = Change(True, True, 0.4, warp=np.array([[1, 0, 60.0], [0, 1, 0]]))
    ask = lambda d, change: stored(d).judge(PHOTO, PHOTO, seat(), change, Question.ITEM_KIND).value  # noqa: E731
    assert ask(item("cart", x=230), shifted) is Value.NORMAL
    assert ask(item("cart", x=230), Change(True, True, 0.4)) is Value.WRONG_ITEM


def test_filter_reports_how_the_photo_moved_in_photo_pixels():
    rng = np.random.default_rng(7)
    base = cv2.resize(rng.integers(40, 220, (45, 80, 3), np.uint8), (1920, 1080), interpolation=cv2.INTER_CUBIC)
    moved = cv2.warpAffine(base, np.float32([[1, 0, 12], [0, 1, -6]]), (1920, 1080), borderMode=cv2.BORDER_REPLICATE)
    f = AlignedFilter()
    f.fit([base])
    change = f.check(moved, seat())
    assert change.usable and change.warp is not None
    at = change.warp @ [900, 500, 1]  # 기준 사진의 (900, 500)은 받은 사진의 (912, 494)에 있다
    assert at == pytest.approx([912, 494], abs=2)
    assert "warp" not in change.detail  # 근거는 JSON으로 저장된다


def test_stored_file_round_trip_and_service_wiring(tmp_path):
    path = tmp_path / "detections.json"
    photo = {"source": "a.jpg", "boxes": [{"cls": "box", "xyxy": [135, 150, 165, 190], "score": 0.8}]}
    path.write_text(json.dumps({"format": DETECTIONS_FORMAT, "model": "fake", "photos": {photo_key(PHOTO): photo}}), encoding="utf-8")
    inspector = build_inspector(ServiceSettings(data_dir=tmp_path, detections_file=path))
    assert inspector.items.detector.precomputed and "detect-stored-fake" in inspector.label
    assert [d.kind for d in inspector.items.detector.detect(PHOTO.copy())] == ["box"]
    assert build_inspector(ServiceSettings(data_dir=tmp_path)).items is None
    assert ServiceSettings.from_env({"ZONECHECK_DETECTIONS_FILE": str(path)}).detections_file == path


def test_stored_file_of_another_format_is_refused(tmp_path):
    path = tmp_path / "detections.json"
    path.write_text('{"format": "zonecheck-boxes/1"}', encoding="utf-8")
    with pytest.raises(ValueError, match="형식"):
        StoredDetector.load(path)
    with pytest.raises(ValueError, match="읽지 못했습니다"):
        StoredDetector.load(tmp_path / "없음.json")


def test_predictions_saved_beside_the_photos_can_be_scored(tmp_path):
    scene = tmp_path / "장면"
    scene.mkdir()
    (scene / "scene.json").write_text("{}", encoding="utf-8")
    cv2.imencode(".png", PHOTO)[1].tofile(str(scene / "a.png"))
    with pytest.raises(ValueError, match="하나여야"):
        stored_predictions(tmp_path, "fake")
    boxes = [{"cls": "drum", "xyxy": [1, 2, 3, 4], "score": 0.5}]
    (scene / "pred.fake-1.json").write_text(json.dumps({"images": {"a.png": {"boxes": boxes}}}), encoding="utf-8")
    assert stored_predictions(tmp_path, "fake").detect(PHOTO) == (Detection("drum", (1, 2, 3, 4), 0.5),)
