"""TDD 테스트: 기하·4점 Homography·접지점·수량·팬아웃 (T-GEO-01 ~ T-GEO-09)."""

from __future__ import annotations

import pytest

from app.services.geometry import (
    apply_homography,
    compute_homography,
    evaluate_absence_qty,
    evaluate_keep_in_point,
    evaluate_keep_out_point,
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


def test_t_geo_05_keep_in_normal_boundary_violation():
    sq = [(0.0, 0.0), (200.0, 0.0), (200.0, 200.0), (0.0, 200.0)]
    v1, _ = evaluate_keep_in_point((100.0, 100.0), sq, safety_margin_cm=20.0, boundary_tolerance_cm=10.0)
    v2, _ = evaluate_keep_in_point((195.0, 100.0), sq, safety_margin_cm=20.0, boundary_tolerance_cm=10.0)
    v3, _ = evaluate_keep_in_point((205.0, 100.0), sq, safety_margin_cm=20.0, boundary_tolerance_cm=10.0)
    v4, _ = evaluate_keep_in_point((230.0, 100.0), sq, safety_margin_cm=20.0, boundary_tolerance_cm=10.0)
    assert (v1, v2, v3, v4) == ("NORMAL", "BOUNDARY", "BOUNDARY", "VIOLATION_CANDIDATE")


def test_t_geo_06_keep_out_safety_margin_cm():
    sq = [(0.0, 0.0), (200.0, 0.0), (200.0, 200.0), (0.0, 200.0)]
    assert evaluate_keep_out_point((230.0, 100.0), sq, safety_margin_cm=50.0)[0] == "VIOLATION_CANDIDATE"
    assert evaluate_keep_out_point((280.0, 100.0), sq, safety_margin_cm=50.0)[0] == "NORMAL"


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
        boundary_tolerance_cm=35.0,
        is_priority_safety=False,
    )
    assert r_exit["verdict"] == "NORMAL"
    assert r_5s["verdict"] == "BOUNDARY"
