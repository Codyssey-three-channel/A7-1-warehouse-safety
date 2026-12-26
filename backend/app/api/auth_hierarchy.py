"""Auth · 공간 계층 · 카메라/4점 보정 · 물체/세그멘테이션 · 맞춤 데이터셋 · 스트리밍 자산 프록시 API."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/api/auth_hierarchy.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import datetime as dt
import hashlib
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_current_user, require_roles
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import (
    create_token,
    decode_token,
    is_token_revoked,
    revoke_token_payload,
    ensure_utc,
    utcnow,
    verify_password,
)
from app.models import (
    ApprovalRequest,
    Assignment,
    Camera,
    CameraCalibration,
    CustomDataset,
    CustomDatasetSample,
    DeviceHealth,
    EvidenceAsset,
    Facility,
    Inspection,
    Line,
    ObjectProfile,
    PlannedUse,
    Site,
    User,
    UserRole,
    Zone,
    ZoneRule,
    ZoneSchedule,
)
from app.services.adapters import get_detector_adapter, get_segmenter_adapter, get_storage_adapter, image_size, known_classes
from app.services.alert_confirm import is_important_zone
from app.services.approval_service import create_and_submit_request, write_audit
from app.services.inspection_service import KST, planned_now, save_asset
from app.services.photos import person_problem, read_photo
from app.services.geometry import compute_homography, polygon_area, validate_polygon
from app.services.record_retention import disposal_manager

router = APIRouter()


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
class LoginBody(BaseModel):
    email: str
    password: str


class RefreshBody(BaseModel):
    refresh_token: str


class LogoutBody(BaseModel):
    refresh_token: str | None = None


@router.post("/auth/login")
def login(body: LoginBody, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    settings = get_settings()
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    ip = request.client.host if request.client else None
    now = utcnow()

    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="이메일 또는 비밀번호가 올바르지 않습니다.")

    locked_until = ensure_utc(user.locked_until)
    if locked_until and locked_until > now:
        mins = max(1, int((locked_until - now).total_seconds() // 60) + 1)
        raise HTTPException(status_code=423, detail=f"로그인 {settings.login_max_failures}회 실패로 계정이 잠겼습니다. {mins}분 후 재시도하세요.")

    if not verify_password(body.password, user.password_hash):
        user.failed_login_count += 1
        if user.failed_login_count >= settings.login_max_failures:
            user.locked_until = now + dt.timedelta(minutes=settings.login_lockout_minutes)
        write_audit(db, site_id=user.site_id, actor_user_id=user.id, action="LOGIN_FAILED", resource_type="USER", resource_id=user.id, after_json={"failed_count": user.failed_login_count}, ip_addr=ip)
        db.commit()
        raise HTTPException(status_code=401, detail="이메일 또는 비밀번호가 올바르지 않습니다.")

    user.failed_login_count = 0
    user.locked_until = None
    roles = [r.role_code for r in db.scalars(select(UserRole).where(UserRole.user_id == user.id)).all()]
    access = create_token(user.id, user.site_id, roles, "access")
    refresh = create_token(user.id, user.site_id, roles, "refresh")
    write_audit(db, site_id=user.site_id, actor_user_id=user.id, action="LOGIN_SUCCESS", resource_type="USER", resource_id=user.id, ip_addr=ip)
    db.commit()
    return {
        "access_token": access,
        "refresh_token": refresh,
        "token_type": "bearer",
        "user": {"id": user.id, "email": user.email, "name": user.name, "site_id": user.site_id, "roles": roles},
    }


@router.post("/auth/refresh")
def refresh_token(body: RefreshBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        payload = decode_token(body.refresh_token)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Refresh 토큰이 유효하지 않습니다.") from exc
    if payload.get("type") != "refresh":
        raise HTTPException(status_code=401, detail="Refresh 토큰 타입이 아닙니다.")
    if is_token_revoked(db, payload.get("jti")):
        raise HTTPException(status_code=401, detail="이미 폐기되거나 재사용된 Refresh 토큰입니다.")
    user = db.scalar(select(User).where(User.id == payload.get("sub"), User.is_active.is_(True)))
    if not user:
        raise HTTPException(status_code=401, detail="사용자를 찾을 수 없습니다.")
    roles = [r.role_code for r in db.scalars(select(UserRole).where(UserRole.user_id == user.id)).all()]
    revoke_token_payload(db, payload, reason="ROTATED")
    new_access = create_token(user.id, user.site_id, roles, "access")
    new_refresh = create_token(user.id, user.site_id, roles, "refresh")
    db.commit()
    return {
        "access_token": new_access,
        "refresh_token": new_refresh,
        "token_type": "bearer",
    }


@router.post("/auth/logout")
def logout(
    request: Request,
    body: LogoutBody | None = None,
    ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        raw_access = auth_header.split(" ", 1)[1].strip()
        try:
            revoke_token_payload(db, decode_token(raw_access), reason="LOGOUT")
        except Exception:
            pass
    if body and body.refresh_token:
        try:
            rt_payload = decode_token(body.refresh_token)
            if rt_payload.get("sub") == ctx.user.id:
                revoke_token_payload(db, rt_payload, reason="LOGOUT")
        except Exception:
            pass
    write_audit(db, site_id=ctx.site_id, actor_user_id=ctx.user.id, action="LOGOUT", resource_type="USER", resource_id=ctx.user.id)
    db.commit()
    return {"status": "ok"}


@router.get("/auth/me")
def me(ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    site = db.scalar(select(Site).where(Site.id == ctx.site_id))
    return {
        "id": ctx.user.id,
        "email": ctx.user.email,
        "name": ctx.user.name,
        "site_id": ctx.site_id,
        "site_name": site.name if site else "",
        "timezone": site.timezone if site else "Asia/Seoul",
        "roles": ctx.roles,
    }


# ---------------------------------------------------------------------------
# Assets streaming proxy (MinIO 외부 미노출, Q30)
# ---------------------------------------------------------------------------
@router.get("/assets/{asset_id}/content")
def stream_asset(asset_id: str, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> Response:
    asset = db.scalar(select(EvidenceAsset).where(EvidenceAsset.id == asset_id, EvidenceAsset.site_id == ctx.site_id))
    if not asset:
        raise HTTPException(status_code=404, detail="자산을 찾을 수 없습니다.")
    if asset.deleted_at is not None:
        raise HTTPException(status_code=410, detail="보존 기간 만료로 파기된 증빙입니다(해시 메타데이터 보존).")
    data = get_storage_adapter().read_bytes(asset.storage_key, bucket=asset.bucket)
    if data is None:
        raise HTTPException(status_code=404, detail="저장소 파일이 존재하지 않습니다.")
    return Response(content=data, media_type=asset.mime_type, headers={"X-Asset-Sha256": asset.sha256_hash, "X-Asset-Pinned": str(asset.is_pinned).lower()})


# ---------------------------------------------------------------------------
# Hierarchy (Site -> Facility -> Line -> Zone)
# ---------------------------------------------------------------------------
@router.get("/sites")
def list_sites(ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    sites = db.scalars(select(Site).where(Site.id == ctx.site_id)).all()
    return [{"id": s.id, "name": s.name, "timezone": s.timezone, "annual_report_basis": s.annual_report_basis, "disposal_manager_id": m.id if (m := disposal_manager(db, s.id)) else None} for s in sites]


@router.get("/facilities")
def list_facilities(ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    facs = db.scalars(select(Facility).where(Facility.site_id == ctx.site_id)).all()
    lines = list(db.scalars(select(Line).where(Line.site_id == ctx.site_id)).all())
    zones = list(db.scalars(select(Zone).where(Zone.site_id == ctx.site_id)).all())
    cams = {c.id: c for c in db.scalars(select(Camera).where(Camera.site_id == ctx.site_id)).all()}
    planned = planned_now(db, ctx.site_id, utcnow())
    out = []
    for f in facs:
        f_lines = []
        for ln in [x for x in lines if x.facility_id == f.id]:
            ln_zones = [
                {
                    "id": z.id,
                    "name": z.name,
                    "camera_id": z.camera_id,
                    "camera_name": cams[z.camera_id].name if z.camera_id in cams else "",
                    "is_priority_safety": z.is_priority_safety,
                    "planned": planned[z.id].kind if z.id in planned else None,
                    "is_active": z.is_active,
                    "version": z.version,
                }
                for z in zones
                if z.line_id == ln.id
            ]
            f_lines.append({"id": ln.id, "name": ln.name, "is_active": ln.is_active, "zones": ln_zones})
        out.append({"id": f.id, "name": f.name, "is_active": f.is_active, "lines": f_lines})
    return out


@router.get("/zones")
def list_zones(ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    zones = db.scalars(select(Zone).where(Zone.site_id == ctx.site_id).order_by(Zone.name.asc())).all()
    return [
        {
            "id": z.id,
            "line_id": z.line_id,
            "camera_id": z.camera_id,
            "name": z.name,
            "description": z.description,
            "polygon_json": z.polygon_json,
            "is_priority_safety": z.is_priority_safety,
            "version": z.version,
            "is_active": z.is_active,
        }
        for z in zones
    ]


@router.get("/zones/{zone_id}")
def get_zone_detail(zone_id: str, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    z = db.scalar(select(Zone).where(Zone.id == zone_id, Zone.site_id == ctx.site_id))
    if not z:
        raise HTTPException(status_code=404, detail="구역을 찾을 수 없습니다.")
    cam = db.scalar(select(Camera).where(Camera.id == z.camera_id))
    calib = db.scalar(select(CameraCalibration).where(CameraCalibration.camera_id == z.camera_id, CameraCalibration.is_active.is_(True)))
    rules = list(db.scalars(select(ZoneRule).where(ZoneRule.zone_id == z.id, ZoneRule.is_active.is_(True))).all())
    try:
        known = known_classes(get_detector_adapter())
    except RuntimeError:  # 모델을 못 불러와도 구역 화면은 열린다
        known = None
    objs = list(db.scalars(select(ObjectProfile).where(ObjectProfile.zone_id == z.id)).all())
    scheds = list(db.scalars(select(ZoneSchedule).where(ZoneSchedule.zone_id == z.id)).all())
    assigns = list(db.scalars(select(Assignment).where(Assignment.target_type == "ZONE", Assignment.target_id == z.id)).all())
    user_map = {u.id: u.name for u in db.scalars(select(User).where(User.site_id == ctx.site_id)).all()}
    pending_appr = db.scalars(
        select(ApprovalRequest).where(
            ApprovalRequest.site_id == ctx.site_id,
            ApprovalRequest.status == "PENDING",
            ApprovalRequest.target_id.in_([z.id] + [r.id for r in rules] + [o.id for o in objs]),
        )
    ).all()
    latest_insp = db.scalar(select(Inspection).where(Inspection.camera_id == z.camera_id, Inspection.is_available.is_(True)).order_by(Inspection.captured_at.desc()))

    return {
        "zone": {
            "id": z.id,
            "line_id": z.line_id,
            "camera_id": z.camera_id,
            "name": z.name,
            "description": z.description,
            "polygon_json": z.polygon_json,
            "is_priority_safety": z.is_priority_safety,
            "version": z.version,
            "is_active": z.is_active,
        },
        "camera": {
            "id": cam.id,
            "name": cam.name,
            "input_type": cam.input_type,
            "ref_asset_id": cam.ref_asset_id,
        }
        if cam
        else None,
        "calibration": {
            "mode": calib.mode if calib else "NONE",
            "reprojection_error_cm": calib.reprojection_error_cm if calib else None,
            "homography_matrix_json": calib.homography_matrix_json if calib else None,
            "world_size_cm_json": calib.world_size_cm_json if calib else None,
            "version": calib.version if calib else 0,
        },
        "latest_overlay_asset_id": latest_insp.overlay_asset_id if latest_insp else (cam.ref_asset_id if cam else None),
        "latest_raw_asset_id": latest_insp.raw_asset_id if latest_insp else (cam.ref_asset_id if cam else None),
        "rules": [
            {
                "id": r.id,
                "name": r.name,
                "rule_type": r.rule_type,
                "target_classes_json": r.target_classes_json,
                "safety_margin_cm": r.safety_margin_cm,
                "boundary_tolerance_cm": r.boundary_tolerance_cm,
                "check_interval_sec": r.check_interval_sec,
                "violation_alert_sec": r.violation_alert_sec,
                "sustained_alert_sec": r.sustained_alert_sec,
                "cooldown_sec": r.cooldown_sec,
                "allow_auto_resolve": r.allow_auto_resolve,
                "check_other_items": r.check_other_items,
                "unknown_classes": sorted({c.strip().lower() for c in r.target_classes_json or []} - known) if known is not None else [],
                "is_legal_reference": r.is_legal_reference,
                "version": r.version,
            }
            for r in rules
        ],
        "objects": [
            {
                "id": o.id,
                "label": o.label,
                "model_class_name": o.model_class_name,
                "importance": o.importance,
                "expected_qty": o.expected_qty,
                "max_qty": o.max_qty,
                "is_hazardous": o.is_hazardous,
                "safety_margin_cm": o.safety_margin_cm,
                "is_active": o.is_active,
                "allowed_absence_sec": o.allowed_absence_sec,
                "geometry_json": o.geometry_json,
                "seg_mask_json": o.seg_mask_json,
                "looks_json": o.looks_json or [],
                "registration_mode": o.registration_mode,
                "memo": o.memo,
                "memo_updated_at": o.memo_updated_at.isoformat() if o.memo_updated_at else None,
                "version": o.version,
            }
            for o in objs
        ],
        "schedules": [
            {"day_of_week": s.day_of_week, "start_time": s.start_time, "end_time": s.end_time, "mode": s.mode}
            for s in scheds
        ],
        "assignments": [
            {"user_id": a.user_id, "user_name": user_map.get(a.user_id, ""), "role": a.assignment_role}
            for a in assigns
        ],
        "pending_approvals": [{"id": p.id, "title": p.title, "doc_type": p.doc_type} for p in pending_appr],
    }


class PlannedUseBody(BaseModel):
    kind: Literal["IN_USE", "UNDER_REPAIR"] = "IN_USE"
    target: str = Field(min_length=1, max_length=120)
    substitute: str = Field(default="", max_length=120)  # 중요 구역의 수리일 때 대신 둔 물건
    starts_at: AwareDatetime
    ends_at: AwareDatetime


def _planned_use_out(p: PlannedUse) -> dict[str, Any]:
    return {"id": p.id, "kind": p.kind, "target": p.target, "substitute": p.substitute, "starts_at": ensure_utc(p.starts_at).isoformat(), "ends_at": ensure_utc(p.ends_at).isoformat()}


@router.get("/zones/{zone_id}/planned-uses")
def list_planned_uses(zone_id: str, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(PlannedUse)
        .where(PlannedUse.zone_id == zone_id, PlannedUse.site_id == ctx.site_id, PlannedUse.cancelled_at.is_(None), PlannedUse.ends_at > utcnow())
        .order_by(PlannedUse.starts_at)
    )
    return [_planned_use_out(p) for p in rows]


@router.post("/zones/{zone_id}/planned-uses", status_code=201)
def add_planned_use(
    zone_id: str,
    body: PlannedUseBody,
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """미리 입력하는 '사용 중'과 '고장 수리 중' (통합 명세 A5). 이 시간에는 일반 구역의 알림을 내지 않는다."""
    zone = db.scalar(select(Zone).where(Zone.id == zone_id, Zone.site_id == ctx.site_id))
    if not zone:
        raise HTTPException(status_code=404, detail="구역을 찾을 수 없습니다.")
    if body.kind == "UNDER_REPAIR" and is_important_zone(db, zone):
        payload = {"target": body.target, "substitute": body.substitute, "starts_at": body.starts_at.isoformat(), "ends_at": body.ends_at.isoformat()}
        period = " ~ ".join(f"{t.astimezone(KST):%m-%d %H:%M}" for t in (body.starts_at, body.ends_at))
        req = create_and_submit_request(
            db, site_id=ctx.site_id, requester=ctx.user, doc_type="SCHEDULE_CHANGE", target_type="PLANNED_REPAIR", target_id=zone_id, zone_id=zone_id,
            title=f"{zone.name} 고장 수리 중: {body.target}"[:200], reason=f"수리 기간 {period}. 대신 둔 물건: {body.substitute}", draft_payload=payload,
        )
        db.commit()
        return {"status": "PENDING_APPROVAL", "approval_request_id": req.id, "message": "중요 구역이라 결재를 올렸습니다. 승인될 때까지는 계속 알립니다."}
    if is_important_zone(db, zone):
        raise HTTPException(status_code=422, detail="중요 구역과 중요한 물건이 있는 구역은 사용 중을 미리 입력할 수 없습니다. 알림이 온 뒤 건별로 처리하세요.")
    if body.ends_at <= body.starts_at or body.ends_at <= utcnow():
        raise HTTPException(status_code=422, detail="종료 시각은 시작 시각과 지금보다 뒤여야 합니다.")
    days = get_settings().repair_max_days
    if body.kind == "UNDER_REPAIR" and body.ends_at - body.starts_at > dt.timedelta(days=days):
        raise HTTPException(status_code=422, detail=f"고장 수리 중은 한 번에 최대 {days}일까지 입력할 수 있습니다.")
    if body.kind == "IN_USE" and body.ends_at - body.starts_at > dt.timedelta(hours=24):
        raise HTTPException(status_code=422, detail="사용 중은 한 번에 최대 24시간까지 입력할 수 있습니다. 며칠 걸리는 수리는 '고장 수리 중'으로 입력하세요.")
    use = PlannedUse(
        site_id=ctx.site_id, zone_id=zone_id, kind=body.kind, target=body.target, created_by=ctx.user.id,
        starts_at=body.starts_at.astimezone(dt.timezone.utc), ends_at=body.ends_at.astimezone(dt.timezone.utc),
    )
    db.add(use)
    db.flush()
    out = _planned_use_out(use)
    write_audit(db, site_id=ctx.site_id, actor_user_id=ctx.user.id, action="PLANNED_USE_ADDED", resource_type="ZONE", resource_id=zone_id, after_json=out)
    db.commit()
    return out


@router.delete("/zones/{zone_id}/planned-uses/{use_id}")
def cancel_planned_use(
    zone_id: str,
    use_id: str,
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    use = db.scalar(select(PlannedUse).where(PlannedUse.id == use_id, PlannedUse.zone_id == zone_id, PlannedUse.site_id == ctx.site_id))
    if not use:
        raise HTTPException(status_code=404, detail="입력한 사용 시간을 찾을 수 없습니다.")
    use.cancelled_at = use.cancelled_at or utcnow()
    write_audit(db, site_id=ctx.site_id, actor_user_id=ctx.user.id, action="PLANNED_USE_CANCELLED", resource_type="ZONE", resource_id=zone_id, after_json={"id": use.id})
    db.commit()
    return {"id": use.id, "cancelled": True}


# ---------------------------------------------------------------------------
# Objects & Click Segmentation (P0 / P1)
# ---------------------------------------------------------------------------
class ObjectMemoBody(BaseModel):
    memo: str


@router.patch("/objects/{object_id}/memo")
def update_object_memo(
    object_id: str,
    body: ObjectMemoBody,
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """NOTIFY_ONLY 메모 수정: 즉시 반영 + version 미증가 (Q32 충돌 방지)."""
    obj = db.scalar(select(ObjectProfile).where(ObjectProfile.id == object_id, ObjectProfile.site_id == ctx.site_id))
    if not obj:
        raise HTTPException(status_code=404, detail="객체를 찾을 수 없습니다.")
    before = {"memo": obj.memo, "version": obj.version}
    obj.memo = body.memo
    obj.memo_updated_at = utcnow()
    write_audit(db, site_id=ctx.site_id, actor_user_id=ctx.user.id, action="OBJECT_MEMO_UPDATE_NOTIFY_ONLY", resource_type="OBJECT_PROFILE", resource_id=obj.id, before_json=before, after_json={"memo": obj.memo, "version": obj.version})
    db.commit()
    return {"id": obj.id, "memo": obj.memo, "version": obj.version, "policy_mode": "NOTIFY_ONLY"}


class SegmentPreviewBody(BaseModel):
    asset_id: str  # 화면에 보인 사진
    point_x: float = Field(ge=0)
    point_y: float = Field(ge=0)


@router.post("/objects/segment-preview")
def segment_preview(
    body: SegmentPreviewBody,
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """사진에서 찍은 점의 물건 윤곽을 제안한다 (B8)."""
    asset = db.scalar(select(EvidenceAsset).where(EvidenceAsset.id == body.asset_id, EvidenceAsset.site_id == ctx.site_id, EvidenceAsset.deleted_at.is_(None)))
    image = get_storage_adapter().read_bytes(asset.storage_key, bucket=asset.bucket) if asset and asset.mime_type.startswith("image/") else None
    if not image:
        raise HTTPException(status_code=404, detail="사진이 지워졌습니다. 화면을 새로 고친 뒤 다시 찍으세요.")
    width, height = image_size(image)
    if body.point_x > width or body.point_y > height:
        raise HTTPException(status_code=422, detail="사진 밖을 찍었습니다.")
    try:
        seg = get_segmenter_adapter()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    poly = seg.segment_from_point(image, (body.point_x, body.point_y))
    if not poly:
        raise HTTPException(status_code=422, detail="물건의 윤곽을 찾지 못했습니다. 물건의 가운데를 다시 찍거나 직접 입력하세요.")
    is_mock = seg.model_id.startswith("mock")
    return {"model_id": seg.model_id, "polygon": poly, "is_mock": is_mock, "prompt_ko": "모의 윤곽입니다. 실제 사진을 분석한 결과가 아닙니다." if is_mock else "이 윤곽이 맞나요? 아니면 다른 곳을 다시 찍으세요."}


# ---------------------------------------------------------------------------
# Cameras & 4-Point Homography Calibration
# ---------------------------------------------------------------------------
@router.get("/cameras")
def list_cameras(ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    cams = list(db.scalars(select(Camera).where(Camera.site_id == ctx.site_id)).all())
    # 구역을 그리거나 거리를 잴 때 밑에 깔 사진. 평소 사진은 1시간 뒤 지우므로 남아 있는 것 중 가장 최근 것
    latest_photo = {
        c.id: db.scalar(
            select(EvidenceAsset.id)
            .join(Inspection, Inspection.raw_asset_id == EvidenceAsset.id)
            .where(Inspection.camera_id == c.id, Inspection.is_available.is_(True), EvidenceAsset.deleted_at.is_(None))
            .order_by(Inspection.captured_at.desc())
            .limit(1)
        )
        for c in cams
    }
    out = []
    for c in cams:
        cal = db.scalar(select(CameraCalibration).where(CameraCalibration.camera_id == c.id, CameraCalibration.is_active.is_(True)))
        health = db.scalar(select(DeviceHealth).where(DeviceHealth.camera_id == c.id).order_by(DeviceHealth.recorded_at.desc()))
        out.append(
            {
                "id": c.id,
                "name": c.name,
                "line_id": c.line_id,
                "input_type": c.input_type,
                "channel": c.channel,
                "ref_asset_id": c.ref_asset_id,
                "ref_extra_ids": c.ref_extra_ids_json or [],
                "photo_asset_id": latest_photo.get(c.id) or c.ref_asset_id,
                "moved_since": ensure_utc(c.moved_since).isoformat() if c.moved_notified_at else None,
                "is_active": c.is_active,
                "version": c.version,
                "calibration": {
                    "mode": cal.mode if cal else "NONE",
                    "image_points_json": cal.image_points_json if cal else None,
                    "world_size_cm_json": cal.world_size_cm_json if cal else None,
                    "reprojection_error_cm": cal.reprojection_error_cm if cal else None,
                    "homography_matrix_json": cal.homography_matrix_json if cal else None,
                    "version": cal.version if cal else 0,
                },
                "health": {
                    "status": health.status if health else "UNKNOWN",
                    "last_success_at": health.last_success_at.isoformat() if health and health.last_success_at else None,
                    "latency_ms": health.latency_ms if health else 0,
                    "clock_skew_ms": health.clock_skew_ms if health else 0,
                    "error_detail": health.error_detail if health else None,
                },
            }
        )
    return out


@router.get("/cameras/{camera_id}/health")
def get_camera_health(camera_id: str, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(DeviceHealth).where(DeviceHealth.camera_id == camera_id, DeviceHealth.site_id == ctx.site_id).order_by(DeviceHealth.recorded_at.desc()).limit(20)
    ).all()
    return [
        {
            "status": r.status,
            "last_success_at": r.last_success_at.isoformat() if r.last_success_at else None,
            "latency_ms": r.latency_ms,
            "clock_skew_ms": r.clock_skew_ms,
            "error_detail": r.error_detail,
            "recorded_at": r.recorded_at.isoformat(),
        }
        for r in rows
    ]


class CalibrationBody(BaseModel):
    image_points_json: list[list[float]]
    world_width_cm: float = Field(gt=0)
    world_height_cm: float = Field(gt=0)
    preview_only: bool = False
    reason: str = "바닥 거리 보정 변경"


@router.put("/cameras/{camera_id}/calibration")
def calibrate_camera(
    camera_id: str,
    body: CalibrationBody,
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cam = db.scalar(select(Camera).where(Camera.id == camera_id, Camera.site_id == ctx.site_id))
    if not cam:
        raise HTTPException(status_code=404, detail="카메라를 찾을 수 없습니다.")
    try:
        pts = [(float(p[0]), float(p[1])) for p in body.image_points_json]
        h_mat, err = compute_homography(pts, body.world_width_cm, body.world_height_cm)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if body.preview_only:
        return {"mode": "HOMOGRAPHY", "reprojection_error_cm": err, "homography_matrix": h_mat}

    req = create_and_submit_request(
        db,
        site_id=ctx.site_id,
        requester=ctx.user,
        doc_type="RULE_CALIB_CHANGE",
        target_type="CALIBRATION",
        target_id=cam.id,
        title=f"{cam.name} 바닥 거리 보정 변경",
        reason=body.reason,
        draft_payload={
            "image_points_json": body.image_points_json,
            "world_width_cm": body.world_width_cm,
            "world_height_cm": body.world_height_cm,
            "reprojection_error_cm": err,
        },
    )
    db.commit()
    return {"status": "PENDING_APPROVAL", "approval_request_id": req.id, "reprojection_error_cm": err}


# ---------------------------------------------------------------------------
# Custom Datasets (P2 — Q7 하드 가드: is_synthetic + test 차단!)
# ---------------------------------------------------------------------------
MAX_DATASET_PHOTOS = 20  # 웹 서버의 한 요청 상한(200MB)과 사진마다 도는 사람 확인 시간을 생각한 값


class CustomDatasetCreateBody(BaseModel):
    name: str
    version: str = "v1"
    object_profile_id: str | None = None


class CustomSampleBody(BaseModel):
    split: str
    is_synthetic: bool = False
    asset_id: str | None = None
    annotation_json: dict[str, Any] = Field(default_factory=dict)


class RetrainPoolBody(BaseModel):
    name: str = "retrain_pool_false_positives"
    version: str = "v1.1"
    limit: int = Field(default=200, ge=1, le=2000)


@router.get("/custom-datasets")
def list_custom_datasets(ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    ds_list = list(db.scalars(select(CustomDataset).where(CustomDataset.site_id == ctx.site_id)).all())
    out = []
    for ds in ds_list:
        samples = list(db.scalars(select(CustomDatasetSample).where(CustomDatasetSample.dataset_id == ds.id)).all())
        counts = {"train": 0, "val": 0, "test": 0}
        for s in samples:
            counts[s.split] = counts.get(s.split, 0) + 1
        out.append({"id": ds.id, "name": ds.name, "version": ds.version, "counts": counts})
    return out


@router.post("/custom-datasets")
def create_custom_dataset(
    body: CustomDatasetCreateBody,
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ds = CustomDataset(site_id=ctx.site_id, name=body.name, version=body.version, object_profile_id=body.object_profile_id)
    db.add(ds)
    db.commit()
    return {"id": ds.id, "name": ds.name, "version": ds.version}


@router.post("/custom-datasets/{dataset_id}/samples")
def add_custom_sample(
    dataset_id: str,
    body: CustomSampleBody,
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ds = db.scalar(select(CustomDataset).where(CustomDataset.id == dataset_id, CustomDataset.site_id == ctx.site_id))
    if not ds:
        raise HTTPException(status_code=404, detail="데이터셋을 찾을 수 없습니다.")
    split = body.split.strip().lower()
    if split not in ("train", "val", "test"):
        raise HTTPException(status_code=422, detail="split은 train / val / test 중 하나여야 합니다.")
    if body.is_synthetic and split == "test":
        raise HTTPException(status_code=422, detail="Q7 위반: 합성 데이터(is_synthetic=true)는 test 평가셋에 등록할 수 없습니다.")
    asset_id: str | None = None
    if body.asset_id:
        asset = db.scalar(
            select(EvidenceAsset).where(EvidenceAsset.id == body.asset_id, EvidenceAsset.site_id == ctx.site_id)
        )
        if not asset:
            raise HTTPException(status_code=404, detail="연결할 증빙 이미지(asset_id)를 찾을 수 없습니다.")
        asset_id = asset.id
    sample = CustomDatasetSample(
        site_id=ctx.site_id,
        dataset_id=ds.id,
        split=split,
        asset_id=asset_id,
        is_synthetic=body.is_synthetic,
        annotation_json=body.annotation_json,
    )
    db.add(sample)
    db.commit()
    return {"id": sample.id, "split": sample.split, "is_synthetic": sample.is_synthetic, "asset_id": sample.asset_id}


@router.post("/custom-datasets/{dataset_id}/photos")
def upload_custom_photos(
    dataset_id: str,
    files: list[UploadFile] = File(...),
    split: Literal["train", "val", "test"] = Form(...),
    label: str = Form(..., min_length=1, max_length=80),
    is_synthetic: bool = Form(default=False),
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """학습 사진 여러 장을 올린다 (F-13). 쓸 수 없는 사진은 빼고 이유를 알려 준다. 기한 없이 두므로 사람이 있는 사진은 받지 않는다."""
    ds = db.scalar(select(CustomDataset).where(CustomDataset.id == dataset_id, CustomDataset.site_id == ctx.site_id))
    if not ds:
        raise HTTPException(status_code=404, detail="데이터셋을 찾을 수 없습니다.")
    if is_synthetic and split == "test":
        raise HTTPException(status_code=422, detail="합성 사진은 평가용(test)에 넣을 수 없습니다.")
    if len(files) > MAX_DATASET_PHOTOS:
        raise HTTPException(status_code=422, detail=f"한 번에 {MAX_DATASET_PHOTOS}장까지 올릴 수 있습니다.")
    saved, skipped = 0, []
    for file in files:
        try:
            data, ext, mime = read_photo(file)
            problem = _already_in_dataset(db, ctx.site_id, data) or person_problem(data)
        except HTTPException as exc:
            problem = str(exc.detail)
        if problem:
            skipped.append({"name": file.filename, "reason": problem})
            continue
        asset = save_asset(db, site_id=ctx.site_id, kind="CUSTOM_SAMPLE", data=data, ext=ext, mime_type=mime)
        db.add(CustomDatasetSample(site_id=ctx.site_id, dataset_id=ds.id, split=split, asset_id=asset.id, is_synthetic=is_synthetic, annotation_json={"label": label}))
        db.flush()
        saved += 1
    if saved:
        write_audit(db, site_id=ctx.site_id, actor_user_id=ctx.user.id, action="DATASET_PHOTOS_ADDED", resource_type="CUSTOM_DATASET", resource_id=ds.id, after_json={"split": split, "label": label, "is_synthetic": is_synthetic, "count": saved})
    db.commit()
    return {"dataset_id": ds.id, "saved": saved, "skipped": skipped}


def _already_in_dataset(db: Session, site_id: str, data: bytes) -> str | None:
    """같은 사진이 학습용과 평가용에 함께 들어가면 평가 점수를 믿을 수 없다."""
    found = db.scalar(
        select(CustomDatasetSample.split)
        .join(EvidenceAsset, EvidenceAsset.id == CustomDatasetSample.asset_id)
        .where(CustomDatasetSample.site_id == site_id, EvidenceAsset.sha256_hash == hashlib.sha256(data).hexdigest())
        .limit(1)
    )
    return f"이미 {found}에 있는 사진입니다." if found else None


@router.get("/custom-datasets/{dataset_id}/export")
def export_custom_dataset(
    dataset_id: str,
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """YOLO/재학습 파이프라인 입력용 데이터셋 매니페스트 내보내기 (Q7 검증 포함)."""
    ds = db.scalar(select(CustomDataset).where(CustomDataset.id == dataset_id, CustomDataset.site_id == ctx.site_id))
    if not ds:
        raise HTTPException(status_code=404, detail="데이터셋을 찾을 수 없습니다.")
    samples = list(db.scalars(select(CustomDatasetSample).where(CustomDatasetSample.dataset_id == ds.id)).all())
    for s in samples:
        if s.is_synthetic and s.split == "test":
            raise HTTPException(status_code=422, detail="Q7 위반: 합성 데이터가 test 분할에 존재해 내보낼 수 없습니다.")
    return {
        "schema_version": "1.2",
        "dataset_id": ds.id,
        "name": ds.name,
        "version": ds.version,
        "total": len(samples),
        "samples": [
            {
                "id": s.id,
                "split": s.split,
                "is_synthetic": s.is_synthetic,
                "asset_id": s.asset_id,
                "annotation_json": s.annotation_json,
            }
            for s in samples
        ],
    }


@router.post("/custom-datasets/from-false-positives")
def create_retrain_pool_from_false_positives(
    body: RetrainPoolBody,
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """F-15 최종 승인된 FALSE_POSITIVE 결재 건만 train 전용 retrain_pool 데이터셋으로 추출한다."""
    approved_fp = list(
        db.scalars(
            select(ApprovalRequest)
            .where(
                ApprovalRequest.site_id == ctx.site_id,
                ApprovalRequest.doc_type == "FALSE_POSITIVE",
                ApprovalRequest.status == "APPROVED",
            )
            .limit(body.limit)
        ).all()
    )
    ds = CustomDataset(site_id=ctx.site_id, name=body.name, version=body.version)
    db.add(ds)
    db.flush()
    added = 0
    for req in approved_fp:
        payload = req.draft_payload_json or {}
        asset_id = payload.get("evidence_asset_id")
        if asset_id:
            exists = db.scalar(
                select(EvidenceAsset.id).where(EvidenceAsset.id == asset_id, EvidenceAsset.site_id == ctx.site_id)
            )
            if not exists:
                asset_id = None
        db.add(
            CustomDatasetSample(
                site_id=ctx.site_id,
                dataset_id=ds.id,
                split="train",
                asset_id=asset_id,
                is_synthetic=False,
                annotation_json={
                    "source": "hard_negative_fp",
                    "approval_request_id": req.id,
                    "event_id": req.target_id,
                    "reason": req.reason,
                },
            )
        )
        added += 1
    write_audit(
        db,
        site_id=ctx.site_id,
        actor_user_id=ctx.user.id,
        action="DATASET_RETRAIN_POOL_CREATED",
        resource_type="CUSTOM_DATASET",
        resource_id=ds.id,
        after_json={"version": ds.version, "added_false_positives": added},
    )
    db.commit()
    return {"dataset_id": ds.id, "name": ds.name, "version": ds.version, "added_count": added, "split": "train"}


@router.get("/zones/validate-polygon")
def check_polygon_info() -> dict[str, Any]:
    return {"rule": "최소 3꼭짓점, 중복 꼭짓점·자기교차 금지, 카메라 프레임 경계 내 좌표 권장"}


class PolygonValidateBody(BaseModel):
    polygon_json: list[list[float]]
    image_width: int = Field(default=1280, gt=0)
    image_height: int = Field(default=720, gt=0)


@router.post("/zones/validate-polygon")
def validate_polygon_endpoint(
    body: PolygonValidateBody,
    _ctx: AuthContext = Depends(get_current_user),
) -> dict[str, Any]:
    errors: list[str] = []
    area_px2 = 0.0
    bbox: dict[str, float] | None = None
    out_of_bounds: list[int] = []
    try:
        pts = validate_polygon(body.polygon_json)
        area_px2 = round(polygon_area(pts), 2)
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        bbox = {"x1": round(min(xs), 2), "y1": round(min(ys), 2), "x2": round(max(xs), 2), "y2": round(max(ys), 2)}
        for idx, (px, py) in enumerate(pts):
            if not (0.0 <= px <= body.image_width and 0.0 <= py <= body.image_height):
                out_of_bounds.append(idx)
        if area_px2 < 10.0:
            errors.append("다각형 면적이 너무 작습니다 (최소 10px² 이상 권장).")
    except ValueError as exc:
        errors.append(str(exc))
    if out_of_bounds:
        errors.append(
            f"카메라 프레임({body.image_width}x{body.image_height}) 범위를 벗어난 꼭짓점 인덱스: {out_of_bounds}"
        )
    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "vertex_count": len(body.polygon_json),
        "area_px2": area_px2,
        "bbox": bbox,
        "out_of_bounds_indices": out_of_bounds,
    }
