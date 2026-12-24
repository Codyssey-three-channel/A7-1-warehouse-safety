"""시연(DEMO) 전용 API 라우터 — production 모드에서는 앱에 마운트되지 않음."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/api/demo.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, require_roles
from app.core.database import get_db
from app.core.security import utcnow
from app.models import Camera
from app.services.inspection_service import ingest_frame_and_evaluate
from app.services.demo_scenes import CAMERA_KEYS, DATA, demo_detections, demo_frame, video_path
from app.services.seed import DEMO_PASSWORD

router = APIRouter()

MAX_DEMO_SHOTS = 10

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


@router.get("/demo/cameras")
def list_demo_cameras() -> dict[str, Any]:
    """화면이 틀 영상. 카메라마다 평소 구간이 있고, 시나리오마다 틀기 시작할 때와 판정하는 때가 있다."""
    return {
        "cameras": [{"key": key, "name": name, **DATA["cameras"][key]} for name, key in CAMERA_KEYS.items()],
        "scenarios": {
            code: {"start_sec": s["start_sec"], **{k: DATA["scenes"][s["scene"]][k] for k in ("camera", "video", "at_sec")}}
            for code, s in DATA["scenarios"].items()
        },
    }


@router.get("/demo/videos/{name}")
def get_demo_video(name: str) -> FileResponse:
    """합성 영상이라 로그인을 보지 않는다. <video>는 로그인 토큰을 보내지 못한다."""
    path = video_path(name)
    if path is None:
        raise HTTPException(status_code=404, detail="시연 영상이 없습니다.")
    return FileResponse(path, media_type="video/mp4")


@router.post("/demo/run/{uc_code}")
def run_demo_scenario(
    uc_code: str,
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cams = list(db.scalars(select(Camera).where(Camera.site_id == ctx.site_id)).all())
    if not cams:
        raise HTTPException(status_code=404, detail="등록된 시연 카메라가 없습니다.")
    code = uc_code.upper()

    def shoot(*args: Any, **frame: Any) -> dict[str, Any]:
        """한 번 누르면 알림이 나갈 때까지 같은 장면을 이어서 넣는다 (30초 간격 관측을 압축해 보여 준다)."""
        events: list[str] = []
        for i in range(MAX_DEMO_SHOTS):
            now = utcnow()
            res = ingest_frame_and_evaluate(
                *args, captured_at=now, idempotency_key=f"demo:{code}:{int(now.timestamp() * 1000)}:{i}", **frame
            )
            events += [e for e in res["events_created"] if e not in events]
            if not res.get("pending_alerts"):
                break
        return {**res, "events_created": events, "observations": i + 1}

    if code == "UC-08":
        camera = next((c for c in cams if "CAM-02" in c.name), cams[-1])
        res = shoot(db, site_id=ctx.site_id, camera=camera, image_bytes=b"", is_available=False, error_code="MOCK_RTSP_DISCONNECTED")
    elif code in DATA["scenarios"]:
        scene = DATA["scenarios"][code]["scene"]
        name = next(n for n, key in CAMERA_KEYS.items() if key == DATA["scenes"][scene]["camera"])
        camera = next((c for c in cams if name in c.name), cams[0])
        unsure = {"force_ambiguous": True, "recheck_fail": True} if code == "UC-07" else {}
        res = shoot(db, site_id=ctx.site_id, camera=camera, image_bytes=demo_frame(scene), hint_detections=demo_detections(scene), **unsure)
    else:
        raise HTTPException(status_code=404, detail=f"지원하지 않는 시나리오 코드입니다: {uc_code}")
    db.commit()
    return {"scenario": code, **res}
