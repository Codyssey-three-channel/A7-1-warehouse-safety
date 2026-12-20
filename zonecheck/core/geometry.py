"""구역 다각형 계산. 좌표는 사진의 화소 좌표다(x 오른쪽, y 아래). ref: D-09의 결정 6번"""
from __future__ import annotations

from typing import Iterable, Sequence

import cv2
import numpy as np

from zonecheck.core.types import Point

MIN_AREA = 1.0  # 이보다 좁으면 넓이가 없는 것으로 본다(화소²). 시제품의 값


def polygon_area(points: Sequence[Point]) -> float:
    """다각형의 넓이(화소²). 꼭짓점 순서의 방향과 무관하다."""
    p = np.asarray(points, float)
    x, y = p[:, 0], p[:, 1]
    return float(abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2)


def _cross(o, a, b) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _on_segment(a, b, p) -> bool:
    """a, b, p가 한 직선 위일 때 p가 선분 ab 위에 있는가."""
    return min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])


def _segments_touch(a, b, c, d) -> bool:
    """선분 ab와 cd가 만나는가. 끝점이 닿거나 겹치는 것도 만나는 것이다."""
    d1, d2, d3, d4 = _cross(c, d, a), _cross(c, d, b), _cross(a, b, c), _cross(a, b, d)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and d1 and d2 and d3 and d4:
        return True
    return (
        (d1 == 0 and _on_segment(c, d, a))
        or (d2 == 0 and _on_segment(c, d, b))
        or (d3 == 0 and _on_segment(a, b, c))
        or (d4 == 0 and _on_segment(a, b, d))
    )


def validate_polygon(points: Iterable[Sequence[float]]) -> tuple[Point, ...]:
    """꼭짓점 3개 이상이고 넓이가 있으며 변끼리 엇갈리지 않는 다각형만 받는다. 오목한 것은 받는다."""
    try:
        pts = tuple((float(x), float(y)) for x, y in points)
    except (TypeError, ValueError) as error:
        raise ValueError("구역의 꼭짓점은 (x, y) 숫자 쌍이어야 합니다.") from error
    if len(pts) < 3:
        raise ValueError("구역은 꼭짓점이 3개 이상이어야 합니다.")
    if not np.isfinite(np.array(pts)).all():
        raise ValueError("좌표는 유한한 수여야 합니다.")
    if polygon_area(pts) < MIN_AREA:
        raise ValueError("구역의 넓이가 없습니다.")
    n = len(pts)
    for i in range(n):
        a, b, c = pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        if a == b:
            raise ValueError("같은 꼭짓점이 이어서 두 번 나옵니다.")
        # 이웃한 두 변이 같은 직선 위에서 되돌아가면 접힌 것이다.
        if _cross(a, b, c) == 0 and (b[0] - a[0]) * (c[0] - b[0]) + (b[1] - a[1]) * (c[1] - b[1]) < 0:
            raise ValueError("구역의 변이 접혀 겹칩니다.")
    for i in range(n):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue  # 처음과 마지막 변은 이웃이다
            if _segments_touch(pts[i], pts[(i + 1) % n], pts[j], pts[(j + 1) % n]):
                raise ValueError("구역의 변이 서로 엇갈립니다. 꼭짓점을 둘레를 따라 차례로 찍어 주세요.")
    return pts


def contains(points: Sequence[Point], x: float, y: float) -> bool:
    """점이 구역 안이면 참. 경계 위의 점도 안으로 본다."""
    return cv2.pointPolygonTest(np.asarray(points, np.float32), (float(x), float(y)), False) >= 0


def signed_distance(points: Sequence[Point], xy: np.ndarray) -> np.ndarray:
    """점마다 구역 경계까지의 거리(화소). 안쪽이 양수, 바깥이 음수다."""
    poly = np.asarray(points, np.float32)
    return np.array([cv2.pointPolygonTest(poly, (float(x), float(y)), True) for x, y in np.asarray(xy, float)], float)


def polygon_mask(points: Sequence[Point], shape: tuple) -> np.ndarray:
    """구역 안은 True인 (높이, 너비) 배열. 경계 화소는 구역에 포함한다. 사진 밖으로 나간 부분은 잘린다."""
    mask = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(mask, [np.round(np.asarray(points, float)).astype(np.int32)], 1)
    return mask.astype(bool)
