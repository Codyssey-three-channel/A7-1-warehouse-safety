"""가상 CCTV 시연 카메라. 평가 사진이나 3D 평가 영상을 틀어 주는 scripts/demo/virtual_nvr.py와 짝이다.

구역은 1920x1080 화면 기준이다. 사진 쪽은 정답 라벨의 위치를 보고 잡았고, 영상 쪽은 3D 장면에서 계산했다.
실제 카메라(scripts/demo/live_cameras.py)는 1280x720 화면의 가운데를 쓴다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Assignment, Camera, CameraCalibration, Facility, Line, ObjectProfile, Site, User, UserRole, Zone, ZoneRule
from app.services.adapters import get_detector_adapter
from app.services.geometry import compute_homography
from app.services.inspection_service import save_asset

SCENES = json.loads((Path(__file__).parents[1] / "virtual_cctv.json").read_text(encoding="utf-8"))
VIDEO_SCENES = json.loads((Path(__file__).parents[1] / "virtual_videos.json").read_text(encoding="utf-8"))
REFERENCES = Path(__file__).parents[1] / "virtual_refs"
LIVE_SCENES = json.loads((Path(__file__).parents[1] / "live_cameras.json").read_text(encoding="utf-8"))
CHECK_INTERVAL_SEC = 10


def ensure_virtual_cctv(db: Session, site: Site) -> None:
    """평가 사진을 트는 카메라 3대."""
    _ensure_scenes(db, site, SCENES, "가상 CCTV (평가 데이터)", "AI-Hub 창고 촬영분", "DEMO_VIRTUAL_CCTV")


def ensure_virtual_videos(db: Session, site: Site) -> None:
    """3D로 그린 평가 영상을 트는 카메라."""
    _ensure_scenes(db, site, VIDEO_SCENES, "가상 CCTV (3D 평가 영상)", "3D 가상 창고", "DEMO_VIRTUAL_VIDEOS")


def ensure_live_cameras(db: Session, site: Site) -> None:
    """핸드폰, 컴퓨터 캠, IP CCTV. scripts/demo/live_cameras.py가 1280x720으로 맞춰 보낸다."""
    _ensure_scenes(db, site, LIVE_SCENES, "실제 카메라 시험", "핸드폰·컴퓨터 캠·IP CCTV", "DEMO_LIVE_CAMERAS")


def _ensure_scenes(db: Session, site: Site, scenes: list[dict], facility: str, line_name: str, env_name: str) -> None:
    """가상 카메라와 구역이 없으면 만든다. 모의 탐지기로는 화면을 실제로 볼 수 없어 켜지지 않는다."""
    if get_detector_adapter().model_id.startswith("mock"):
        raise RuntimeError(
            f"{env_name}=true에는 학습한 모델이 필요합니다. DETECTOR_BACKEND=yolo26과 DETECTOR_WEIGHTS_PATH를 확인하고 "
            "pip install -r backend/requirements-detector.txt를 실행하세요."
        )
    if db.get(Camera, scenes[0]["camera_id"]):
        return
    fac = Facility(site_id=site.id, name=facility)
    db.add(fac)
    db.flush()
    line = Line(site_id=site.id, facility_id=fac.id, name=line_name)
    db.add(line)
    db.flush()
    owners = {
        role: db.scalar(select(User.id).join(UserRole, UserRole.user_id == User.id).where(User.site_id == site.id, UserRole.role_code == role).limit(1))
        for role in ("ZONE_ASSIGNEE", "SAFETY_OFFICER")
    }
    for s in scenes:
        cam = Camera(id=s["camera_id"], site_id=site.id, line_id=line.id, name=s["camera"], input_type=s.get("input_type", "MOCK_RTSP"), channel=s["channel"])
        db.add(cam)
        db.flush()
        if name := s.get("reference"):  # 정돈된 처음 화면. ZONE_INSPECTOR=reference일 때 쓴다
            cam.ref_asset_id = save_asset(db, site_id=site.id, kind="REF", data=(REFERENCES / name).read_bytes(), ext="jpg", mime_type="image/jpeg").id
        if size := s.get("zone_size_cm"):  # 바닥 크기를 아는 장면은 cm로 잰다
            matrix, error = compute_homography(s["polygon"], size["width_cm"], size["height_cm"])
            db.add(CameraCalibration(
                site_id=site.id, camera_id=s["camera_id"], mode="HOMOGRAPHY", image_points_json=s["polygon"], world_size_cm_json=size,
                homography_matrix_json=matrix, reprojection_error_cm=error,
            ))
        zone = Zone(
            site_id=site.id, line_id=line.id, camera_id=s["camera_id"], name=s["zone"], description=s["description"],
            polygon_json=s["polygon"], is_priority_safety=s["priority"],
        )
        db.add(zone)
        db.flush()
        db.add(ZoneRule(
            site_id=site.id, zone_id=zone.id, check_interval_sec=CHECK_INTERVAL_SEC, violation_alert_sec=2 * CHECK_INTERVAL_SEC,
            allow_auto_resolve=not s["priority"], **s["rule"],
        ))
        if "item" in s:
            db.add(ObjectProfile(site_id=site.id, zone_id=zone.id, **s["item"]))
        for role, kind in (("ZONE_ASSIGNEE", "PRIMARY"), ("SAFETY_OFFICER", "BACKUP")):
            if owners[role]:
                db.add(Assignment(site_id=site.id, target_type="ZONE", target_id=zone.id, user_id=owners[role], assignment_role=kind))
    db.commit()
