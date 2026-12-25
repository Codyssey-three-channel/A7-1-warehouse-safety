"""공통 전자결재 엔진 (F-15, Q23~Q28, Q32~Q34).

핵심 보장:
- 전 업무 기안자 본인 결재·전결 금지 (4-eyes 강제 -> HTTP 403)
- 상신 시점 결재선 스냅샷 고정 (approval_steps)
- eval() 금지 안전 JSON DSL 전결 조건 평가
- 반려 사유 필수, 첫 결재 전만 회수 가능, 재상신 시 revision_no+1 연결
- 최종 승인 시 target_version 낙관적 락 검증(불일치 -> 409) + 불변 approval_snapshots(SHA-256)
- 에스컬레이션 시 원 행 ESCALATED 보존 + 상위 결재자 새 행 추가 (자동 승인 금지)
"""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/services/approval_service.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from typing import Any

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import mask_sensitive, utcnow
from app.models import (
    ApprovalDelegation,
    ApprovalRequest,
    ApprovalSnapshot,
    ApprovalStep,
    ApprovalTemplate,
    ApprovalTemplateStep,
    Assignment,
    AuditLog,
    Camera,
    CameraCalibration,
    Event,
    EventStateHistory,
    EvidenceAsset,
    Facility,
    LLMDraft,
    Line,
    NotificationPolicy,
    ObjectProfile,
    PlannedUse,
    Report,
    User,
    UserRole,
    Zone,
    ZoneRule,
    ZoneSchedule,
)
from app.services.adapters import get_storage_adapter
from app.services.geometry import compute_homography, validate_polygon
from app.services.pubsub import broker

# 대상마다 쓸 수 있는 문서. 여기에 없으면 승인해도 바뀌는 것이 없으므로 상신할 때 거절한다 (C2)
DOC_TYPES_FOR = {
    "EVENT": {"ACTION_CLOSE", "FALSE_POSITIVE"},
    "REPORT": {"REPORT_OFFICIAL"},
    "ZONE": {"SECTOR_CHANGE"},
    "ZONE_RULE": {"RULE_CALIB_CHANGE"},
    "CALIBRATION": {"RULE_CALIB_CHANGE"},
    "OBJECT_PROFILE": {"OBJECT_CHANGE"},
    "CAMERA": {"CAMERA_CHANGE"},
    "NOTIFICATION_POLICY": {"POLICY_CHANGE"},
    "APPROVAL_TEMPLATE": {"POLICY_CHANGE"},
    "LLM_DRAFT": {"LLM_CONFIG"},
    "ASSIGNMENT": {"ASSIGNMENT_CHANGE"},
    "SCHEDULE": {"SCHEDULE_CHANGE"},
    "PLANNED_REPAIR": {"SCHEDULE_CHANGE"},  # target_id는 구역
}
CREATABLE_TARGETS = {"ZONE", "OBJECT_PROFILE", "CAMERA"}  # target_id 없이 새로 만들 수 있는 대상

# 결재로 바꿀 수 있는 값. 변경 전 값을 보여 줄 때와 반영할 때 같은 목록을 쓴다
RULE_FIELDS = ("name", "target_classes_json", "safety_margin_cm", "boundary_tolerance_cm", "check_interval_sec", "violation_alert_sec", "sustained_alert_sec", "cooldown_sec", "allow_auto_resolve", "check_other_items", "is_legal_reference", "is_active")
OBJECT_FIELDS = ("label", "model_class_name", "importance", "expected_qty", "max_qty", "is_hazardous", "safety_margin_cm", "allowed_absence_sec", "check_interval_sec", "geometry_json", "seg_mask_json", "looks_json", "registration_mode", "is_active")
ZONE_FIELDS = ("name", "description", "polygon_json", "is_priority_safety", "is_active")
CAMERA_FIELDS = ("name", "input_type", "channel", "heartbeat_timeout_sec", "ref_asset_id", "is_active")
POLICY_FIELDS = ("channels_json", "remind_interval_sec", "escalate_after_sec", "escalation_target_role", "is_enabled")

CONFIG_DOC_TYPES = {
    "SECTOR_CHANGE",
    "OBJECT_CHANGE",
    "RULE_CALIB_CHANGE",
    "SCHEDULE_CHANGE",
    "POLICY_CHANGE",
    "CAMERA_CHANGE",
    "ASSIGNMENT_CHANGE",
    "LLM_CONFIG",
}


def check_document_type(doc_type: str, target_type: str) -> None:
    allowed = DOC_TYPES_FOR.get(target_type.upper(), set())
    if doc_type.upper() not in allowed:
        raise HTTPException(status_code=422, detail=f"{target_type}에는 {doc_type} 문서를 쓸 수 없습니다. 승인해도 반영되지 않습니다.")


def canonical_sha256(payload: Any) -> str:
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def write_audit(
    db: Session,
    *,
    site_id: str,
    actor_user_id: str | None,
    action: str,
    resource_type: str,
    resource_id: str | None,
    before_json: dict | None = None,
    after_json: dict | None = None,
    ip_addr: str | None = None,
) -> None:
    db.add(
        AuditLog(
            site_id=site_id,
            actor_user_id=actor_user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            before_json=mask_sensitive(before_json) if before_json is not None else None,
            after_json=mask_sensitive(after_json) if after_json is not None else None,
            ip_addr=ip_addr,
        )
    )


def evaluate_safe_dsl(condition: dict[str, Any] | None, context: dict[str, Any]) -> bool:
    """eval() 없이 허용 키(doc_type/alert_level/importance/is_priority_safety)와 eq/in/and/or만 평가."""
    if not condition:
        return False
    allowed_keys = {"doc_type", "alert_level", "importance", "is_priority_safety"}
    op = condition.get("op")
    if op == "and":
        items = condition.get("conditions", [])
        return bool(items) and all(evaluate_safe_dsl(c, context) for c in items)
    if op == "or":
        items = condition.get("conditions", [])
        return bool(items) and any(evaluate_safe_dsl(c, context) for c in items)
    field = condition.get("field")
    if field not in allowed_keys:
        return False
    actual = context.get(field)
    if op == "eq":
        return actual == condition.get("value")
    if op == "in":
        vals = condition.get("value")
        return isinstance(vals, list) and actual in vals
    return False


def compute_diff(before: dict[str, Any] | None, after: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """바꾸려는 값만 비교한다. 문서에 없는 값은 그대로 유지되므로 보여 주지 않는다."""
    before = before or {}
    diff: dict[str, dict[str, Any]] = {}
    keys = sorted(after.keys())
    for k in keys:
        bv, av = before.get(k), after.get(k)
        if bv != av:
            diff[k] = {"before": bv, "after": av}
    return diff


def _get_user_roles(db: Session, user_id: str) -> list[str]:
    return [r.role_code for r in db.scalars(select(UserRole).where(UserRole.user_id == user_id)).all()]


def _pick_user_by_role(db: Session, site_id: str, role_code: str, exclude_user_id: str | None = None) -> User | None:
    stmt = (
        select(User)
        .join(UserRole, UserRole.user_id == User.id)
        .where(User.site_id == site_id, User.is_active.is_(True), UserRole.role_code == role_code)
        .order_by(User.created_at.asc())
    )
    users = list(db.scalars(stmt).all())
    for u in users:
        if u.id != exclude_user_id:
            return u
    return users[0] if users else None


def resolve_template(
    db: Session, site_id: str, doc_type: str, zone_id: str | None = None, importance: str | None = None
) -> ApprovalTemplate | None:
    templates = list(
        db.scalars(
            select(ApprovalTemplate).where(
                ApprovalTemplate.site_id == site_id,
                ApprovalTemplate.doc_type == doc_type,
                ApprovalTemplate.is_active.is_(True),
            )
        ).all()
    )
    if not templates:
        return None

    def _score(t: ApprovalTemplate) -> int:
        if t.zone_id and t.importance_filter and t.zone_id == zone_id and t.importance_filter == importance:
            return 4
        if t.zone_id and not t.importance_filter and t.zone_id == zone_id:
            return 3
        if not t.zone_id and t.importance_filter and t.importance_filter == importance:
            return 2
        if not t.zone_id and not t.importance_filter:
            return 1
        return 0

    ranked = sorted(templates, key=_score, reverse=True)
    return ranked[0] if _score(ranked[0]) > 0 else templates[0]


def _values(obj: Any, fields: tuple[str, ...]) -> dict[str, Any]:
    return {**{f: getattr(obj, f) for f in fields}, "version": obj.version}


def current_assignments(db: Session, zone_id: str) -> list[dict[str, str]]:
    rows = db.scalars(select(Assignment).where(Assignment.target_type == "ZONE", Assignment.target_id == zone_id).order_by(Assignment.assignment_role, Assignment.user_id))
    return [{"user_id": a.user_id, "role": a.assignment_role} for a in rows]


def current_schedules(db: Session, zone_id: str) -> list[dict[str, Any]]:
    rows = db.scalars(select(ZoneSchedule).where(ZoneSchedule.zone_id == zone_id).order_by(ZoneSchedule.day_of_week, ZoneSchedule.start_time))
    return [{"day_of_week": s.day_of_week, "start_time": s.start_time, "end_time": s.end_time, "mode": s.mode} for s in rows]


def _well_formed(target_type: str, payload: dict[str, Any]) -> bool:
    try:
        if target_type == "ASSIGNMENT":
            rows = payload["assignments"]
            users = {r["user_id"] for r in rows}
            return len(users) == len(rows) and [r["role"] for r in rows].count("PRIMARY") == 1 and {r["role"] for r in rows} <= {"PRIMARY", "BACKUP", "CC"}
        if target_type == "SCHEDULE":
            return all(
                r["day_of_week"] in range(7) and re.fullmatch(r"\d\d:\d\d", r["start_time"]) and re.fullmatch(r"\d\d:\d\d", r["end_time"]) and r["start_time"] < r["end_time"]
                for r in payload["schedules"]
            )
        if target_type == "ZONE" and "rule" in payload:
            rule = payload["rule"]
            return set(rule) == {"rule_type", "target_classes_json", "safety_margin_cm"} and rule["rule_type"] in ("KEEP_IN", "KEEP_OUT") and rule["safety_margin_cm"] >= 0
    except (KeyError, TypeError):
        return False
    return True


def _validate_payload(db: Session, site_id: str, target_type: str, target_id: str | None, payload: dict[str, Any], before: dict[str, Any]) -> None:
    """승인한 뒤에야 잘못된 값이 드러나지 않게 상신할 때 확인한다."""
    if not payload:
        raise HTTPException(status_code=422, detail="바꿀 값이 없습니다.")
    if target_id:
        model = {"ZONE": Zone, "ASSIGNMENT": Zone, "SCHEDULE": Zone, "PLANNED_REPAIR": Zone, "ZONE_RULE": ZoneRule, "OBJECT_PROFILE": ObjectProfile, "CAMERA": Camera, "CALIBRATION": Camera, "NOTIFICATION_POLICY": NotificationPolicy, "APPROVAL_TEMPLATE": ApprovalTemplate}[target_type]
        if not db.scalar(select(model.id).where(model.id == target_id, model.site_id == site_id)):
            raise HTTPException(status_code=404, detail="바꿀 대상을 찾을 수 없습니다.")
    for key, value in payload.items():
        if isinstance(value, (int, float)) and value < 0:
            raise HTTPException(status_code=422, detail=f"{key}은(는) 0보다 작을 수 없습니다.")
    required = {"ASSIGNMENT": ("assignments",), "SCHEDULE": ("schedules",), "PLANNED_REPAIR": ("target", "substitute", "starts_at", "ends_at"), "APPROVAL_TEMPLATE": ("steps",)}.get(target_type, ())
    if not target_id:
        required = {"ZONE": ("camera_id", "name", "polygon_json"), "OBJECT_PROFILE": ("zone_id", "label"), "CAMERA": ("facility_name", "line_name", "name")}[target_type]
    if missing := [k for k in required if not payload.get(k)]:
        raise HTTPException(status_code=422, detail=f"필요한 값이 없습니다: {', '.join(missing)}")
    if not _well_formed(target_type, payload):
        raise HTTPException(status_code=422, detail="담당자, 운영 시간 또는 규칙의 형식이 올바르지 않습니다.")
    if target_type == "PLANNED_REPAIR":
        repair_period(payload)
    if target_type == "NOTIFICATION_POLICY":
        _check_policy({**before, **payload})
    if target_type == "APPROVAL_TEMPLATE":
        _check_template_steps(db, site_id, payload["steps"])
    if target_type == "ZONE" and payload.get("polygon_json"):
        try:
            validate_polygon(payload["polygon_json"])
        except (ValueError, TypeError, IndexError) as exc:
            raise HTTPException(status_code=422, detail=f"구역 모양이 올바르지 않습니다: {exc}") from exc
    if target_type == "OBJECT_PROFILE":
        zone_id = payload.get("zone_id") or db.scalar(select(ObjectProfile.zone_id).where(ObjectProfile.id == target_id))
        check_quantity(db, zone_id, {"model_class_name": "cardboard_box", **before, **payload}, object_id=target_id)


def _check_policy(values: dict[str, Any]) -> None:
    """바꾼 뒤의 값으로 본다. 화면 알림은 끌 수 없고 '우선 확인'은 확인할 때까지 계속 알린다 (A7, B9)."""
    try:
        channels, remind, escalate = values["channels_json"], int(values["remind_interval_sec"]), int(values["escalate_after_sec"])
        ok = isinstance(channels, list) and "SSE" in channels and len(set(channels)) == len(channels) and set(channels) <= {"SSE", "SLACK", "SMTP"}
        ok = ok and values["escalation_target_role"] in ("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER", "ZONE_ASSIGNEE")
    except (KeyError, TypeError, ValueError):
        ok = False
    if not ok:
        raise HTTPException(status_code=422, detail="알림 채널 또는 상급자 역할이 올바르지 않습니다. 화면 알림(SSE)은 뺄 수 없습니다.")
    if not 60 <= remind <= 86400 or not remind <= escalate <= 7 * 86400:
        raise HTTPException(status_code=422, detail="재알림은 1분에서 24시간 사이, 상급자 알림은 재알림 간격과 같거나 길고 7일 안이어야 합니다.")
    if values.get("alert_level") == "PRIORITY" and values.get("is_enabled") is not True:
        raise HTTPException(status_code=422, detail="'우선 확인' 알림은 끌 수 없습니다.")


def _check_template_steps(db: Session, site_id: str, steps: Any) -> None:
    """마지막 단계는 최종 결재 하나다. 맡을 사람이 없는 역할은 단계가 조용히 빠지므로 막는다."""
    try:
        line = [s for s in steps if s["step_type"] != "CC"]
        ok = 1 <= len(line) <= 5 and len(steps) <= 8 and line[-1]["step_type"] == "FINAL_APPROVE"
        ok = ok and all(s["step_type"] in ("REVIEW", "AGREE") for s in line[:-1]) and all(isinstance(s["due_hours"], int) and 1 <= s["due_hours"] <= 720 for s in steps)
        roles, escalate_to = {s["assignee_ref"] for s in steps}, {s.get("escalate_to_ref") for s in steps} - {None}
        ok = ok and "VIEWER" not in {s["assignee_ref"] for s in line} | escalate_to
    except (KeyError, TypeError, IndexError):
        ok = False
    if not ok:
        raise HTTPException(status_code=422, detail="결재선은 검토나 합의 뒤에 최종 결재 하나로 끝나야 하고 최대 5단계입니다. 열람 전용은 참조만 할 수 있습니다.")
    have = set(db.scalars(select(UserRole.role_code).join(User, User.id == UserRole.user_id).where(User.site_id == site_id, User.is_active.is_(True))))
    if missing := sorted((roles | escalate_to) - have):
        raise HTTPException(status_code=422, detail=f"이 역할을 맡은 사용자가 없습니다: {', '.join(missing)}")


def template_steps(db: Session, template_id: str) -> list[dict[str, Any]]:
    rows = db.scalars(select(ApprovalTemplateStep).where(ApprovalTemplateStep.template_id == template_id).order_by(ApprovalTemplateStep.step_order))
    return [{"step_type": s.step_type, "assignee_ref": s.assignee_ref, "due_hours": s.due_hours, "escalate_to_ref": s.escalate_to_ref} for s in rows]


def repair_period(payload: dict[str, Any]) -> tuple[dt.datetime, dt.datetime]:
    """중요 구역의 '고장 수리 중' 시작과 종료 (A5). 상신할 때와 승인할 때 모두 본다."""
    days = get_settings().repair_max_days
    try:
        starts, ends = (dt.datetime.fromisoformat(payload[k]).astimezone(dt.timezone.utc) for k in ("starts_at", "ends_at"))
        ok = all(isinstance(payload[k], str) and 0 < len(payload[k].strip()) <= 120 for k in ("target", "substitute"))
    except (KeyError, TypeError, ValueError):
        ok = False
    if not ok:
        raise HTTPException(status_code=422, detail="수리할 물건, 대신 둔 물건, 시작과 종료 시각을 모두 적어야 합니다.")
    if ends <= starts or ends <= utcnow():
        raise HTTPException(status_code=422, detail="종료 시각은 시작 시각과 지금보다 뒤여야 합니다.")
    if ends - starts > dt.timedelta(days=days):
        raise HTTPException(status_code=422, detail=f"고장 수리 중은 한 번에 최대 {days}일까지 입력할 수 있습니다.")
    return starts, ends


def is_counted_payload(values: dict[str, Any]) -> bool:
    return bool(values.get("expected_qty")) or values.get("max_qty") is not None


def check_quantity(db: Session, zone_id: str, values: dict[str, Any], *, object_id: str | None = None) -> None:
    """수량을 셀 수 있는 등록인지 본다 (B7)."""
    low, high = values.get("expected_qty"), values.get("max_qty")
    if low and high is not None and high < low:
        raise HTTPException(status_code=422, detail="최대 수량은 최소 수량보다 작을 수 없습니다.")
    if not is_counted_payload(values) or values.get("is_active") is False:
        return
    if db.scalar(select(ZoneRule.id).where(ZoneRule.zone_id == zone_id, ZoneRule.rule_type == "KEEP_OUT", ZoneRule.is_active.is_(True)).limit(1)):
        raise HTTPException(status_code=422, detail="비워 둘 구역에는 수량을 정할 수 없습니다.")
    for o in db.scalars(select(ObjectProfile).where(ObjectProfile.zone_id == zone_id, ObjectProfile.is_active.is_(True), ObjectProfile.model_class_name == values["model_class_name"])):
        if o.id != object_id and is_counted_payload(_values(o, OBJECT_FIELDS)):
            raise HTTPException(status_code=422, detail=f"이 구역에는 같은 종류의 수량이 이미 있습니다({o.label}). 그 물건의 수량을 고쳐 주세요.")


def _use_looks(db: Session, site_id: str, new: list[str] | None, old: list[str] | None) -> None:
    """승인된 모습은 계속 두고, 빠진 모습은 보관 기간 뒤에 지운다."""
    for asset_id in new or []:
        asset = db.scalar(select(EvidenceAsset).where(EvidenceAsset.id == asset_id, EvidenceAsset.site_id == site_id, EvidenceAsset.kind == "OBJECT_LOOK"))
        if asset is None or asset.deleted_at:
            raise HTTPException(status_code=409, detail="등록한 모습의 사진이 없습니다. 다시 골라 올려 주세요.")
        asset.is_pinned, asset.expires_at = True, None
    for asset_id in set(old or []) - set(new or []):
        if asset := db.get(EvidenceAsset, asset_id):
            asset.is_pinned, asset.expires_at = False, utcnow() + dt.timedelta(days=get_settings().evidence_retention_days)


def _sync_quantity_rule(db: Session, obj: ObjectProfile) -> None:
    """수량을 넣은 물건마다 수량 규칙을 하나씩 둔다. 수량을 지우면 그 규칙을 끈다."""
    db.flush()
    name = obj.model_class_name
    rules = list(db.scalars(select(ZoneRule).where(ZoneRule.zone_id == obj.zone_id, ZoneRule.is_active.is_(True))))
    mine = [r for r in rules if r.rule_type == "ABSENCE_WATCH" and name in (r.target_classes_json or [])]
    if not obj.is_active or not is_counted_payload(_values(obj, OBJECT_FIELDS)):
        for r in mine:
            if r.target_classes_json == [name]:
                r.is_active = False
                r.version += 1
        return
    others = {
        o.model_class_name
        for o in db.scalars(select(ObjectProfile).where(ObjectProfile.zone_id == obj.zone_id, ObjectProfile.is_active.is_(True), ObjectProfile.id != obj.id))
        if is_counted_payload(_values(o, OBJECT_FIELDS))
    }
    if any(not others & (set(r.target_classes_json) - {name}) for r in mine):
        return
    for r in mine:  # 다른 물건을 세는 규칙이다
        r.target_classes_json = [c for c in r.target_classes_json if c != name]
        r.version += 1
    important = obj.importance == "HIGH" or db.get(Zone, obj.zone_id).is_priority_safety
    db.add(
        ZoneRule(
            site_id=obj.site_id, zone_id=obj.zone_id, name=f"{obj.label} 수량"[:120], rule_type="ABSENCE_WATCH", target_classes_json=[name],
            safety_margin_cm=0.0, sustained_alert_sec=obj.allowed_absence_sec or 1800, cooldown_sec=0 if important else 600,
            check_other_items=not any(r.check_other_items for r in rules),
        )
    )


def _snapshot_target(db: Session, site_id: str, target_type: str, target_id: str | None) -> tuple[dict[str, Any] | None, int | None]:
    if not target_id:
        return None, None
    tt = target_type.upper()
    if tt == "ZONE":
        obj = db.scalar(select(Zone).where(Zone.id == target_id, Zone.site_id == site_id))
        if obj:
            return _values(obj, ZONE_FIELDS), obj.version
    elif tt == "ZONE_RULE":
        obj = db.scalar(select(ZoneRule).where(ZoneRule.id == target_id, ZoneRule.site_id == site_id))
        if obj:
            return _values(obj, ("rule_type", *RULE_FIELDS)), obj.version
    elif tt == "OBJECT_PROFILE":
        obj = db.scalar(select(ObjectProfile).where(ObjectProfile.id == target_id, ObjectProfile.site_id == site_id))
        if obj:
            return _values(obj, OBJECT_FIELDS), obj.version
    elif tt == "CAMERA":
        obj = db.scalar(select(Camera).where(Camera.id == target_id, Camera.site_id == site_id))
        if obj:
            return _values(obj, CAMERA_FIELDS), obj.version
    elif tt == "CALIBRATION":
        obj = db.scalar(select(CameraCalibration).where(CameraCalibration.camera_id == target_id, CameraCalibration.site_id == site_id, CameraCalibration.is_active.is_(True)))
        if obj:
            return {"mode": obj.mode, "image_points_json": obj.image_points_json, "world_size_cm_json": obj.world_size_cm_json, "reprojection_error_cm": obj.reprojection_error_cm, "version": obj.version}, obj.version
    elif tt == "EVENT":
        obj = db.scalar(select(Event).where(Event.id == target_id, Event.site_id == site_id))
        if obj:
            return {"action_status": obj.action_status, "alert_level": obj.alert_level, "human_reason": obj.human_reason, "inspection_verdict": obj.inspection_verdict}, 1
    elif tt == "REPORT":
        obj = db.scalar(select(Report).where(Report.id == target_id, Report.site_id == site_id))
        if obj:
            return {"title": obj.title, "status": obj.status, "revision_no": obj.revision_no, "granularity": obj.granularity, "data_type": obj.data_type}, obj.revision_no
    elif tt == "NOTIFICATION_POLICY":
        obj = db.scalar(select(NotificationPolicy).where(NotificationPolicy.id == target_id, NotificationPolicy.site_id == site_id))
        if obj:
            return _values(obj, ("alert_level", *POLICY_FIELDS)), obj.version
    elif tt == "APPROVAL_TEMPLATE":
        obj = db.scalar(select(ApprovalTemplate).where(ApprovalTemplate.id == target_id, ApprovalTemplate.site_id == site_id))
        if obj:
            return {"steps": template_steps(db, obj.id)}, obj.version
    elif tt == "ASSIGNMENT":
        return {"assignments": current_assignments(db, target_id)}, None
    elif tt == "SCHEDULE":
        return {"schedules": current_schedules(db, target_id)}, None
    return None, None


def create_and_submit_request(
    db: Session,
    *,
    site_id: str,
    requester: User,
    doc_type: str,
    target_type: str,
    target_id: str | None,
    title: str,
    reason: str,
    draft_payload: dict[str, Any],
    zone_id: str | None = None,
    importance: str | None = None,
    submit_now: bool = True,
    previous_request_id: str | None = None,
    ip_addr: str | None = None,
) -> ApprovalRequest:
    doc_type = doc_type.upper()
    target_type = target_type.upper()
    if target_type not in DOC_TYPES_FOR or not (target_id or target_type in CREATABLE_TARGETS):
        raise HTTPException(status_code=422, detail="승인해도 반영할 수 없는 문서입니다. 대상을 확인하세요.")

    # 중복 대기 상신 방지 (Q25, Q33)
    draft_name_norm = None
    if target_id:
        existing_pending = db.scalar(
            select(ApprovalRequest).where(
                ApprovalRequest.site_id == site_id,
                ApprovalRequest.target_type == target_type,
                ApprovalRequest.target_id == target_id,
                ApprovalRequest.status == "PENDING",
            )
        )
        if existing_pending:
            raise HTTPException(
                status_code=409,
                detail=f"동일 대상에 진행 중인 결재 문서가 이미 존재합니다 ({existing_pending.id}).",
            )
    else:
        raw_name = str(draft_payload.get("name") or draft_payload.get("label") or title).strip().lower()
        if raw_name:
            draft_name_norm = raw_name[:150]
            dup_new = db.scalar(
                select(ApprovalRequest).where(
                    ApprovalRequest.site_id == site_id,
                    ApprovalRequest.doc_type == doc_type,
                    ApprovalRequest.target_id.is_(None),
                    ApprovalRequest.draft_name_norm == draft_name_norm,
                    ApprovalRequest.status == "PENDING",
                )
            )
            if dup_new:
                raise HTTPException(status_code=409, detail="동일 이름의 신규 등록 결재 문서가 이미 대기 중입니다.")

    before_payload, target_version = _snapshot_target(db, site_id, target_type, target_id)
    if doc_type in CONFIG_DOC_TYPES and target_type != "LLM_DRAFT":
        _validate_payload(db, site_id, target_type, target_id, draft_payload, before_payload or {})
    rev_no = 1
    if previous_request_id:
        prev = db.scalar(
            select(ApprovalRequest).where(ApprovalRequest.id == previous_request_id, ApprovalRequest.site_id == site_id)
        )
        if prev:
            rev_no = prev.revision_no + 1

    req = ApprovalRequest(
        site_id=site_id,
        doc_type=doc_type,
        target_type=target_type,
        target_id=target_id,
        target_version=target_version,
        draft_name_norm=draft_name_norm,
        title=title,
        reason=reason,
        requester_id=requester.id,
        status="DRAFT",
        previous_request_id=previous_request_id,
        revision_no=rev_no,
        draft_payload_json=draft_payload,
        before_payload_json=before_payload,
    )
    db.add(req)
    db.flush()

    if submit_now:
        submit_existing_request(db, req, requester, zone_id=zone_id, importance=importance, ip_addr=ip_addr)
    return req


def submit_existing_request(
    db: Session,
    req: ApprovalRequest,
    requester: User,
    *,
    zone_id: str | None = None,
    importance: str | None = None,
    ip_addr: str | None = None,
) -> ApprovalRequest:
    tmpl = resolve_template(db, req.site_id, req.doc_type, zone_id=zone_id, importance=importance)
    if tmpl is None or tmpl.policy_mode == "EXEMPT":
        tmpl_steps: list[ApprovalTemplateStep] = []
    else:
        tmpl_steps = list(
            db.scalars(
                select(ApprovalTemplateStep)
                .where(ApprovalTemplateStep.template_id == tmpl.id)
                .order_by(ApprovalTemplateStep.step_order.asc())
            ).all()
        )

    now = utcnow()
    req.status = "PENDING"
    req.submitted_at = now

    # 결재선 스냅샷 생성 (4-eyes: FIELD_MANAGER 기안 시 SITE_ADMIN 폴백, Q34)
    assigned_steps: list[ApprovalStep] = []
    if tmpl_steps:
        for ts in tmpl_steps:
            if ts.assignee_type == "USER":
                assignee = db.scalar(select(User).where(User.id == ts.assignee_ref, User.site_id == req.site_id))
            else:
                assignee = _pick_user_by_role(db, req.site_id, ts.assignee_ref, exclude_user_id=requester.id)
            if assignee is None:
                continue
            # 본인 결재 방지를 위한 폴백 (Q34)
            if assignee.id == requester.id and ts.step_type != "CC":
                fallback = _pick_user_by_role(db, req.site_id, "SITE_ADMIN", exclude_user_id=requester.id)
                if fallback is not None:
                    assignee = fallback
            assigned_steps.append(
                ApprovalStep(
                    site_id=req.site_id,
                    request_id=req.id,
                    step_order=ts.step_order,
                    step_type=ts.step_type,
                    assigned_user_id=assignee.id,
                    delegated_condition_json=ts.delegated_condition_json,
                    escalate_to_ref=ts.escalate_to_ref,
                    status="NOTIFIED" if ts.step_type == "CC" else "WAITING",
                    due_at=now + dt.timedelta(hours=ts.due_hours),
                )
            )
    else:
        # 기본 안전 폴백: SAFETY_OFFICER 검토 -> SITE_ADMIN 최종
        rev_u = _pick_user_by_role(db, req.site_id, "SAFETY_OFFICER", exclude_user_id=requester.id)
        fin_u = _pick_user_by_role(db, req.site_id, "SITE_ADMIN", exclude_user_id=requester.id)
        if rev_u:
            assigned_steps.append(
                ApprovalStep(site_id=req.site_id, request_id=req.id, step_order=1, step_type="REVIEW", assigned_user_id=rev_u.id, status="WAITING", due_at=now + dt.timedelta(hours=24))
            )
        if fin_u and (not rev_u or fin_u.id != rev_u.id):
            assigned_steps.append(
                ApprovalStep(site_id=req.site_id, request_id=req.id, step_order=2, step_type="FINAL_APPROVE", assigned_user_id=fin_u.id, status="WAITING", due_at=now + dt.timedelta(hours=48))
            )

    # 첫 번째 비-CC 단계를 PENDING으로 활성화 (동일 step_order 병렬 합의 모두 활성화)
    non_cc_orders = sorted({s.step_order for s in assigned_steps if s.step_type != "CC"})
    if non_cc_orders:
        first_order = non_cc_orders[0]
        for s in assigned_steps:
            if s.step_order == first_order and s.step_type != "CC":
                s.status = "PENDING"
            db.add(s)
    else:
        raise HTTPException(status_code=400, detail="유효한 결재자(기안자 제외 4-eyes)를 찾을 수 없습니다.")

    # 대상 엔티티에 pending_approval_request_id 연결 (Q33)
    if req.target_type == "EVENT" and req.target_id:
        ev = db.scalar(select(Event).where(Event.id == req.target_id, Event.site_id == req.site_id))
        if ev:
            ev.pending_approval_request_id = req.id
    elif req.target_type == "REPORT" and req.target_id:
        rep = db.scalar(select(Report).where(Report.id == req.target_id, Report.site_id == req.site_id))
        if rep:
            rep.status = "PENDING_APPROVAL"
            rep.approval_request_id = req.id

    write_audit(
        db,
        site_id=req.site_id,
        actor_user_id=requester.id,
        action="APPROVAL_SUBMIT",
        resource_type="APPROVAL_REQUEST",
        resource_id=req.id,
        after_json={"doc_type": req.doc_type, "target_type": req.target_type, "target_id": req.target_id, "revision_no": req.revision_no},
        ip_addr=ip_addr,
    )
    db.flush()
    broker.publish(req.site_id, "approval.updated", {"request_id": req.id, "status": req.status, "title": req.title})
    return req


def _find_delegator_for_actor(db: Session, site_id: str, actor_id: str, assigned_user_id: str, doc_type: str) -> str | None:
    if actor_id == assigned_user_id:
        return None
    now = utcnow()
    delegs = list(
        db.scalars(
            select(ApprovalDelegation).where(
                ApprovalDelegation.site_id == site_id,
                ApprovalDelegation.delegator_user_id == assigned_user_id,
                ApprovalDelegation.delegate_user_id == actor_id,
                ApprovalDelegation.is_active.is_(True),
            )
        ).all()
    )
    for d in delegs:
        vf = d.valid_from if d.valid_from.tzinfo else d.valid_from.replace(tzinfo=dt.timezone.utc)
        vt = d.valid_to if d.valid_to.tzinfo else d.valid_to.replace(tzinfo=dt.timezone.utc)
        if vf <= now <= vt and (d.doc_type is None or d.doc_type == doc_type):
            return d.delegator_user_id
    return None


def _set_assignments(db: Session, site_id: str, zone_id: str, rows: list[dict[str, str]]) -> None:
    users = {u for u in db.scalars(select(User.id).where(User.site_id == site_id, User.is_active.is_(True)))}
    if any(r["user_id"] not in users for r in rows):
        raise HTTPException(status_code=422, detail="담당자로 지정한 사용자를 찾을 수 없습니다.")
    for old in db.scalars(select(Assignment).where(Assignment.site_id == site_id, Assignment.target_type == "ZONE", Assignment.target_id == zone_id)):
        db.delete(old)
    db.flush()
    for r in rows:
        db.add(Assignment(site_id=site_id, target_type="ZONE", target_id=zone_id, user_id=r["user_id"], assignment_role=r["role"]))


def _apply_approved_domain_change(db: Session, req: ApprovalRequest, actor_id: str) -> tuple[str, str]:
    payload = dict(req.draft_payload_json or {})
    tt = req.target_type.upper()

    if req.doc_type in ("ACTION_CLOSE", "FALSE_POSITIVE") and req.target_id:
        ev = db.scalar(select(Event).where(Event.id == req.target_id, Event.site_id == req.site_id))
        if ev is None:
            raise HTTPException(status_code=404, detail="대상 이벤트를 찾을 수 없습니다.")
        old_status = ev.action_status
        new_status = "FALSE_POSITIVE" if req.doc_type == "FALSE_POSITIVE" else "RESOLVED"
        ev.action_status = new_status
        ev.is_provisional_alert = False
        ev.resolved_at = utcnow()
        ev.pending_approval_request_id = None
        if req.doc_type == "FALSE_POSITIVE":
            ev.human_reason = "FALSE_POSITIVE"
        db.add(
            EventStateHistory(
                site_id=req.site_id,
                event_id=ev.id,
                from_status=old_status,
                to_status=new_status,
                actor_user_id=actor_id,
                note=f"F-15 결재 승인 종결 ({req.id})",
            )
        )
        return "EVENT", ev.id

    if req.doc_type == "REPORT_OFFICIAL" and req.target_id:
        rep = db.scalar(select(Report).where(Report.id == req.target_id, Report.site_id == req.site_id))
        if rep is None:
            raise HTTPException(status_code=404, detail="대상 보고서를 찾을 수 없습니다.")
        rep.status = "APPROVED"
        # 인용 증빙 is_pinned=True (최대 1년 보관, B3)
        for aid in rep.cited_asset_ids_json or []:
            asset = db.scalar(select(EvidenceAsset).where(EvidenceAsset.id == aid, EvidenceAsset.site_id == req.site_id))
            if asset:
                asset.is_pinned = True
        return "REPORT", rep.id

    if tt == "ZONE_RULE" and req.target_id:
        rule = db.scalar(select(ZoneRule).where(ZoneRule.id == req.target_id, ZoneRule.site_id == req.site_id))
        if rule is None:
            raise HTTPException(status_code=404, detail="대상 구역 규칙을 찾을 수 없습니다.")
        if req.target_version is not None and rule.version != req.target_version:
            raise HTTPException(status_code=409, detail="대상 규칙 버전이 변경되었습니다(낙관적 락 충돌). 최신본으로 재상신하세요.")
        for field in RULE_FIELDS:
            if field in payload:
                setattr(rule, field, payload[field])
        rule.version += 1
        return "ZONE_RULE", rule.id

    if tt == "ZONE":
        if req.target_id:
            zone = db.scalar(select(Zone).where(Zone.id == req.target_id, Zone.site_id == req.site_id))
            if zone is None:
                raise HTTPException(status_code=404, detail="대상 구역을 찾을 수 없습니다.")
            if req.target_version is not None and zone.version != req.target_version:
                raise HTTPException(status_code=409, detail="대상 구역 버전이 변경되었습니다(낙관적 락 충돌).")
            if "polygon_json" in payload:
                validate_polygon(payload["polygon_json"])
            for field in ZONE_FIELDS:
                if field in payload:
                    setattr(zone, field, payload[field])
            zone.version += 1
            return "ZONE", zone.id
        else:
            validate_polygon(payload["polygon_json"])
            cam = db.scalar(select(Camera).where(Camera.id == payload["camera_id"], Camera.site_id == req.site_id))
            if cam is None:
                raise HTTPException(status_code=404, detail="구역을 둘 카메라를 찾을 수 없습니다.")
            zone = Zone(
                site_id=req.site_id,
                line_id=cam.line_id,
                camera_id=cam.id,
                name=payload["name"],
                description=payload.get("description", ""),
                polygon_json=payload["polygon_json"],
                is_priority_safety=bool(payload.get("is_priority_safety", False)),
            )
            db.add(zone)
            db.flush()
            if rule := payload.get("rule"):
                db.add(ZoneRule(site_id=req.site_id, zone_id=zone.id, name=f"{zone.name} 규칙"[:120], cooldown_sec=0 if zone.is_priority_safety else 600, **rule))
            if payload.get("assignee_user_id"):
                _set_assignments(db, req.site_id, zone.id, [{"user_id": payload["assignee_user_id"], "role": "PRIMARY"}])
            return "ZONE", zone.id

    if tt == "OBJECT_PROFILE":
        if req.target_id:
            obj = db.scalar(select(ObjectProfile).where(ObjectProfile.id == req.target_id, ObjectProfile.site_id == req.site_id))
            if obj is None:
                raise HTTPException(status_code=404, detail="대상 객체를 찾을 수 없습니다.")
            if req.target_version is not None and obj.version != req.target_version:
                raise HTTPException(status_code=409, detail="대상 객체 버전이 변경되었습니다(낙관적 락 충돌).")
            check_quantity(db, obj.zone_id, {**_values(obj, OBJECT_FIELDS), **payload}, object_id=obj.id)
            looks = payload.get("looks_json", obj.looks_json)
            _use_looks(db, req.site_id, looks if payload.get("is_active", obj.is_active) else None, obj.looks_json)
            for field in OBJECT_FIELDS:
                if field in payload:
                    setattr(obj, field, payload[field])
            obj.version += 1
            _sync_quantity_rule(db, obj)
            return "OBJECT_PROFILE", obj.id
        else:
            if not db.scalar(select(Zone.id).where(Zone.id == payload["zone_id"], Zone.site_id == req.site_id)):
                raise HTTPException(status_code=404, detail="대상 구역을 찾을 수 없습니다.")
            payload.setdefault("model_class_name", "cardboard_box")
            check_quantity(db, payload["zone_id"], payload)
            _use_looks(db, req.site_id, payload.get("looks_json"), None)
            obj = ObjectProfile(
                site_id=req.site_id,
                zone_id=payload["zone_id"],
                label=payload["label"],
                model_class_name=payload.get("model_class_name", "cardboard_box"),
                importance=payload.get("importance", "NORMAL"),
                expected_qty=payload.get("expected_qty"),
                max_qty=payload.get("max_qty"),
                is_hazardous=bool(payload.get("is_hazardous", False)),
                safety_margin_cm=payload.get("safety_margin_cm"),
                allowed_absence_sec=payload.get("allowed_absence_sec"),
                check_interval_sec=payload.get("check_interval_sec"),
                geometry_json=payload.get("geometry_json", {}),
                seg_mask_json=payload.get("seg_mask_json"),
                looks_json=payload.get("looks_json"),
                registration_mode=payload.get("registration_mode", "MANUAL"),
            )
            db.add(obj)
            _sync_quantity_rule(db, obj)
            return "OBJECT_PROFILE", obj.id

    if tt == "CALIBRATION" and req.target_id:
        pts = [(float(p[0]), float(p[1])) for p in payload["image_points_json"]]
        w_cm = float(payload["world_width_cm"])
        h_cm = float(payload["world_height_cm"])
        h_mat, err = compute_homography(pts, w_cm, h_cm)
        old = db.scalar(
            select(CameraCalibration).where(
                CameraCalibration.camera_id == req.target_id,
                CameraCalibration.site_id == req.site_id,
                CameraCalibration.is_active.is_(True),
            )
        )
        new_ver = 1
        if old:
            if req.target_version is not None and old.version != req.target_version:
                raise HTTPException(status_code=409, detail="보정 버전이 변경되었습니다(낙관적 락 충돌).")
            old.is_active = False
            new_ver = old.version + 1
        cal = CameraCalibration(
            site_id=req.site_id,
            camera_id=req.target_id,
            mode="HOMOGRAPHY",
            image_points_json=payload["image_points_json"],
            world_size_cm_json={"width_cm": w_cm, "height_cm": h_cm},
            homography_matrix_json=h_mat,
            reprojection_error_cm=err,
            version=new_ver,
            is_active=True,
        )
        db.add(cal)
        db.flush()
        return "CALIBRATION", cal.id

    if tt == "ASSIGNMENT":
        _set_assignments(db, req.site_id, req.target_id, payload["assignments"])
        return "ASSIGNMENT", req.target_id

    if tt == "PLANNED_REPAIR":
        starts, ends = repair_period(payload)
        # 결재를 기다리는 동안은 알림이 나갔다. 승인한 때부터 멈춘다
        db.add(PlannedUse(site_id=req.site_id, zone_id=req.target_id, kind="UNDER_REPAIR", target=payload["target"].strip(), substitute=payload["substitute"].strip(), starts_at=max(starts, utcnow()), ends_at=ends, created_by=req.requester_id))
        return "PLANNED_REPAIR", req.target_id

    if tt == "SCHEDULE":
        for old in db.scalars(select(ZoneSchedule).where(ZoneSchedule.zone_id == req.target_id, ZoneSchedule.site_id == req.site_id)):
            db.delete(old)
        for s in payload["schedules"]:
            db.add(ZoneSchedule(site_id=req.site_id, zone_id=req.target_id, day_of_week=s["day_of_week"], start_time=s["start_time"], end_time=s["end_time"], mode=s.get("mode", "ALERT_ON")))
        return "SCHEDULE", req.target_id

    if tt == "CAMERA" and not req.target_id:
        fac = db.scalar(select(Facility).where(Facility.site_id == req.site_id, Facility.name == payload["facility_name"]))
        if fac is None:
            fac = Facility(site_id=req.site_id, name=payload["facility_name"])
            db.add(fac)
            db.flush()
        line = db.scalar(select(Line).where(Line.facility_id == fac.id, Line.name == payload["line_name"]))
        if line is None:
            line = Line(site_id=req.site_id, facility_id=fac.id, name=payload["line_name"])
            db.add(line)
            db.flush()
        cam = Camera(site_id=req.site_id, line_id=line.id, name=payload["name"], input_type=payload.get("input_type", "NVR"), channel=payload.get("channel"))
        db.add(cam)
        db.flush()
        return "CAMERA", cam.id

    if tt == "CAMERA":
        cam = db.scalar(select(Camera).where(Camera.id == req.target_id, Camera.site_id == req.site_id))
        if cam is None:
            raise HTTPException(status_code=404, detail="대상 카메라를 찾을 수 없습니다.")
        if req.target_version is not None and cam.version != req.target_version:
            raise HTTPException(status_code=409, detail="카메라 버전이 변경되었습니다.")
        if "ref_asset_id" in payload:
            new = db.scalar(select(EvidenceAsset).where(EvidenceAsset.id == payload["ref_asset_id"], EvidenceAsset.site_id == req.site_id, EvidenceAsset.kind == "REF"))
            if new is None or new.deleted_at:
                raise HTTPException(status_code=409, detail="기준 사진의 보관 기간이 지났습니다. 다시 올려 주세요.")
            old = db.get(EvidenceAsset, cam.ref_asset_id) if cam.ref_asset_id else None
            if old and old.id != new.id:
                old.is_pinned, old.expires_at = False, utcnow() + dt.timedelta(days=get_settings().evidence_retention_days)
            new.is_pinned, new.expires_at = True, None
            cam.moved_since = cam.moved_notified_at = None  # 새 기준 사진과 처음부터 다시 견준다 (A15)
        for field in CAMERA_FIELDS:
            if field in payload:
                setattr(cam, field, payload[field])
        cam.version += 1
        return "CAMERA", cam.id

    if tt == "NOTIFICATION_POLICY" and req.target_id:
        pol = db.scalar(select(NotificationPolicy).where(NotificationPolicy.id == req.target_id, NotificationPolicy.site_id == req.site_id))
        if pol:
            for field in POLICY_FIELDS:
                if field in payload:
                    setattr(pol, field, payload[field])
            pol.version += 1
            return "NOTIFICATION_POLICY", pol.id

    if tt == "APPROVAL_TEMPLATE" and req.target_id:
        tmpl = db.scalar(select(ApprovalTemplate).where(ApprovalTemplate.id == req.target_id, ApprovalTemplate.site_id == req.site_id))
        if tmpl:
            _check_template_steps(db, req.site_id, payload["steps"])  # 기다리는 동안 그 역할의 사용자가 정지됐을 수 있다
            db.execute(delete(ApprovalTemplateStep).where(ApprovalTemplateStep.template_id == tmpl.id))
            order = 0
            for s in payload["steps"]:
                order += s["step_type"] != "CC"
                db.add(
                    ApprovalTemplateStep(
                        template_id=tmpl.id, step_order=99 if s["step_type"] == "CC" else order, step_type=s["step_type"], assignee_type="ROLE",
                        assignee_ref=s["assignee_ref"], due_hours=s["due_hours"], remind_hours=max(1, s["due_hours"] // 2), escalate_to_ref=s.get("escalate_to_ref"),
                    )
                )
            tmpl.version += 1
            return "APPROVAL_TEMPLATE", tmpl.id

    if tt == "LLM_DRAFT" and req.target_id:
        draft = db.scalar(select(LLMDraft).where(LLMDraft.id == req.target_id, LLMDraft.site_id == req.site_id))
        if draft:
            target_rule_id = payload.get("target_rule_id")
            changes = payload.get("proposed_changes")
            if target_rule_id and isinstance(changes, dict):
                rule = db.scalar(
                    select(ZoneRule).where(ZoneRule.id == target_rule_id, ZoneRule.site_id == req.site_id)
                )
                if rule is None:
                    raise HTTPException(status_code=404, detail="LLM 초안 대상 구역 규칙을 찾을 수 없습니다.")
                expected_ver = payload.get("target_rule_version")
                if expected_ver is not None and rule.version != expected_ver:
                    raise HTTPException(status_code=409, detail="대상 규칙 버전이 변경되었습니다(낙관적 락 충돌).")
                for field in (
                    "safety_margin_cm",
                    "boundary_tolerance_cm",
                    "check_interval_sec",
                    "violation_alert_sec",
                    "sustained_alert_sec",
                    "cooldown_sec",
                    "allow_auto_resolve",
                ):
                    if field in changes:
                        setattr(rule, field, changes[field])
                rule.version += 1
            draft.applied_at = utcnow()
            return "LLM_DRAFT", draft.id

    raise HTTPException(status_code=422, detail="승인해도 반영할 수 없는 문서입니다. 반려해 주세요.")


def _report_photos(db: Session, rep: Report) -> list[tuple[str, bytes]]:
    """(설명, 얼굴을 가린 사진). 결재 때 본 사진과 다르면 PDF를 만들지 않는다."""
    out = []
    for p in (rep.summary_json or {}).get("photos", []):
        asset = db.get(EvidenceAsset, p["asset_id"])
        data = None if asset is None or asset.deleted_at else get_storage_adapter().read_bytes(asset.storage_key, bucket=asset.bucket)
        if not data or hashlib.sha256(data).hexdigest() != p["sha256"]:
            raise HTTPException(status_code=409, detail=f"보고서 사진을 읽을 수 없습니다: {p['title']}. 보고서를 다시 상신하세요.")
        out.append((f"{p['opened_at']}  {p['title']}", data))
    return out


def _finalize_approved(db: Session, req: ApprovalRequest, actor_id: str, ip_addr: str | None) -> ApprovalSnapshot:
    entity_type, entity_id = _apply_approved_domain_change(db, req, actor_id)
    req.status = "APPROVED"
    req.decided_at = utcnow()
    snap_data = {
        "request_id": req.id,
        "doc_type": req.doc_type,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "revision_no": req.revision_no,
        "title": req.title,
        "requester_id": req.requester_id,
        "before": req.before_payload_json,
        "after": req.draft_payload_json,
        "approved_by": actor_id,
        "decided_at": req.decided_at.isoformat(),
    }
    sha = canonical_sha256(snap_data)
    snap = ApprovalSnapshot(
        site_id=req.site_id,
        request_id=req.id,
        entity_type=entity_type,
        entity_id=entity_id,
        revision_no=req.revision_no,
        snapshot_json=snap_data,
        sha256_hash=sha,
    )
    db.add(snap)
    db.flush()
    if req.doc_type == "REPORT_OFFICIAL" and req.target_id:
        rep = db.scalar(select(Report).where(Report.id == req.target_id, Report.site_id == req.site_id))
        if rep:
            rep.snapshot_id = snap.id
            # 공식 확정 PDF 생성 및 영구 버킷(assets-persistent) 보존 (is_pinned=True)
            from app.services.inspection_service import save_asset
            from app.services.pdf_builder import build_official_report_pdf

            pdf_bytes = build_official_report_pdf(
                report_id=rep.id,
                title=rep.title,
                granularity=rep.granularity,
                data_type=rep.data_type,
                period_start=str(rep.period_start),
                period_end=str(rep.period_end),
                revision_no=rep.revision_no,
                snapshot_sha256=sha,
                approved_by=actor_id,
                decided_at_iso=req.decided_at.isoformat(),
                summary=rep.summary_json or {},
                photos=_report_photos(db, rep),
            )
            pdf_asset = save_asset(
                db,
                site_id=req.site_id,
                kind="REPORT_PDF",
                data=pdf_bytes,
                ext="pdf",
                mime_type="application/pdf",
                is_pinned=True,
            )
            rep.pdf_asset_id = pdf_asset.id
    write_audit(
        db,
        site_id=req.site_id,
        actor_user_id=actor_id,
        action="APPROVAL_APPROVED",
        resource_type="APPROVAL_REQUEST",
        resource_id=req.id,
        after_json={"sha256_hash": sha, "entity_type": entity_type, "entity_id": entity_id},
        ip_addr=ip_addr,
    )
    broker.publish(req.site_id, "approval.updated", {"request_id": req.id, "status": "APPROVED", "sha256_hash": sha})
    return snap


def approve_step(
    db: Session,
    *,
    request_id: str,
    actor: User,
    comment: str = "",
    ip_addr: str | None = None,
) -> ApprovalRequest:
    req = db.scalar(select(ApprovalRequest).where(ApprovalRequest.id == request_id, ApprovalRequest.site_id == actor.site_id))
    if req is None:
        raise HTTPException(status_code=404, detail="결재 문서를 찾을 수 없습니다.")
    if req.status != "PENDING":
        raise HTTPException(status_code=400, detail=f"결재 대기 상태가 아닙니다({req.status}).")
    # 4-eyes 하드 차단 (Q27, Q34)
    if req.requester_id == actor.id:
        raise HTTPException(status_code=403, detail="4-eyes 원칙 위반: 기안자 본인은 결재·전결할 수 없습니다.")

    pending_steps = list(
        db.scalars(
            select(ApprovalStep)
            .where(ApprovalStep.request_id == req.id, ApprovalStep.status == "PENDING")
            .order_by(ApprovalStep.step_order.asc())
        ).all()
    )
    target_step: ApprovalStep | None = None
    delegated_from: str | None = None
    for s in pending_steps:
        if s.assigned_user_id == actor.id:
            target_step = s
            break
        d_from = _find_delegator_for_actor(db, actor.site_id, actor.id, s.assigned_user_id, req.doc_type)
        if d_from:
            target_step = s
            delegated_from = d_from
            break
    if target_step is None:
        raise HTTPException(status_code=403, detail="현재 단계의 결재 권한(또는 유효한 대결 위임)이 없습니다.")

    now = utcnow()
    target_step.status = "APPROVED"
    target_step.acted_by_user_id = actor.id
    target_step.delegated_from_user_id = delegated_from
    target_step.comment = comment
    target_step.acted_at = now
    db.flush()

    # 전결 조건 충족 여부 검사 (안전 JSON DSL)
    if target_step.step_type == "DELEGATED_FINAL" and target_step.delegated_condition_json:
        ctx = {
            "doc_type": req.doc_type,
            "alert_level": (req.draft_payload_json or {}).get("alert_level"),
            "importance": (req.draft_payload_json or {}).get("importance"),
            "is_priority_safety": (req.draft_payload_json or {}).get("is_priority_safety"),
        }
        if evaluate_safe_dsl(target_step.delegated_condition_json, ctx):
            later_steps = list(
                db.scalars(
                    select(ApprovalStep).where(
                        ApprovalStep.request_id == req.id,
                        ApprovalStep.status.in_(["WAITING", "PENDING"]),
                        ApprovalStep.id != target_step.id,
                    )
                ).all()
            )
            for ls in later_steps:
                ls.status = "SKIPPED_BY_DELEGATED"
            _finalize_approved(db, req, actor.id, ip_addr)
            return req

    # 동일 step_order(병렬 합의 AGREE) 전원 동의 확인
    remaining_same_order = list(
        db.scalars(
            select(ApprovalStep).where(
                ApprovalStep.request_id == req.id,
                ApprovalStep.step_order == target_step.step_order,
                ApprovalStep.step_type != "CC",
                ApprovalStep.status == "PENDING",
                ApprovalStep.id != target_step.id,
            )
        ).all()
    )
    if remaining_same_order:
        write_audit(db, site_id=req.site_id, actor_user_id=actor.id, action="APPROVAL_STEP_AGREE", resource_type="APPROVAL_REQUEST", resource_id=req.id, after_json={"step_id": target_step.id, "delegated_from": delegated_from}, ip_addr=ip_addr)
        return req

    # 다음 대기 단계 활성화
    waiting = list(
        db.scalars(
            select(ApprovalStep)
            .where(ApprovalStep.request_id == req.id, ApprovalStep.status == "WAITING", ApprovalStep.step_type != "CC")
            .order_by(ApprovalStep.step_order.asc())
        ).all()
    )
    if waiting:
        next_order = waiting[0].step_order
        for ws in waiting:
            if ws.step_order == next_order:
                ws.status = "PENDING"
        write_audit(db, site_id=req.site_id, actor_user_id=actor.id, action="APPROVAL_STEP_APPROVED", resource_type="APPROVAL_REQUEST", resource_id=req.id, after_json={"step_id": target_step.id, "next_order": next_order, "delegated_from": delegated_from}, ip_addr=ip_addr)
        broker.publish(req.site_id, "approval.updated", {"request_id": req.id, "status": "PENDING", "step_order": next_order})
        return req

    _finalize_approved(db, req, actor.id, ip_addr)
    return req


def reject_step(
    db: Session,
    *,
    request_id: str,
    actor: User,
    comment: str,
    ip_addr: str | None = None,
) -> ApprovalRequest:
    if not comment or not comment.strip():
        raise HTTPException(status_code=422, detail="반려 사유는 필수 입력입니다.")
    req = db.scalar(select(ApprovalRequest).where(ApprovalRequest.id == request_id, ApprovalRequest.site_id == actor.site_id))
    if req is None:
        raise HTTPException(status_code=404, detail="결재 문서를 찾을 수 없습니다.")
    if req.status != "PENDING":
        raise HTTPException(status_code=400, detail="결재 대기 상태에서만 반려할 수 있습니다.")
    if req.requester_id == actor.id:
        raise HTTPException(status_code=403, detail="기안자 본인은 반려 처리할 수 없습니다(회수 사용).")

    pending_steps = list(
        db.scalars(select(ApprovalStep).where(ApprovalStep.request_id == req.id, ApprovalStep.status == "PENDING")).all()
    )
    target_step: ApprovalStep | None = None
    delegated_from: str | None = None
    for s in pending_steps:
        if s.assigned_user_id == actor.id:
            target_step = s
            break
        d_from = _find_delegator_for_actor(db, actor.site_id, actor.id, s.assigned_user_id, req.doc_type)
        if d_from:
            target_step = s
            delegated_from = d_from
            break
    if target_step is None:
        raise HTTPException(status_code=403, detail="현재 단계의 결재 권한이 없습니다.")

    now = utcnow()
    target_step.status = "REJECTED"
    target_step.acted_by_user_id = actor.id
    target_step.delegated_from_user_id = delegated_from
    target_step.comment = comment.strip()
    target_step.acted_at = now
    req.status = "REJECTED"
    req.decided_at = now

    if req.target_type == "EVENT" and req.target_id:
        ev = db.scalar(select(Event).where(Event.id == req.target_id, Event.site_id == req.site_id))
        if ev:
            ev.pending_approval_request_id = None
    elif req.target_type == "REPORT" and req.target_id:
        rep = db.scalar(select(Report).where(Report.id == req.target_id, Report.site_id == req.site_id))
        if rep:
            rep.status = "DRAFT"

    write_audit(db, site_id=req.site_id, actor_user_id=actor.id, action="APPROVAL_REJECTED", resource_type="APPROVAL_REQUEST", resource_id=req.id, after_json={"comment": comment.strip()}, ip_addr=ip_addr)
    broker.publish(req.site_id, "approval.updated", {"request_id": req.id, "status": "REJECTED"})
    return req


def withdraw_request(db: Session, *, request_id: str, actor: User, ip_addr: str | None = None) -> ApprovalRequest:
    req = db.scalar(select(ApprovalRequest).where(ApprovalRequest.id == request_id, ApprovalRequest.site_id == actor.site_id))
    if req is None:
        raise HTTPException(status_code=404, detail="결재 문서를 찾을 수 없습니다.")
    if req.requester_id != actor.id:
        raise HTTPException(status_code=403, detail="기안자 본인만 회수할 수 있습니다.")
    if req.status != "PENDING":
        raise HTTPException(status_code=400, detail="대기 중인 문서만 회수할 수 있습니다.")
    acted = db.scalar(
        select(ApprovalStep).where(
            ApprovalStep.request_id == req.id,
            ApprovalStep.status.in_(["APPROVED", "REJECTED"]),
        )
    )
    if acted:
        raise HTTPException(status_code=400, detail="첫 결재가 이미 진행되어 회수할 수 없습니다.")
    req.status = "WITHDRAWN"
    req.decided_at = utcnow()
    if req.target_type == "EVENT" and req.target_id:
        ev = db.scalar(select(Event).where(Event.id == req.target_id, Event.site_id == req.site_id))
        if ev:
            ev.pending_approval_request_id = None
    write_audit(db, site_id=req.site_id, actor_user_id=actor.id, action="APPROVAL_WITHDRAWN", resource_type="APPROVAL_REQUEST", resource_id=req.id, ip_addr=ip_addr)
    broker.publish(req.site_id, "approval.updated", {"request_id": req.id, "status": "WITHDRAWN"})
    return req


def escalate_overdue_steps(db: Session, site_id: str) -> int:
    """미결 due_at 초과 시 원 행 ESCALATED 보존 + 상위 결재자 새 행 추가 (자동 승인 금지, Q33)."""
    now = utcnow()
    pending = list(
        db.scalars(
            select(ApprovalStep).where(
                ApprovalStep.site_id == site_id,
                ApprovalStep.status == "PENDING",
                ApprovalStep.due_at.is_not(None),
            )
        ).all()
    )
    count = 0
    for step in pending:
        due = step.due_at if step.due_at.tzinfo else step.due_at.replace(tzinfo=dt.timezone.utc)
        if due > now:
            continue
        req = db.scalar(select(ApprovalRequest).where(ApprovalRequest.id == step.request_id))
        if not req or req.status != "PENDING":
            continue
        target_role = step.escalate_to_ref or "SITE_ADMIN"
        upper = _pick_user_by_role(db, site_id, target_role, exclude_user_id=req.requester_id)
        if not upper:
            continue
        step.status = "ESCALATED"
        step.escalated_at = now
        db.add(
            ApprovalStep(
                site_id=site_id,
                request_id=req.id,
                step_order=step.step_order,
                step_type=step.step_type,
                assigned_user_id=upper.id,
                escalate_to_ref="SITE_ADMIN",
                status="PENDING",
                due_at=now + dt.timedelta(hours=24),
                comment=f"기한 초과 상위 에스컬레이션 (원 담당: {step.assigned_user_id})",
            )
        )
        write_audit(db, site_id=site_id, actor_user_id=None, action="APPROVAL_ESCALATED", resource_type="APPROVAL_REQUEST", resource_id=req.id, after_json={"old_step_id": step.id, "escalated_to": upper.id})
        count += 1
    return count
