"""사진을 읽는 판정: 거름망(정렬·조명 보정), 판정 자리(아래 경계, 화면 기준), 둘을 묶은 흐름.

앞부분은 손으로 그린 '달라진 화소' 지도로 판정 규칙만 보고, 뒷부분은 합성 장면(tests/scenes.py)으로 전체 흐름을 본다.
합성 장면의 정답은 상자의 바닥면이 구역의 바닥과 겹치는 넓이로 계산한다. 장면의 시드는 scenes.TEST_SEED 하나다.
"""
import json
import sys
import zlib
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent))
import scenes as S  # noqa: E402

from zonecheck.core.types import Importance, UnseenReason, Value, Zone, ZoneKind  # noqa: E402
from zonecheck.judge.aligned import AlignedFilter  # noqa: E402
from zonecheck.judge.base import Change, Question  # noqa: E402
from zonecheck.judge.floor import BottomEdgeJudge, ScreenJudge  # noqa: E402
from zonecheck.judge.inspector import BasicInspector  # noqa: E402
from zonecheck.judge.params import AlignedParams, FloorParams  # noqa: E402

AT = datetime(2026, 12, 20, 9, 0)


# ---------------------------------------------------------------------------
# 판정 규칙: 손으로 그린 지도
# ---------------------------------------------------------------------------

SHAPE = (360, 640)
# 화면에서 사다리꼴로 보이는 바닥 구역. 위(먼 쪽) y=150, 아래(가까운 쪽) y=220
TRAPEZOID = ((250.0, 150.0), (390.0, 150.0), (420.0, 220.0), (220.0, 220.0))


def zone_of(kind: ZoneKind, polygon=TRAPEZOID, id: str = "z") -> Zone:
    return Zone(id, id, kind, Importance.NORMAL, tuple(polygon), timedelta(minutes=5), timedelta(minutes=30))


def drawn(*polygons, shape=SHAPE) -> Change:
    """다각형들을 달라진 화소로 칠한 거름망의 답."""
    mask = np.zeros(shape, np.uint8)
    for polygon in polygons:
        cv2.fillPoly(mask, [np.array(polygon, np.int32)], 1)
    return Change(True, True, 0.2, mask.astype(bool))


def block(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def ask(change: Change, kind=ZoneKind.KEEP_CLEAR, question=Question.FLOOR_INSIDE, judge=None, polygon=TRAPEZOID):
    return (judge or BottomEdgeJudge()).judge(None, None, zone_of(kind, polygon), change, question)


def test_blob_standing_inside_the_zone_is_object_present():
    verdict = ask(drawn(block(300, 120, 340, 200)))
    assert verdict.value is Value.OBJECT_PRESENT
    assert verdict.evidence["inside_ratio"] == 1.0
    assert verdict.evidence["blob_box"] == [300, 120, 340, 200]
    assert verdict.evidence["blob_area"] == 41 * 81
    assert verdict.confidence == 1.0


def test_blob_standing_in_front_only_occludes_the_zone():
    """아래 경계가 구역보다 카메라 쪽에 있다: 물건은 구역 밖에 서서 화면에서만 가린다."""
    change = drawn(block(300, 160, 340, 260))
    verdict = ask(change)
    assert verdict.value is Value.NORMAL
    assert verdict.evidence["occluding"] is True and "가림" in verdict.evidence["note"]
    assert verdict.evidence["outside_ratio"] == 1.0
    assert ask(change, judge=ScreenJudge()).value is Value.OBJECT_PRESENT  # 화면 기준은 물건 있음으로 본다


def test_leaning_side_outline_is_not_taken_for_floor_contact():
    """옆에 선 키 큰 물건의 기운 윤곽은 구역 안을 지나가도 바닥에 닿은 곳이 아니다."""
    leaning = [(190, 240), (240, 240), (300, 110), (250, 110)]
    verdict = ask(drawn(leaning))
    assert verdict.value is Value.NORMAL and verdict.evidence["occluding"] is True
    assert verdict.evidence["steep_px"] > 20
    # 가파른 열을 빼지 않으면 그 윤곽이 구역 안의 바닥으로 읽힌다
    naive = BottomEdgeJudge(replace(FloorParams(), max_slope=float("inf")))
    assert ask(drawn(leaning), judge=naive).value is Value.OBJECT_PRESENT


def test_blob_resting_on_the_line_is_undecided():
    verdict = ask(drawn(block(300, 160, 340, 221)))
    assert (verdict.value, verdict.reason) == (Value.UNSEEN, UnseenReason.UNDECIDED)
    assert verdict.evidence["on_line_ratio"] == 1.0


def test_blob_coming_in_over_the_far_line_by_a_hair_is_undecided():
    """먼 쪽 선을 넘어 들어온 모양인데 아래 경계가 선에 걸렸다: 바닥이 구역 안인지 뒤인지 가를 수 없다."""
    verdict = ask(drawn(block(300, 90, 340, 151)))
    assert (verdict.value, verdict.reason) == (Value.UNSEEN, UnseenReason.UNDECIDED)


def test_blob_cut_by_the_bottom_of_the_photo_is_occluded():
    verdict = ask(drawn(block(300, 160, 340, 359)))
    assert (verdict.value, verdict.reason) == (Value.UNSEEN, UnseenReason.OCCLUDED)
    assert verdict.evidence["cut"] is True and verdict.evidence["cut_px"] == 41


def test_occluder_hiding_most_of_the_zone_is_occluded():
    verdict = ask(drawn(block(225, 140, 415, 300)))
    assert (verdict.value, verdict.reason) == (Value.UNSEEN, UnseenReason.OCCLUDED)
    assert verdict.evidence["covered"] > FloorParams().max_occluded_ratio


def test_fragment_inside_a_hole_of_the_occluder_is_not_a_separate_object():
    """색이 바닥과 비슷해 구멍이 난 덩어리: 구멍 속 조각의 아래 끝을 바닥으로 읽지 않는다."""
    # 앞에 선 물건의 테두리만 달라지고(가운데는 비었다) 그 안에 조각 하나가 구역 안에 있다
    frame = [block(300, 160, 304, 260), block(336, 160, 340, 260), block(300, 160, 340, 164), block(300, 256, 340, 260)]
    verdict = ask(drawn(*frame, block(312, 180, 328, 200)))
    assert verdict.value is Value.NORMAL and verdict.evidence["blobs"] == 1


def test_object_inside_wins_over_an_occluder_elsewhere():
    verdict = ask(drawn(block(260, 160, 290, 260), block(330, 150, 370, 200)))
    assert verdict.value is Value.OBJECT_PRESENT and verdict.evidence["blobs"] == 2


def test_specks_do_not_decide():
    """구역 넓이에 견줘 아주 작은 조각만 있으면 물건 있음이라고 하지 않는다."""
    verdict = ask(drawn(block(300, 180, 302, 182), block(350, 190, 352, 192)))
    assert (verdict.value, verdict.reason) == (Value.UNSEEN, UnseenReason.UNDECIDED)


def test_unchanged_zone_is_normal_and_unusable_change_is_unseen():
    quiet = Change(True, False, 0.0, np.zeros(SHAPE, bool))
    assert ask(quiet).value is Value.NORMAL
    blind = Change(False, False, 0.0, None, UnseenReason.MISALIGNED)
    for judge in (BottomEdgeJudge(), ScreenJudge()):
        verdict = ask(blind, judge=judge)
        assert (verdict.value, verdict.reason) == (Value.UNSEEN, UnseenReason.MISALIGNED)


def test_judges_refuse_questions_they_do_not_answer():
    for judge in (BottomEdgeJudge(), ScreenJudge()):
        assert judge.answers == {Question.FLOOR_INSIDE, Question.SEAT_EMPTY}
        with pytest.raises(ValueError):
            ask(drawn(block(300, 120, 340, 200)), question=Question.COUNT, judge=judge)


def test_large_photo_gives_the_same_answer_in_photo_coordinates():
    """계산은 줄인 크기로 하지만 근거의 좌표와 넓이는 원래 사진의 화소다."""
    big_zone = tuple((x * 3, y * 3) for x, y in TRAPEZOID)
    change = drawn(block(900, 360, 1020, 600), shape=(1080, 1920))
    verdict = ask(change, polygon=big_zone)
    assert verdict.value is Value.OBJECT_PRESENT
    assert verdict.evidence["blob_box"] == pytest.approx([900, 360, 1020, 600], abs=4)
    assert verdict.evidence["blob_area"] == pytest.approx(121 * 241, rel=0.05)


SEAT_BOX = block(280, 150, 380, 220)  # 화면에서 네모로 보이는 지정석


def test_seat_is_empty_when_unchanged_and_occupied_when_changed():
    quiet = Change(True, False, 0.001, np.zeros(SHAPE, bool))
    assert ask(quiet, ZoneKind.HOME, Question.SEAT_EMPTY, polygon=SEAT_BOX).value is Value.EMPTY_HOME
    there = drawn(block(290, 120, 370, 210))
    assert ask(there, ZoneKind.HOME, Question.SEAT_EMPTY, polygon=SEAT_BOX).value is Value.NORMAL


def test_seat_item_inside_the_line_is_normal_even_if_it_rises_over_the_far_line_on_screen():
    there = drawn(block(290, 100, 370, 210))
    verdict = ask(there, ZoneKind.HOME, polygon=SEAT_BOX)
    assert verdict.value is Value.NORMAL and verdict.evidence["inside_ratio"] == 1.0
    # 화면 기준은 키 때문에 선 밖으로 나간 것으로 본다
    assert ask(there, ZoneKind.HOME, judge=ScreenJudge(), polygon=SEAT_BOX).value is Value.OVER_LINE


@pytest.mark.parametrize("item", [block(290, 150, 370, 240), block(340, 130, 420, 210)], ids=["앞으로", "옆으로"])
def test_seat_item_with_its_bottom_past_the_line_is_over_line(item):
    verdict = ask(drawn(item), ZoneKind.HOME, polygon=SEAT_BOX)
    assert verdict.value is Value.OVER_LINE
    assert verdict.evidence["outside_ratio"] >= FloorParams().min_outside_ratio


# ---------------------------------------------------------------------------
# 합성 장면: 거름망과 전체 흐름
# ---------------------------------------------------------------------------

AISLE = S.rect(-0.6, 0.6, 4.4, 5.6)  # 카메라 정면의 통로
SIDE = S.rect(-3.0, -1.8, 4.4, 5.6)  # 왼쪽으로 치우친 통로
SEAT = S.rect(1.6, 2.6, 4.5, 5.5)  # 오른쪽의 지정석
GROUND = {"aisle": AISLE, "side": SIDE, "seat": SEAT}
ZONES = [
    S.make_zone("aisle", ZoneKind.KEEP_CLEAR, AISLE),
    S.make_zone("side", ZoneKind.KEEP_CLEAR, SIDE),
    S.make_zone("seat", ZoneKind.HOME, SEAT),
]
BROWN, RED, GREEN, BLUE = (70, 120, 170), (60, 60, 190), (60, 140, 60), (150, 90, 40)


def seat_item(x=2.1, y=5.0):
    return S.box(x, y, 0.8, 0.8, 0.7, color=BLUE)


BOXES = {
    "빈 장면": [],
    "통로 안": [S.box(0.1, 5.0, 0.5, 0.5, 0.6, color=RED)],
    "통로 안, 돌려 놓음": [S.box(-0.2, 4.9, 0.5, 0.4, 0.9, turn=30, color=BROWN)],
    "통로 앞의 키 큰 상자": [S.box(0.0, 3.8, 0.35, 0.35, 0.9, color=RED)],
    "통로 옆의 키 큰 상자": [S.box(-1.5, 4.85, 0.5, 0.5, 1.5, color=GREEN)],
    "통로 앞의 넓고 키 큰 상자": [S.box(0.0, 3.7, 0.9, 0.4, 1.3, color=RED)],
    "사진 아래에서 잘린 기둥": [S.box(0.0, 1.55, 0.15, 0.3, 2.2, color=BLUE)],
    "먼 쪽 선에 걸침": [S.box(0.0, 5.6, 0.5, 0.5, 0.6, color=RED)],
    "왼쪽 선에 걸침": [S.box(-0.6, 5.0, 0.5, 0.5, 0.6, color=RED)],
    "오른쪽 선에 걸침": [S.box(0.6, 5.0, 0.5, 0.5, 0.6, color=RED)],
    "앞쪽 선에 걸침": [S.box(0.0, 4.4, 0.5, 0.5, 0.6, color=RED)],
    "지정석에 놓임": [seat_item()],
    "지정석에서 앞으로 나감": [seat_item(y=4.6)],
    "지정석에서 오른쪽으로 나감": [seat_item(x=2.5)],
    "지정석에서 왼쪽으로 나감": [seat_item(x=1.7)],
    "지정석에서 뒤로 나감": [seat_item(y=5.4)],
}
LIGHTS = {
    "어두워짐": {"gain": 0.6},
    "밝아짐": {"gain": 1.35},
    "색온도": {"tint": [0.83, 1.0, 1.13]},
    "한쪽이 밝음": {"slope": 0.35},
}


class World:
    """한 번 등록한 장면. 바닥 기준과 화면 기준이 같은 거름망을 나눠 쓴다."""

    def __init__(self):
        self.tex = S.floor(S.TEST_SEED, GROUND.values())
        self.references = S.references(self.tex, S.TEST_SEED)
        self.filter = AlignedFilter()
        self.floor = BasicInspector(self.filter, BottomEdgeJudge())
        self.screen = BasicInspector(self.filter, ScreenJudge())
        self.floor.fit(self.references)
        self.screen.fit(self.references)
        self._photos: dict = {}

    def photo(self, name: str, light: str | None = None, shake=None) -> np.ndarray:
        key = (name, light, shake)
        if key not in self._photos:
            index = zlib.crc32(repr(key).encode()) % 10_000  # 시험을 도는 순서와 무관하게 같은 사진이 나오게 한다
            self._photos[key] = S.shot(self.tex, S.TEST_SEED * 100_000 + index, BOXES[name], LIGHTS.get(light), shake)
        return self._photos[key]

    def see(self, name: str, light: str | None = None, shake=None, by: str = "floor") -> dict:
        observations = getattr(self, by).inspect(self.photo(name, light, shake), AT, ZONES)
        return {o.zone_id: o for o in observations}


@pytest.fixture(scope="module")
def world():
    return World()


def truth(name: str, zone_id: str) -> float:
    """정답: 장면의 상자 바닥면이 구역과 겹친 넓이(m²)."""
    return max((S.overlap_area(b, GROUND[zone_id]) for b in BOXES[name]), default=0.0)


def test_empty_scene(world):
    seen = world.see("빈 장면")
    assert seen["aisle"].value is Value.NORMAL and seen["side"].value is Value.NORMAL
    assert seen["seat"].value is Value.EMPTY_HOME
    assert seen["aisle"].evidence["filter"]["score"] < AlignedParams().area


@pytest.mark.parametrize("name", ["통로 안", "통로 안, 돌려 놓음"])
def test_box_inside_the_aisle_is_object_present(world, name):
    assert truth(name, "aisle") > 0 and truth(name, "side") == 0
    seen = world.see(name)
    assert seen["aisle"].value is Value.OBJECT_PRESENT
    assert seen["aisle"].evidence["judge"]["inside_ratio"] > 0.5
    assert seen["side"].value is Value.NORMAL and seen["seat"].value is Value.EMPTY_HOME
    assert world.see(name, by="screen")["aisle"].value is Value.OBJECT_PRESENT


@pytest.mark.parametrize("name, zone_id", [("통로 앞의 키 큰 상자", "aisle"), ("통로 옆의 키 큰 상자", "side")])
def test_tall_box_outside_only_occludes(world, name, zone_id):
    """구역 밖에 세운 키 큰 상자가 화면에서 구역을 가린다: 바닥 기준은 정상, 화면 기준은 물건 있음."""
    assert truth(name, zone_id) == 0
    floor, screen = world.see(name)[zone_id], world.see(name, by="screen")[zone_id]
    assert floor.evidence["filter"]["changed"] is True  # 화면에서는 구역이 달라졌다
    assert floor.value is Value.NORMAL
    assert floor.evidence["judge"]["occluding"] is True and "가림" in floor.evidence["judge"]["note"]
    assert screen.value is Value.OBJECT_PRESENT


def test_wide_tall_box_in_front_hides_the_aisle(world):
    name = "통로 앞의 넓고 키 큰 상자"
    assert truth(name, "aisle") == 0
    seen = world.see(name)["aisle"]
    assert (seen.value, seen.reason) == (Value.UNSEEN, UnseenReason.OCCLUDED)


def test_blob_cut_by_the_bottom_of_the_photo(world):
    """카메라 바로 앞의 키 큰 것이 사진 아래에서 잘린 채 통로를 가린다."""
    seen = world.see("사진 아래에서 잘린 기둥")["aisle"]
    assert (seen.value, seen.reason) == (Value.UNSEEN, UnseenReason.OCCLUDED)
    assert seen.evidence["judge"]["cut"] is True
    assert world.see("사진 아래에서 잘린 기둥", by="screen")["aisle"].value is Value.OBJECT_PRESENT


@pytest.mark.parametrize("name", ["먼 쪽 선에 걸침", "왼쪽 선에 걸침", "오른쪽 선에 걸침"])
def test_box_straddling_the_line_is_object_present(world, name):
    """비워 둘 곳은 바닥이 조금이라도 들어오면 물건 있음이다."""
    assert truth(name, "aisle") > 0
    assert world.see(name)["aisle"].value is Value.OBJECT_PRESENT


@pytest.mark.xfail(strict=True, reason="한계: 카메라 정면에서 앞쪽 선에 걸친 물건은 들어온 바닥이 제 몸에 가려, 구역 밖에 서서 가리는 것과 가르지 못한다")
def test_box_straddling_the_near_line_is_object_present(world):
    name = "앞쪽 선에 걸침"
    assert truth(name, "aisle") > 0
    assert world.see(name)["aisle"].value is Value.OBJECT_PRESENT


@pytest.mark.parametrize("light", list(LIGHTS))
def test_light_change_alone_is_normal(world, light):
    seen = world.see("빈 장면", light=light)
    assert [seen[z].value for z in ("aisle", "side", "seat")] == [Value.NORMAL, Value.NORMAL, Value.EMPTY_HOME]


def test_light_change_does_not_hide_a_box(world):
    assert world.see("통로 안", light="어두워짐")["aisle"].value is Value.OBJECT_PRESENT


def test_small_shake_is_aligned_away(world):
    shake = (0.6, -0.4, 0.3)  # 카메라의 좌우, 상하, 회전 각도
    seen = world.see("빈 장면", shake=shake)
    assert [seen[z].value for z in ("aisle", "side", "seat")] == [Value.NORMAL, Value.NORMAL, Value.EMPTY_HOME]
    assert seen["aisle"].evidence["filter"]["aligned"] is True
    assert world.see("통로 안", shake=shake)["aisle"].value is Value.OBJECT_PRESENT


@pytest.mark.parametrize("shake", [(5.0, -3.0, 2.0), (12.0, -8.0, 5.0)], ids=["5도", "12도"])
def test_moved_camera_is_unseen_misaligned(world, shake):
    for by in ("floor", "screen"):
        seen = world.see("빈 장면", shake=shake, by=by)
        assert all((o.value, o.reason) == (Value.UNSEEN, UnseenReason.MISALIGNED) for o in seen.values())


def test_very_dark_photo_is_unseen_dark(world):
    dark = (world.photo("빈 장면").astype(np.float32) * 0.08).astype(np.uint8)
    observations = world.floor.inspect(dark, AT, ZONES)
    assert all((o.value, o.reason) == (Value.UNSEEN, UnseenReason.DARK) for o in observations)


def test_seat_with_its_item_is_normal(world):
    name = "지정석에 놓임"
    assert truth(name, "seat") == pytest.approx(0.64)  # 바닥면 전부가 자리 안
    seen = world.see(name)
    assert seen["seat"].value is Value.NORMAL
    assert seen["aisle"].value is Value.NORMAL and seen["side"].value is Value.NORMAL


@pytest.mark.parametrize("name", ["지정석에서 앞으로 나감", "지정석에서 오른쪽으로 나감", "지정석에서 왼쪽으로 나감"])
def test_seat_item_over_the_line(world, name):
    assert 0 < truth(name, "seat") < 0.64  # 바닥면의 일부만 자리 안
    seen = world.see(name)["seat"]
    assert seen.value is Value.OVER_LINE
    assert seen.evidence["judge"]["outside_ratio"] >= FloorParams().min_outside_ratio


@pytest.mark.xfail(strict=True, reason="한계: 뒤쪽 선을 넘은 부분은 물건 뒤에 가려 보이지 않는다. 보이는 바닥 경계는 자리 안에 있다")
def test_seat_item_over_the_far_line(world):
    name = "지정석에서 뒤로 나감"
    assert 0 < truth(name, "seat") < 0.64
    assert world.see(name)["seat"].value is Value.OVER_LINE


def test_inspector_handles_all_zones_with_one_pass_over_the_photo(world):
    photo = world.photo("통로 안").copy()  # 처음 보는 배열
    before = world.filter.frames_computed
    observations = world.floor.inspect(photo, AT, ZONES)
    assert world.filter.frames_computed == before + 1  # 구역이 셋이어도 정렬과 차이 계산은 한 번
    assert [o.zone_id for o in observations] == ["aisle", "side", "seat"]
    assert [o.value for o in observations] == [Value.OBJECT_PRESENT, Value.NORMAL, Value.EMPTY_HOME]
    assert all(o.captured_at == AT and o.judge == "aligned/1+bottom-edge/1" for o in observations)
    assert world.screen.inspect(photo, AT, ZONES)[0].judge == "aligned/1+screen/1"
    assert world.filter.frames_computed == before + 1  # 같은 사진은 다른 판정 자리가 물어도 다시 계산하지 않는다
    for o in observations:
        assert 0.0 <= o.confidence <= 1.0
        json.dumps(o.evidence, ensure_ascii=False)  # 근거는 그대로 저장할 수 있어야 한다
    assert observations[0].evidence["filter"]["score"] >= AlignedParams().area
    assert "inside_ratio" in observations[0].evidence["judge"]


def test_filter_mask_covers_the_whole_photo_and_is_shared(world):
    photo = world.photo("통로 앞의 키 큰 상자")
    changes = [world.filter.check(photo, zone) for zone in ZONES]
    aisle = changes[0]
    assert aisle.usable and aisle.changed and aisle.mask.shape == photo.shape[:2] and aisle.mask.dtype == bool
    assert changes[1].mask is aisle.mask and not changes[1].changed  # 같은 지도를 구역마다 다시 쓴다
    inside = cv2.fillPoly(np.zeros(photo.shape[:2], np.uint8), [np.int32(np.round(ZONES[0].polygon))], 1) > 0
    assert aisle.score == pytest.approx(aisle.mask[inside].mean())  # 구역 넓이 대비 달라진 화소
    assert aisle.mask[~inside].any()  # 구역 밖으로 이어진 부분도 지도에 남는다


def test_filter_notices_a_photo_edited_in_place(world):
    photo = world.photo("빈 장면").copy()
    assert not world.filter.check(photo, ZONES[0]).changed
    cv2.rectangle(photo, (300, 140), (340, 170), RED, -1)  # 통로 한가운데
    assert world.filter.check(photo, ZONES[0]).changed


def test_filter_does_not_learn_from_checked_photos(world):
    """오래 놓인 물건을 배경으로 배워 버리면 안 된다."""
    first = world.filter.check(world.photo("통로 안"), ZONES[0]).score
    for _ in range(3):
        world.filter.check(world.photo("빈 장면").copy(), ZONES[0])
        again = world.filter.check(world.photo("통로 안").copy(), ZONES[0]).score
    assert again == pytest.approx(first)


def test_large_photo_is_shrunk_for_the_work_and_answered_in_full_size(world):
    grow = lambda image: cv2.resize(image, (1280, 720), interpolation=cv2.INTER_CUBIC)  # noqa: E731
    zones = [replace(z, polygon=tuple((x * 2, y * 2) for x, y in z.polygon)) for z in ZONES]
    inspector = BasicInspector(AlignedFilter(), BottomEdgeJudge())
    inspector.fit([grow(r) for r in world.references])
    photo = grow(world.photo("통로 안"))
    assert inspector.filter.check(photo, zones[0]).mask.shape == (720, 1280)
    observations = inspector.inspect(photo, AT, zones)
    assert [o.value for o in observations] == [Value.OBJECT_PRESENT, Value.NORMAL, Value.EMPTY_HOME]
    small = world.see("통로 안")["aisle"].evidence["judge"]["blob_box"]
    assert observations[0].evidence["judge"]["blob_box"] == pytest.approx([v * 2 for v in small], abs=8)


def test_single_reference_is_enough(world):
    inspector = BasicInspector(AlignedFilter(), BottomEdgeJudge())
    inspector.fit(world.references[:1])
    assert inspector.inspect(world.photo("통로 안"), AT, ZONES[:1])[0].value is Value.OBJECT_PRESENT
    assert inspector.inspect(world.photo("빈 장면"), AT, ZONES[:1])[0].value is Value.NORMAL


def test_misuse_is_reported(world):
    fresh = AlignedFilter()
    with pytest.raises(RuntimeError):
        fresh.check(world.photo("빈 장면"), ZONES[0])
    with pytest.raises(RuntimeError):
        BasicInspector(fresh, BottomEdgeJudge()).inspect(world.photo("빈 장면"), AT, ZONES)
    with pytest.raises(ValueError):
        fresh.fit([])
    with pytest.raises(ValueError):
        fresh.fit([world.references[0], world.references[0][:100]])
    with pytest.raises(ValueError):
        world.filter.check(np.zeros((100, 100, 3), np.uint8), ZONES[0])

    class CountOnly:
        name, version, answers = "count-only", "0", frozenset({Question.COUNT})

    with pytest.raises(ValueError):
        BasicInspector(fresh, CountOnly())


def test_zone_outside_the_photo_is_unseen(world):
    away = zone_of(ZoneKind.KEEP_CLEAR, block(700, 400, 800, 500), id="away")
    seen = world.floor.inspect(world.photo("빈 장면"), AT, [away])[0]
    assert (seen.value, seen.reason) == (Value.UNSEEN, UnseenReason.UNDECIDED)
