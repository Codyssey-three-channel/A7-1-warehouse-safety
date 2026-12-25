"""수집(Edge/업로드/SSE) · 안전 알림 이벤트 · 공통 전자결재(F-15) API."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/api/events_approvals.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import asyncio
import datetime as dt
import hmac
import json
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, can_handle_alerts, get_current_user, require_roles
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import ensure_utc, utcnow
from app.models import (
    ApprovalDelegation,
    ApprovalRequest,
    ApprovalSnapshot,
    ApprovalStep,
    ApprovalTemplate,
    ApprovalTemplateStep,
    Assignment,
    Camera,
    Detection,
    Event,
    EvidenceAsset,
    EventAction,
    EventStateHistory,
    Inspection,
    NotificationDelivery,
    User,
    Zone,
)
from app.services.alert_confirm import is_important_zone
from app.services.approval_service import (
    DOC_TYPES_FOR,
    check_document_type,
    approve_step,
    compute_diff,
    create_and_submit_request,
    escalate_overdue_steps,
    reject_step,
    withdraw_request,
    write_audit,
)
from app.services.inspection_service import PhotoUnavailable, blurred_event_photo, ingest_frame_and_evaluate, save_asset
from app.services.date_range import kst_days
from app.services.faces import MAX_BOXES, check_boxes
from app.services.photos import read_photo
from app.services.pubsub import broker
from app.services.recurrence import find_recurrences
from app.services.demo_scenes import demo_frame, scene_for
from app.services.video_check import inspect_video

router = APIRouter()
KST = ZoneInfo("Asia/Seoul")


# ---------------------------------------------------------------------------
# Edge Ingest & Upload & SSE
# ---------------------------------------------------------------------------
class EdgeIngestBody(BaseModel):
    camera_id: str
    idempotency_key: str
    captured_at: str
    source_resolution: str = "640x360"
    is_available: bool = True
    error_code: str | None = None
    image_base64: str | None = None
    # 이하 필드는 demo 모드 전용 (production 모드에서는 403 거부)
    scene: str | None = None
    hint_detections: list[dict[str, Any]] | None = None
    force_ambiguous: bool = False
    recheck_fail: bool = False


@router.post("/edge/ingest")
def edge_ingest(
    body: EdgeIngestBody,
    x_edge_token: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    import base64

    settings = get_settings()
    if not x_edge_token or not hmac.compare_digest(x_edge_token, settings.edge_api_token):
        raise HTTPException(status_code=401, detail="유효하지 않은 Edge 토큰입니다.")

    # 운영 모드에서는 모의 시나리오/탐지 힌트 주입 원천 차단
    if not settings.is_demo_mode:
        if body.hint_detections is not None or body.force_ambiguous or body.recheck_fail or body.scene is not None:
            raise HTTPException(status_code=403, detail="production 모드에서는 모의 필드(scene/hint_detections/force_ambiguous/recheck_fail)가 허용되지 않습니다.")

    cam = db.scalar(select(Camera).where(Camera.id == body.camera_id))
    if not cam:
        raise HTTPException(status_code=404, detail="카메라를 찾을 수 없습니다.")
    cap_dt = dt.datetime.fromisoformat(body.captured_at.replace("Z", "+00:00"))

    if not body.is_available:
        img = b""
    elif body.image_base64:
        try:
            img = base64.b64decode(body.image_base64, validate=True)
        except Exception as exc:
            raise HTTPException(status_code=422, detail="유효한 base64 이미지가 아닙니다.") from exc
    elif settings.is_demo_mode:
        scene = scene_for(cam.name, body.scene or "normal")
        if scene is None:
            raise HTTPException(status_code=422, detail=f"없는 시연 장면입니다: {body.scene}")
        img = demo_frame(scene)
    else:
        raise HTTPException(status_code=422, detail="production 모드에서는 실제 프레임(image_base64)이 필수입니다.")

    res = ingest_frame_and_evaluate(
        db,
        site_id=cam.site_id,
        camera=cam,
        image_bytes=img,
        captured_at=cap_dt,
        idempotency_key=body.idempotency_key,
        source_resolution=body.source_resolution,
        hint_detections=body.hint_detections if settings.is_demo_mode else None,
        force_ambiguous=body.force_ambiguous if settings.is_demo_mode else False,
        recheck_fail=body.recheck_fail if settings.is_demo_mode else False,
        is_available=body.is_available,
        error_code=body.error_code,
    )
    db.commit()
    return res


@router.post("/inspections/upload")
async def upload_inspection_image(
    camera_id: str = Form(...),
    file: UploadFile = File(...),
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings = get_settings()
    cam = db.scalar(select(Camera).where(Camera.id == camera_id, Camera.site_id == ctx.site_id))
    if not cam:
        raise HTTPException(status_code=404, detail="카메라를 찾을 수 없습니다.")
    raw = await file.read()
    if len(raw) > settings.max_image_upload_mb * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"이미지 업로드 상한({settings.max_image_upload_mb}MB)을 초과했습니다.")
    if not raw:
        raise HTTPException(status_code=422, detail="빈 파일입니다.")
    now = utcnow()
    idem = f"upload:{cam.id}:{int(now.timestamp()*1000)}"
    res = ingest_frame_and_evaluate(
        db,
        site_id=ctx.site_id,
        camera=cam,
        image_bytes=raw,
        captured_at=now,
        idempotency_key=idem,
        source_resolution="upload",
        uploaded=True,
    )
    db.commit()
    return res


@router.post("/inspections/video")
def upload_inspection_video(
    camera_id: str = Form(...),
    interval_sec: int = Form(default=0, ge=0, le=3600),
    recorded_at: AwareDatetime | None = Form(default=None),
    file: UploadFile = File(...),
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """올린 영상에서 일정한 간격으로 사진을 뽑아 차례로 점검한다 (F-17). interval_sec가 0이면 카메라의 점검 주기를 쓴다."""
    cam = db.scalar(select(Camera).where(Camera.id == camera_id, Camera.site_id == ctx.site_id))
    if not cam:
        raise HTTPException(status_code=404, detail="카메라를 찾을 수 없습니다.")
    return inspect_video(db, ctx.site_id, cam, file.file, interval_sec=interval_sec, recorded_at=recorded_at, actor_user_id=ctx.user.id)


@router.get("/inspections/detection-reuse")
def detection_reuse_stats(
    days: int = Query(default=7, ge=1, le=90),
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """변화 감지 게이트가 생략한(shadow면 생략했을) 추론 수와 shadow 불일치율."""
    rows = db.execute(
        select(Inspection.detection_source, func.count())
        .where(
            Inspection.site_id == ctx.site_id,
            Inspection.detection_source.is_not(None),
            Inspection.captured_at >= utcnow() - dt.timedelta(days=days),
        )
        .group_by(Inspection.detection_source)
    ).all()
    counts = {k: 0 for k in ("DETECTOR", "REUSED", "SHADOW_MATCH", "SHADOW_MISMATCH")} | dict(rows)
    total = sum(counts.values())
    shadow = counts["SHADOW_MATCH"] + counts["SHADOW_MISMATCH"]
    return {
        "mode": get_settings().change_gate_mode,
        "days": days,
        "counts": counts,
        "reusable_rate": round((counts["REUSED"] + shadow) / total, 4) if total else None,
        "shadow_mismatch_rate": round(counts["SHADOW_MISMATCH"] / shadow, 4) if shadow else None,
    }


@router.get("/events/stream")
async def sse_events_stream(
    request: Request,
    ctx: AuthContext = Depends(get_current_user),
) -> StreamingResponse:
    broker.bind_loop(asyncio.get_running_loop())
    queue = broker.subscribe(ctx.site_id)

    async def event_gen():
        try:
            yield f"data: {json.dumps({'type': 'connected', 'site_id': ctx.site_id})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {msg}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            broker.unsubscribe(ctx.site_id, queue)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# Events (당일 종결 vs 조치 필요 분리, Q10/Q21/Q22/Q31)
# ---------------------------------------------------------------------------
@router.get("/events")
def list_events(
    tab: str = Query(default="action_required", pattern="^(today_closed|action_required|all)$"),
    alert_level: str | None = None,
    zone_id: str | None = None,
    assignee_id: str | None = None,
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """담당자는 구역의 주 담당자, 기간은 알림이 처음 생긴 날(한국 시간)이다."""
    stmt = select(Event).where(Event.site_id == ctx.site_id, *kst_days(Event.opened_at, date_from, date_to))
    if assignee_id:
        stmt = stmt.where(Event.zone_id.in_(select(Assignment.target_id).where(Assignment.target_type == "ZONE", Assignment.assignment_role == "PRIMARY", Assignment.user_id == assignee_id)))
    if alert_level:
        stmt = stmt.where(Event.alert_level == alert_level.upper())
    if zone_id:
        stmt = stmt.where(Event.zone_id == zone_id)

    rows = list(db.scalars(stmt.order_by(Event.opened_at.desc())).all())
    today_kst = utcnow().astimezone(KST).date()
    zone_rows = db.scalars(select(Zone).where(Zone.site_id == ctx.site_id)).all()
    zones, priority_zones = {z.id: z.name for z in zone_rows}, {z.id for z in zone_rows if is_important_zone(db, z)}
    assigns = list(db.scalars(select(Assignment).where(Assignment.site_id == ctx.site_id, Assignment.target_type == "ZONE", Assignment.assignment_role == "PRIMARY")).all())
    users = {u.id: u.name for u in db.scalars(select(User).where(User.site_id == ctx.site_id)).all()}
    primary_map = {a.target_id: users.get(a.user_id, "") for a in assigns}

    filtered = []
    for e in rows:
        is_closed = e.action_status in ("RESOLVED", "FALSE_POSITIVE")
        if tab == "action_required" and is_closed:
            continue
        if tab == "today_closed":
            if not is_closed or not e.resolved_at:
                continue
            if ensure_utc(e.resolved_at).astimezone(KST).date() != today_kst:  # type: ignore[union-attr]
                continue
        filtered.append(
            {
                "id": e.id,
                "zone_id": e.zone_id,
                "zone_name": zones.get(e.zone_id, ""),
                "is_priority_zone": e.zone_id in priority_zones,
                "title": e.title,
                "summary": e.summary,
                "alert_level": e.alert_level,
                "inspection_verdict": e.inspection_verdict,
                "absence_subtype": e.absence_subtype,
                "remind_count": e.remind_count,
                "escalated_at": ensure_utc(e.escalated_at).isoformat() if e.escalated_at else None,
                "action_status": e.action_status,
                "human_reason": e.human_reason,
                "valid_until": e.valid_until.isoformat() if e.valid_until else None,
                "is_provisional_alert": e.is_provisional_alert,
                "is_legal_reference": e.is_legal_reference,
                "calibration_missing": e.calibration_missing,
                "detected_qty": e.detected_qty,
                "expected_qty": e.expected_qty,
                "occurrence_count": e.occurrence_count,
                "pending_approval_request_id": e.pending_approval_request_id,
                "primary_assignee": primary_map.get(e.zone_id, ""),
                "opened_at": e.opened_at.isoformat(),
                "acknowledged_at": e.acknowledged_at.isoformat() if e.acknowledged_at else None,
                "last_seen_at": e.last_seen_at.isoformat(),
                "resolved_at": e.resolved_at.isoformat() if e.resolved_at else None,
            }
        )
    mine = {z: can_handle_alerts(db, ctx, z) for z in {f["zone_id"] for f in filtered}}
    shown = {f["id"] for f in filtered}
    handled = _handled(db, [e for e in rows if e.id in shown], users)
    again = find_recurrences(db, [e for e in rows if e.id in shown])
    return [f | {"handled": handled.get(f["id"]), "can_handle": mine[f["zone_id"]], "recurrence": again.get(f["id"])} for f in filtered]


def _handled(db: Session, events: list[Event], users: dict[str, str]) -> dict[str, dict[str, str]]:
    """누가 언제 처리했나 (A9). 여러 사람이 같은 알림을 받아도 처리됐는지 알 수 있게 한다. 아직 열려 있으면 없다."""
    rows = db.scalars(
        select(EventStateHistory)
        .where(EventStateHistory.event_id.in_([e.id for e in events if e.action_status != "ALERT_OPEN"]))
        .order_by(EventStateHistory.changed_at)
    )
    return {h.event_id: {"by": users.get(h.actor_user_id or "", "시스템"), "at": ensure_utc(h.changed_at).isoformat()} for h in rows}


def _overlay_or_raw(db: Session, insp: Inspection) -> str | None:
    """30일이 지난 미결 건은 표시한 사진을 지우고 얼굴을 가린 사진만 남긴다. 그때는 그것을 보여 준다."""
    overlay = db.get(EvidenceAsset, insp.overlay_asset_id) if insp.overlay_asset_id else None
    return overlay.id if overlay and not overlay.deleted_at else insp.raw_asset_id


@router.get("/events/{event_id}")
def get_event_detail(event_id: str, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    e = db.scalar(select(Event).where(Event.id == event_id, Event.site_id == ctx.site_id))
    if not e:
        raise HTTPException(status_code=404, detail="이벤트를 찾을 수 없습니다.")
    zone = db.scalar(select(Zone).where(Zone.id == e.zone_id))
    insp = db.scalar(select(Inspection).where(Inspection.id == e.inspection_id))
    dets = list(db.scalars(select(Detection).where(Detection.inspection_id == e.inspection_id)).all())
    hist = list(db.scalars(select(EventStateHistory).where(EventStateHistory.event_id == e.id).order_by(EventStateHistory.changed_at.asc())).all())
    acts = list(db.scalars(select(EventAction).where(EventAction.event_id == e.id).order_by(EventAction.created_at.asc())).all())
    dels = list(db.scalars(select(NotificationDelivery).where(NotificationDelivery.event_id == e.id).order_by(NotificationDelivery.sent_at.asc())).all())
    users = {u.id: u.name for u in db.scalars(select(User).where(User.site_id == ctx.site_id)).all()}
    return {
        "event": {
            "id": e.id,
            "zone_id": e.zone_id,
            "zone_name": zone.name if zone else "",
            "title": e.title,
            "summary": e.summary,
            "alert_level": e.alert_level,
            "inspection_verdict": e.inspection_verdict,
            "absence_subtype": e.absence_subtype,
            "remind_count": e.remind_count,
            "escalated_at": ensure_utc(e.escalated_at).isoformat() if e.escalated_at else None,
            "action_status": e.action_status,
            "human_reason": e.human_reason,
            "valid_until": e.valid_until.isoformat() if e.valid_until else None,
            "is_provisional_alert": e.is_provisional_alert,
            "is_legal_reference": e.is_legal_reference,
            "calibration_missing": e.calibration_missing,
            "detected_qty": e.detected_qty,
            "expected_qty": e.expected_qty,
            "occurrence_count": e.occurrence_count,
            "pending_approval_request_id": e.pending_approval_request_id,
            "opened_at": e.opened_at.isoformat(),
            "acknowledged_at": e.acknowledged_at.isoformat() if e.acknowledged_at else None,
            "last_seen_at": e.last_seen_at.isoformat(),
            "resolved_at": e.resolved_at.isoformat() if e.resolved_at else None,
            "handled": _handled(db, [e], users).get(e.id),
            "can_handle": can_handle_alerts(db, ctx, e.zone_id),
            "recurrence": find_recurrences(db, [e]).get(e.id),
        },
        "evidence": {
            "raw_asset_id": insp.raw_asset_id if insp else None,
            "overlay_asset_id": _overlay_or_raw(db, insp) if insp else None,
            "recheck_asset_id": insp.recheck_asset_id if insp else None,
            "observation_status": insp.observation_status if insp else None,
            "recheck_attempted": insp.recheck_attempted if insp else False,
            "recheck_result": insp.recheck_result if insp else None,
            "model_id": insp.model_id if insp else None,
            "model_version": insp.model_version if insp else None,
        },
        "detections": [
            {
                "class_name": d.class_name,
                "confidence": round(d.confidence, 3),
                "bbox_json": d.bbox_json,
                "footpoint_px_json": d.footpoint_px_json,
                "footpoint_cm_json": d.footpoint_cm_json,
                "margin_distance_cm": d.margin_distance_cm,
            }
            for d in dets
        ],
        "history": [
            {"from_status": h.from_status, "to_status": h.to_status, "actor": users.get(h.actor_user_id or "", "시스템"), "note": h.note, "changed_at": h.changed_at.isoformat()}
            for h in hist
        ],
        "actions": [
            {"id": a.id, "action_type": a.action_type, "actor": users.get(a.actor_user_id, ""), "content": a.content, "photo_asset_id": a.evidence_asset_id, "created_at": a.created_at.isoformat()}
            for a in acts
        ],
        "deliveries": [
            {"channel": d.channel, "status": d.status, "error_message": d.error_message, "sent_at": d.sent_at.isoformat()}
            for d in dels
        ],
    }


NOT_MY_ZONE = "맡은 구역의 알림만 처리할 수 있습니다. 구역 담당자나 관리자에게 알려 주세요."


def _check_not_readonly(ctx: AuthContext) -> None:
    if not ctx.has_any("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER", "ZONE_ASSIGNEE"):
        raise HTTPException(status_code=403, detail="열람 전용 계정은 조치할 수 없습니다.")


def _event_to_handle(db: Session, ctx: AuthContext, event_id: str | None) -> Event:
    """구역 담당자는 맡은 구역의 알림만 처리한다 (C3, 이슈 51)."""
    _check_not_readonly(ctx)
    e = db.scalar(select(Event).where(Event.id == event_id, Event.site_id == ctx.site_id))
    if not e:
        raise HTTPException(status_code=404, detail="이벤트를 찾을 수 없습니다.")
    if not can_handle_alerts(db, ctx, e.zone_id):
        raise HTTPException(status_code=403, detail=NOT_MY_ZONE)
    return e


@router.post("/events/{event_id}/ack")
def ack_event(event_id: str, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    e = _event_to_handle(db, ctx, event_id)
    old = e.action_status
    if e.action_status == "ALERT_OPEN":
        e.action_status = "ACKNOWLEDGED"
    if e.acknowledged_at is None:
        e.acknowledged_at = utcnow()
    db.add(EventAction(site_id=ctx.site_id, event_id=e.id, actor_user_id=ctx.user.id, action_type="ACK", content="알림 확인"))
    db.add(EventStateHistory(site_id=ctx.site_id, event_id=e.id, from_status=old, to_status=e.action_status, actor_user_id=ctx.user.id, note="담당자 확인"))
    db.commit()
    broker.publish(ctx.site_id, "event.updated", {"event_id": e.id, "action_status": e.action_status})
    return {"id": e.id, "action_status": e.action_status, "acknowledged_at": e.acknowledged_at.isoformat()}


def _set_reason(db: Session, e: Event, ctx: AuthContext, reason: str, valid_hours: float, note: str) -> None:
    e.human_reason = reason
    old = e.action_status
    if reason in ("IN_USE", "MOVING_WORK"):
        max_hours = get_settings().priority_in_use_max_min / 60 if _is_priority_case(db, e) else 24.0
        e.valid_until = utcnow() + dt.timedelta(hours=min(max_hours, max(0.5, valid_hours)))
        if e.action_status == "ALERT_OPEN":
            e.action_status = "ACKNOWLEDGED"
    db.add(EventAction(site_id=ctx.site_id, event_id=e.id, actor_user_id=ctx.user.id, action_type="REASON", content=f"{reason} ({note})"))
    db.add(EventStateHistory(site_id=ctx.site_id, event_id=e.id, from_status=old, to_status=e.action_status, actor_user_id=ctx.user.id, note=f"사유 지정: {reason}"))


def _is_priority_case(db: Session, e: Event) -> bool:
    return e.alert_level == "PRIORITY" or is_important_zone(db, db.get(Zone, e.zone_id))


class BulkInUseBody(BaseModel):
    event_ids: list[str] = Field(min_length=1, max_length=100)
    valid_hours: float = Field(default=2.0, gt=0, le=24)
    note: str = ""


@router.post("/events/bulk-in-use")
def bulk_in_use(body: BulkInUseBody, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """일반 구역의 알림 여러 건을 한 번에 '사용 중'으로 한다. 중요 구역은 건별로만 처리한다 (A5)."""
    _check_not_readonly(ctx)
    done, skipped = [], []
    for e in db.scalars(select(Event).where(Event.id.in_(body.event_ids), Event.site_id == ctx.site_id)):
        if not can_handle_alerts(db, ctx, e.zone_id):
            skipped.append({"id": e.id, "title": e.title, "reason": "맡은 구역이 아닙니다."})
        elif _is_priority_case(db, e):
            skipped.append({"id": e.id, "title": e.title, "reason": "중요 구역은 건별로 처리하세요."})
        elif e.action_status not in ("ALERT_OPEN", "ACKNOWLEDGED", "IN_PROGRESS"):
            skipped.append({"id": e.id, "title": e.title, "reason": "이미 끝났거나 정상으로 돌아온 건입니다."})
        else:
            _set_reason(db, e, ctx, "IN_USE", body.valid_hours, body.note)
            done.append(e.id)
    db.commit()
    for event_id in done:
        broker.publish(ctx.site_id, "event.updated", {"event_id": event_id, "action_status": "ACKNOWLEDGED"})
    message = f"{len(done)}건을 '사용 중'으로 처리했습니다." + (f" {len(skipped)}건은 제외했습니다: {skipped[0]['reason']}" if skipped else "")
    return {"updated": done, "skipped": skipped, "message": message}


@router.get("/events/{event_id}/blurred-photo")
def get_blurred_photo(event_id: str, box: list[str] = Query(default=[], max_length=MAX_BOXES), ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> Response:
    """보고서에 넣기 전에 얼굴이 가려졌는지 사람이 확인하는 사진. box=x1,y1,x2,y2 는 직접 더 가릴 곳이다."""
    try:
        boxes = check_boxes([[float(v) for v in b.split(",")] for b in box])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="가릴 네모가 올바르지 않습니다.") from exc
    e = db.scalar(select(Event).where(Event.id == event_id, Event.site_id == ctx.site_id))
    if not e:
        raise HTTPException(status_code=404, detail="이벤트를 찾을 수 없습니다.")
    try:
        return Response(content=blurred_event_photo(db, e, boxes), media_type="image/png", headers={"Cache-Control": "no-store"})
    except PhotoUnavailable as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class VerdictBody(BaseModel):
    human_reason: str  # IN_USE / MOVING_WORK / MISPLACED_VIOLATION / FALSE_POSITIVE / UNVERIFIABLE
    valid_hours: float = 2.0
    note: str = ""


@router.post("/events/{event_id}/verdict")
def set_event_verdict(
    event_id: str,
    body: VerdictBody,
    ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _check_not_readonly(ctx)
    allowed_reasons = {"IN_USE", "MOVING_WORK", "MISPLACED_VIOLATION", "FALSE_POSITIVE", "UNVERIFIABLE"}
    reason = body.human_reason.upper()
    if reason not in allowed_reasons:
        raise HTTPException(status_code=422, detail=f"유효하지 않은 사유입니다: {reason}")
    e = _event_to_handle(db, ctx, event_id)

    if reason == "FALSE_POSITIVE":
        # 오탐 확정은 직접 종결 금지 -> 반드시 F-15 결재 상신 (Q22, Q23)
        req = create_and_submit_request(
            db,
            site_id=ctx.site_id,
            requester=ctx.user,
            doc_type="FALSE_POSITIVE",
            target_type="EVENT",
            target_id=e.id,
            title=f"[오탐 확정] {e.title}",
            reason=body.note or "현장 확인 결과 오탐 판단 — 결재 승인 요청",
            draft_payload={"alert_level": e.alert_level, "requested_reason": "FALSE_POSITIVE", "note": body.note},
            zone_id=e.zone_id,
        )
        db.commit()
        return {"status": "PENDING_APPROVAL", "approval_request_id": req.id, "message": "오탐 확정은 F-15 결재 승인 후 종결됩니다."}

    _set_reason(db, e, ctx, reason, body.valid_hours, body.note)
    db.commit()
    broker.publish(ctx.site_id, "event.updated", {"event_id": e.id, "action_status": e.action_status})
    return {"id": e.id, "human_reason": e.human_reason, "valid_until": ensure_utc(e.valid_until).isoformat() if e.valid_until else None}


_ALLOWED_ACTION_TYPES = {
    "ACK",
    "REASON",
    "MITIGATE",
    "EXTEND_TTL",
    "POST_ACTION",
    "CLOSE_REQUEST",
    "FP_REQUEST",
}


class ActionBody(BaseModel):
    content: str
    action_type: str = "MITIGATE"


@router.post("/events/{event_id}/actions")
def add_event_action(event_id: str, body: ActionBody, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    _check_not_readonly(ctx)
    act_type = body.action_type.upper()
    if act_type not in _ALLOWED_ACTION_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"허용되지 않는 action_type 입니다: {act_type} (허용: {sorted(_ALLOWED_ACTION_TYPES)})",
        )
    return _save_action(db, ctx, event_id, act_type, body.content)


@router.post("/events/{event_id}/action-photo")
def add_action_photo(
    event_id: str,
    content: str = Form(default="", max_length=2000),
    file: UploadFile = File(...),
    ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """조치한 뒤의 사진을 조치 기록에 붙인다. 다른 증거 사진처럼 30일 보관한다 (B3)."""
    _check_not_readonly(ctx)
    return _save_action(db, ctx, event_id, "MITIGATE", content.strip() or "조치 사진", read_photo(file))


def _save_action(db: Session, ctx: AuthContext, event_id: str, act_type: str, content: str, photo: tuple[bytes, str, str] | None = None) -> dict[str, Any]:
    e = _event_to_handle(db, ctx, event_id)
    asset = save_asset(db, site_id=ctx.site_id, kind="ACTION", data=photo[0], ext=photo[1], mime_type=photo[2]) if photo else None
    old = e.action_status
    if e.action_status in ("ALERT_OPEN", "ACKNOWLEDGED"):
        e.action_status = "IN_PROGRESS"
    act = EventAction(site_id=ctx.site_id, event_id=e.id, actor_user_id=ctx.user.id, action_type=act_type, content=content, evidence_asset_id=asset.id if asset else None)
    db.add(act)
    db.add(EventStateHistory(site_id=ctx.site_id, event_id=e.id, from_status=old, to_status=e.action_status, actor_user_id=ctx.user.id, note=content[:200]))
    db.commit()
    broker.publish(ctx.site_id, "event.updated", {"event_id": e.id, "action_status": e.action_status})
    return {"id": act.id, "action_status": e.action_status}


class ResolveBody(BaseModel):
    note: str = "현장 조치 완료"


@router.post("/events/{event_id}/resolve")
def resolve_event(event_id: str, body: ResolveBody, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    e = _event_to_handle(db, ctx, event_id)
    if e.alert_level == "PRIORITY":
        # '우선 확인' 최종 종결은 F-15 결재 필수 (Q23, Q27)
        req = create_and_submit_request(
            db,
            site_id=ctx.site_id,
            requester=ctx.user,
            doc_type="ACTION_CLOSE",
            target_type="EVENT",
            target_id=e.id,
            title=f"[우선 확인 종결] {e.title}",
            reason=body.note,
            draft_payload={"alert_level": e.alert_level, "note": body.note},
            zone_id=e.zone_id,
        )
        db.commit()
        return {"status": "PENDING_APPROVAL", "approval_request_id": req.id, "message": "'우선 확인' 최종 종결은 F-15 결재 승인 후 반영됩니다."}

    old = e.action_status
    e.action_status = "RESOLVED"
    e.is_provisional_alert = False
    e.resolved_at = utcnow()
    db.add(EventStateHistory(site_id=ctx.site_id, event_id=e.id, from_status=old, to_status="RESOLVED", actor_user_id=ctx.user.id, note=body.note))
    db.commit()
    broker.publish(ctx.site_id, "event.updated", {"event_id": e.id, "action_status": "RESOLVED"})
    return {"id": e.id, "action_status": "RESOLVED"}


@router.post("/events/{event_id}/recheck")
def manual_recheck(event_id: str, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    from app.services.adapters import get_detector_adapter, get_storage_adapter
    from app.services.inspection_service import _classify_observation

    e = _event_to_handle(db, ctx, event_id)
    insp = db.scalar(select(Inspection).where(Inspection.id == e.inspection_id))
    recheck_result = "UNVERIFIABLE"
    note = "수동 재확인 대상 원본 이미지가 없어 확인 불가 유지"
    if insp:
        asset_id = insp.recheck_asset_id or insp.raw_asset_id
        asset = db.scalar(select(EvidenceAsset).where(EvidenceAsset.id == asset_id)) if asset_id else None
        raw_bytes = get_storage_adapter().read_bytes(asset.storage_key, bucket=asset.bucket) if asset and asset.deleted_at is None else None
        if raw_bytes:
            try:
                detector = get_detector_adapter()
                dets = detector.detect(raw_bytes, get_settings().detector_confidence)
                recheck_result = _classify_observation(dets)
                note = f"수동 고해상도 재확인 완료 ({detector.model_id} → {recheck_result})"
            except Exception as exc:
                recheck_result = "UNVERIFIABLE"
                note = f"수동 재확인 실패(정상 치환 금지): {str(exc)[:120]}"
        insp.recheck_attempted = True
        insp.recheck_result = recheck_result
    db.add(EventAction(site_id=ctx.site_id, event_id=e.id, actor_user_id=ctx.user.id, action_type="MITIGATE", content=note))
    db.commit()
    return {"event_id": e.id, "recheck_result": recheck_result}


# ---------------------------------------------------------------------------
# F-15 Approvals (5탭 결재함 · 결재선 · 대결 · 에스컬레이션 · 스냅샷)
# ---------------------------------------------------------------------------
@router.get("/approvals")
def list_approvals(
    tab: str = Query(default="inbox", pattern="^(inbox|submitted|completed|rejected|cc|all)$"),
    ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    reqs = list(
        db.scalars(select(ApprovalRequest).where(ApprovalRequest.site_id == ctx.site_id).order_by(ApprovalRequest.created_at.desc())).all()
    )
    users = {u.id: u.name for u in db.scalars(select(User).where(User.site_id == ctx.site_id)).all()}
    all_steps = list(db.scalars(select(ApprovalStep).where(ApprovalStep.site_id == ctx.site_id)).all())
    steps_by_req: dict[str, list[ApprovalStep]] = {}
    for s in all_steps:
        steps_by_req.setdefault(s.request_id, []).append(s)
    snaps = {sn.request_id: sn.sha256_hash for sn in db.scalars(select(ApprovalSnapshot).where(ApprovalSnapshot.site_id == ctx.site_id)).all()}

    out = []
    for r in reqs:
        r_steps = steps_by_req.get(r.id, [])
        is_my_pending = r.status == "PENDING" and any(s.status == "PENDING" and s.assigned_user_id == ctx.user.id for s in r_steps)
        is_my_cc = any(s.step_type == "CC" and s.assigned_user_id == ctx.user.id for s in r_steps)
        if tab == "inbox" and not is_my_pending:
            continue
        if tab == "submitted" and not (r.requester_id == ctx.user.id and r.status in ("DRAFT", "PENDING")):
            continue
        if tab == "completed" and r.status != "APPROVED":
            continue
        if tab == "rejected" and r.status not in ("REJECTED", "WITHDRAWN"):
            continue
        if tab == "cc" and not is_my_cc:
            continue
        out.append(
            {
                "id": r.id,
                "doc_type": r.doc_type,
                "target_type": r.target_type,
                "target_id": r.target_id,
                "title": r.title,
                "reason": r.reason,
                "status": r.status,
                "revision_no": r.revision_no,
                "requester_id": r.requester_id,
                "requester_name": users.get(r.requester_id, ""),
                "snapshot_sha256": snaps.get(r.id),
                "submitted_at": r.submitted_at.isoformat() if r.submitted_at else None,
                "decided_at": r.decided_at.isoformat() if r.decided_at else None,
                "created_at": r.created_at.isoformat(),
            }
        )
    return out


@router.get("/approvals/{request_id}")
def get_approval_detail(request_id: str, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    r = db.scalar(select(ApprovalRequest).where(ApprovalRequest.id == request_id, ApprovalRequest.site_id == ctx.site_id))
    if not r:
        raise HTTPException(status_code=404, detail="결재 문서를 찾을 수 없습니다.")
    users = {u.id: u.name for u in db.scalars(select(User).where(User.site_id == ctx.site_id)).all()}
    steps = list(
        db.scalars(select(ApprovalStep).where(ApprovalStep.request_id == r.id).order_by(ApprovalStep.step_order.asc())).all()
    )
    snap = db.scalar(select(ApprovalSnapshot).where(ApprovalSnapshot.request_id == r.id))
    return {
        "request": {
            "id": r.id,
            "doc_type": r.doc_type,
            "target_type": r.target_type,
            "target_id": r.target_id,
            "target_version": r.target_version,
            "title": r.title,
            "reason": r.reason,
            "status": r.status,
            "revision_no": r.revision_no,
            "previous_request_id": r.previous_request_id,
            "requester_id": r.requester_id,
            "requester_name": users.get(r.requester_id, ""),
            "before_payload_json": r.before_payload_json,
            "draft_payload_json": r.draft_payload_json,
            "diff": compute_diff(r.before_payload_json, r.draft_payload_json),
            "submitted_at": r.submitted_at.isoformat() if r.submitted_at else None,
            "decided_at": r.decided_at.isoformat() if r.decided_at else None,
        },
        "steps": [
            {
                "id": s.id,
                "step_order": s.step_order,
                "step_type": s.step_type,
                "assigned_user_id": s.assigned_user_id,
                "assigned_user_name": users.get(s.assigned_user_id, ""),
                "acted_by_user_name": users.get(s.acted_by_user_id or "", "") if s.acted_by_user_id else None,
                "delegated_from_user_name": users.get(s.delegated_from_user_id or "", "") if s.delegated_from_user_id else None,
                "status": s.status,
                "comment": s.comment,
                "due_at": s.due_at.isoformat() if s.due_at else None,
                "acted_at": s.acted_at.isoformat() if s.acted_at else None,
            }
            for s in steps
        ],
        "snapshot": {
            "id": snap.id,
            "sha256_hash": snap.sha256_hash,
            "revision_no": snap.revision_no,
            "created_at": snap.created_at.isoformat(),
        }
        if snap
        else None,
    }


class ApprovalCreateBody(BaseModel):
    doc_type: str
    target_type: str
    target_id: str | None = None
    title: str
    reason: str = ""
    draft_payload_json: dict[str, Any] = Field(default_factory=dict)
    zone_id: str | None = None
    submit_now: bool = True


@router.post("/approvals")
def create_approval(body: ApprovalCreateBody, request: Request, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    _check_not_readonly(ctx)
    check_document_type(body.doc_type, body.target_type)
    if body.target_type == "EVENT":
        _event_to_handle(db, ctx, body.target_id)
    req = create_and_submit_request(
        db,
        site_id=ctx.site_id,
        requester=ctx.user,
        doc_type=body.doc_type,
        target_type=body.target_type,
        target_id=body.target_id,
        title=body.title,
        reason=body.reason,
        draft_payload=body.draft_payload_json,
        zone_id=body.zone_id,
        submit_now=body.submit_now,
        ip_addr=request.client.host if request.client else None,
    )
    db.commit()
    return {"id": req.id, "status": req.status, "revision_no": req.revision_no}


class StepActionBody(BaseModel):
    comment: str = ""


@router.post("/approvals/{request_id}/approve")
def api_approve(request_id: str, body: StepActionBody, request: Request, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    req = approve_step(db, request_id=request_id, actor=ctx.user, comment=body.comment, ip_addr=request.client.host if request.client else None)
    db.commit()
    return {"id": req.id, "status": req.status}


@router.post("/approvals/{request_id}/reject")
def api_reject(request_id: str, body: StepActionBody, request: Request, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    req = reject_step(db, request_id=request_id, actor=ctx.user, comment=body.comment, ip_addr=request.client.host if request.client else None)
    db.commit()
    return {"id": req.id, "status": req.status}


@router.post("/approvals/{request_id}/withdraw")
def api_withdraw(request_id: str, request: Request, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    req = withdraw_request(db, request_id=request_id, actor=ctx.user, ip_addr=request.client.host if request.client else None)
    db.commit()
    return {"id": req.id, "status": req.status}


class ResubmitBody(BaseModel):
    reason: str = "수정 재상신"
    draft_payload_json: dict[str, Any] | None = None


@router.post("/approvals/{request_id}/resubmit")
def api_resubmit(request_id: str, body: ResubmitBody, request: Request, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    prev = db.scalar(select(ApprovalRequest).where(ApprovalRequest.id == request_id, ApprovalRequest.site_id == ctx.site_id))
    if not prev:
        raise HTTPException(status_code=404, detail="이전 결재 문서를 찾을 수 없습니다.")
    if prev.requester_id != ctx.user.id:
        raise HTTPException(status_code=403, detail="기안자 본인만 재상신할 수 있습니다.")
    if prev.status not in ("REJECTED", "WITHDRAWN"):
        raise HTTPException(status_code=400, detail="반려 또는 회수된 문서만 재상신할 수 있습니다.")
    if prev.target_type == "EVENT":
        _event_to_handle(db, ctx, prev.target_id)
    req = create_and_submit_request(
        db,
        site_id=ctx.site_id,
        requester=ctx.user,
        doc_type=prev.doc_type,
        target_type=prev.target_type,
        target_id=prev.target_id,
        title=f"{prev.title} (v{prev.revision_no + 1})",
        reason=body.reason,
        draft_payload=body.draft_payload_json or prev.draft_payload_json,
        previous_request_id=prev.id,
        ip_addr=request.client.host if request.client else None,
    )
    db.commit()
    return {"id": req.id, "status": req.status, "revision_no": req.revision_no}


@router.post("/approvals/escalate-overdue")
def api_escalate_overdue(ctx: AuthContext = Depends(require_roles("SITE_ADMIN")), db: Session = Depends(get_db)) -> dict[str, int]:
    cnt = escalate_overdue_steps(db, ctx.site_id)
    db.commit()
    return {"escalated_count": cnt}


@router.get("/approval-templates")
def list_templates(ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    tmpls = list(db.scalars(select(ApprovalTemplate).where(ApprovalTemplate.site_id == ctx.site_id)).all())
    out = []
    for t in tmpls:
        steps = list(
            db.scalars(select(ApprovalTemplateStep).where(ApprovalTemplateStep.template_id == t.id).order_by(ApprovalTemplateStep.step_order.asc())).all()
        )
        out.append(
            {
                "id": t.id,
                "doc_type": t.doc_type,
                "name": t.name,
                "policy_mode": t.policy_mode,
                "is_active": t.is_active,
                "steps": [
                    {
                        "step_order": s.step_order,
                        "step_type": s.step_type,
                        "assignee_ref": s.assignee_ref,
                        "due_hours": s.due_hours,
                        "remind_hours": s.remind_hours,
                        "escalate_to_ref": s.escalate_to_ref,
                    }
                    for s in steps
                ],
            }
        )
    return out


class DelegationCreateBody(BaseModel):
    delegate_user_id: str
    doc_type: str | None = None  # 비우면 모든 문서
    valid_from: AwareDatetime
    valid_to: AwareDatetime
    reason: str = Field(default="부재중 대결 위임", max_length=500)


@router.get("/approval-delegations")
def list_delegations(ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    users = {u.id: u.name for u in db.scalars(select(User).where(User.site_id == ctx.site_id)).all()}
    rows = db.scalars(select(ApprovalDelegation).where(ApprovalDelegation.site_id == ctx.site_id)).all()
    return [
        {
            "id": d.id,
            "delegator_user_id": d.delegator_user_id,
            "delegator_name": users.get(d.delegator_user_id, ""),
            "delegate_user_id": d.delegate_user_id,
            "delegate_name": users.get(d.delegate_user_id, ""),
            "doc_type": d.doc_type,
            "valid_from": ensure_utc(d.valid_from).isoformat(),
            "valid_to": ensure_utc(d.valid_to).isoformat(),
            "reason": d.reason,
            "is_active": d.is_active,
        }
        for d in rows
    ]


@router.post("/approval-delegations")
def create_delegation(body: DelegationCreateBody, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    _check_not_readonly(ctx)
    if body.delegate_user_id == ctx.user.id:
        raise HTTPException(status_code=422, detail="본인에게 대결을 위임할 수 없습니다.")
    if not db.scalar(select(User.id).where(User.id == body.delegate_user_id, User.site_id == ctx.site_id, User.is_active.is_(True))):
        raise HTTPException(status_code=422, detail="같은 사업장의 사용자에게만 위임할 수 있습니다.")
    if body.doc_type and body.doc_type not in set().union(*DOC_TYPES_FOR.values()):
        raise HTTPException(status_code=422, detail="없는 문서 종류입니다.")
    vf, vt = body.valid_from.astimezone(dt.timezone.utc), body.valid_to.astimezone(dt.timezone.utc)
    if vt <= vf:
        raise HTTPException(status_code=422, detail="종료 시각은 시작 시각보다 이후여야 합니다.")
    if vt <= utcnow():
        raise HTTPException(status_code=422, detail="이미 지난 기간입니다.")
    d = ApprovalDelegation(
        site_id=ctx.site_id,
        delegator_user_id=ctx.user.id,
        delegate_user_id=body.delegate_user_id,
        doc_type=body.doc_type,
        valid_from=vf,
        valid_to=vt,
        reason=body.reason,
    )
    db.add(d)
    db.flush()
    write_audit(db, site_id=ctx.site_id, actor_user_id=ctx.user.id, action="DELEGATION_CREATED", resource_type="APPROVAL_DELEGATION", resource_id=d.id, after_json={"delegate_user_id": body.delegate_user_id, "doc_type": body.doc_type, "valid_from": vf.isoformat(), "valid_to": vt.isoformat()})
    db.commit()
    return {"id": d.id, "is_active": d.is_active}


@router.post("/approval-delegations/{delegation_id}/end")
def end_delegation(delegation_id: str, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """맡긴 사람이 일찍 돌아오면 기간이 남아도 끝낸다."""
    d = db.scalar(select(ApprovalDelegation).where(ApprovalDelegation.id == delegation_id, ApprovalDelegation.site_id == ctx.site_id))
    if not d:
        raise HTTPException(status_code=404, detail="대리 결재를 찾을 수 없습니다.")
    if d.delegator_user_id != ctx.user.id and not ctx.has_any("SITE_ADMIN"):
        raise HTTPException(status_code=403, detail="맡긴 사람이나 사업장 관리자만 끝낼 수 있습니다.")
    if d.is_active:
        d.is_active = False
        write_audit(db, site_id=ctx.site_id, actor_user_id=ctx.user.id, action="DELEGATION_ENDED", resource_type="APPROVAL_DELEGATION", resource_id=d.id, before_json={"is_active": True}, after_json={"is_active": False})
    db.commit()
    return {"id": d.id, "is_active": d.is_active}
