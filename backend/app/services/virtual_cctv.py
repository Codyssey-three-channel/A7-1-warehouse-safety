"""가상 CCTV 시연 카메라. 평가 데이터(학습에 없던 AI-Hub 촬영분)를 틀어 주는 scripts/demo/virtual_nvr.py와 짝이다.

구역은 1920x1080 화면 기준이며, 사진이 아니라 정답 라벨의 위치를 보고 잡았다.
"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Assignment, Camera, Facility, Line, ObjectProfile, Site, User, UserRole, Zone, ZoneRule
from app.services.adapters import get_detector_adapter

SCENES = json.loads((Path(__file__).parents[1] / "virtual_cctv.json").read_text(encoding="utf-8"))
CHECK_INTERVAL_SEC = 10


def ensure_virtual_cctv(db: Session, site: Site) -> None:
    """가상 카메라와 구역이 없으면 만든다. 모의 탐지기로는 실제 사진을 판정할 수 없어 켜지지 않는다."""
    if get_detector_adapter().model_id.startswith("mock"):
        raise RuntimeError(
            "DEMO_VIRTUAL_CCTV=true에는 학습한 모델이 필요합니다. DETECTOR_BACKEND=yolo26과 DETECTOR_WEIGHTS_PATH를 확인하고 "
            "pip install -r backend/requirements-detector.txt를 실행하세요."
        )
    if db.get(Camera, SCENES[0]["camera_id"]):
        return
    fac = Facility(site_id=site.id, name="가상 CCTV (평가 데이터)")
    db.add(fac)
    db.flush()
    line = Line(site_id=site.id, facility_id=fac.id, name="AI-Hub 창고 촬영분")
    db.add(line)
    db.flush()
    owners = {
        role: db.scalar(select(User.id).join(UserRole, UserRole.user_id == User.id).where(User.site_id == site.id, UserRole.role_code == role).limit(1))
        for role in ("ZONE_ASSIGNEE", "SAFETY_OFFICER")
    }
    for s in SCENES:
        db.add(Camera(id=s["camera_id"], site_id=site.id, line_id=line.id, name=s["camera"], input_type="MOCK_RTSP", channel=s["channel"]))
        db.flush()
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
