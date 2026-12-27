"""점검 수집 · 1회 팬아웃 · 비동기 2단계 재확인 · 이벤트 상태 머신 · 보고서/보존 서비스."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/services/inspection_service.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import datetime as dt
import hashlib
import io
import logging
from collections.abc import Iterable
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from PIL import Image, ImageFilter

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import ensure_utc, utcnow
from app.models import (
    Assignment,
    Camera,
    CameraCalibration,
    Detection,
    DeviceHealth,
    Event,
    EventStateHistory,
    EvidenceAsset,
    Inspection,
    NotificationDelivery,
    NotificationPolicy,
    PlannedUse,
    ObjectProfile,
    User,
    Zone,
    ZoneRule,
    ZoneSchedule,
    new_uuid,
)
from app.services.adapters import DetectionResult, get_detector_adapter, get_storage_adapter, known_classes, send_notification
from app.services.approval_service import write_audit
from app.services.alert_confirm import (
    ACTIVE_STATUSES,
    AMBIGUOUS,
    LEVEL_ORDER,
    OPEN_STATUSES,
    RuleContext,
    get_streak,
    is_important_zone,
    is_late,
    needs_real_detection,
    observe,
    state_of,
    verdict_of,
)
from app.services.camera_moved import watch_camera
from app.services.change_gate import GateDecision, closest_light, compare_frames, parse_ignore_rects
from app.services.faces import BLUR_SCORE, FaceModelMissing, find_faces
from app.services.pubsub import broker
from app.services.record_retention import log_disposal
from app.services.recurrence import find_recurrences
from app.services.registered_look import FOUND_BY, LookUnavailable, add_registered
from app.services.zone_inspector import CannotInspect, ZoneResult, ZoneSpec, get_zone_inspector, judge
from app.services.scene_renderer import render_overlay

KST = ZoneInfo("Asia/Seoul")
LEVEL_LABELS = {"PRIORITY": "우선 확인", "NEEDS_REVIEW": "확인 필요", "CAUTION": "주의"}
log = logging.getLogger(__name__)


def _compute_weights_sha256(weights_path: str) -> str | None:
    if not weights_path:
        return None
    p = Path(weights_path)
    if not p.is_file():
        return None
    stat = p.stat()
    return _hash_file(str(p), stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=4)
def _hash_file(path: str, _mtime_ns: int, _size: int) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _apply_person_face_blur(image_bytes: bytes, detections: list[DetectionResult], faces: list[list[float]] | None = None) -> tuple[bytes, bool]:
    """찾은 사람의 위쪽 35%와 얼굴 모델이 찾은 네모(faces)를 흐리게 한다."""
    regions = [
        [d["bbox_xyxy"][0], d["bbox_xyxy"][1], d["bbox_xyxy"][2], d["bbox_xyxy"][1] + (d["bbox_xyxy"][3] - d["bbox_xyxy"][1]) * 0.35]
        for d in detections
        if str(d.get("class_name", "")).strip().lower() == "person"
        and isinstance(d.get("bbox_xyxy"), list)
        and len(d["bbox_xyxy"]) == 4
    ] + (faces or [])
    if not regions or not image_bytes:
        return image_bytes, False
    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    except Exception:
        return image_bytes, False
    w, h = img.size
    applied = False
    for bx in regions:
        x1, y1, x2, y2 = map(float, bx)
        ix1 = max(0, min(w - 1, int(x1)))
        iy1 = max(0, min(h - 1, int(y1)))
        ix2 = max(ix1 + 1, min(w, int(x2)))
        iy2 = max(iy1 + 1, min(h, int(y2)))
        if ix2 > ix1 and iy2 > iy1:
            # 가까이 찍힌 큰 얼굴은 고정된 세기로는 알아볼 수 있어 크기에 맞춘다
            crop = img.crop((ix1, iy1, ix2, iy2)).filter(ImageFilter.GaussianBlur(radius=max(10, (ix2 - ix1) / 6)))
            img.paste(crop, (ix1, iy1, ix2, iy2))
            applied = True
    if not applied:
        return image_bytes, False
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue(), True


def blurred_event_photo(db: Session, event: Event, boxes: list[list[float]] | None = None) -> bytes:
    """알림 때 찍은 사진에서 사람의 얼굴 부분을 가린 사본. 밖으로 나가는 보고서에 쓴다 (B2). 원본은 바꾸지 않는다.

    boxes는 자동으로 못 가린 얼굴을 담당자가 화면에서 직접 그린 네모(픽셀 x1, y1, x2, y2)다.
    """
    detector = get_detector_adapter()
    known = known_classes(detector)
    if known is not None and "person" not in known:
        raise PhotoUnavailable("지금 모델은 사람을 찾지 못해 얼굴을 가릴 수 없습니다.")
    insp = db.get(Inspection, event.inspection_id) if event.inspection_id else None
    asset = db.get(EvidenceAsset, insp.raw_asset_id) if insp and insp.raw_asset_id else None
    data = None if asset is None or asset.deleted_at else get_storage_adapter().read_bytes(asset.storage_key, bucket=asset.bucket)
    if not data:
        raise PhotoUnavailable("알림 사진이 없거나 보관 기간이 지났습니다.")
    # 흐릿한 사람도 가리도록 점검 때보다 낮은 신뢰도로 다시 찾는다
    try:
        faces = find_faces(data, BLUR_SCORE)
    except FaceModelMissing as exc:
        raise PhotoUnavailable(str(exc)) from exc
    # 가릴 것이 없어도 PNG로 다시 저장한다. 원본의 촬영 정보(위치 등)가 나가지 않고, 화면에서 그린 네모와 방향도 맞는다
    blurred, applied = _apply_person_face_blur(data, detector.detect(data, 0.10), faces + (boxes or []))
    if applied:
        return blurred
    try:
        out = io.BytesIO()
        Image.open(io.BytesIO(data)).convert("RGB").save(out, format="PNG")
    except Exception as exc:
        raise PhotoUnavailable("알림 사진을 열 수 없습니다.") from exc
    return out.getvalue()


class PhotoUnavailable(Exception):
    pass


def save_asset(
    db: Session,
    *,
    site_id: str,
    kind: str,
    data: bytes,
    ext: str = "png",
    mime_type: str = "image/png",
    is_pinned: bool = False,
    blur_applied: bool = False,
) -> EvidenceAsset:
    settings = get_settings()
    storage = get_storage_adapter()
    now = utcnow()
    digest = hashlib.sha256(data).hexdigest()
    target_bucket = (
        "assets-persistent"
        if is_pinned or kind.upper() in ("REF", "CUSTOM_SAMPLE", "REPORT_PDF", "OBJECT_LOOK")
        else "evidence"
    )
    key = f"{kind.lower()}/{site_id}/{now.strftime('%Y/%m/%d')}/{digest[:16]}-{new_uuid()[:8]}.{ext}"  # 같은 사진이 두 번 저장돼도 한쪽을 지울 때 다른 쪽이 남게 한다
    storage_key, size_bytes, sha = storage.save_bytes(key, data, bucket=target_bucket)
    expires_at = None
    if kind.upper() in ("RAW", "OVERLAY", "RECHECK") and not is_pinned:
        expires_at = now + dt.timedelta(minutes=settings.routine_photo_retention_min)
    if kind.upper() in ("REPORT_PHOTO", "ACTION", "OBJECT_LOOK") and not is_pinned:  # 보고서 사진과 등록한 모습은 승인되면 고정된다
        expires_at = now + dt.timedelta(days=settings.evidence_retention_days)
    if kind.upper() == "REPORT_PDF":
        expires_at = now + dt.timedelta(days=settings.report_pdf_retention_days)
    asset = EvidenceAsset(
        site_id=site_id,
        kind=kind.upper(),
        bucket=target_bucket,
        storage_key=storage_key,
        mime_type=mime_type,
        size_bytes=size_bytes,
        sha256_hash=sha,
        blur_applied=blur_applied,
        is_pinned=is_pinned,
        expires_at=expires_at,
    )
    db.add(asset)
    db.flush()
    return asset


def keep_evidence(db: Session, inspection_id: str | None, *, first_detection: bool = False) -> None:
    """이 점검의 사진을 더 오래 둔다. 기본은 짧게 두고 지우며, 이미 지운 사진은 되살릴 수 없다 (5.8절)."""
    insp = db.get(Inspection, inspection_id) if inspection_id else None
    if insp is None:
        return
    settings = get_settings()
    keep = dt.timedelta(hours=settings.first_detection_retention_hours) if first_detection else dt.timedelta(days=settings.evidence_retention_days)
    until = utcnow() + keep
    for asset_id in filter(None, (insp.raw_asset_id, insp.overlay_asset_id, insp.recheck_asset_id)):
        asset = db.get(EvidenceAsset, asset_id)
        if asset and asset.deleted_at is None and asset.expires_at and ensure_utc(asset.expires_at) < until:
            asset.expires_at = until


def is_alert_enabled_for_zone(db: Session, zone: Zone, captured_at: dt.datetime) -> bool:
    """운영 시간표 가드 (Q21, Q35): 안전 구역은 24h 상시, 일반 구역은 schedule 기준."""
    if zone.is_priority_safety:
        return True
    scheds = list(db.scalars(select(ZoneSchedule).where(ZoneSchedule.zone_id == zone.id)).all())
    if not scheds:
        return True
    local_ts = ensure_utc(captured_at).astimezone(KST)  # type: ignore[union-attr]
    dow = local_ts.weekday()
    hhmm = local_ts.strftime("%H:%M")
    for s in scheds:
        if s.day_of_week == dow and s.start_time <= hhmm <= s.end_time:
            return s.mode == "ALERT_ON"
    return False


def camera_interval_sec(db: Session, camera: Camera) -> int:
    """카메라의 촬영 주기. 이 카메라를 쓰는 규칙 가운데 가장 짧은 점검 주기다."""
    sec = db.scalar(
        select(func.min(ZoneRule.check_interval_sec))
        .join(Zone, Zone.id == ZoneRule.zone_id)
        .where(Zone.camera_id == camera.id, Zone.is_active.is_(True), ZoneRule.is_active.is_(True))
    )
    return max(1, sec or 30)


@dataclass(frozen=True)
class PlannedTime:
    """미리 입력한 시간 하나. 취소했으면 취소한 때 끝난 것으로 본다."""

    zone_id: str
    kind: str
    approved: bool
    starts_at: dt.datetime
    ends_at: dt.datetime

    def quiets(self, *, important: bool, absence: bool) -> bool:
        """알리지 않는가 (A5). 중요 구역은 결재받은 수리일 때 물건이 없거나 부족한 것만 멈춘다. 막힘 같은 것은 계속 알린다."""
        return self.approved and absence if important else True


def planned_times(db: Session, site_id: str, start: dt.datetime, end: dt.datetime) -> list[PlannedTime]:
    """start와 end 사이에 걸친 것. 결재 없이 넣은 뒤 중요 구역으로 바뀐 것은 뺀다. 겹치면 결재받은 것, 수리 중이 뒤에 온다."""
    rows = db.scalars(
        select(PlannedUse).join(Zone, Zone.id == PlannedUse.zone_id)
        .where(PlannedUse.site_id == site_id, PlannedUse.starts_at <= end, PlannedUse.ends_at > start, or_(Zone.is_priority_safety.is_(False), PlannedUse.substitute != ""))
        .order_by(PlannedUse.substitute != "", PlannedUse.kind)
    )
    times = [
        PlannedTime(p.zone_id, p.kind, bool(p.substitute), ensure_utc(p.starts_at), min(ensure_utc(p.ends_at), ensure_utc(p.cancelled_at or p.ends_at)))
        for p in rows
    ]
    return [t for t in times if t.ends_at > max(t.starts_at, start)]


def planned_now(db: Session, site_id: str, at: dt.datetime) -> dict[str, PlannedTime]:
    return {t.zone_id: t for t in planned_times(db, site_id, at, at)}


def is_quiet(db: Session, planned: dict[str, PlannedTime], ev: Event, zone: Zone) -> bool:
    """사용 중이나 고장 수리 중으로 미리 입력한 시간 (A5)."""
    return zone.id in planned and planned[zone.id].quiets(important=is_important_zone(db, zone), absence=ev.absence_subtype is not None)


def notification_policy(db: Session, event: Event) -> NotificationPolicy | None:
    policies = db.scalars(
        select(NotificationPolicy).where(
            NotificationPolicy.site_id == event.site_id,
            NotificationPolicy.alert_level == event.alert_level,
            NotificationPolicy.is_enabled.is_(True),
        )
    ).all()
    return next((p for p in policies if p.zone_id == event.zone_id), None) or next((p for p in policies if p.zone_id is None), None)


def dispatch_notifications(
    db: Session,
    event: Event,
    zone: Zone,
    *,
    now: dt.datetime | None = None,
    prefix: str = "",
    recipients: list[str] | None = None,
) -> None:
    """등급의 정책에 정해진 채널로 한 번씩 보낸다. recipients를 주면 주 담당자 대신 그 사람들에게 보낸다."""
    policy = notification_policy(db, event)
    if recipients is None:
        recipients = list(db.scalars(
            select(Assignment.user_id).where(Assignment.target_type == "ZONE", Assignment.target_id == zone.id, Assignment.assignment_role == "PRIMARY")
        ))
    emails = list(db.scalars(select(User.email).where(User.id.in_(recipients), User.is_active.is_(True))))
    title = f"[{LEVEL_LABELS.get(event.alert_level, event.alert_level)}] " + (f"[{prefix}] " if prefix else "") + event.title
    body = f"구역: {zone.name}\n발생: {ensure_utc(event.opened_at).astimezone(KST):%m-%d %H:%M}\n{event.summary}"  # 메일만 보고 어디로 갈지 알 수 있게 한다
    for ch in policy.channels_json if policy else ["SSE"]:
        status, err = send_notification(ch, title, body, to=emails)
        for user_id in recipients or [None]:
            db.add(
                NotificationDelivery(
                    site_id=event.site_id,
                    event_id=event.id,
                    recipient_user_id=user_id,
                    channel=ch,
                    status=status,
                    attempt_no=event.remind_count + 1,
                    error_message=err,
                )
            )
    event.last_notified_at = now or utcnow()
    if prefix:
        broker.publish(event.site_id, "event.reminded", {"event_id": event.id, "alert_level": event.alert_level, "title": title})


def _is_ambiguous(d: DetectionResult) -> bool:
    settings = get_settings()
    x1, y1, x2, y2 = map(float, d["bbox_xyxy"])
    area = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    return settings.ambiguous_low <= float(d["confidence"]) < settings.ambiguous_high or area <= settings.min_box_area_px


def _classify_observation(detections: list[DetectionResult], *, force_ambiguous: bool = False) -> str:
    if force_ambiguous:
        return "AMBIGUOUS"
    if not detections:
        return "NOT_DETECTED"
    return "AMBIGUOUS" if any(_is_ambiguous(d) for d in detections) else "DETECTED"


def _usable_ignore_rects(image_bytes: bytes, zones: list[Zone]) -> list[tuple[float, float, float, float]]:
    """활성 구역과 겹치는 무시 영역은 버린다. 구역 안의 변화를 못 보게 되기 때문이다."""
    rects = parse_ignore_rects(get_settings().change_gate_ignore_rects)
    if not rects:
        return []
    try:
        w, h = Image.open(io.BytesIO(image_bytes)).size
    except Exception:
        return []
    bounds = []
    for z in zones:
        xs, ys = [p[0] / w for p in z.polygon_json], [p[1] / h for p in z.polygon_json]
        bounds.append((min(xs), min(ys), max(xs), max(ys)))
    return [r for r in rects if not any(r[0] < b[2] and b[0] < r[2] and r[1] < b[3] and b[1] < r[3] for b in bounds)]


def _check_change_gate(
    db: Session,
    *,
    camera: Camera,
    zones: list[Zone],
    image_bytes: bytes,
    captured_at: dt.datetime,
    weights_sha256: str | None,
    looks_key: str,
) -> tuple[GateDecision, Inspection | None]:
    """마지막으로 탐지기가 실제로 돈 점검과 비교한다. 조건이 하나라도 어긋나면 탐지를 요구한다."""
    settings = get_settings()
    ref = db.scalar(
        select(Inspection)
        .where(
            Inspection.camera_id == camera.id,
            Inspection.detection_source == "DETECTOR",
            Inspection.captured_at <= captured_at,
        )
        .order_by(Inspection.captured_at.desc())
        .limit(1)
    )
    if ref is None or ref.raw_detections_json is None:
        return GateDecision(False, None, "NO_REFERENCE"), None
    max_reuse = settings.change_gate_max_reuse_sec
    if any(is_important_zone(db, z) for z in zones):
        max_reuse = min(max_reuse, settings.change_gate_important_max_reuse_sec)
        if max_reuse <= 0:
            return GateDecision(False, None, "IMPORTANT_ZONE"), None
    if captured_at - ensure_utc(ref.captured_at) >= dt.timedelta(seconds=max_reuse):
        return GateDecision(False, None, "REFERENCE_EXPIRED"), None
    if ref.observation_status == "AMBIGUOUS" or ref.recheck_attempted:
        return GateDecision(False, None, "REFERENCE_AMBIGUOUS"), None
    if (
        ref.weights_sha256 != weights_sha256
        or ref.conf_threshold != settings.detector_confidence
        or ref.model_id.startswith("mock") != (settings.detector_backend.lower() == "mock")
    ):
        return GateDecision(False, None, "MODEL_CHANGED"), None
    if ref.looks_key != looks_key:
        return GateDecision(False, None, "LOOKS_CHANGED"), None
    asset = db.get(EvidenceAsset, ref.raw_asset_id) if ref.raw_asset_id else None
    data = get_storage_adapter().read_bytes(asset.storage_key, bucket=asset.bucket) if asset and asset.deleted_at is None else None
    if not data:
        return GateDecision(False, None, "NO_REFERENCE"), None
    return compare_frames(data, image_bytes, _usable_ignore_rects(image_bytes, zones)), ref


def _same_detections(a: list[DetectionResult], b: list[DetectionResult]) -> bool:
    """클래스가 같고 IoU 0.5 이상으로 하나씩 짝지어지는지."""

    def iou(p: list[float], q: list[float]) -> float:
        inter = max(0.0, min(p[2], q[2]) - max(p[0], q[0])) * max(0.0, min(p[3], q[3]) - max(p[1], q[1]))
        area = (p[2] - p[0]) * (p[3] - p[1]) + (q[2] - q[0]) * (q[3] - q[1]) - inter
        return inter / area if area > 0 else 0.0

    left = list(b)
    for d in a:
        match = next((o for o in left if o["class_name"] == d["class_name"] and iou(o["bbox_xyxy"], d["bbox_xyxy"]) >= 0.5), None)
        if match is None:
            return False
        left.remove(match)
    return not left


def _registered_looks(db: Session, objects: Iterable[ObjectProfile]) -> tuple[list[tuple[str, bytes]], str]:
    """(물건 이름, 등록한 모습)의 목록과, 목록이 바뀌었는지 알아볼 짧은 값 (B10)."""
    wanted = sorted({(o.model_class_name.strip().lower(), asset_id) for o in objects for asset_id in o.looks_json or []})
    if not wanted:
        return [], ""
    looks = []
    for name, asset_id in wanted:
        asset = db.get(EvidenceAsset, asset_id)
        data = get_storage_adapter().read_bytes(asset.storage_key, bucket=asset.bucket) if asset and asset.deleted_at is None else None
        if data:
            looks.append((name, data))
        else:
            log.warning("등록한 모습의 사진을 읽지 못했습니다: %s", asset_id)
    return looks, hashlib.sha256(repr(wanted).encode()).hexdigest()[:16]


def reference_photo(db: Session, camera: Camera, photo: bytes) -> bytes | None:
    """카메라의 기준 사진. 빛이 다른 기준 사진을 더 두었으면 점검 사진과 밝기가 가장 비슷한 것을 고른다."""
    assets = [db.get(EvidenceAsset, i) for i in (camera.ref_asset_id, *(camera.ref_extra_ids_json or [])) if i]
    photos = [get_storage_adapter().read_bytes(a.storage_key, bucket=a.bucket) for a in assets if a and a.deleted_at is None]
    return closest_light([p for p in photos if p], photo)


def ingest_frame_and_evaluate(
    db: Session,
    *,
    site_id: str,
    camera: Camera,
    image_bytes: bytes,
    captured_at: dt.datetime,
    idempotency_key: str,
    source_resolution: str = "1280x720",
    hint_detections: list[DetectionResult] | None = None,
    recheck_detections: list[DetectionResult] | None = None,
    recheck_fail: bool = False,
    force_ambiguous: bool = False,
    is_available: bool = True,
    error_code: str | None = None,
    uploaded: bool = False,
    interval_sec: int | None = None,
) -> dict[str, Any]:
    """카메라 프레임 1회 추론 -> 소속 활성 구역 전체 팬아웃 판정 (idempotent).

    uploaded는 카메라가 아니라 사람이 올린 사진이나 영상이다. 늘 탐지기를 돌리고, 카메라의 상태는 바꾸지 않는다.
    interval_sec는 올린 영상에서 사진을 뽑은 간격이다. 비우면 카메라의 점검 주기를 쓴다.
    """
    existing = db.scalar(select(Inspection).where(Inspection.idempotency_key == idempotency_key))
    if existing:
        return {"duplicate": True, "inspection_id": existing.id, "events_created": []}

    settings = get_settings()
    now = utcnow()
    cap_utc = ensure_utc(captured_at) or now
    clock_skew_ms = int(abs((now - cap_utc).total_seconds()) * 1000)

    if not is_available:
        insp = Inspection(
            site_id=site_id,
            camera_id=camera.id,
            idempotency_key=idempotency_key,
            captured_at=cap_utc,
            received_at=now,
            source_resolution=source_resolution,
            observation_status="NOT_DETECTED",
            inspection_verdict="INSPECTION_UNAVAILABLE",
            is_available=False,
            error_code=error_code or "STREAM_OFFLINE",
        )
        watched = db.scalars(select(ZoneRule.target_classes_json).join(Zone, Zone.id == ZoneRule.zone_id).where(Zone.camera_id == camera.id, Zone.is_active.is_(True), ZoneRule.is_active.is_(True)))
        insp.object_verdicts = _joined(_pairs("INSPECTION_UNAVAILABLE", {t for targets in watched for t in targets or []}))
        db.add(insp)
        db.add(
            DeviceHealth(
                site_id=site_id,
                camera_id=camera.id,
                status="OFFLINE",
                latency_ms=0,
                clock_skew_ms=clock_skew_ms,
                error_detail=error_code or "STREAM_OFFLINE",
            )
        )
        db.flush()
        broker.publish(site_id, "camera.health", {"camera_id": camera.id, "status": "OFFLINE", "error_code": insp.error_code})
        return {"duplicate": False, "inspection_id": insp.id, "verdict": "INSPECTION_UNAVAILABLE", "capture_interval_sec": camera_interval_sec(db, camera), "events_created": _check_unseen(db, camera, cap_utc)}

    zones = list(
        db.scalars(
            select(Zone).where(Zone.camera_id == camera.id, Zone.site_id == site_id, Zone.is_active.is_(True))
        ).all()
    )
    weights_sha256 = _compute_weights_sha256(settings.detector_weights_path)
    interval_sec = interval_sec or camera_interval_sec(db, camera)
    contexts: list[RuleContext] = []
    registered: dict[str, set[str]] = {}  # 구역마다 그 자리에 있어도 되는 물건
    camera_objects: list[ObjectProfile] = []
    for zone in zones:
        objects = list(
            db.scalars(select(ObjectProfile).where(ObjectProfile.zone_id == zone.id, ObjectProfile.is_active.is_(True)).order_by(ObjectProfile.created_at)).all()
        )
        camera_objects += objects
        registered[zone.id] = {o.model_class_name.strip().lower() for o in objects}
        for rule in db.scalars(select(ZoneRule).where(ZoneRule.zone_id == zone.id, ZoneRule.is_active.is_(True))).all():
            contexts.append(RuleContext.build(zone, rule, objects, interval_sec))

    looks, looks_key = _registered_looks(db, camera_objects)
    planned = planned_now(db, site_id, cap_utc)

    def may_alert(ctx: RuleContext, absence: bool = False) -> bool:
        """일반 구역은 작업 시간 밖이거나 미리 입력한 시간이면 기록만 한다. 중요 구역은 결재받은 수리 중에만 빈 것을 알리지 않는다 (Q21, A5)."""
        if ctx.zone.id in planned and planned[ctx.zone.id].quiets(important=ctx.priority, absence=absence):
            return False
        return ctx.priority or is_alert_enabled_for_zone(db, ctx.zone, cap_utc)

    simulated = hint_detections is not None or recheck_detections is not None or force_ambiguous or recheck_fail
    gate, gate_ref = GateDecision(False, None, "OFF"), None
    if settings.change_gate_mode != "off" and not uploaded and not simulated:
        gate, gate_ref = _check_change_gate(
            db, camera=camera, zones=zones, image_bytes=image_bytes, captured_at=cap_utc, weights_sha256=weights_sha256, looks_key=looks_key
        )
        if gate.unchanged and any(may_alert(c) and needs_real_detection(db, c) for c in contexts):
            gate = GateDecision(False, gate.score, "PENDING_ALERT")

    if not uploaded and not simulated:
        watch_camera(db, camera, reference_photo(db, camera, image_bytes), image_bytes, cap_utc)

    cannot_inspect = None
    detection_source = "DETECTOR"
    inspector = get_zone_inspector(lambda: reference_photo(db, camera, image_bytes))
    if gate.unchanged and settings.change_gate_mode == "on":
        # 추론만 생략한다. 아래의 구역 규칙 판정과 이벤트 처리는 똑같이 수행한다.
        detection_source = "REUSED"
        dets = [dict(d) for d in gate_ref.raw_detections_json]
        model_id, model_version = gate_ref.model_id, gate_ref.model_version
    else:
        try:
            dets = inspector.look(image_bytes, hints=hint_detections)
        except CannotInspect as exc:
            dets, cannot_inspect = [], exc.code
        if looks and not cannot_inspect and hint_detections is None:
            try:
                dets = add_registered(dets, image_bytes, looks)
            except LookUnavailable as exc:  # 점검은 모델만으로 계속한다
                log.warning("%s", exc)
        model_id, model_version = inspector.model_id, inspector.model_version
        if gate.unchanged:
            detection_source = "SHADOW_MATCH" if _same_detections(gate_ref.raw_detections_json, dets) else "SHADOW_MISMATCH"
    raw_detections = None if simulated or cannot_inspect else [dict(d) for d in dets]
    stored_raw_bytes = image_bytes
    blur_applied = False
    if settings.face_blur_enabled:
        try:
            faces = find_faces(image_bytes, BLUR_SCORE)
        except Exception as exc:  # 점검은 멈추지 않는다. 사람의 위쪽은 그대로 가린다
            log.warning("저장할 사진에서 얼굴을 찾지 못했습니다: %s", exc)
            faces = []
        stored_raw_bytes, blur_applied = _apply_person_face_blur(image_bytes, dets, faces)
    raw_asset = save_asset(db, site_id=site_id, kind="RAW", data=stored_raw_bytes, blur_applied=blur_applied)
    obs_status = _classify_observation(dets, force_ambiguous=force_ambiguous or bool(cannot_inspect))

    recheck_attempted = False
    recheck_result = None
    recheck_asset_id = None
    if obs_status == "AMBIGUOUS":
        recheck_attempted = True
        recheck_asset = save_asset(db, site_id=site_id, kind="RECHECK", data=stored_raw_bytes, blur_applied=blur_applied)
        recheck_asset_id = recheck_asset.id
        if recheck_fail or cannot_inspect:
            recheck_result = "UNVERIFIABLE"
        elif recheck_detections is not None:
            dets = recheck_detections
            obs_status = _classify_observation(dets, force_ambiguous=False)
            recheck_result = obs_status
        else:
            recheck_result = "NEEDS_REVIEW"

    calib = db.scalar(
        select(CameraCalibration).where(
            CameraCalibration.camera_id == camera.id,
            CameraCalibration.site_id == site_id,
            CameraCalibration.is_active.is_(True),
        )
    )
    h_matrix = calib.homography_matrix_json if calib and calib.mode == "HOMOGRAPHY" else None
    calibration_missing = h_matrix is None

    insp = Inspection(
        site_id=site_id,
        camera_id=camera.id,
        idempotency_key=idempotency_key,
        captured_at=cap_utc,
        received_at=now,
        source_resolution=source_resolution,
        observation_status=obs_status,
        inspection_verdict="NORMAL",
        recheck_attempted=recheck_attempted,
        recheck_result=recheck_result,
        is_available=True,
        calibration_missing=calibration_missing,
        model_id=model_id,
        model_version=model_version,
        looks_key=looks_key,
        weights_sha256=weights_sha256,
        conf_threshold=settings.detector_confidence,
        raw_asset_id=raw_asset.id,
        recheck_asset_id=recheck_asset_id,
        error_code=cannot_inspect,
        detection_source=detection_source,
        detection_ref_inspection_id=gate_ref.id if gate.unchanged and gate_ref else None,
        change_score=gate.score,
        raw_detections_json=raw_detections,
    )
    db.add(insp)
    db.flush()

    all_overlay_dets: list[dict[str, Any]] = []
    worst_global_verdict = "NORMAL"
    created_event_ids: list[str] = []
    pending_alerts: list[dict[str, Any]] = []
    first_detection = False
    counted = {(c.zone.id, t.strip().lower()) for c in contexts if c.rule.rule_type == "ABSENCE_WATCH" for t in c.target_classes}
    for c in contexts:
        if c.rule.rule_type != "KEEP_OUT":
            registered[c.zone.id] |= {t.strip().lower() for t in c.rule.target_classes_json or []}
    zone_verdicts: dict[str, str] = {}
    objects_seen = _pairs("", (t for c in contexts for t in c.target_classes))  # 이 사진에서 본 물건과 판정

    def note_zone(zone_id: str, verdict: str) -> None:
        if _VERDICT_RANK.get(verdict, 1) >= _VERDICT_RANK.get(zone_verdicts.get(zone_id, "NORMAL"), 1):
            zone_verdicts[zone_id] = verdict

    homes = [
        (c.zone, [(float(p[0]), float(p[1])) for p in c.zone.polygon_json], frozenset(t.strip().lower() for t in (*(c.rule.target_classes_json or []), *c.look_classes)))
        for c in contexts
        if c.rule.rule_type in ("KEEP_IN", "ABSENCE_WATCH")
    ]

    keep_photo = False
    if recheck_result == "UNVERIFIABLE":
        # 볼 수 없는 사진. 정상으로 바꾸지 않고, 오래 이어질 때만 알린다 (B4)
        worst_global_verdict = "UNVERIFIABLE"
        zone_verdicts = {c.zone.id: "UNVERIFIABLE" for c in contexts}
        objects_seen |= _pairs("UNVERIFIABLE", (t for c in contexts for t in c.target_classes))
    else:
        for zone in zones:
            keep_photo |= _handle_resolved_observation(db, site_id=site_id, zone=zone, rule=None, captured_at=cap_utc)
        for ctx in contexts:
            zone, rule, matched_obj = ctx.zone, ctx.rule, ctx.qty_object
            exp_qty = matched_obj.expected_qty if matched_obj else None
            if rule.rule_type == "KEEP_IN":
                # 수량을 넣지 않은 지정석도 비면 알린다 (5.1절). 수량 규칙이 있으면 비었는지는 그쪽이 본다. 두 번 알리지 않는다
                exp_qty = None if any((zone.id, t.strip().lower()) in counted for t in ctx.target_classes) else exp_qty or 1

            spec = ZoneSpec(
                rule_type=rule.rule_type,
                polygon=[(float(p[0]), float(p[1])) for p in zone.polygon_json],
                target_classes=[*ctx.target_classes, *ctx.look_classes],
                homography=h_matrix,
                safety_margin_cm=rule.safety_margin_cm,
                boundary_tolerance_cm=rule.boundary_tolerance_cm,
                expected_qty=exp_qty,
                max_qty=matched_obj.max_qty if matched_obj else None,
                check_other_items=rule.check_other_items,
                is_priority=ctx.priority,
                item_margins_cm=ctx.item_margins_cm,
                allowed_classes=frozenset(registered[zone.id]),
                other_homes=tuple((polygon, classes) for z, polygon, classes in homes if z.id != zone.id),
            )
            res = judge(dets, spec)
            for md in res.items:
                all_overlay_dets.append(md)
                db.add(
                    Detection(
                        site_id=site_id,
                        inspection_id=insp.id,
                        object_profile_id=matched_obj.id if matched_obj else None,
                        class_name=md["class_name"],
                        confidence=float(md["confidence"]),
                        bbox_json=md["bbox_xyxy"],
                        footpoint_px_json=md["footpoint_px"],
                        footpoint_cm_json=md["footpoint_cm"],
                        margin_distance_cm=md["margin_distance_cm"],
                        outside_ratio=md.get("outside_ratio"),
                        is_rechecked=recheck_attempted,
                        quality_features_json={"source": source_resolution, "recheck": recheck_attempted, **{k: md[k] for k in ("found_by", "matches") if k in md}},
                    )
                )

            unknown = set() if simulated else inspector.cannot_find(replace(spec, target_classes=ctx.target_classes))
            if res.verdict == "NORMAL" and rule.rule_type != "KEEP_OUT" and spec.max_qty is None:
                # 배우지 않은 물건이라도 등록한 모습으로 제자리에서 찾았으면 정상이다 (B10)
                unknown -= {str(d["class_name"]).strip().lower() for d in res.items if d.get("found_by") == FOUND_BY}
            if unknown and res.verdict in ("NORMAL", "ABSENCE_CANDIDATE"):
                # 모델이 배우지 않은 물건은 안 보여도 없다고 할 수 없다. 정상으로도, 빈자리로도 기록하지 않는다
                insp.error_code = MODEL_CLASS_UNKNOWN
                note_zone(zone.id, "UNVERIFIABLE")
                objects_seen |= _pairs("UNVERIFIABLE", unknown)
                if worst_global_verdict == "NORMAL":
                    worst_global_verdict = "UNVERIFIABLE"
                continue

            observed = state_of(res.verdict, res.absence_subtype)
            if recheck_result == "NEEDS_REVIEW":
                # 신뢰도가 낮은 물건을 빼면 상태가 달라지는 구역만 애매하다. 나머지 구역은 그대로 판정한다
                sure = judge([d for d in dets if not _is_ambiguous(d)], spec)
                if force_ambiguous or state_of(sure.verdict, sure.absence_subtype) != observed:
                    observed = AMBIGUOUS
            verdict = verdict_of(observed)[0]
            note_zone(zone.id, verdict)
            objects_seen |= _pairs(verdict, [*ctx.target_classes, *(d["class_name"] for d in res.items if d.get("found_by") == FOUND_BY)] if verdict == "NORMAL" else _object_classes(verdict, res, matched_obj, ctx.target_classes).split(","))
            if _VERDICT_RANK.get(verdict, 1) > _VERDICT_RANK.get(worst_global_verdict, 1):
                worst_global_verdict = verdict

            streak = get_streak(db, rule)
            if is_late(streak, cap_utc):
                continue  # 늦게 도착한 과거 사진 -> 기록만 저장
            was_clear = streak is None or not streak.counts_json
            streak, confirmed = observe(
                db,
                ctx,
                streak,
                state=None if observed == "NORMAL" else observed,
                captured_at=cap_utc,
                inspection_id=insp.id,
                reused=detection_source == "REUSED",
            )
            if observed == "NORMAL":
                keep_photo |= _handle_resolved_observation(db, site_id=site_id, zone=zone, rule=rule, captured_at=cap_utc)
                continue
            if was_clear:
                first_detection = True
            if not may_alert(ctx, verdict == "ABSENCE_CANDIDATE") or (observed == AMBIGUOUS and not ctx.priority):
                continue

            if confirmed != observed:
                pending_alerts.append(
                    {
                        "rule_id": rule.id,
                        "zone_name": zone.name,
                        "state": observed,
                        "count": streak.counts_json[observed],
                        "required": ctx.required_count(observed),
                    }
                )
            if confirmed is None:
                continue  # 연속 횟수를 채우기 전 -> 기록만 저장 (A1, A4)

            # 관측은 이탈이어도 횟수를 채운 것이 걸침뿐이면 걸침으로 알린다
            ev_verdict, ev_subtype = verdict_of(confirmed)
            title, summary = _format_event_text(zone, rule, matched_obj, ev_verdict, ev_subtype, res.detected_qty, exp_qty, res.other_items)
            ev, newly_alerted = _open_or_merge_event(
                db,
                site_id=site_id,
                zone=zone,
                rule=rule,
                obj=matched_obj,
                insp=insp,
                verdict=ev_verdict,
                alert_level=ctx.level(confirmed),
                absence_subtype=ev_subtype,
                detected_qty=res.detected_qty,
                expected_qty=exp_qty,
                title=title,
                summary=summary,
                object_classes=_object_classes(ev_verdict, res, matched_obj, ctx.target_classes),
                captured_at=cap_utc,
                calibration_missing=calibration_missing,
                note=f"{streak.counts_json[confirmed]}회 연속 관측, 첫 감지 {ensure_utc(streak.first_seen_at).astimezone(KST):%Y-%m-%d %H:%M:%S} KST",
            )
            if newly_alerted:
                keep_photo = True
                keep_evidence(db, streak.first_inspection_id)
            if ev:
                created_event_ids.append(ev.id)

    insp.inspection_verdict = worst_global_verdict
    insp.zone_verdicts_json = zone_verdicts
    insp.object_verdicts = _joined(objects_seen)
    overlay_bytes = render_overlay(
        stored_raw_bytes,
        [{"name": z.name, "polygon_json": z.polygon_json, "is_priority_safety": z.is_priority_safety} for z in zones],
        all_overlay_dets if all_overlay_dets else dets,
        badge_text=f"VERDICT: {worst_global_verdict}" + (" [UNQUALIFIED]" if calibration_missing else ""),
    )
    overlay_asset = save_asset(db, site_id=site_id, kind="OVERLAY", data=overlay_bytes, blur_applied=blur_applied)
    insp.overlay_asset_id = overlay_asset.id
    if keep_photo or first_detection:
        keep_evidence(db, insp.id, first_detection=not keep_photo)
    if recheck_result == "UNVERIFIABLE":
        if not uploaded:  # 화면은 가려졌어도 사진은 다시 들어온다. 끊김은 끝났다
            for zone in zones:
                _handle_resolved_observation(db, site_id=site_id, zone=zone, rule=None, captured_at=cap_utc, verdict="INSPECTION_UNAVAILABLE")
        db.flush()
        created_event_ids += _check_unseen(db, camera, cap_utc)

    if not uploaded:  # 올린 사진과 영상은 카메라가 살아 있다는 뜻이 아니다
        db.add(DeviceHealth(
            site_id=site_id,
            camera_id=camera.id,
            status="ONLINE" if clock_skew_ms < settings.clock_skew_warn_sec * 1000 else "DEGRADED",
            last_success_at=cap_utc,
            latency_ms=42,
            clock_skew_ms=clock_skew_ms,
            error_detail="CLOCK_SKEW_WARNING" if clock_skew_ms >= settings.clock_skew_warn_sec * 1000 else None,
        ))
    db.flush()
    broker.publish(
        site_id,
        "inspection.completed",
        {"inspection_id": insp.id, "camera_id": camera.id, "verdict": worst_global_verdict, "events": created_event_ids},
    )
    return {
        "duplicate": False,
        "inspection_id": insp.id,
        "observation_status": obs_status,
        "detection_source": detection_source,
        "change_gate_reason": gate.reason,
        "verdict": worst_global_verdict,
        "recheck_attempted": recheck_attempted,
        "recheck_result": recheck_result,
        "calibration_missing": calibration_missing,
        "events_created": created_event_ids,
        "capture_interval_sec": interval_sec,
        "pending_alerts": pending_alerts,
    }


MODEL_CLASS_UNKNOWN = "MODEL_CLASS_UNKNOWN"  # 점검 기록의 error_code

# 한 장에 여러 구역이 있을 때 점검의 대표 판정을 고르는 순서
_VERDICT_RANK = {"NORMAL": 0, "UNVERIFIABLE": 0.5, "VIOLATION_CANDIDATE": 2}


def _check_unseen(db: Session, camera: Camera, now: dt.datetime) -> list[str]:
    from app.services.unseen import check_unseen  # 서로 부르는 모듈이라 여기서 불러온다

    return check_unseen(db, camera, now)


def open_unseen_event(db: Session, *, zone: Zone, insp: Inspection, verdict: str, captured_at: dt.datetime) -> Event | None:
    lost = verdict == "INSPECTION_UNAVAILABLE"
    ev, newly_alerted = _open_or_merge_event(
        db,
        site_id=zone.site_id,
        zone=zone,
        rule=None,
        obj=None,
        insp=insp,
        verdict=verdict,
        alert_level="NEEDS_REVIEW",
        absence_subtype=None,
        detected_qty=None,
        expected_qty=None,
        title=f"{zone.name} {'카메라 끊김' if lost else '화면을 볼 수 없음'}",
        summary="사진이 들어오지 않아 점검하지 못하고 있습니다." if lost else "가려지거나 어두워 점검하지 못하고 있습니다. 정상이라는 뜻이 아닙니다.",
        captured_at=captured_at,
        calibration_missing=False,
    )
    if newly_alerted:
        keep_evidence(db, insp.id)
    return ev


def _pairs(verdict: str, names: Iterable[str]) -> set[str]:
    """그 물건의 판정과, 판정과 상관없이 찾을 때 쓰는 물건 이름."""
    clean = {n.strip().lower() for n in names if n.strip()}
    return {f"{verdict}:{n}" for n in clean} | {f":{n}" for n in clean}


def _joined(pairs: set[str]) -> str:
    return f",{','.join(sorted(pairs))}," if pairs else ""


def _object_classes(verdict: str, res: ZoneResult, obj: ObjectProfile | None, targets: Iterable[str]) -> str:
    """어떤 물건 때문에 알렸는지. 질문 조회에서 물건 이름으로 고를 때 쓴다 (5.9절)."""
    if verdict == "WRONG_ITEM":
        names = res.other_items
    else:
        names = res.offenders or ([obj.model_class_name] if obj else targets)
    return f",{','.join(sorted({n.strip().lower() for n in names}))},"[:200] if names else ""


def _format_event_text(
    zone: Zone,
    rule: ZoneRule,
    obj: ObjectProfile | None,
    verdict: str,
    absence_subtype: str | None,
    detected_qty: int | None,
    expected_qty: int | None,
    other_items: list[str] = [],
) -> tuple[str, str]:
    if verdict == AMBIGUOUS:
        return f"{zone.name} 판독 애매", "신뢰도가 낮은 물건 때문에 구역 상태를 정하지 못했습니다. 현장 확인이 필요합니다."
    if verdict == "WRONG_ITEM":
        return f"{zone.name} 다른 종류의 물건", f"지정된 물건이 아닌 것이 있습니다: {', '.join(sorted(set(other_items)))}."
    if verdict == "OVER_QUANTITY":
        return f"{obj.label} 최대 수량 초과 ({detected_qty}/{obj.max_qty})", f"최대 {obj.max_qty}개인 구역에서 {detected_qty}개가 탐지되었습니다."
    if verdict == "BOUNDARY":
        return f"{zone.name} 경계 걸침 감지", "발점은 선을 넘지 않았지만 물체 아랫변이 선을 넘었습니다(위반 집계 제외, 주의)."
    if absence_subtype == "LOW_QUANTITY":
        label = obj.label if obj else zone.name
        return f"{label} 수량 감소 ({detected_qty}/{expected_qty})", f"기준 수량 {expected_qty}개 중 {detected_qty}개만 탐지되어 보충 확인이 필요합니다."
    if absence_subtype == "FULL_ABSENCE":
        label = obj.label if obj else zone.name
        return f"{label} 전량 부재 (0/{expected_qty or 1})", "필수 물품이 구역 내 탐지되지 않았습니다. 현장 확인이 필요합니다."
    if rule.rule_type == "KEEP_OUT":
        return f"{zone.name} 금지 구역 침범/적치", "통로·비상구·안전 구역 내부 또는 마진 이내 객체가 탐지되었습니다."
    return f"{zone.name} 정위치 이탈 후보", "기준 구역 외부에 대상 객체가 위치합니다."


def _same_cause(rule: ZoneRule | None, verdict: str | None) -> ColumnElement[bool]:
    """같은 일로 볼 이벤트. 규칙이 없는 '볼 수 없음'은 카메라 끊김과 가려짐을 나눈다. 할 일이 다르다 (5.4절)."""
    if rule:
        return Event.rule_id == rule.id
    return and_(Event.rule_id.is_(None), *([Event.inspection_verdict == verdict] if verdict else []))


def _open_or_merge_event(
    db: Session,
    *,
    site_id: str,
    zone: Zone,
    rule: ZoneRule | None,
    obj: ObjectProfile | None,
    insp: Inspection,
    verdict: str,
    alert_level: str,
    absence_subtype: str | None,
    detected_qty: int | None,
    expected_qty: int | None,
    title: str,
    summary: str,
    captured_at: dt.datetime,
    calibration_missing: bool,
    object_classes: str = "",
    note: str | None = None,
) -> tuple[Event | None, bool]:
    """(이벤트, 이번에 새로 알렸는지). 알림을 억제하면 이벤트는 None이다."""
    open_evs = db.scalars(
        select(Event)
        .where(
            Event.site_id == site_id,
            Event.zone_id == zone.id,
            _same_cause(rule, verdict),
            Event.action_status.in_(OPEN_STATUSES),
        )
        .order_by(Event.opened_at.desc())
    ).all()
    # 진행 중인 건이 먼저다. 정상으로 돌아왔던 건은 종결 결재가 걸려 있지 않을 때만 다시 연다
    open_ev = next((e for e in open_evs if e.action_status in ACTIVE_STATUSES), None) or next(
        (e for e in open_evs if not e.pending_approval_request_id), None
    )

    if open_ev:
        open_ev.last_seen_at = captured_at
        open_ev.occurrence_count += 1
        # IN_USE / MOVING_WORK 유효 시간에는 알리지 않는다 (Q21)
        valid_until = ensure_utc(open_ev.valid_until)
        if valid_until and valid_until > captured_at and open_ev.human_reason in ("IN_USE", "MOVING_WORK"):
            return None, False
        open_ev.detected_qty = detected_qty
        open_ev.expected_qty = expected_qty
        reopened = open_ev.action_status == "POST_ACTION_PENDING"
        escalated = LEVEL_ORDER.get(alert_level, 0) > LEVEL_ORDER.get(open_ev.alert_level, 0)
        if not (reopened or escalated):
            return open_ev, False  # 증거 사진은 알린 때의 것을 그대로 둔다
        open_ev.inspection_id = insp.id
        open_ev.alert_level = alert_level
        open_ev.inspection_verdict = verdict
        open_ev.absence_subtype = absence_subtype
        open_ev.title = title
        open_ev.summary = summary
        open_ev.object_classes = object_classes
        open_ev.remind_count, open_ev.escalated_at = 0, None
        old_status = open_ev.action_status
        if reopened:
            open_ev.action_status = "ALERT_OPEN"
            open_ev.human_reason = open_ev.valid_until = open_ev.acknowledged_at = None
        elif old_status == "ACKNOWLEDGED":
            open_ev.action_status = "ALERT_OPEN"  # 더 심해졌으므로 다시 확인을 받는다
        db.add(
            EventStateHistory(
                site_id=site_id,
                event_id=open_ev.id,
                from_status=old_status,
                to_status=open_ev.action_status,
                note=("정상 복귀 뒤 다시 발생" if reopened else f"{alert_level}(으)로 등급 상향") + (f" / {note}" if note else ""),
                changed_at=captured_at,
            )
        )
        dispatch_notifications(db, open_ev, zone)
        broker.publish(site_id, "event.escalated", {"event_id": open_ev.id, "alert_level": alert_level, "title": title})
        return open_ev, True

    # 쿨다운 체크 (Q15: 우선 구역 0초 허용)
    last_closed = db.scalar(
        select(Event)
        .where(
            Event.site_id == site_id,
            Event.zone_id == zone.id,
            _same_cause(rule, verdict),
            Event.action_status.in_(["RESOLVED", "FALSE_POSITIVE"]),
        )
        .order_by(Event.resolved_at.desc())
    )
    if last_closed and last_closed.cooldown_until:
        cu = ensure_utc(last_closed.cooldown_until)
        if cu and cu > captured_at:
            return None, False

    ev = Event(
        site_id=site_id,
        zone_id=zone.id,
        object_profile_id=obj.id if obj else None,
        rule_id=rule.id if rule else None,
        inspection_id=insp.id,
        title=title,
        summary=summary,
        alert_level=alert_level,
        inspection_verdict=verdict,
        absence_subtype=absence_subtype,
        object_classes=object_classes,
        action_status="ALERT_OPEN",
        is_legal_reference=bool(rule.is_legal_reference) if rule else False,
        calibration_missing=calibration_missing,
        detected_qty=detected_qty,
        expected_qty=expected_qty,
        previous_event_id=last_closed.id if last_closed else None,
        opened_at=captured_at,
        last_seen_at=captured_at,
    )
    db.add(ev)
    db.flush()
    db.add(
        EventStateHistory(
            site_id=site_id,
            event_id=ev.id,
            from_status=None,
            to_status="ALERT_OPEN",
            note=f"{alert_level} / {verdict}" + (f" / {note}" if note else ""),
            changed_at=captured_at,
        )
    )
    dispatch_notifications(db, ev, zone)
    broker.publish(
        site_id,
        "event.created",
        {"event_id": ev.id, "zone_id": zone.id, "alert_level": ev.alert_level, "title": ev.title, "verdict": ev.inspection_verdict},
    )
    return ev, True


def _handle_resolved_observation(
    db: Session,
    *,
    site_id: str,
    zone: Zone,
    rule: ZoneRule | None,
    captured_at: dt.datetime,
    verdict: str | None = None,
) -> bool:
    """바뀐 건이 있으면 True. rule이 None이면 '볼 수 없음' 건이고, verdict를 주면 그 원인의 건만 본다. 현장 해소 관측 시: '주의'(CAUTION) + allow_auto_resolve 만 자동 RESOLVED, 나머지는 POST_ACTION_PENDING (Q21)."""
    open_evs = list(
        db.scalars(
            select(Event).where(
                Event.site_id == site_id,
                Event.zone_id == zone.id,
                _same_cause(rule, verdict),
                Event.action_status.in_(["ALERT_OPEN", "ACKNOWLEDGED", "IN_PROGRESS"]),
            )
        ).all()
    )
    for ev in open_evs:
        old = ev.action_status
        if ev.alert_level == "CAUTION" and rule and rule.allow_auto_resolve:
            ev.action_status = "RESOLVED"
            ev.resolved_at = captured_at
            ev.cooldown_until = captured_at + dt.timedelta(seconds=rule.cooldown_sec)
            note = "현장 해소 관측 — '주의' 등급 자동 종결 (Q21)"
        else:
            ev.action_status = "POST_ACTION_PENDING"
            note = "현장 해소 관측 — 사후 처리 및 결재 대기"
        db.add(EventStateHistory(site_id=site_id, event_id=ev.id, from_status=old, to_status=ev.action_status, note=note, changed_at=captured_at))
        broker.publish(site_id, "event.updated", {"event_id": ev.id, "action_status": ev.action_status})
    return bool(open_evs)


PLANNED = "PLANNED"  # 보고서에서 미리 입력한 시간의 점검


def _report_verdict(insp: Inspection, zone_id: str | None, planned: dict[str, list[PlannedTime]], important: set[str]) -> str:
    """보고서에 셀 판정. 미리 입력한 시간의 구역은 빼고, 남는 구역이 없으면 PLANNED다 (A5, A8). 볼 수 없던 것은 그대로 점검 불가다."""
    by_zone = insp.zone_verdicts_json or {}
    if zone_id:
        by_zone = {zone_id: by_zone.get(zone_id, insp.inspection_verdict)}
    at = ensure_utc(insp.captured_at)

    def is_planned(zid: str, verdict: str) -> bool:
        return verdict not in ("INSPECTION_UNAVAILABLE", "UNVERIFIABLE") and any(
            t.starts_at <= at < t.ends_at and t.quiets(important=zid in important, absence=verdict == "ABSENCE_CANDIDATE") for t in planned.get(zid, ())
        )

    left = {z: v for z, v in by_zone.items() if not is_planned(z, v)}
    if zone_id:
        return left.get(zone_id, PLANNED)
    if len(left) == len(by_zone):
        return insp.inspection_verdict
    return max(left.values(), key=lambda v: _VERDICT_RANK.get(v, 1), default=PLANNED)


def compute_report_summary(
    db: Session,
    *,
    site_id: str,
    period_start: dt.date,
    period_end: dt.date,
    data_type: str = "INTERNAL_5S",
    zone_id: str | None = None,
) -> dict[str, Any]:
    """Q10 / Q31 산식: 정상률 = 정상 / (총 점검 - 점검 불가 - 걸침), 평균 확인/처리 시간 분리."""
    start_dt = dt.datetime.combine(period_start, dt.time.min, tzinfo=KST).astimezone(dt.timezone.utc)
    end_dt = dt.datetime.combine(period_end, dt.time.max, tzinfo=KST).astimezone(dt.timezone.utc)

    insp_stmt = select(Inspection).where(
        Inspection.site_id == site_id,
        Inspection.captured_at >= start_dt,
        Inspection.captured_at <= end_dt,
    )
    if zone_id:
        target_zone = db.scalar(select(Zone).where(Zone.id == zone_id, Zone.site_id == site_id))
        if target_zone is not None:
            insp_stmt = insp_stmt.where(
                (Inspection.zone_id == zone_id)
                | (Inspection.zone_id.is_(None) & (Inspection.camera_id == target_zone.camera_id))
            )
        else:
            insp_stmt = insp_stmt.where(Inspection.zone_id == zone_id)
    insps = list(db.scalars(insp_stmt).all())

    ev_stmt = select(Event).where(
        Event.site_id == site_id,
        Event.opened_at >= start_dt,
        Event.opened_at <= end_dt,
        Event.is_legal_reference.is_(data_type == "LEGAL_REF"),
    )
    if zone_id:
        ev_stmt = ev_stmt.where(Event.zone_id == zone_id)
    evs = list(db.scalars(ev_stmt).all())

    if zone_id:  # 한 사진에 여러 구역이 있어 이 구역의 판정만 센다. 끊긴 사진은 카메라 전체가 점검 불가다
        insps = [i for i in insps if i.zone_verdicts_json is None or zone_id in i.zone_verdicts_json]
    planned: dict[str, list[PlannedTime]] = {}
    for t in planned_times(db, site_id, start_dt, end_dt):
        planned.setdefault(t.zone_id, []).append(t)
    important = {zid for zid in planned if is_important_zone(db, db.get(Zone, zid))}
    verdicts = [_report_verdict(i, zone_id, planned, important) for i in insps]
    total_insp = len(insps)
    unavailable_cnt = sum(1 for v in verdicts if v in ("INSPECTION_UNAVAILABLE", "UNVERIFIABLE"))
    boundary_cnt = verdicts.count("BOUNDARY")
    normal_cnt = verdicts.count("NORMAL")
    planned_cnt = verdicts.count(PLANNED)
    denom = total_insp - unavailable_cnt - boundary_cnt - planned_cnt
    normal_rate = round((normal_cnt / denom) * 100.0, 2) if denom > 0 else None

    provisional_cnt = sum(1 for e in evs if e.is_provisional_alert and e.action_status not in ("RESOLVED", "FALSE_POSITIVE"))
    confirmed_violations = sum(1 for e in evs if _is_violation(e))
    closed_cnt = sum(1 for e in evs if e.action_status in ("RESOLVED", "FALSE_POSITIVE"))
    boundary_events = sum(1 for e in evs if e.inspection_verdict == "BOUNDARY")

    ack_secs = [
        (ensure_utc(e.acknowledged_at) - ensure_utc(e.opened_at)).total_seconds()  # type: ignore[operator]
        for e in evs
        if e.acknowledged_at is not None
    ]
    res_secs = [
        (ensure_utc(e.resolved_at) - ensure_utc(e.opened_at)).total_seconds()  # type: ignore[operator]
        for e in evs
        if e.resolved_at is not None
    ]

    # 미결 건은 언제 시작했든 기간 끝까지 남아 있으면 표시한다 (A8)
    open_stmt = select(Event).where(
        Event.site_id == site_id,
        Event.opened_at <= end_dt,
        Event.is_legal_reference.is_(data_type == "LEGAL_REF"),
        or_(Event.action_status.in_(OPEN_STATUSES), Event.resolved_at > end_dt),
    )
    if zone_id:
        open_stmt = open_stmt.where(Event.zone_id == zone_id)
    open_cases = list(db.scalars(open_stmt.order_by(Event.opened_at)).all())

    again = find_recurrences(db, evs)  # 조치 뒤 재발 (이슈 50)
    repeats: dict[str, int] = {}
    for e in evs:
        if e.id in again:
            repeats[e.zone_id] = repeats.get(e.zone_id, 0) + 1
    zone_names = {z.id: z.name for z in db.scalars(select(Zone).where(Zone.id.in_(repeats)))} if repeats else {}

    by_day: dict[str, int] = {}
    for e in evs:
        day_key = ensure_utc(e.opened_at).astimezone(KST).strftime("%Y-%m-%d")  # type: ignore[union-attr]
        by_day[day_key] = by_day.get(day_key, 0) + 1

    return {
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "data_type": data_type,
        "zone_id": zone_id,
        "zone_name": db.scalar(select(Zone.name).where(Zone.id == zone_id, Zone.site_id == site_id)) if zone_id else None,
        "total_inspections": total_insp,
        "normal_count": normal_cnt,
        "unavailable_count": unavailable_cnt,
        "boundary_count": boundary_cnt,
        "planned_count": planned_cnt,
        "normal_rate_pct": normal_rate,  # denom == 0 -> None (UI 표시: N/A)
        "total_events": len(evs),
        "provisional_alerts": provisional_cnt,
        "confirmed_violations": confirmed_violations,
        "boundary_events_excluded_from_violations": boundary_events,
        "closed_events": closed_cnt,
        "closure_rate_pct": round((closed_cnt / len(evs)) * 100.0, 1) if evs else None,
        "avg_ack_minutes": round(sum(ack_secs) / len(ack_secs) / 60.0, 1) if ack_secs else None,
        "avg_resolve_minutes": round(sum(res_secs) / len(res_secs) / 60.0, 1) if res_secs else None,
        "recurred_events": len(again),
        "recurred_zones": [{"zone_id": z, "zone_name": zone_names.get(z, ""), "count": n} for z, n in sorted(repeats.items(), key=lambda x: (-x[1], zone_names.get(x[0], "")))[:10]],
        "open_events": len(open_cases),
        "open_cases": [
            {"id": e.id, "title": e.title, "alert_level": e.alert_level, "action_status": e.action_status, "opened_at": ensure_utc(e.opened_at).isoformat(), "remind_count": e.remind_count}
            for e in open_cases[:50]
        ],
        "daily_trend": [{"date": k, "count": v} for k, v in sorted(by_day.items())],
        "disclaimer": "본 보고서의 자동 스냅샷 점검 결과는 법정 안전 점검 및 사람의 현장 확인을 대체하지 않습니다.",
    }


def expire_in_use_holds(db: Session, site_id: str) -> int:
    """UC-09: IN_USE / MOVING_WORK TTL(기본 2시간) 만료 시 억제 해제 및 재점검 필요 상태 기록."""
    now = utcnow()
    held = list(
        db.scalars(
            select(Event).where(
                Event.site_id == site_id,
                Event.human_reason.in_(["IN_USE", "MOVING_WORK"]),
                Event.valid_until.is_not(None),
                Event.action_status.in_(["ALERT_OPEN", "ACKNOWLEDGED", "IN_PROGRESS", "POST_ACTION_PENDING"]),
            )
        ).all()
    )
    expired = 0
    planned = planned_now(db, site_id, now)
    for ev in held:
        vu = ensure_utc(ev.valid_until)
        zone = db.get(Zone, ev.zone_id)
        if vu is None or vu > now:
            continue
        if ev.action_status != "POST_ACTION_PENDING" and is_quiet(db, planned, ev, zone):
            continue  # 미리 입력한 시간에는 알리지 않는다. 그 시간이 끝나면 다시 본다 (5.3절)
        old_status = ev.action_status
        old_reason = ev.human_reason
        ev.valid_until = None
        if ev.action_status == "POST_ACTION_PENDING":
            continue  # 이미 정상으로 돌아왔다. 입력한 사유를 남긴다
        ev.human_reason = None
        ev.action_status = "ALERT_OPEN"
        ev.remind_count, ev.escalated_at = 0, None
        if ev.alert_level == "CAUTION":
            ev.alert_level = "NEEDS_REVIEW"  # 끝났는데 그대로면 "확인 필요" (A5)
        if ev.alert_level == "PRIORITY" or is_alert_enabled_for_zone(db, zone, now):
            dispatch_notifications(db, ev, zone, now=now, prefix="사용 시간 끝남")
        db.add(
            EventStateHistory(
                site_id=site_id,
                event_id=ev.id,
                from_status=old_status,
                to_status=ev.action_status,
                actor_user_id=None,
                note=f"'{old_reason}' TTL 만료 — 자동 재점검 필요 (UC-09)",
                changed_at=now,
            )
        )
        broker.publish(
            site_id,
            "event.recheck_due",
            {"event_id": ev.id, "zone_id": ev.zone_id, "previous_reason": old_reason},
        )
        expired += 1
    return expired


def _is_violation(e: Event) -> bool:
    """위반 건수에 넣는가. 일반 구역의 걸침은 사람이 고른 사유와 상관없이 뺀다 (A3)."""
    if e.alert_level == "PRIORITY":
        return e.human_reason == "MISPLACED_VIOLATION" or (e.action_status == "RESOLVED" and e.human_reason not in ("FALSE_POSITIVE", "IN_USE", "MOVING_WORK", "UNVERIFIABLE"))
    return e.human_reason == "MISPLACED_VIOLATION" and e.inspection_verdict != "BOUNDARY"


def _photo_expiry(asset: EvidenceAsset) -> dt.datetime | None:
    settings = get_settings()
    if asset.kind == "REPORT_PDF":  # 설정을 바꾸면 이미 만든 PDF에도 적용한다
        return ensure_utc(asset.created_at) + dt.timedelta(days=settings.report_pdf_retention_days)
    if asset.is_pinned:
        return ensure_utc(asset.created_at) + dt.timedelta(days=settings.pinned_evidence_retention_days)
    return ensure_utc(asset.expires_at)


def _replace_with_blurred(db: Session, event: Event, asset: EvidenceAsset) -> bool:
    """미결 건의 알림 사진을 얼굴을 가린 사본으로 바꾼다. 원본은 지운다. 가릴 수 없으면 False (B3)."""
    try:
        data = blurred_event_photo(db, event)
    except PhotoUnavailable:
        return False
    storage = get_storage_adapter()
    old_key, old_bucket = asset.storage_key, asset.bucket
    new_key, size, sha = storage.save_bytes(f"blurred/{asset.site_id}/{asset.id}.png", data, bucket=asset.bucket)
    asset.storage_key, asset.size_bytes, asset.sha256_hash, asset.mime_type, asset.blur_applied = new_key, size, sha, "image/png", True
    storage.delete(old_key, bucket=old_bucket)
    return True


def run_retention_sweep(db: Session, *, site_id: str, actor_user_id: str | None = None) -> dict[str, int]:
    """기한이 지난 사진과 보고서 PDF를 지운다 (B3, 5.5절). 지금 쓰는 기준 사진과 등록한 모습은 지우지 않는다."""
    now = utcnow()
    storage = get_storage_adapter()
    candidates = list(
        db.scalars(
            select(EvidenceAsset).where(
                EvidenceAsset.site_id == site_id,
                EvidenceAsset.deleted_at.is_(None),
                EvidenceAsset.kind.in_(("RAW", "OVERLAY", "RECHECK", "ACTION", "REPORT_PHOTO", "REPORT_PDF"))
                | (EvidenceAsset.kind.in_(("REF", "OBJECT_LOOK")) & EvidenceAsset.is_pinned.is_(False)),  # 승인되지 않았거나 바꾸고 지운 기준 사진과 등록한 모습
            )
        ).all()
    )
    open_photos = {
        asset_id: event
        for event, asset_id in db.execute(
            select(Event, Inspection.raw_asset_id)
            .join(Inspection, Inspection.id == Event.inspection_id)
            .where(Event.site_id == site_id, Event.action_status.in_(OPEN_STATUSES))
        )
    }
    max_age = dt.timedelta(days=get_settings().pinned_evidence_retention_days)
    deleted = blurred = failed = 0
    files: list[str] = []
    for asset in candidates:
        exp = _photo_expiry(asset)
        if exp is None or exp > now:
            continue
        event = open_photos.get(asset.id)
        if event and now - ensure_utc(asset.created_at) < max_age:
            if asset.blur_applied:
                continue
            original = asset.storage_key
            try:
                kept = _replace_with_blurred(db, event, asset)
            except Exception:  # 모델을 못 불러온 경우 등. 사진을 잃지 않게 두고 다음 정리 때 다시 한다
                log.exception("미결 사진을 가리지 못했습니다 (asset %s)", asset.id)
                failed += 1
                continue
            if kept:
                blurred += 1
                files.append(original)  # 가린 사본만 남기고 원본은 지웠다
                continue
        storage.delete(asset.storage_key, bucket=asset.bucket)
        asset.deleted_at = now
        deleted += 1
        files.append(asset.storage_key)
    if deleted or blurred or failed or actor_user_id:  # 1분마다 도는 작업이라 한 일이 없으면 기록하지 않는다
        log_disposal(db, site_id, actor_user_id, {"deleted_count": deleted, "blurred_count": blurred, "blur_failed_count": failed}, files)
    return {"deleted_count": deleted, "blurred_count": blurred, "blur_failed_count": failed, "checked_count": len(candidates)}
