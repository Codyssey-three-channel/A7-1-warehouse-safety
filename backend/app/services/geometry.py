"""순수 기하 · 바닥 4점 Homography · 접지점 우선 · '걸침'/수량 판정 엔진 (Q4, Q15, Q17).

DB·CV 프레임워크 의존성 없이 단위 테스트 가능하도록 순수 함수로 설계.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/services/geometry.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
# - cheol zonecheck/judge/detect.py 120~162행 (커밋 dd4f949): 다른 물건과 수량 다름.

from __future__ import annotations

import math
from typing import Any

import numpy as np

Point = tuple[float, float]


def compute_homography(image_points: list[Point], world_width_cm: float, world_height_cm: float) -> tuple[list[list[float]], float]:
    """바닥 4점(좌상→우상→우하→좌하) -> 실측 평면 사각형(cm) DLT Homography 계산."""
    if len(image_points) != 4:
        raise ValueError("Homography 보정에는 정확히 4개의 점이 필요합니다.")
    if world_width_cm <= 0 or world_height_cm <= 0:
        raise ValueError("실측 가로/세로 길이(cm)는 0보다 커야 합니다.")

    dst_points = [
        (0.0, 0.0),
        (world_width_cm, 0.0),
        (world_width_cm, world_height_cm),
        (0.0, world_height_cm),
    ]
    rows = []
    for (x, y), (u, v) in zip(image_points, dst_points):
        rows.append([-x, -y, -1.0, 0.0, 0.0, 0.0, x * u, y * u, u])
        rows.append([0.0, 0.0, 0.0, -x, -y, -1.0, x * v, y * v, v])
    a = np.asarray(rows, dtype=np.float64)
    _, _, vt = np.linalg.svd(a)
    h = vt[-1].reshape(3, 3)
    if abs(h[2, 2]) < 1e-12:
        raise ValueError("유효하지 않은 4점 구성입니다(일직선 또는 중복 점).")
    h = h / h[2, 2]

    # 재투영 오차(cm)
    errors = []
    for src, dst in zip(image_points, dst_points):
        px, py = apply_homography(h, src)
        errors.append(math.hypot(px - dst[0], py - dst[1]))
    mean_err = float(sum(errors) / len(errors))
    return h.tolist(), round(mean_err, 4)


def apply_homography(h_matrix: Any, pt: Point) -> Point:
    h = np.asarray(h_matrix, dtype=np.float64)
    vec = h @ np.array([pt[0], pt[1], 1.0], dtype=np.float64)
    if abs(vec[2]) < 1e-12:
        return (float("nan"), float("nan"))
    return (float(vec[0] / vec[2]), float(vec[1] / vec[2]))


def _ccw(a: Point, b: Point, c: Point) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segments_intersect(p1: Point, p2: Point, q1: Point, q2: Point) -> bool:
    d1 = _ccw(p1, p2, q1)
    d2 = _ccw(p1, p2, q2)
    d3 = _ccw(q1, q2, p1)
    d4 = _ccw(q1, q2, p2)
    return (d1 * d2 < 0) and (d3 * d4 < 0)


def validate_polygon(points: list[list[float]] | list[Point]) -> list[Point]:
    pts: list[Point] = [(float(p[0]), float(p[1])) for p in points]
    if len(pts) < 3:
        raise ValueError("다각형은 최소 3개의 꼭짓점이 필요합니다.")
    n = len(pts)
    for i in range(n):
        p1, p2 = pts[i], pts[(i + 1) % n]
        if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) < 1e-3:
            raise ValueError("중복된 다각형 꼭짓점이 포함되어 있습니다.")
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            q1, q2 = pts[j], pts[(j + 1) % n]
            if _segments_intersect(p1, p2, q1, q2):
                raise ValueError("자기교차 다각형은 허용되지 않습니다.")
    return pts


def polygon_area(points: list[Point]) -> float:
    """Shoelace 공식 기반 다각형 면적(px² 또는 cm²)."""
    n = len(points)
    if n < 3:
        return 0.0
    total = 0.0
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        total += x1 * y2 - x2 * y1
    return abs(total) * 0.5


def bbox_outside_ratio(
    bbox_xyxy: list[float] | tuple[float, float, float, float],
    zone_polygon_px: list[Point],
    *,
    grid: int = 5,
) -> float:
    """바운딩 박스 면적 중 다각형 외부에 위치한 비율(0.0~1.0)을 균등 격자 샘플링으로 계산."""
    x1, y1, x2, y2 = map(float, bbox_xyxy)
    if x2 <= x1 or y2 <= y1 or len(zone_polygon_px) < 3:
        return 0.0
    steps = max(2, grid)
    outside = 0
    total = steps * steps
    for ix in range(steps):
        px = x1 + (x2 - x1) * (ix + 0.5) / steps
        for iy in range(steps):
            py = y1 + (y2 - y1) * (iy + 0.5) / steps
            if not point_in_polygon((px, py), zone_polygon_px):
                outside += 1
    return round(outside / total, 4)


def point_in_polygon(pt: Point, polygon: list[Point]) -> bool:
    """오목 다각형 포함 Ray Casting 판정."""
    x, y = pt
    inside = False
    n = len(polygon)
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _point_to_segment_dist(pt: Point, a: Point, b: Point) -> float:
    px, py = pt
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq < 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_len_sq))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def signed_distance_to_polygon(pt: Point, polygon: list[Point]) -> float:
    """내부면 양수(+), 외부면 음수(-), 경계면 0.0."""
    min_dist = min(
        _point_to_segment_dist(pt, polygon[i], polygon[(i + 1) % len(polygon)])
        for i in range(len(polygon))
    )
    return min_dist if point_in_polygon(pt, polygon) else -min_dist


def extract_footpoint_px(
    bbox_xyxy: list[float] | tuple[float, float, float, float],
    mask_polygon: list[list[float]] | list[Point] | None = None,
) -> Point:
    """접지점 우선(Q17): 마스크가 있으면 최하단 바닥 접지 중심, 없으면 bbox 하단 중앙."""
    if mask_polygon and len(mask_polygon) >= 3:
        pts = [(float(p[0]), float(p[1])) for p in mask_polygon]
        max_y = max(p[1] for p in pts)
        band = [p[0] for p in pts if p[1] >= max_y - 6.0]
        return (sum(band) / len(band), max_y)
    x1, _y1, x2, y2 = map(float, bbox_xyxy)
    return ((x1 + x2) / 2.0, float(y2))


# 참고: giyeop의 evaluate_keep_in_point, evaluate_keep_out_point(172~196행)를 합쳐 걸침을 아랫변 전체로 보게 바꿨다.
def judge_against_line(
    foot_depth_cm: float,
    edge_depth_cm: float,
    boundary_tolerance_cm: float,
    *,
    is_priority_safety: bool = False,
) -> str:
    """판정선을 넘은 깊이(cm, 넘었으면 양수)로 판정한다 (통합 명세 A2·A3, 5.2절).

    발점이 넘으면 이탈, 아랫변만 허용값 이상 넘으면 걸침이다. 중요 구역은 아랫변이 선에 닿기만 해도 이탈로 본다.
    """
    if is_priority_safety:
        return "VIOLATION_CANDIDATE" if max(foot_depth_cm, edge_depth_cm) >= 0 else "NORMAL"
    if foot_depth_cm > 0:
        return "VIOLATION_CANDIDATE"
    return "BOUNDARY" if edge_depth_cm > 0 and edge_depth_cm >= boundary_tolerance_cm else "NORMAL"


def edge_distance_range(a: Point, b: Point, polygon: list[Point]) -> tuple[float, float]:
    """선분 위 점들의 부호 있는 거리(안쪽 +) 최솟값과 최댓값. 2cm 이하 간격으로 찍어 구한다."""
    steps = min(400, max(16, math.ceil(math.hypot(b[0] - a[0], b[1] - a[1]) / 2.0)))
    dists = [
        signed_distance_to_polygon((a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps), polygon)
        for i in range(steps + 1)
    ]
    return min(dists), max(dists)


def alert_level_for(state: str, is_priority_safety: bool, *, counted: bool = False, hazardous: bool = False) -> str:
    """상태별 알림 등급. counted는 수량을 세는 규칙인지, hazardous는 위험물인지 (B7)."""
    if state == "BOUNDARY":
        return "CAUTION"
    if state in ("LOW_QUANTITY", "OVER_QUANTITY"):
        return "NEEDS_REVIEW" if hazardous else "CAUTION"
    if state in ("WRONG_ITEM", "NEEDS_REVIEW"):
        return "NEEDS_REVIEW"
    if state == "FULL_ABSENCE" and counted:
        return "PRIORITY"
    return "PRIORITY" if is_priority_safety else "NEEDS_REVIEW"


def evaluate_absence_qty(
    detected_qty: int,
    expected_qty: int,
    *,
    is_priority_item: bool = False,
) -> dict[str, Any]:
    """ABSENCE_WATCH 수량 비교 (Q3, UC-05): 3->2->0 단계 전환."""
    if detected_qty >= expected_qty:
        return {"verdict": "NORMAL", "absence_subtype": None, "alert_level": None}
    if detected_qty > 0:
        return {"verdict": "ABSENCE_CANDIDATE", "absence_subtype": "LOW_QUANTITY", "alert_level": "CAUTION"}
    return {
        "verdict": "ABSENCE_CANDIDATE",
        "absence_subtype": "FULL_ABSENCE",
        "alert_level": "PRIORITY" if is_priority_item else "NEEDS_REVIEW",
    }


UNKNOWN_OBJECT = "unknown_object"  # 기준 사진과 달라진 곳. 종류를 모른다
NOT_AN_ITEM = {"person", UNKNOWN_OBJECT}  # 지정석의 "다른 물건"으로 세지 않는다


def evaluate_zone_detections(
    *,
    rule_type: str,
    zone_polygon_px: list[Point],
    target_classes: list[str],
    detections: list[dict[str, Any]],
    homography_matrix: list[list[float]] | None,
    safety_margin_cm: float = 50.0,
    boundary_tolerance_cm: float = 10.0,
    expected_qty: int | None = None,
    max_qty: int | None = None,
    check_other_items: bool = False,
    is_priority_safety: bool = False,
    item_margins_cm: dict[str, float] | None = None,
    allowed_classes: frozenset[str] = frozenset(),
    px_per_cm_fallback: float = 2.0,
) -> dict[str, Any]:
    """카메라 1회 추론 결과를 단일 구역/규칙에 대해 팬아웃 판정 (Q15, Q17)."""
    calibration_missing = homography_matrix is None
    if homography_matrix is not None:
        zone_poly_cm = [apply_homography(homography_matrix, p) for p in zone_polygon_px]
    else:
        zone_poly_cm = [(p[0] / px_per_cm_fallback, p[1] / px_per_cm_fallback) for p in zone_polygon_px]

    target_set = {c.strip().lower() for c in target_classes if c.strip()}
    matched: list[dict[str, Any]] = []
    edge_ranges: list[tuple[float, float]] = []
    worst_verdict = "NORMAL"
    absence_subtype: str | None = None
    alert_level: str | None = None

    other_items: list[str] = []
    offenders: list[str] = []
    for det in detections:
        cls_name = str(det.get("class_name", "")).strip().lower()
        is_target = not target_set or cls_name in target_set or (rule_type == "KEEP_OUT" and cls_name == UNKNOWN_OBJECT)
        if not is_target and (rule_type == "KEEP_OUT" or cls_name in NOT_AN_ITEM):
            continue
        fp_px = extract_footpoint_px(det["bbox_xyxy"], det.get("mask_polygon"))
        if homography_matrix is not None:
            fp_cm = apply_homography(homography_matrix, fp_px)
        else:
            fp_cm = (fp_px[0] / px_per_cm_fallback, fp_px[1] / px_per_cm_fallback)

        dist_cm = signed_distance_to_polygon(fp_cm, zone_poly_cm)
        if not is_target:
            if dist_cm >= 0 and cls_name not in allowed_classes:
                other_items.append(cls_name)
            continue
        out_ratio = bbox_outside_ratio(det["bbox_xyxy"], zone_polygon_px)
        x1, _y1, x2, y2 = map(float, det["bbox_xyxy"])
        corners = [(x1, y2), (x2, y2)]
        if homography_matrix is not None:
            left, right = (apply_homography(homography_matrix, p) for p in corners)
        else:
            left, right = ((p[0] / px_per_cm_fallback, p[1] / px_per_cm_fallback) for p in corners)
        edge_ranges.append(edge_distance_range(left, right, zone_poly_cm))
        enriched = {
            **det,
            "footpoint_px": [round(fp_px[0], 2), round(fp_px[1], 2)],
            "footpoint_cm": [round(fp_cm[0], 2), round(fp_cm[1], 2)],
            "margin_distance_cm": round(dist_cm, 2),
            "outside_ratio": out_ratio,
        }
        matched.append(enriched)

    if rule_type == "KEEP_IN" and not matched:
        if expected_qty and expected_qty > 0:
            res = evaluate_absence_qty(0, expected_qty, is_priority_item=is_priority_safety)
            worst_verdict = res["verdict"]
            absence_subtype = res["absence_subtype"]
            alert_level = res["alert_level"]

    elif rule_type in ("KEEP_IN", "KEEP_OUT"):
        # 판정선: 금지 구역은 안전 거리만큼 바깥, 중요 지정석은 안전 거리만큼 안쪽, 일반 지정석은 그은 선 그대로
        # 물건별 안전 거리와 규칙의 값 중 큰 쪽을 쓴다. 종류를 모르는 물건에는 가장 큰 값을 쓴다 (B5)
        margins = item_margins_cm or {}
        for d, (edge_min, edge_max) in zip(matched, edge_ranges):
            name = str(d["class_name"]).strip().lower()
            margin = max([safety_margin_cm, *(margins.values() if name == UNKNOWN_OBJECT else [margins.get(name, 0.0)])])
            if rule_type == "KEEP_OUT":
                foot_depth, edge_depth = d["margin_distance_cm"] + margin, edge_max + margin
            else:
                inset = margin if is_priority_safety else 0.0
                foot_depth, edge_depth = inset - d["margin_distance_cm"], inset - edge_min
            v = judge_against_line(foot_depth, edge_depth, boundary_tolerance_cm, is_priority_safety=is_priority_safety)
            if v != "NORMAL":
                offenders.append(name)
            if v == "VIOLATION_CANDIDATE" or (v == "BOUNDARY" and worst_verdict == "NORMAL"):
                worst_verdict = v
                alert_level = alert_level_for(v, is_priority_safety)

    elif rule_type == "ABSENCE_WATCH":
        qty_in_zone = sum(1 for d in matched if d["margin_distance_cm"] >= -boundary_tolerance_cm)
        req_qty = expected_qty if expected_qty is not None else 1
        res = evaluate_absence_qty(qty_in_zone, req_qty, is_priority_item=True)
        worst_verdict = res["verdict"]
        absence_subtype = res["absence_subtype"]
        alert_level = res["alert_level"]
        if worst_verdict == "NORMAL" and max_qty is not None and qty_in_zone > max_qty:
            worst_verdict, alert_level = "OVER_QUANTITY", "CAUTION"

    # 지정석이 비고 다른 물건이 놓였으면 "비었음"보다 "다른 물건"이 더 알맞다. 수량 규칙의 0개는 그대로 알린다 (B7)
    hidden = ("NORMAL", "BOUNDARY", "OVER_QUANTITY", *(("ABSENCE_CANDIDATE",) if rule_type == "KEEP_IN" else ()))
    if check_other_items and other_items and worst_verdict in hidden:
        absence_subtype = None
        worst_verdict, alert_level = "WRONG_ITEM", "NEEDS_REVIEW"

    return {
        "verdict": worst_verdict,
        "absence_subtype": absence_subtype,
        "alert_level": alert_level,
        "detected_qty": qty_in_zone if rule_type == "ABSENCE_WATCH" else len(matched),
        "other_items": other_items,
        "offenders": offenders,
        "expected_qty": expected_qty,
        "calibration_missing": calibration_missing,
        "matched_detections": matched,
    }
