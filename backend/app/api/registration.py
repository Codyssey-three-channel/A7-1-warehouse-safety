"""등록과 변경: 사용자, 카메라, 구역, 물체, 규칙, 기준 사진, 담당자, 운영 시간 (통합 명세 A13·A14·B5·B7·C2·C3).

사업장과 사용자 등록만 바로 반영한다. 나머지는 모두 결재를 올리고 승인되면 approval_service가 반영한다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import MANAGERS, AuthContext, covers_zone, require_roles
from app.core.database import get_db
from app.core.security import hash_password
from app.models import ApprovalTemplate, Camera, EvidenceAsset, Inspection, NotificationPolicy, ObjectProfile, Site, User, UserRole, Zone, ZoneRule
from app.services.adapters import get_storage_adapter
from app.services.approval_service import create_and_submit_request, write_audit
from app.services.change_gate import is_usable_photo
from app.services.geometry import UNKNOWN_OBJECT
from app.services.glossary import OBJECT_NAMES, class_of
from app.services.inspection_service import LEVEL_LABELS, save_asset
from app.services.photos import person_problem
from app.services.registered_look import MAX_LOOKS, MIN_FEATURES, LookUnavailable, cut_out, feature_count
from app.services.sites import create_site

router = APIRouter()

Role = Literal["SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER", "ZONE_ASSIGNEE", "VIEWER"]
managers = require_roles(*MANAGERS)
managers_or_assignee = require_roles(*MANAGERS, "ZONE_ASSIGNEE")


# ---------------------------------------------------------------------------
# 사업장 (C3)
# ---------------------------------------------------------------------------
class SiteCreateBody(BaseModel):
    site_name: str = Field(min_length=1, max_length=120, pattern=r"\S")
    admin_email: str = Field(min_length=3, max_length=160, pattern=r"^[^@\s,]+@[^@\s,]+$")
    admin_name: str = Field(min_length=1, max_length=80, pattern=r"\S")
    admin_password: str = Field(min_length=12, max_length=128)


@router.post("/sites", status_code=201)
def add_site(body: SiteCreateBody, ctx: AuthContext = Depends(require_roles("SITE_ADMIN")), db: Session = Depends(get_db)) -> dict[str, Any]:
    """새 사업장과 그곳의 첫 관리자를 만든다. 만든 사람도 새 사업장의 자료는 볼 수 없다."""
    site, admin = create_site(db, name=body.site_name, admin_email=body.admin_email, admin_name=body.admin_name, admin_password=body.admin_password)
    out = {"site_id": site.id, "site_name": site.name, "admin_email": admin.email}
    write_audit(db, site_id=ctx.site_id, actor_user_id=ctx.user.id, action="SITE_CREATED", resource_type="SITE", resource_id=site.id, after_json=out)
    write_audit(db, site_id=site.id, actor_user_id=None, action="SITE_CREATED", resource_type="SITE", resource_id=site.id, after_json=out)
    db.commit()
    return out


class DisposalManagerBody(BaseModel):
    user_id: str


@router.put("/sites/disposal-manager")
def set_disposal_manager(body: DisposalManagerBody, ctx: AuthContext = Depends(require_roles("SITE_ADMIN")), db: Session = Depends(get_db)) -> dict[str, Any]:
    """사진 파기 담당자를 정한다. 관리자 한 사람이다 (B3)."""
    user = db.scalar(select(User).where(User.id == body.user_id, User.site_id == ctx.site_id, User.is_active.is_(True)))
    if user is None or "SITE_ADMIN" not in _roles_of(db, user.id):
        raise HTTPException(status_code=422, detail="사용 중인 관리자 계정만 파기 담당자가 될 수 있습니다.")
    site = db.get(Site, ctx.site_id)
    before = (site.settings_json or {}).get("disposal_manager_id")
    site.settings_json = {**(site.settings_json or {}), "disposal_manager_id": user.id}
    write_audit(db, site_id=site.id, actor_user_id=ctx.user.id, action="DISPOSAL_MANAGER_SET", resource_type="SITE", resource_id=site.id, before_json={"disposal_manager_id": before}, after_json={"disposal_manager_id": user.id})
    db.commit()
    return {"disposal_manager_id": user.id}


# ---------------------------------------------------------------------------
# 사용자 (결재 없이 바로 반영하고 감사 기록을 남긴다)
# ---------------------------------------------------------------------------
class UserCreateBody(BaseModel):
    email: str = Field(min_length=3, max_length=160, pattern=r"^[^@\s,]+@[^@\s,]+$")
    name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=12, max_length=128)
    roles: list[Role] = Field(min_length=1)


class UserUpdateBody(BaseModel):
    is_active: bool | None = None
    roles: list[Role] | None = Field(default=None, min_length=1)
    password: str | None = Field(default=None, min_length=12, max_length=128)


def _roles_of(db: Session, user_id: str) -> list[str]:
    return sorted(db.scalars(select(UserRole.role_code).where(UserRole.user_id == user_id)))


@router.post("/users", status_code=201)
def create_user(body: UserCreateBody, ctx: AuthContext = Depends(require_roles("SITE_ADMIN")), db: Session = Depends(get_db)) -> dict[str, Any]:
    email = body.email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):  # 로그인이 이메일만으로 사람을 찾는다
        raise HTTPException(status_code=409, detail="이미 등록된 이메일입니다.")
    user = User(site_id=ctx.site_id, email=email, name=body.name.strip(), password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    roles = sorted(set(body.roles))
    db.add_all(UserRole(user_id=user.id, role_code=r) for r in roles)
    out = {"id": user.id, "email": email, "name": user.name, "roles": roles, "is_active": True}
    write_audit(db, site_id=ctx.site_id, actor_user_id=ctx.user.id, action="USER_CREATED", resource_type="USER", resource_id=user.id, after_json=out)
    db.commit()
    return out


@router.patch("/users/{user_id}")
def update_user(user_id: str, body: UserUpdateBody, ctx: AuthContext = Depends(require_roles("SITE_ADMIN")), db: Session = Depends(get_db)) -> dict[str, Any]:
    user = db.scalar(select(User).where(User.id == user_id, User.site_id == ctx.site_id))
    if not user:
        raise HTTPException(status_code=404, detail="사용자를 찾을 수 없습니다.")
    if user.id == ctx.user.id and (body.is_active is False or (body.roles and "SITE_ADMIN" not in body.roles)):
        raise HTTPException(status_code=422, detail="자기 자신을 정지하거나 관리자 역할을 뺄 수 없습니다.")
    before = {"is_active": user.is_active, "roles": _roles_of(db, user.id)}
    if body.is_active is not None:
        user.is_active = body.is_active
    if body.password:
        user.password_hash, user.failed_login_count, user.locked_until = hash_password(body.password), 0, None
    if body.roles:
        for row in db.scalars(select(UserRole).where(UserRole.user_id == user.id)):
            db.delete(row)
        db.flush()
        db.add_all(UserRole(user_id=user.id, role_code=r) for r in set(body.roles))
        db.flush()
    after = {"is_active": user.is_active, "roles": _roles_of(db, user.id), "password_changed": bool(body.password)}
    write_audit(db, site_id=ctx.site_id, actor_user_id=ctx.user.id, action="USER_UPDATED", resource_type="USER", resource_id=user.id, before_json=before, after_json=after)
    db.commit()
    return {"id": user.id, **after}


# ---------------------------------------------------------------------------
# 결재를 올리는 등록·변경
# ---------------------------------------------------------------------------
def _submit(db: Session, ctx: AuthContext, doc_type: str, target_type: str, target_id: str | None, title: str, payload: dict[str, Any], reason: str, zone_id: str | None = None) -> dict[str, Any]:
    if not payload:
        raise HTTPException(status_code=422, detail="바꿀 값이 없습니다.")
    req = create_and_submit_request(
        db, site_id=ctx.site_id, requester=ctx.user, doc_type=doc_type, target_type=target_type, target_id=target_id,
        title=title[:200], reason=reason, draft_payload=payload, zone_id=zone_id, importance=payload.get("importance"),
    )
    db.commit()
    return {"status": "PENDING_APPROVAL", "approval_request_id": req.id}


def _get(db: Session, ctx: AuthContext, model: Any, row_id: str, label: str) -> Any:
    row = db.scalar(select(model).where(model.id == row_id, model.site_id == ctx.site_id))
    if row is None:
        raise HTTPException(status_code=404, detail=f"{label}을(를) 찾을 수 없습니다.")
    return row


def _zone_for(db: Session, ctx: AuthContext, zone_id: str) -> Zone:
    """구역 담당자는 자기가 맡은 구역만 바꿀 수 있다 (A13)."""
    zone = _get(db, ctx, Zone, zone_id, "구역")
    if not covers_zone(db, ctx, zone_id):
        raise HTTPException(status_code=403, detail="담당하는 구역만 바꿀 수 있습니다.")
    return zone


class CameraCreateBody(BaseModel):
    facility_name: str = Field(min_length=1, max_length=120)
    line_name: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=120)
    input_type: Literal["UPLOAD", "VIDEO", "NVR"] = "NVR"
    channel: str | None = Field(default=None, max_length=32)
    reason: str = "카메라 등록"


@router.post("/cameras", status_code=201)
def request_camera(body: CameraCreateBody, ctx: AuthContext = Depends(managers), db: Session = Depends(get_db)) -> dict[str, Any]:
    if db.scalar(select(Camera.id).where(Camera.site_id == ctx.site_id, Camera.name == body.name)):
        raise HTTPException(status_code=409, detail="같은 이름의 카메라가 있습니다.")
    return _submit(db, ctx, "CAMERA_CHANGE", "CAMERA", None, f"카메라 등록: {body.name}", body.model_dump(exclude={"reason"}), body.reason)


MAX_OTHER_LIGHTS = 4  # 첫 기준 사진 말고 더 둘 수 있는 수


@router.post("/cameras/{camera_id}/reference-photo", status_code=201)
def request_reference_photo(
    camera_id: str, other_light: bool = False, ctx: AuthContext = Depends(managers), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """최근 점검 사진을 기준 사진으로 올린다. 오래 남는 사진이라 사람이 찍힌 것은 쓰지 않는다.

    other_light면 지금 기준 사진을 그대로 두고, 밤이나 역광처럼 빛이 다를 때의 사진으로 더한다. 기준 사진을 바꾸면 더한 사진은 모두 뺀다.
    """
    cam = _get(db, ctx, Camera, camera_id, "카메라")
    extra = cam.ref_extra_ids_json or []
    if other_light and not cam.ref_asset_id:
        raise HTTPException(status_code=409, detail="기준 사진을 먼저 정하세요.")
    if other_light and len(extra) >= MAX_OTHER_LIGHTS:
        raise HTTPException(status_code=409, detail=f"빛이 다른 기준 사진은 {MAX_OTHER_LIGHTS}장까지 둘 수 있습니다. 기준 사진을 바꾸면 모두 빠집니다.")
    raw = db.scalar(
        select(EvidenceAsset)
        .join(Inspection, Inspection.raw_asset_id == EvidenceAsset.id)
        .where(Inspection.camera_id == cam.id, Inspection.is_available.is_(True), EvidenceAsset.deleted_at.is_(None))
        .order_by(Inspection.captured_at.desc())
        .limit(1)
    )
    data = get_storage_adapter().read_bytes(raw.storage_key, bucket=raw.bucket) if raw else None
    if not data:
        raise HTTPException(status_code=409, detail="최근 점검 사진이 없습니다. 먼저 이 카메라의 사진을 점검하세요.")
    if problem := person_problem(data):
        raise HTTPException(status_code=409, detail=f"최근 점검 사진을 쓸 수 없습니다. {problem}")
    if other_light and not is_usable_photo(data):
        raise HTTPException(status_code=409, detail="최근 점검 사진이 너무 어둡거나 하얗게 날아가 기준 사진으로 쓸 수 없습니다.")
    ref = save_asset(db, site_id=ctx.site_id, kind="REF", data=data, mime_type=raw.mime_type)
    what = "빛이 다른 기준 사진 추가" if other_light else "기준 사진 변경"
    changes = {"ref_extra_ids_json": [*extra, ref.id]} if other_light else {"ref_asset_id": ref.id, **({"ref_extra_ids_json": []} if extra else {})}
    return {**_submit(db, ctx, "CAMERA_CHANGE", "CAMERA", cam.id, f"{cam.name} {what}", changes, what), "asset_id": ref.id}


Points = list[tuple[float, float]]


class ZoneCreateBody(BaseModel):
    camera_id: str
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    polygon_json: Points = Field(min_length=4, max_length=4)
    is_priority_safety: bool = False
    rule_type: Literal["KEEP_IN", "KEEP_OUT"]
    target_classes: list[str] = Field(min_length=1)
    safety_margin_cm: float = Field(ge=0, le=1000)
    assignee_user_id: str
    reason: str = "구역 등록"


@router.post("/zones", status_code=201)
def request_zone(body: ZoneCreateBody, ctx: AuthContext = Depends(managers), db: Session = Depends(get_db)) -> dict[str, Any]:
    cam = _get(db, ctx, Camera, body.camera_id, "카메라")
    _get(db, ctx, User, body.assignee_user_id, "담당자")
    if db.scalar(select(Zone.id).where(Zone.site_id == ctx.site_id, Zone.name == body.name)):
        raise HTTPException(status_code=409, detail="같은 이름의 구역이 있습니다.")
    payload = body.model_dump(mode="json", exclude={"reason", "rule_type", "target_classes", "safety_margin_cm"})
    payload["rule"] = {"rule_type": body.rule_type, "target_classes_json": [c.strip().lower() for c in body.target_classes], "safety_margin_cm": body.safety_margin_cm}
    return _submit(db, ctx, "SECTOR_CHANGE", "ZONE", None, f"구역 등록: {body.name} ({cam.name})", payload, body.reason)


class ZoneUpdateBody(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    polygon_json: Points | None = Field(default=None, min_length=4, max_length=4)
    is_priority_safety: bool | None = None
    is_active: bool | None = None
    reason: str = "구역 변경"


@router.patch("/zones/{zone_id}")
def request_zone_change(zone_id: str, body: ZoneUpdateBody, ctx: AuthContext = Depends(managers_or_assignee), db: Session = Depends(get_db)) -> dict[str, Any]:
    zone = _zone_for(db, ctx, zone_id)
    changes = body.model_dump(mode="json", exclude_none=True, exclude={"reason"})
    if set(changes) - {"is_priority_safety"} and not set(ctx.roles) & set(MANAGERS):
        raise HTTPException(status_code=403, detail="구역 담당자는 중요도만 바꿀 수 있습니다.")
    return _submit(db, ctx, "SECTOR_CHANGE", "ZONE", zone.id, f"{zone.name} 구역 변경", changes, body.reason, zone.id)


class AssignmentRow(BaseModel):
    user_id: str
    role: Literal["PRIMARY", "BACKUP", "CC"]


class AssignmentsBody(BaseModel):
    assignments: list[AssignmentRow]
    reason: str = "담당자 변경"

    @model_validator(mode="after")
    def _one_primary(self) -> AssignmentsBody:
        if sum(a.role == "PRIMARY" for a in self.assignments) != 1:
            raise ValueError("주 담당자는 한 명이어야 합니다.")
        if len({a.user_id for a in self.assignments}) != len(self.assignments):
            raise ValueError("같은 사람을 두 번 넣을 수 없습니다.")
        return self


@router.put("/zones/{zone_id}/assignments")
def request_assignments(zone_id: str, body: AssignmentsBody, ctx: AuthContext = Depends(managers), db: Session = Depends(get_db)) -> dict[str, Any]:
    zone = _get(db, ctx, Zone, zone_id, "구역")
    return _submit(db, ctx, "ASSIGNMENT_CHANGE", "ASSIGNMENT", zone.id, f"{zone.name} 담당자 변경", body.model_dump(exclude={"reason"}), body.reason, zone.id)


class ScheduleRow(BaseModel):
    day_of_week: int = Field(ge=0, le=6, description="0=월요일")
    start_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")

    @model_validator(mode="after")
    def _start_before_end(self) -> ScheduleRow:
        if self.start_time >= self.end_time:
            raise ValueError("끝나는 시간은 시작 시간보다 뒤여야 합니다.")
        return self


class SchedulesBody(BaseModel):
    schedules: list[ScheduleRow] = Field(min_length=1)
    reason: str = "운영 시간 변경"


@router.put("/zones/{zone_id}/schedules")
def request_schedules(zone_id: str, body: SchedulesBody, ctx: AuthContext = Depends(managers), db: Session = Depends(get_db)) -> dict[str, Any]:
    zone = _get(db, ctx, Zone, zone_id, "구역")
    return _submit(db, ctx, "SCHEDULE_CHANGE", "SCHEDULE", zone.id, f"{zone.name} 운영 시간 변경", body.model_dump(exclude={"reason"}), body.reason, zone.id)


class ZoneRuleUpdateBody(BaseModel):
    safety_margin_cm: float | None = Field(default=None, ge=0, le=1000)
    boundary_tolerance_cm: float | None = Field(default=None, ge=0)
    check_interval_sec: int | None = Field(default=None, ge=1)
    violation_alert_sec: int | None = Field(default=None, ge=0)
    sustained_alert_sec: int | None = Field(default=None, ge=0)
    cooldown_sec: int | None = Field(default=None, ge=0)
    check_other_items: bool | None = None
    allow_auto_resolve: bool | None = None
    is_active: bool | None = None
    reason: str = "규칙 변경 결재 상신"


@router.patch("/zones/{zone_id}/rules/{rule_id}")
def request_rule_change(zone_id: str, rule_id: str, body: ZoneRuleUpdateBody, ctx: AuthContext = Depends(managers), db: Session = Depends(get_db)) -> dict[str, Any]:
    rule = db.scalar(select(ZoneRule).where(ZoneRule.id == rule_id, ZoneRule.zone_id == zone_id, ZoneRule.site_id == ctx.site_id))
    if not rule:
        raise HTTPException(status_code=404, detail="규칙을 찾을 수 없습니다.")
    changes = body.model_dump(exclude_none=True, exclude={"reason"})
    out = _submit(db, ctx, "RULE_CALIB_CHANGE", "ZONE_RULE", rule.id, f"{rule.name} 규칙 변경 요청", changes, body.reason, zone_id)
    return {**out, "message": "승인 전까지 기존 ACTIVE 규칙이 유지됩니다."}


# ---------------------------------------------------------------------------
# 알림 정책과 결재선 (A7, B9, F-15)
# ---------------------------------------------------------------------------
class PolicyUpdateBody(BaseModel):
    channels_json: list[Literal["SSE", "SLACK", "SMTP"]] | None = None
    remind_interval_sec: int | None = None
    escalate_after_sec: int | None = None
    escalation_target_role: Role | None = None
    reason: str = "알림 정책 변경"


@router.patch("/notification-policies/{policy_id}")
def request_policy_change(policy_id: str, body: PolicyUpdateBody, ctx: AuthContext = Depends(managers), db: Session = Depends(get_db)) -> dict[str, Any]:
    policy = _get(db, ctx, NotificationPolicy, policy_id, "알림 정책")
    level = LEVEL_LABELS.get(policy.alert_level, policy.alert_level)
    return _submit(db, ctx, "POLICY_CHANGE", "NOTIFICATION_POLICY", policy.id, f"'{level}' 알림 정책 변경", body.model_dump(exclude_none=True, exclude={"reason"}), body.reason)


class TemplateStepBody(BaseModel):
    step_type: Literal["REVIEW", "AGREE", "FINAL_APPROVE", "CC"]
    assignee_ref: Role
    due_hours: int = Field(ge=1, le=720)
    escalate_to_ref: Role | None = None


class TemplateUpdateBody(BaseModel):
    steps: list[TemplateStepBody]
    reason: str = "결재선 변경"


@router.put("/approval-templates/{template_id}")
def request_template_change(template_id: str, body: TemplateUpdateBody, ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER")), db: Session = Depends(get_db)) -> dict[str, Any]:
    """결재선을 바꾸는 것도 결재를 받는다. 승인된 뒤에 올리는 문서부터 새 결재선을 쓴다."""
    template = _get(db, ctx, ApprovalTemplate, template_id, "결재선")
    return _submit(db, ctx, "POLICY_CHANGE", "APPROVAL_TEMPLATE", template.id, f"결재선 변경: {template.name}", body.model_dump(exclude={"reason"}), body.reason)


class ObjectFields(BaseModel):
    importance: Literal["HIGH", "NORMAL"] = "NORMAL"
    expected_qty: int | None = Field(default=None, ge=1, description="있어야 하는 최소 수량")
    max_qty: int | None = Field(default=None, ge=1, description="비우면 상한 없음")
    is_hazardous: bool = False
    safety_margin_cm: float | None = Field(default=None, ge=0, le=1000, description="비우면 규칙의 값")
    allowed_absence_sec: int | None = Field(default=None, ge=60)


class ObjectCreateBody(ObjectFields):
    label: str = Field(min_length=1, max_length=120)
    model_class_name: str = Field(default="cardboard_box", min_length=1, max_length=64)  # 목록에 없는 물건은 직접 정한 이름
    photo_asset_id: str | None = Field(default=None, description="윤곽을 딴 사진. 넣으면 윤곽 안쪽을 등록한 모습으로 저장한다 (B10)")
    geometry_json: dict[str, Any] = Field(default_factory=dict)
    seg_mask_json: list[list[float]] | None = None
    registration_mode: str = "MANUAL"
    reason: str = "신규 물체 등록 요청"


@router.post("/zones/{zone_id}/objects")
def register_object_approval(zone_id: str, body: ObjectCreateBody, ctx: AuthContext = Depends(managers_or_assignee), db: Session = Depends(get_db)) -> dict[str, Any]:
    zone = _zone_for(db, ctx, zone_id)
    payload = {**body.model_dump(exclude={"reason", "photo_asset_id"}), "zone_id": zone_id}
    payload["model_class_name"] = _class_name(body.model_class_name, has_look=bool(body.photo_asset_id))
    note = None
    if body.photo_asset_id:
        look_id, note = _save_look(db, ctx, body.photo_asset_id, body.seg_mask_json)
        payload["looks_json"] = [look_id]
    return {**_submit(db, ctx, "OBJECT_CHANGE", "OBJECT_PROFILE", None, f"{zone.name} 물체 등록: {body.label}", payload, body.reason, zone_id), "look_note": note}


def _class_name(name: str, *, has_look: bool) -> str:
    """모델이 배운 종류가 아니면 직접 정한 이름이다. 그런 물건은 등록한 모습으로만 찾는다."""
    name = " ".join(name.split()).lower()
    if name in OBJECT_NAMES:
        return name
    if same := class_of(name):  # "소화기"라고 직접 적으면 모델이 배운 소화기로 등록한다
        return same
    if not name or set(name) & set(",%") or name == UNKNOWN_OBJECT:
        raise HTTPException(status_code=422, detail="물건 이름에는 쉼표와 %를 쓸 수 없습니다.")
    if not has_look:
        raise HTTPException(status_code=422, detail="목록에 없는 물건은 사진에서 골라 윤곽과 함께 등록해야 찾을 수 있습니다.")
    return name


def _save_look(db: Session, ctx: AuthContext, photo_asset_id: str, polygon: list[list[float]] | None) -> tuple[str, str | None]:
    """윤곽 안쪽을 잘라 저장한다. 점검 사진은 곧 지우므로 결재를 올릴 때 저장한다. (사진 번호, 알릴 말)"""
    photo = db.scalar(select(EvidenceAsset).where(EvidenceAsset.id == photo_asset_id, EvidenceAsset.site_id == ctx.site_id, EvidenceAsset.deleted_at.is_(None)))
    data = get_storage_adapter().read_bytes(photo.storage_key, bucket=photo.bucket) if photo and photo.mime_type.startswith("image/") else None
    if not data:
        raise HTTPException(status_code=409, detail="사진이 지워졌습니다. 화면을 새로 고친 뒤 물건을 다시 고르세요.")
    if not polygon:
        raise HTTPException(status_code=422, detail="사진에서 물건의 윤곽을 먼저 정하세요.")
    try:
        look = cut_out(data, polygon)
    except (ValueError, TypeError, IndexError) as exc:
        raise HTTPException(status_code=422, detail=f"윤곽을 쓸 수 없습니다: {exc}") from exc
    if problem := person_problem(look):
        raise HTTPException(status_code=409, detail=f"이 모습은 저장할 수 없습니다. {problem}")
    try:
        few = feature_count(look) < MIN_FEATURES
    except LookUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    note = "무늬나 글자가 적어 이 모습으로는 찾기 어려울 수 있습니다. 무늬가 잘 보이는 면을 크게 찍어 다시 등록해 보세요." if few else None
    return save_asset(db, site_id=ctx.site_id, kind="OBJECT_LOOK", data=look).id, note


class ObjectUpdateBody(ObjectFields):
    is_active: bool = True
    photo_asset_id: str | None = Field(default=None, description="모습(다른 면)을 하나 더할 때 윤곽을 딴 사진")
    look_polygon: list[list[float]] | None = Field(default=None, description="더할 모습의 윤곽")
    remove_look: str | None = Field(default=None, description="지울 모습의 사진 번호")
    reason: str = "물체 변경"


@router.patch("/objects/{object_id}")
def request_object_change(object_id: str, body: ObjectUpdateBody, ctx: AuthContext = Depends(managers_or_assignee), db: Session = Depends(get_db)) -> dict[str, Any]:
    """보낸 값만 바꾼다. 수량과 안전 거리는 null을 보내면 지운다."""
    obj = _get(db, ctx, ObjectProfile, object_id, "물체")
    _zone_for(db, ctx, obj.zone_id)
    changes = body.model_dump(exclude_unset=True, exclude={"reason", "photo_asset_id", "look_polygon", "remove_look"})
    looks, note = list(obj.looks_json or []), None
    if body.remove_look:
        if body.remove_look not in looks:
            raise HTTPException(status_code=404, detail="지울 모습을 찾을 수 없습니다.")
        looks.remove(body.remove_look)
    if body.photo_asset_id:
        if len(looks) >= MAX_LOOKS:
            raise HTTPException(status_code=422, detail=f"한 물건에는 모습을 {MAX_LOOKS}개까지 등록할 수 있습니다. 하나를 지우고 더하세요.")
        look_id, note = _save_look(db, ctx, body.photo_asset_id, body.look_polygon)
        looks.append(look_id)
    if body.remove_look or body.photo_asset_id:
        changes["looks_json"] = looks
    return {**_submit(db, ctx, "OBJECT_CHANGE", "OBJECT_PROFILE", obj.id, f"{obj.label} 물체 변경", changes, body.reason, obj.zone_id), "look_note": note}
