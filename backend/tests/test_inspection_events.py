"""TDD 테스트: 점검 수집·재확인·상태 머신·알림·시간표 (T-INSP-01 ~ T-INSP-09)."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import database as db_mod
from app.models import Camera, Event, Inspection, Zone
from app.services.inspection_service import ingest_frame_and_evaluate, is_alert_enabled_for_zone
from app.services.scene_renderer import render_warehouse_scene
from conftest import get_demo_user_headers, get_first_camera

KST = ZoneInfo("Asia/Seoul")


def test_t_insp_01_idempotency_dedup(demo_client: TestClient):
    hdr = {"X-Edge-Token": "test-edge-token-demo"}
    sh = get_demo_user_headers(demo_client, "safety@local")
    cam1 = get_first_camera(demo_client, sh, "CAM-01")
    payload = {
        "camera_id": cam1["id"],
        "idempotency_key": "idem-unique-1",
        "captured_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "scene": "normal",
    }
    r1 = demo_client.post("/api/v1/edge/ingest", headers=hdr, json=payload)
    r2 = demo_client.post("/api/v1/edge/ingest", headers=hdr, json=payload)
    assert r1.status_code == 200 and r1.json()["duplicate"] is False
    assert r2.status_code == 200 and r2.json()["duplicate"] is True


def test_t_insp_02_upload_limits_and_bad_edge_token(demo_client: TestClient):
    sh = get_demo_user_headers(demo_client, "safety@local")
    cam1 = get_first_camera(demo_client, sh, "CAM-01")

    r_bad = demo_client.post(
        "/api/v1/edge/ingest",
        headers={"X-Edge-Token": "bad-token"},
        json={"camera_id": cam1["id"], "idempotency_key": "bad", "captured_at": dt.datetime.now(dt.timezone.utc).isoformat()},
    )
    assert r_bad.status_code == 401

    r_empty = demo_client.post(
        "/api/v1/inspections/upload",
        headers=sh,
        data={"camera_id": cam1["id"]},
        files={"file": ("empty.png", b"", "image/png")},
    )
    assert r_empty.status_code == 422

    r_big = demo_client.post(
        "/api/v1/inspections/upload",
        headers=sh,
        data={"camera_id": cam1["id"]},
        files={"file": ("huge.png", b"0" * (21 * 1024 * 1024), "image/png")},
    )
    assert r_big.status_code == 413


def test_t_insp_03_to_06_uc_01_through_uc_08_end_to_end(demo_client: TestClient):
    sh = get_demo_user_headers(demo_client, "safety@local")
    for code, expected_verdict in [
        ("UC-01", "VIOLATION_CANDIDATE"),
        ("UC-02", "VIOLATION_CANDIDATE"),
        ("UC-03-CLEAR", "NORMAL"),
        ("UC-04", "ABSENCE_CANDIDATE"),
        ("UC-05-LOW", "ABSENCE_CANDIDATE"),
        ("CLEAR-CAM2", "NORMAL"),
        ("UC-05-ZERO", "ABSENCE_CANDIDATE"),
        ("UC-06", "BOUNDARY"),
        ("UC-07", "UNVERIFIABLE"),
        ("UC-08", "INSPECTION_UNAVAILABLE"),
    ]:
        r = demo_client.post(f"/api/v1/demo/run/{code}", headers=sh)
        assert r.status_code == 200, (code, r.text)
        assert r.json()["verdict"] == expected_verdict, (code, r.json())

    # UC-03-CLEAR: PRIORITY 이벤트는 자동 RESOLVED 금지 -> POST_ACTION_PENDING 유지
    evs = demo_client.get("/api/v1/events?tab=action_required", headers=sh).json()
    exit_evs = [e for e in evs if e["zone_name"] == "비상구-통로-01"]
    assert any(e["action_status"] == "POST_ACTION_PENDING" for e in exit_evs)

    # 보고서 집계에서 BOUNDARY/UNAVAILABLE 제외 확인
    rep = demo_client.get("/api/v1/reports/summary?granularity=weekly&year=2026&data_type=INTERNAL_5S", headers=sh).json()
    assert rep["boundary_count"] >= 1
    assert rep["unavailable_count"] >= 1


def test_t_insp_07_in_use_2h_ttl(demo_client: TestClient):
    ah = get_demo_user_headers(demo_client, "assignee@local")
    evs = demo_client.get("/api/v1/events?tab=action_required", headers=ah).json()
    ev = evs[0]
    r = demo_client.post(f"/api/v1/events/{ev['id']}/verdict", headers=ah, json={"human_reason": "IN_USE", "valid_hours": 2})
    assert r.status_code == 200
    detail = demo_client.get(f"/api/v1/events/{ev['id']}", headers=ah).json()["event"]
    assert detail["human_reason"] == "IN_USE"
    assert detail["valid_until"] is not None


def test_t_insp_08_schedule_guard_24h_vs_record_only(demo_client: TestClient):
    # 일요일(weekday=6) KST 10:00
    sunday_kst = dt.datetime(2026, 12, 20, 10, 0, tzinfo=KST)
    assert sunday_kst.weekday() == 6
    with db_mod.SessionLocal() as db:
        z_exit = db.scalar(select(Zone).where(Zone.name == "비상구-통로-01"))
        z_5s = db.scalar(select(Zone).where(Zone.name == "자재정위치-04"))
        assert is_alert_enabled_for_zone(db, z_exit, sunday_kst) is True
        assert is_alert_enabled_for_zone(db, z_5s, sunday_kst) is False

        # 월요일 10:00 KST -> 일반 구역 ALERT_ON
        monday_kst = dt.datetime(2026, 12, 21, 10, 0, tzinfo=KST)
        assert is_alert_enabled_for_zone(db, z_5s, monday_kst) is True


def test_t_insp_09_dedup_merge_increments_occurrence(demo_client: TestClient):
    with db_mod.SessionLocal() as db:
        cam1 = db.scalar(select(Camera).where(Camera.name.like("%CAM-01%")))
        before_cnt = db.scalar(select(Event).where(Event.zone_id.isnot(None), Event.title.like("%비상구%"))).occurrence_count
        ingest_frame_and_evaluate(
            db,
            site_id=cam1.site_id,
            camera=cam1,
            image_bytes=render_warehouse_scene("CAM-01 EXIT & 5S", "exit_blocked"),
            captured_at=dt.datetime.now(dt.timezone.utc),
            idempotency_key="merge-test-1",
            hint_detections=[{"class_name": "cardboard_box", "confidence": 0.91, "bbox_xyxy": [500, 360, 670, 515]}],
        )
        db.commit()
        after_cnt = db.scalar(select(Event).where(Event.zone_id.isnot(None), Event.title.like("%비상구%"))).occurrence_count
        assert after_cnt == before_cnt + 1
