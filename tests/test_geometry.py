"""구역 다각형: 검증, 안팎, 마스크."""
import numpy as np
import pytest

from zonecheck.core.geometry import contains, polygon_area, polygon_mask, signed_distance, validate_polygon

SQUARE = [(10, 10), (20, 10), (20, 20), (10, 20)]
# 위가 파인 오목한 다각형(V자 홈). 홈의 꼭짓점은 (15, 10)이다.
NOTCH = [(0, 0), (15, 10), (30, 0), (30, 30), (0, 30)]
# ㄴ자
ELL = [(0, 0), (10, 0), (10, 20), (30, 20), (30, 30), (0, 30)]


def test_convex_polygon_is_accepted_and_returned_as_floats():
    assert validate_polygon(SQUARE) == ((10.0, 10.0), (20.0, 10.0), (20.0, 20.0), (10.0, 20.0))
    assert validate_polygon(reversed(SQUARE))[0] == (10.0, 20.0)  # 도는 방향은 가리지 않는다


def test_concave_polygon_is_accepted():
    assert len(validate_polygon(NOTCH)) == 5
    assert len(validate_polygon(ELL)) == 6


@pytest.mark.parametrize(
    "bad",
    [
        [(0, 0), (1, 1)],  # 점 2개
        [(0, 0), (5, 5), (10, 10)],  # 한 직선 위: 넓이 0
        [(0, 0), (0.5, 0), (0, 0.5)],  # 넓이가 1화소보다 작다
        [(0, 0), (float("nan"), 3), (3, 3)],
        [(0, 0), (float("inf"), 3), (3, 3)],
        [(0, 0), (10, 0), (10, 0), (10, 10)],  # 같은 점이 이어서 두 번
        [(0, 0), (10, 0), "xy", (0, 10)],  # 숫자 쌍이 아님
    ],
)
def test_degenerate_polygons_are_rejected(bad):
    with pytest.raises(ValueError):
        validate_polygon(bad)


@pytest.mark.parametrize(
    "crossed",
    [
        [(0, 0), (10, 10), (10, 0), (0, 10)],  # 나비 모양
        [(0, 0), (10, 0), (10, 10), (5, -5), (0, 10)],  # 한 변이 다른 변을 뚫는다
        [(0, 0), (10, 0), (10, 10), (5, 0), (0, 10)],  # 꼭짓점이 다른 변 위에 닿는다
        [(0, 0), (10, 0), (5, 0), (5, 10)],  # 변이 접혀 겹친다
    ],
)
def test_self_crossing_polygons_are_rejected(crossed):
    with pytest.raises(ValueError):
        validate_polygon(crossed)


def test_inside_and_outside():
    assert contains(SQUARE, 15, 15)
    assert not contains(SQUARE, 21, 15)
    assert not contains(SQUARE, 9.9, 15)


def test_boundary_counts_as_inside():
    assert contains(SQUARE, 10, 15)  # 변 위
    assert contains(SQUARE, 20, 20)  # 꼭짓점
    assert contains(NOTCH, 7.5, 5)  # 오목한 쪽의 변 위


def test_concave_zone_excludes_the_notch():
    assert contains(NOTCH, 5, 15)
    assert contains(NOTCH, 15, 12)
    assert not contains(NOTCH, 15, 5)  # 홈 안은 구역 밖이다
    assert contains(ELL, 5, 5) and contains(ELL, 25, 25)
    assert not contains(ELL, 20, 10)


def test_signed_distance_is_positive_inside():
    d = signed_distance(SQUARE, np.array([(15, 15), (10, 15), (23, 15)]))
    assert d.tolist() == pytest.approx([5, 0, -3])


def test_mask_matches_contains_on_every_pixel():
    for polygon in (SQUARE, ELL):  # 변이 가로세로로 곧은 다각형은 화소 하나까지 같다
        mask = polygon_mask(polygon, (32, 32))
        expected = np.array([[contains(polygon, x, y) for x in range(32)] for y in range(32)])
        assert (mask == expected).all()


def test_mask_of_slanted_concave_polygon_differs_only_on_the_boundary():
    mask = polygon_mask(NOTCH, (32, 32))
    points = np.array([(x, y) for y in range(32) for x in range(32)])
    distance = signed_distance(NOTCH, points).reshape(32, 32)
    assert mask[distance >= 1].all()  # 안쪽은 모두 채운다
    assert not mask[distance <= -1].any()  # 바깥은 채우지 않는다(홈 포함)
    assert not mask[5, 15]


def test_mask_area():
    assert polygon_mask(SQUARE, (30, 30)).sum() == 11 * 11  # 경계 화소를 포함한다
    assert polygon_area(SQUARE) == 100
    # 오목한 다각형: 화소 수는 넓이에 둘레의 절반쯤을 더한 값에 가깝다
    ell = polygon_mask(ELL, (40, 40)).sum()
    assert polygon_area(ELL) == 500
    assert 500 <= ell <= 500 + 60 + 1
    assert polygon_mask(ELL, (40, 40))[10, 20] == False  # noqa: E712  ㄴ자의 빈 쪽
    assert polygon_mask(SQUARE, (30, 30)).dtype == bool


def test_mask_clips_zone_that_leaves_the_image():
    mask = polygon_mask([(-10, -10), (5, -10), (5, 5), (-10, 5)], (20, 20))
    assert mask.sum() == 36
    assert polygon_mask([(100, 100), (120, 100), (120, 120)], (20, 20)).sum() == 0
