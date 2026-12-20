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
from zonecheck.judge.params import AlignedParams, FloorParams, SeatParams  # noqa: E402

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
    """옆에 선 키 큰 물건의 기운 윤곽은 구역 안을 지나가도 바닥에 닿은 곳이 아니다.

    세로 모서리는 화면 가운데에서 멀어지는 쪽으로 기운다. 그래서 화면 오른쪽에 선 물건이 오른쪽으로 기운 모양으로 그린다.
    (처음에는 왼쪽에 서서 가운데로 기운 모양이었다. 기운 방향으로 옆 윤곽과 바닥의 옆 변을 가르게 규칙을 바꾸면서
    실제 카메라에서 나올 수 있는 모양으로 고쳤다. 가운데로 기운 경계는 아래 시험에서 본다.)
    """
    leaning = [(330, 240), (380, 240), (460, 110), (410, 110)]
    verdict = ask(drawn(leaning))
    assert verdict.value is Value.NORMAL and verdict.evidence["occluding"] is True
    assert verdict.evidence["steep_px"] > 20
    # 가파른 열을 빼지 않으면 그 윤곽이 구역 안의 바닥으로 읽힌다
    naive = BottomEdgeJudge(replace(FloorParams(), max_slope=float("inf")))
    assert ask(drawn(leaning), judge=naive).value is Value.OBJECT_PRESENT


def test_steep_edge_rising_toward_the_center_is_floor_contact():
    """위로 갈수록 화면 가운데로 다가오는 경계는 가팔라도 바닥에 닿은 선(물건의 옆 변)이다. 세로 모서리는 그쪽으로 기울 수 없다."""
    toward_center = [(190, 240), (240, 240), (300, 110), (250, 110)]
    verdict = ask(drawn(toward_center))
    assert verdict.value is Value.OBJECT_PRESENT
    assert verdict.evidence["steep_px"] == 0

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


# ---------------------------------------------------------------------------
# 기준 사진에서 물건이 놓여 있던 지정석: 손으로 그린 사진
# ---------------------------------------------------------------------------

OCCUPIED_SEAT = replace(zone_of(ZoneKind.HOME, SEAT_BOX, id="seat"), baseline_occupied=True)
ITEM = block(290, 120, 370, 210)  # 기준 사진에서 물건이 화면에 차지한 곳


def plain_floor(seed: int, gain: float = 1.0) -> np.ndarray:
    """줄눈과 테이프가 있는 회색 바닥. seed가 달라도 바닥은 같고 잡음만 다르다."""
    base = np.full((*SHAPE, 3), (128.0, 132.0, 136.0))
    base += cv2.GaussianBlur(np.random.default_rng(1).normal(0, 25, SHAPE), (0, 0), 6)[..., None]
    base[::40] -= 25
    base[:, ::40] -= 25
    cv2.polylines(base, [np.array(SEAT_BOX, np.int32)], True, S.TAPE, 2)
    base = base * gain + np.random.default_rng(seed + 10).normal(0, 3, base.shape)
    return np.clip(base, 0, 255).astype(np.uint8)


def with_block(photo: np.ndarray, polygon, color) -> np.ndarray:
    out = photo.copy()
    cv2.fillPoly(out, [np.array(polygon, np.int32)], color)
    return out


def seat_answers(now: np.ndarray, change: Change, judge=None, reference=None, aligned=True):
    """지정석의 두 질문을 흐름대로 묻는다: 비었는가, 비지 않았으면 선을 넘었는가."""
    judge = judge or BottomEdgeJudge()
    reference = with_block(plain_floor(0), ITEM, BLUE) if reference is None else reference
    if aligned:
        change = replace(change, aligned=now)
    empty = judge.judge(reference, now, OCCUPIED_SEAT, change, Question.SEAT_EMPTY)
    if empty.value is not Value.NORMAL:
        return empty, empty
    return empty, judge.judge(reference, now, OCCUPIED_SEAT, change, Question.FLOOR_INSIDE)


def test_occupied_seat_unchanged_means_the_item_is_still_there():
    now = with_block(plain_floor(1), ITEM, BLUE)
    quiet = Change(True, False, 0.001, np.zeros(SHAPE, bool))
    for judge in (BottomEdgeJudge(), ScreenJudge()):
        empty, final = seat_answers(now, quiet, judge)
        assert empty.value is Value.NORMAL and empty.evidence["branch"] == "unchanged"
        assert final.value is Value.NORMAL


def test_occupied_seat_is_empty_when_the_item_spot_looks_like_the_floor_around():
    for judge in (BottomEdgeJudge(), ScreenJudge()):
        empty, _ = seat_answers(plain_floor(1), drawn(ITEM), judge)
        assert empty.value is Value.EMPTY_HOME
        assert empty.evidence["branch"] == "floor_like" and empty.evidence["basis"] == "reference_item"
        assert empty.evidence["floor_similarity"] >= 0.9


def test_occupied_seat_empty_under_another_light():
    empty, _ = seat_answers(plain_floor(1, gain=0.6), drawn(ITEM))
    assert empty.value is Value.EMPTY_HOME


def test_occupied_seat_with_a_different_box_reads_as_reseated():
    """물건 자리에 색과 크기가 다른 상자: 비지 않았고 선을 넘지도 않았다.
    기본값은 자리 안에 다시 놓은 것으로 보아 정상이다(D-08의 결정 3번). 다른 물건이 놓인 것과 가르지 못하는 것은 알고 고른 약점이다."""
    other = block(300, 140, 360, 205)
    now = with_block(plain_floor(1), other, RED)
    empty, final = seat_answers(now, drawn(ITEM, other))
    assert empty.value is Value.NORMAL and empty.evidence["branch"] == "not_floor"
    assert empty.evidence["floor_similarity"] < 0.6
    assert final.value is Value.NORMAL and final.evidence["branch"] == "reseated"
    # 화면 기준은 빈자리 판정까지는 같고, 그 뒤는 화면에서 구역 밖으로 나간 비율로 가른다.
    # 키 큰 물건이 있던 곳은 먼 쪽 선 위로도 달라지므로 선 걸침으로 읽는다
    empty, final = seat_answers(now, drawn(ITEM, other), ScreenJudge())
    assert empty.evidence["branch"] == "not_floor" and final.value is Value.OVER_LINE
    inside_only = drawn(block(290, 155, 370, 210))  # 달라진 곳이 구역 안에만 있다
    _, final = seat_answers(now, inside_only, ScreenJudge())
    assert final.value is Value.NORMAL and final.evidence["branch"] == "reseated"


def test_high_importance_seat_leaves_a_reseated_item_undecided():
    """중요 구역(소화기 자리 등)은 다른 물건으로 바뀐 것을 놓치지 않게 판단을 미룬다. 이어지면 사건 규칙이 알린다."""
    other = block(300, 140, 360, 205)
    now = with_block(plain_floor(1), other, RED)
    high = replace(OCCUPIED_SEAT, importance=Importance.HIGH)
    for judge, change in ((BottomEdgeJudge(), drawn(ITEM, other)), (ScreenJudge(), drawn(block(290, 155, 370, 210)))):
        final = judge.judge(with_block(plain_floor(0), ITEM, BLUE), now, high, replace(change, aligned=now), Question.FLOOR_INSIDE)
        assert (final.value, final.reason) == (Value.UNSEEN, UnseenReason.UNDECIDED)
    lenient = replace(SeatParams(), reseated_is_normal_in_high=True)
    final = BottomEdgeJudge(seat=lenient).judge(
        with_block(plain_floor(0), ITEM, BLUE), now, high, replace(drawn(ITEM, other), aligned=now), Question.FLOOR_INSIDE)
    assert final.value is Value.NORMAL and final.evidence["branch"] == "reseated"


def test_occupied_seat_strict_setting_leaves_a_reseated_item_undecided():
    """설정을 끄면 억지로 답하지 않고 '볼 수 없음(판단 못 함)'으로 두어 담당자가 정리한다."""
    other = block(300, 140, 360, 205)
    now = with_block(plain_floor(1), other, RED)
    strict = replace(SeatParams(), reseated_is_normal=False)
    _, final = seat_answers(now, drawn(ITEM, other), BottomEdgeJudge(seat=strict))
    assert (final.value, final.reason) == (Value.UNSEEN, UnseenReason.UNDECIDED)
    assert final.evidence["branch"] == "undecided"
    _, final = seat_answers(now, drawn(block(290, 155, 370, 210)), ScreenJudge(seat=strict))
    assert (final.value, final.reason) == (Value.UNSEEN, UnseenReason.UNDECIDED)


def test_occupied_seat_item_pushed_out_toward_the_camera_is_over_line():
    pushed = block(290, 160, 370, 250)
    now = with_block(plain_floor(1), pushed, BLUE)
    for judge in (BottomEdgeJudge(), ScreenJudge()):
        empty, final = seat_answers(now, drawn(ITEM, pushed), judge)
        assert empty.value is Value.NORMAL and empty.evidence["branch"] == "not_floor"
        assert final.value is Value.OVER_LINE and final.evidence["branch"] == "over_line"


def test_occupied_seat_uses_the_aligned_photo_when_the_filter_gives_one():
    """판정 자리는 거름망이 구역 좌표에 맞춘 사진을 본다. 흔들린 원래 사진은 구역과 어긋나 있다."""
    aligned = plain_floor(1)
    shaken = np.roll(with_block(aligned, block(0, 0, 639, 359), RED), 15, axis=1)  # 판정에 쓰이면 안 되는 사진
    change = replace(drawn(ITEM), aligned=aligned)
    empty, _ = seat_answers(shaken, change, aligned=False)
    assert empty.value is Value.EMPTY_HOME


def test_occupied_seat_without_a_visible_item_in_the_reference_falls_back_to_changed_pixels():
    """기준 사진의 물건이 바닥과 같은 색이면 물건이 있던 자리를 기준 사진에서 얻지 못한다."""
    reference = plain_floor(0)  # 물건이 바닥과 구분되지 않는다
    empty, _ = seat_answers(plain_floor(1), drawn(ITEM), reference=reference)
    assert empty.value is Value.EMPTY_HOME and empty.evidence["basis"] == "changed"
    # 달라진 화소도 거의 없으면 답하지 않는다
    speck = Change(True, True, 0.01, drawn(block(300, 160, 304, 164)).mask)
    empty, _ = seat_answers(plain_floor(1), speck, reference=reference)
    assert (empty.value, empty.reason) == (Value.UNSEEN, UnseenReason.UNDECIDED)
    assert empty.evidence["branch"] == "no_floor_reference"


def test_baseline_flag_does_not_change_other_zones():
    """빈 채로 등록한 지정석과 비워 둘 곳은 전과 같이 읽는다."""
    quiet = Change(True, False, 0.001, np.zeros(SHAPE, bool))
    assert ask(quiet, ZoneKind.HOME, Question.SEAT_EMPTY, polygon=SEAT_BOX).value is Value.EMPTY_HOME
    keep_clear = replace(zone_of(ZoneKind.KEEP_CLEAR), baseline_occupied=True)  # 지정석이 아니면 표시는 쓰이지 않는다
    verdict = BottomEdgeJudge().judge(None, None, keep_clear, drawn(block(300, 120, 340, 200)), Question.FLOOR_INSIDE)
    assert verdict.value is Value.OBJECT_PRESENT


# ---------------------------------------------------------------------------
# 기준 사진에서 물건이 놓여 있던 지정석: 합성 장면
# ---------------------------------------------------------------------------

CART_SEAT = S.rect(1.6, 2.6, 4.5, 5.5)  # 대차 자리
BIN_SEAT = S.rect(-2.0, -1.4, 4.7, 5.3)  # 통 자리
GRAY_SEAT = S.rect(-0.5, 0.5, 6.0, 7.0)  # 바닥과 비슷한 밝은 회색 물건의 자리
LIGHT_GRAY = (200, 200, 200)
STOCK = {
    "cart": S.box(2.1, 5.0, 0.8, 0.8, 0.7, color=BLUE),
    "bin": S.box(-1.7, 5.0, 0.4, 0.4, 0.5, color=GREEN),
    "gray": S.box(0.0, 6.5, 0.7, 0.7, 1.0, color=LIGHT_GRAY),
}
STOCKED_ZONES = [
    S.make_zone("cart", ZoneKind.HOME, CART_SEAT, baseline_occupied=True),
    S.make_zone("bin", ZoneKind.HOME, BIN_SEAT, baseline_occupied=True),
    S.make_zone("gray", ZoneKind.HOME, GRAY_SEAT, baseline_occupied=True),
    S.make_zone("walk", ZoneKind.KEEP_CLEAR, S.rect(-0.6, 0.6, 3.4, 4.4)),  # 빈 채로 등록한 통로
]


def stocked(**changes) -> list:
    """제자리에 놓인 물건들에서 일부를 바꾸거나(상자) 뺀(None) 장면."""
    items = {**STOCK, **changes}
    return [b for b in items.values() if b is not None]


STOCKED_SCENES = {
    "그대로": stocked(),
    "통을 뺌": stocked(bin=None),
    "대차를 뺌": stocked(cart=None),
    "밝은 회색 물건을 뺌": stocked(gray=None),
    "대차가 앞으로 밀려남": stocked(cart=S.box(2.1, 4.5, 0.8, 0.8, 0.7, color=BLUE)),
    "대차가 옆으로 밀려남": stocked(cart=S.box(2.6, 5.0, 0.8, 0.8, 0.7, color=BLUE)),
    "대차가 뒤로 밀려남": stocked(cart=S.box(2.1, 5.5, 0.8, 0.8, 0.7, color=BLUE)),
    "대차 자리에 다른 상자": stocked(cart=S.box(2.1, 5.0, 0.6, 0.5, 0.4, turn=20, color=RED)),
}


class StockedWorld:
    """물건이 제자리에 놓인 채로 등록한 장면."""

    def __init__(self):
        seats = [CART_SEAT, BIN_SEAT, GRAY_SEAT]
        self.tex = S.floor(S.TEST_SEED, seats)
        self.references = S.references(self.tex, S.TEST_SEED, boxes=stocked())
        self.filter = AlignedFilter()
        self.floor = BasicInspector(self.filter, BottomEdgeJudge())
        self.screen = BasicInspector(self.filter, ScreenJudge())
        # 다시 놓은 물건을 정상으로 보지 않는 설정(D-08의 결정 3번에서 고르지 않은 쪽)
        self.strict = BasicInspector(self.filter, BottomEdgeJudge(seat=replace(SeatParams(), reseated_is_normal=False)))
        for inspector in (self.floor, self.screen, self.strict):
            inspector.fit(self.references)
        self._photos: dict = {}

    def see(self, name: str, light: str | None = None, shake=None, by: str = "floor") -> dict:
        key = (name, light, shake)
        if key not in self._photos:
            index = zlib.crc32(repr(key).encode()) % 10_000
            seed = S.TEST_SEED * 100_000 + 20_000 + index
            self._photos[key] = S.shot(self.tex, seed, STOCKED_SCENES[name], LIGHTS.get(light), shake)
        return {o.zone_id: o for o in getattr(self, by).inspect(self._photos[key], AT, STOCKED_ZONES)}


@pytest.fixture(scope="module")
def stock():
    return StockedWorld()


def values(seen: dict, *zone_ids) -> list:
    return [seen[z].value for z in zone_ids]


def test_stocked_seats_as_registered_are_normal(stock):
    for by in ("floor", "screen"):
        seen = stock.see("그대로", by=by)
        assert values(seen, "cart", "bin", "gray", "walk") == [Value.NORMAL] * 4
    assert stock.see("그대로")["cart"].evidence["judge"]["branch"] == "unchanged"


@pytest.mark.parametrize("light", list(LIGHTS))
def test_stocked_seats_under_another_light_are_normal(stock, light):
    assert values(stock.see("그대로", light=light), "cart", "bin", "gray", "walk") == [Value.NORMAL] * 4


def test_stocked_seats_in_a_slightly_shaken_photo_are_normal(stock):
    assert values(stock.see("그대로", shake=(0.6, -0.4, 0.3)), "cart", "bin", "gray", "walk") == [Value.NORMAL] * 4


@pytest.mark.parametrize("name, seat", [("통을 뺌", "bin"), ("대차를 뺌", "cart")])
def test_stocked_seat_whose_item_was_taken_away_is_empty(stock, name, seat):
    for by in ("floor", "screen"):
        seen = stock.see(name, by=by)
        assert seen[seat].value is Value.EMPTY_HOME
        judged = seen[seat].evidence["judge"]
        assert judged["branch"] == "floor_like" and judged["floor_similarity"] >= SeatParams().min_floor_ratio
        others = [z for z in ("cart", "bin", "gray", "walk") if z != seat]
        assert values(seen, *others) == [Value.NORMAL] * 3  # 다른 자리는 그대로다


def test_stocked_seat_empty_is_seen_through_light_change_and_shake(stock):
    assert stock.see("통을 뺌", light="어두워짐")["bin"].value is Value.EMPTY_HOME
    assert stock.see("대차를 뺌", light="색온도")["cart"].value is Value.EMPTY_HOME
    shaken = stock.see("통을 뺌", shake=(0.6, -0.4, 0.3))
    assert shaken["bin"].value is Value.EMPTY_HOME and shaken["bin"].evidence["filter"]["aligned"] is True
    assert values(shaken, "cart", "gray", "walk") == [Value.NORMAL] * 3


@pytest.mark.parametrize("name", ["대차가 앞으로 밀려남", "대차가 옆으로 밀려남"])
def test_stocked_item_pushed_over_the_line(stock, name):
    seen = stock.see(name)["cart"]
    assert seen.value is Value.OVER_LINE
    assert seen.evidence["judge"]["branch"] == "over_line"
    assert seen.evidence["seat"]["branch"] == "not_floor" and "floor_similarity" in seen.evidence["seat"]
    assert values(stock.see(name), "bin", "gray") == [Value.NORMAL] * 2


def test_stocked_item_pushed_over_the_far_line_is_missed(stock):
    """뒤쪽 선을 넘은 바닥은 물건에 가려 보이지 않는다. 선 걸침이라고 하지 못한다.
    기본값은 자리 안에 다시 놓은 것으로 읽어 정상이 된다(놓침). 다시 놓은 물건을 정상으로 보기로 한 대가다(D-08의 결정 3번)."""
    seen = stock.see("대차가 뒤로 밀려남")["cart"]
    assert seen.value is Value.NORMAL and seen.evidence["judge"]["branch"] == "reseated"
    seen = stock.see("대차가 뒤로 밀려남", by="strict")["cart"]
    assert (seen.value, seen.reason) == (Value.UNSEEN, UnseenReason.UNDECIDED)


def test_stocked_seat_with_a_different_box_reads_as_reseated(stock):
    """다른 상자가 놓여도 다시 놓은 물건과 가르지 못해 정상이 된다. 설정을 끄면 판단을 미룬다."""
    seen = stock.see("대차 자리에 다른 상자")["cart"]
    assert seen.value is Value.NORMAL and seen.evidence["judge"]["branch"] == "reseated"
    seen = stock.see("대차 자리에 다른 상자", by="strict")["cart"]
    assert (seen.value, seen.reason) == (Value.UNSEEN, UnseenReason.UNDECIDED)
    assert seen.evidence["judge"]["branch"] == "undecided"
    assert seen.evidence["seat"]["floor_similarity"] < SeatParams().min_floor_ratio
    json.dumps(seen.evidence, ensure_ascii=False)


@pytest.mark.xfail(strict=True, reason="한계: 바닥과 비슷한 밝은 회색 물건은 기준 사진에서도 달라진 화소에서도 자리를 얻지 못해, 뺀 뒤에 '자리 비움' 대신 '볼 수 없음(판단 못 함)'이 나온다")
def test_stocked_light_gray_item_taken_away_is_empty(stock):
    assert stock.see("밝은 회색 물건을 뺌")["gray"].value is Value.EMPTY_HOME


def test_stocked_light_gray_item_taken_away_is_at_least_not_called_normal(stock):
    """위 한계에서도 이 장면은 '정상'으로 읽히지 않는다(거름망이 달라진 것은 본다)."""
    seen = stock.see("밝은 회색 물건을 뺌")["gray"]
    assert seen.value in (Value.EMPTY_HOME, Value.UNSEEN)


def test_stocked_seat_stays_normal_when_only_a_neighbour_was_taken_away():
    """옆자리의 물건이 치워져 이 구역의 화면 일부가 달라져도, 물건이 있던 자리와 그 가장자리가 그대로면 정상이다."""
    from datetime import timedelta

    from zonecheck.core.types import Importance, Zone, ZoneKind
    from zonecheck.judge.base import Change, Question

    rng = np.random.default_rng(3)
    floor_img = np.clip(128 + rng.normal(0, 2, (360, 640, 3)), 0, 255).astype(np.uint8)
    before = floor_img.copy()
    before[230:290, 220:280] = (150, 60, 20)  # 이 자리의 물건
    before[150:240, 310:350] = (30, 30, 170)  # 옆자리의 물건. 화면에서 이 구역의 위쪽을 조금 덮는다
    now = floor_img.copy()
    now[230:290, 220:280] = (150, 60, 20)
    mask = np.zeros((360, 640), np.uint8)
    mask[150:240, 310:350] = 255
    zone = Zone(
        "seat", "통 자리", ZoneKind.HOME, Importance.NORMAL, ((200, 200), (360, 200), (360, 300), (200, 300)),
        timedelta(minutes=5), timedelta(minutes=30), None, True,
    )
    change = Change(True, True, 0.1, mask, None, {}, now)
    for judge in (BottomEdgeJudge(), ScreenJudge()):
        empty = judge.judge(before, now, zone, change, Question.SEAT_EMPTY)
        assert empty.value is Value.NORMAL and empty.evidence["branch"] == "item_unchanged"
        over = judge.judge(before, now, zone, change, Question.FLOOR_INSIDE)
        assert over.value is Value.NORMAL and over.evidence["branch"] == "item_unchanged"
