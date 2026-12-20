"""시연(DEMO) 전용 API 라우터 — production 모드에서는 앱에 마운트되지 않음."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, require_roles
from app.core.database import get_db
from app.core.security import utcnow
from app.models import Camera
from app.services.inspection_service import ingest_frame_and_evaluate
from app.services.scene_renderer import render_warehouse_scene
from app.services.seed import DEMO_PASSWORD

router = APIRouter()

DEMO_ACCOUNTS = [
    {"email": "assignee@local", "label": "김구역", "role": "구역 담당자 (기안/조치)", "color": "border-sky-300 bg-sky-50"},
    {"email": "safety@local", "label": "박안전", "role": "안전 담당자 (검토/확정)", "color": "border-amber-300 bg-amber-50"},
    {"email": "manager@local", "label": "이현장", "role": "현장 관리자 (최종 승인)", "color": "border-emerald-300 bg-emerald-50"},
    {"email": "admin@local", "label": "최시스템", "role": "시스템 관리자 (감사/폴백)", "color": "border-purple-300 bg-purple-50"},
    {"email": "viewer@local", "label": "정열람", "role": "열람 전용 (쓰기 차단)", "color": "border-slate-300 bg-slate-50"},
]


@router.get("/demo/accounts")
def list_demo_accounts() -> dict[str, Any]:
    """데모 로그인 화면용 계정 목록 반환 (production 모드 미마운트 -> 404)."""
    return {"password": DEMO_PASSWORD, "accounts": DEMO_ACCOUNTS}


@router.post("/demo/run/{uc_code}")
def run_demo_scenario(
    uc_code: str,
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cams = list(db.scalars(select(Camera).where(Camera.site_id == ctx.site_id)).all())
    if not cams:
        raise HTTPException(status_code=404, detail="등록된 시연 카메라가 없습니다.")
    cam1 = next((c for c in cams if "CAM-01" in c.name), cams[0])
    cam2 = next((c for c in cams if "CAM-02" in c.name), cams[-1])
    now = utcnow()
    code = uc_code.upper()
    idem = f"demo:{code}:{int(now.timestamp()*1000)}"

    if code == "UC-01":
        res = ingest_frame_and_evaluate(db, site_id=ctx.site_id, camera=cam1, image_bytes=render_warehouse_scene("CAM-01 EXIT & 5S", "exit_blocked"), captured_at=now, idempotency_key=idem, hint_detections=[{"class_name": "cardboard_box", "confidence": 0.92, "bbox_xyxy": [500, 360, 670, 515], "mask_polygon": None}])
    elif code == "UC-02":
        res = ingest_frame_and_evaluate(db, site_id=ctx.site_id, camera=cam1, image_bytes=render_warehouse_scene("CAM-01 EXIT & 5S", "person_in_zone"), captured_at=now, idempotency_key=idem, hint_detections=[{"class_name": "person", "confidence": 0.95, "bbox_xyxy": [558, 305, 634, 545], "mask_polygon": None}])
    elif code == "UC-03-CLEAR":
        res = ingest_frame_and_evaluate(db, site_id=ctx.site_id, camera=cam1, image_bytes=render_warehouse_scene("CAM-01 EXIT & 5S", "normal"), captured_at=now, idempotency_key=idem, hint_detections=[{"class_name": "cardboard_box", "confidence": 0.92, "bbox_xyxy": [960, 410, 1080, 540], "mask_polygon": None}])
    elif code == "UC-03-HAZMAT":
        res = ingest_frame_and_evaluate(db, site_id=ctx.site_id, camera=cam1, image_bytes=render_warehouse_scene("CAM-01 EXIT & 5S", "exit_blocked"), captured_at=now, idempotency_key=idem, hint_detections=[{"class_name": "jerrycan", "confidence": 0.91, "bbox_xyxy": [510, 390, 610, 540], "mask_polygon": None}, {"class_name": "cardboard_box", "confidence": 0.90, "bbox_xyxy": [960, 410, 1080, 540], "mask_polygon": None}])
    elif code == "UC-04":
        # 소화기 부재 시나리오 분리: 말통 3개 정상 유지 + 소화기 0개
        res = ingest_frame_and_evaluate(db, site_id=ctx.site_id, camera=cam2, image_bytes=render_warehouse_scene("CAM-02 JERRYCAN & EXT", "ext_missing"), captured_at=now, idempotency_key=idem, hint_detections=[{"class_name": "jerrycan", "confidence": 0.92, "bbox_xyxy": [175, 410, 267, 545], "mask_polygon": None}, {"class_name": "jerrycan", "confidence": 0.91, "bbox_xyxy": [320, 410, 412, 545], "mask_polygon": None}, {"class_name": "jerrycan", "confidence": 0.90, "bbox_xyxy": [465, 410, 557, 545], "mask_polygon": None}])
    elif code == "UC-05-LOW":
        res = ingest_frame_and_evaluate(db, site_id=ctx.site_id, camera=cam2, image_bytes=render_warehouse_scene("CAM-02 JERRYCAN & EXT", "qty_2"), captured_at=now, idempotency_key=idem, hint_detections=[{"class_name": "jerrycan", "confidence": 0.89, "bbox_xyxy": [175, 410, 267, 545], "mask_polygon": None}, {"class_name": "jerrycan", "confidence": 0.87, "bbox_xyxy": [320, 410, 412, 545], "mask_polygon": None}, {"class_name": "fire_extinguisher", "confidence": 0.93, "bbox_xyxy": [835, 398, 907, 545], "mask_polygon": None}, {"class_name": "fire_extinguisher", "confidence": 0.92, "bbox_xyxy": [1010, 398, 1082, 545], "mask_polygon": None}])
    elif code == "UC-05-ZERO":
        res = ingest_frame_and_evaluate(db, site_id=ctx.site_id, camera=cam2, image_bytes=render_warehouse_scene("CAM-02 JERRYCAN & EXT", "qty_0"), captured_at=now, idempotency_key=idem, hint_detections=[{"class_name": "fire_extinguisher", "confidence": 0.93, "bbox_xyxy": [835, 398, 907, 545], "mask_polygon": None}, {"class_name": "fire_extinguisher", "confidence": 0.92, "bbox_xyxy": [1010, 398, 1082, 545], "mask_polygon": None}])
    elif code == "UC-06":
        res = ingest_frame_and_evaluate(db, site_id=ctx.site_id, camera=cam1, image_bytes=render_warehouse_scene("CAM-01 EXIT & 5S", "boundary"), captured_at=now, idempotency_key=idem, hint_detections=[{"class_name": "cardboard_box", "confidence": 0.86, "bbox_xyxy": [1150, 430, 1270, 545], "mask_polygon": None}])
    elif code == "UC-07":
        res = ingest_frame_and_evaluate(db, site_id=ctx.site_id, camera=cam1, image_bytes=render_warehouse_scene("CAM-01 EXIT & 5S", "ambiguous"), captured_at=now, idempotency_key=idem, hint_detections=[{"class_name": "cardboard_box", "confidence": 0.34, "bbox_xyxy": [550, 410, 598, 456], "mask_polygon": None}], force_ambiguous=True, recheck_fail=True)
    elif code == "UC-08":
        res = ingest_frame_and_evaluate(db, site_id=ctx.site_id, camera=cam2, image_bytes=b"", captured_at=now, idempotency_key=idem, is_available=False, error_code="MOCK_RTSP_DISCONNECTED")
    elif code == "CLEAR-CAM2":
        res = ingest_frame_and_evaluate(db, site_id=ctx.site_id, camera=cam2, image_bytes=render_warehouse_scene("CAM-02 JERRYCAN & EXT", "normal"), captured_at=now, idempotency_key=idem, hint_detections=[{"class_name": "jerrycan", "confidence": 0.92, "bbox_xyxy": [175, 410, 267, 545], "mask_polygon": None}, {"class_name": "jerrycan", "confidence": 0.91, "bbox_xyxy": [320, 410, 412, 545], "mask_polygon": None}, {"class_name": "jerrycan", "confidence": 0.90, "bbox_xyxy": [465, 410, 557, 545], "mask_polygon": None}, {"class_name": "fire_extinguisher", "confidence": 0.94, "bbox_xyxy": [835, 398, 907, 545], "mask_polygon": None}, {"class_name": "fire_extinguisher", "confidence": 0.92, "bbox_xyxy": [1010, 398, 1082, 545], "mask_polygon": None}])
    else:
        raise HTTPException(status_code=404, detail=f"지원하지 않는 시나리오 코드입니다: {uc_code}")
    db.commit()
    return {"scenario": code, **res}
