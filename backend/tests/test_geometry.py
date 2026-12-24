"""TDD 테스트: 기하·4점 Homography·접지점·수량·팬아웃 (T-GEO-01 ~ T-GEO-09)."""

from __future__ import annotations

import pytest

from app.services.geometry import (
    apply_homography,
    compute_homography,
    evaluate_absence_qty,
    evaluate_zone_detections,
    extract_footpoint_px,
    point_in_polygon,
    signed_distance_to_polygon,
    validate_polygon,
)


def test_t_geo_01_homography_roundtrip_accuracy():
    img_pts = [(100.0, 100.0), (500.0, 120.0), (560.0, 420.0), (60.0, 400.0)]
    h, err = compute_homography(img_pts, 200.0, 300.0)
    assert err < 0.5
    expected = [(0.0, 0.0), (200.0, 0.0), (200.0, 300.0), (0.0, 300.0)]
    for src, tgt in zip(img_pts, expected):
        ox, oy = apply_homography(h, src)
        assert abs(ox - tgt[0]) < 0.5 and abs(oy - tgt[1]) < 0.5


def test_t_geo_02_invalid_polygon_and_collinear_homography():
    with pytest.raises(ValueError):
        validate_polygon([(0, 0), (10, 0)])  # < 3 pts
    with pytest.raises(ValueError):
        validate_polygon([(0, 0), (10, 0), (10, 10), (0, 0)])  # duplicate vertex
    with pytest.raises(ValueError):
        compute_homography([(0, 0), (10, 0), (20, 0), (30, 0)], 100.0, 100.0)  # collinear


def test_t_geo_03_concave_l_shape_polygon_and_signed_distance():
    l_shape = [(0.0, 0.0), (100.0, 0.0), (100.0, 40.0), (40.0, 40.0), (40.0, 100.0), (0.0, 100.0)]
    assert point_in_polygon((20.0, 80.0), l_shape) is True
    assert point_in_polygon((80.0, 80.0), l_shape) is False
    assert signed_distance_to_polygon((20.0, 20.0), l_shape) > 0
    assert signed_distance_to_polygon((80.0, 80.0), l_shape) < 0
    assert signed_distance_to_polygon((40.0, 70.0), l_shape) == pytest.approx(0.0, abs=1e-6)


def test_t_geo_04_footpoint_prefers_mask_bottom_over_bbox_center():
    assert extract_footpoint_px([10, 10, 110, 210]) == (60.0, 210.0)
    mask = [[20, 10], [40, 10], [90, 200], [110, 200]]
    fx, fy = extract_footpoint_px([10, 10, 110, 210], mask)
    assert fx == pytest.approx(100.0) and fy == pytest.approx(200.0)


SQUARE = [(0, 0), (400, 0), (400, 400), (0, 400)]  # 2px = 1cm


def judge(rule_type: str, x1: float, x2: float, *, margin: float, priority: bool, tolerance: float = 10.0) -> tuple:
    """아랫변이 y=200, x1~x2(px)인 물체 하나를 판정한다."""
    res = evaluate_zone_detections(
        rule_type=rule_type,
        zone_polygon_px=SQUARE,
        target_classes=["cardboard_box"],
        detections=[{"class_name": "cardboard_box", "confidence": 0.9, "bbox_xyxy": [x1, 100, x2, 200]}],
        homography_matrix=None,
        safety_margin_cm=margin,
        boundary_tolerance_cm=tolerance,
        is_priority_safety=priority,
    )
    return res["verdict"], res["alert_level"]


def test_t_geo_05_keep_in_general_uses_drawn_line_and_10cm_overlap():
    normal, boundary, out = ("NORMAL", None), ("BOUNDARY", "CAUTION"), ("VIOLATION_CANDIDATE", "NEEDS_REVIEW")
    assert judge("KEEP_IN", 100, 200, margin=15, priority=False) == normal
    assert judge("KEEP_IN", 318, 418, margin=15, priority=False) == normal  # 9cm 넘음
    assert judge("KEEP_IN", 320, 420, margin=15, priority=False) == boundary  # 10cm 넘음
    assert judge("KEEP_IN", 345, 445, margin=15, priority=False) == boundary  # 발점은 아직 안쪽
    assert judge("KEEP_IN", 360, 460, margin=15, priority=False) == out  # 발점이 넘음


def test_t_geo_06_keep_out_line_is_zone_plus_safety_margin():
    # 안전 거리 50cm -> 판정선은 x=500px
    normal, boundary, out = ("NORMAL", None), ("BOUNDARY", "CAUTION"), ("VIOLATION_CANDIDATE", "NEEDS_REVIEW")
    assert judge("KEEP_OUT", 482, 582, margin=50, priority=False) == normal  # 9cm 넘음
    assert judge("KEEP_OUT", 478, 578, margin=50, priority=False) == boundary
    assert judge("KEEP_OUT", 440, 540, margin=50, priority=False) == out


def test_t_geo_06b_priority_zone_has_no_tolerance():
    out = ("VIOLATION_CANDIDATE", "PRIORITY")
    assert judge("KEEP_OUT", 500, 600, margin=50, priority=True) == out  # 안전 거리 선에 닿음
    assert judge("KEEP_OUT", 502, 602, margin=50, priority=True) == ("NORMAL", None)
    assert judge("KEEP_IN", 270, 370, margin=15, priority=True) == out  # 안쪽 15cm 선에 닿음
    assert judge("KEEP_IN", 268, 368, margin=15, priority=True) == ("NORMAL", None)


def test_t_geo_06c_zero_tolerance_still_needs_overlap():
    assert judge("KEEP_IN", 100, 200, margin=0, priority=False, tolerance=0)[0] == "NORMAL"
    assert judge("KEEP_IN", 330, 402, margin=0, priority=False, tolerance=0)[0] == "BOUNDARY"


def test_t_geo_06d_edge_across_narrow_zone_is_caught():
    """양 끝과 발점이 모두 밖이어도 아랫변이 좁은 구역을 가로지르면 침범이다."""
    res = evaluate_zone_detections(
        rule_type="KEEP_OUT",
        zone_polygon_px=[(120, 0), (140, 0), (140, 400), (120, 400)],
        target_classes=["cardboard_box"],
        detections=[{"class_name": "cardboard_box", "confidence": 0.9, "bbox_xyxy": [100, 100, 400, 200]}],
        homography_matrix=None,
        safety_margin_cm=0.0,
        is_priority_safety=True,
    )
    assert res["verdict"] == "VIOLATION_CANDIDATE"


def test_t_geo_07_uncalibrated_pixel_fallback_flag():
    res = evaluate_zone_detections(
        rule_type="KEEP_OUT",
        zone_polygon_px=[(0, 0), (100, 0), (100, 100), (0, 100)],
        target_classes=["cardboard_box"],
        detections=[{"class_name": "cardboard_box", "confidence": 0.9, "bbox_xyxy": [20, 20, 60, 60]}],
        homography_matrix=None,
    )
    assert res["calibration_missing"] is True
    assert res["verdict"] == "VIOLATION_CANDIDATE"


def test_t_geo_08_absence_qty_3_2_0():
    assert evaluate_absence_qty(3, 3)["verdict"] == "NORMAL"
    low = evaluate_absence_qty(2, 3)
    assert (low["verdict"], low["absence_subtype"], low["alert_level"]) == ("ABSENCE_CANDIDATE", "LOW_QUANTITY", "CAUTION")
    zero_p = evaluate_absence_qty(0, 3, is_priority_item=True)
    assert (zero_p["verdict"], zero_p["absence_subtype"], zero_p["alert_level"]) == ("ABSENCE_CANDIDATE", "FULL_ABSENCE", "PRIORITY")
    zero_n = evaluate_absence_qty(0, 3, is_priority_item=False)
    assert zero_n["alert_level"] == "NEEDS_REVIEW"


def test_t_geo_09_single_frame_fanout_multi_zone():
    img_pts = [(400.0, 260.0), (800.0, 260.0), (860.0, 610.0), (340.0, 610.0)]
    h, _ = compute_homography(img_pts, 200.0, 300.0)
    dets = [{"class_name": "cardboard_box", "confidence": 0.9, "bbox_xyxy": [1150, 430, 1270, 545]}]
    r_exit = evaluate_zone_detections(
        rule_type="KEEP_OUT",
        zone_polygon_px=img_pts,
        target_classes=["cardboard_box"],
        detections=dets,
        homography_matrix=h,
        safety_margin_cm=50.0,
        boundary_tolerance_cm=10.0,
        is_priority_safety=True,
    )
    r_5s = evaluate_zone_detections(
        rule_type="KEEP_IN",
        zone_polygon_px=[(870, 320), (1210, 320), (1235, 615), (890, 615)],
        target_classes=["cardboard_box"],
        detections=dets,
        homography_matrix=h,
        safety_margin_cm=15.0,
        boundary_tolerance_cm=10.0,
        is_priority_safety=False,
    )
    assert r_exit["verdict"] == "NORMAL"
    assert r_5s["verdict"] == "BOUNDARY"
