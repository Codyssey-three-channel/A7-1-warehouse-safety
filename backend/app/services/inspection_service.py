"""점검 수집 · 1회 팬아웃 · 비동기 2단계 재확인 · 이벤트 상태 머신 · 보고서/보존 서비스."""

from __future__ import annotations

import datetime as dt
import hashlib
import io
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from PIL import Image, ImageFilter

from sqlalchemy import select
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
    ObjectProfile,
    User,
    Zone,
    ZoneRule,
    ZoneSchedule,
)
from app.services.adapters import DetectionResult, get_detector_adapter, get_storage_adapter, send_notification
from app.services.approval_service import write_audit
from app.services.alert_confirm import (
    LEVEL_ORDER,
    OPEN_STATUSES,
    get_streak,
    is_late,
    needs_real_detection,
    observe,
    required_count,
    state_of,
    verdict_of,
)
from app.services.change_gate import GateDecision, compare_frames, parse_ignore_rects
from app.services.geometry import alert_level_for, evaluate_zone_detections
from app.services.pubsub import broker
from app.services.scene_renderer import render_overlay, render_warehouse_scene

KST = ZoneInfo("Asia/Seoul")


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


def _apply_person_face_blur(image_bytes: bytes, detections: list[DetectionResult]) -> tuple[bytes, bool]:
    """face_blur_enabled=true 시 person 탐지 상단 35%(안면 영역)에 Pillow GaussianBlur 적용."""
    person_boxes = [
        d["bbox_xyxy"]
        for d in detections
        if str(d.get("class_name", "")).strip().lower() == "person"
        and isinstance(d.get("bbox_xyxy"), list)
        and len(d["bbox_xyxy"]) == 4
    ]
    if not person_boxes or not image_bytes:
        return image_bytes, False
    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    except Exception:
        return image_bytes, False
    w, h = img.size
    applied = False
    for bx in person_boxes:
        x1, y1, x2, y2 = map(float, bx)
        ix1 = max(0, min(w - 1, int(x1)))
        iy1 = max(0, min(h - 1, int(y1)))
        ix2 = max(ix1 + 1, min(w, int(x2)))
        iy2 = max(iy1 + 1, min(h, int(y1 + (y2 - y1) * 0.35)))
        if ix2 > ix1 and iy2 > iy1:
            crop = img.crop((ix1, iy1, ix2, iy2)).filter(ImageFilter.GaussianBlur(radius=10))
            img.paste(crop, (ix1, iy1, ix2, iy2))
            applied = True
    if not applied:
        return image_bytes, False
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue(), True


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
        if is_pinned or kind.upper() in ("REF", "CUSTOM_SAMPLE", "REPORT_PDF")
        else "evidence"
    )
    key = f"{kind.lower()}/{site_id}/{now.strftime('%Y/%m/%d')}/{digest[:16]}.{ext}"
    storage_key, size_bytes, sha = storage.save_bytes(key, data, bucket=target_bucket)
    expires_at = None
    if kind.upper() in ("RAW", "OVERLAY", "RECHECK") and not is_pinned:
        expires_at = now + dt.timedelta(days=settings.evidence_retention_days)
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


def _dispatch_notifications(db: Session, event: Event, zone: Zone) -> None:
    policies = list(
        db.scalars(
            select(NotificationPolicy).where(
                NotificationPolicy.site_id == event.site_id,
                NotificationPolicy.alert_level == event.alert_level,
                NotificationPolicy.is_enabled.is_(True),
            )
        ).all()
    )
    zone_pol = next((p for p in policies if p.zone_id == zone.id), None)
    pol = zone_pol or next((p for p in policies if p.zone_id is None), None)
    channels = pol.channels_json if pol else ["SSE"]
    assignees = list(
        db.scalars(
            select(Assignment).where(Assignment.target_type == "ZONE", Assignment.target_id == zone.id)
        ).all()
    )
    recipient_id = assignees[0].user_id if assignees else None
    for ch in channels:
        status, err = send_notification(ch, f"[{event.alert_level}] {event.title}", event.summary)
        db.add(
            NotificationDelivery(
                site_id=event.site_id,
                event_id=event.id,
                recipient_user_id=recipient_id,
                channel=ch,
                status=status,
                error_message=err,
            )
        )


def _classify_observation(detections: list[DetectionResult], *, force_ambiguous: bool = False) -> str:
    settings = get_settings()
    if force_ambiguous:
        return "AMBIGUOUS"
    if not detections:
        return "NOT_DETECTED"
    for d in detections:
        x1, y1, x2, y2 = map(float, d["bbox_xyxy"])
        area = max(0.0, x2 - x1) * max(0.0, y2 - y1)
        if settings.ambiguous_low <= float(d["confidence"]) < settings.ambiguous_high or area <= settings.min_box_area_px:
            return "AMBIGUOUS"
    return "DETECTED"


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
    if captured_at - ensure_utc(ref.captured_at) >= dt.timedelta(seconds=settings.change_gate_max_reuse_sec):
        return GateDecision(False, None, "REFERENCE_EXPIRED"), None
    if ref.observation_status == "AMBIGUOUS" or ref.recheck_attempted:
        return GateDecision(False, None, "REFERENCE_AMBIGUOUS"), None
    if (
        ref.weights_sha256 != weights_sha256
        or ref.conf_threshold != settings.detector_conf_threshold
        or ref.model_id.startswith("mock") != (settings.detector_backend.lower() == "mock")
    ):
        return GateDecision(False, None, "MODEL_CHANGED"), None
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
    allow_detection_reuse: bool = True,
) -> dict[str, Any]:
    """카메라 프레임 1회 추론 -> 소속 활성 구역 전체 팬아웃 판정 (idempotent)."""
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
        return {"duplicate": False, "inspection_id": insp.id, "verdict": "INSPECTION_UNAVAILABLE", "events_created": []}

    zones = list(
        db.scalars(
            select(Zone).where(Zone.camera_id == camera.id, Zone.site_id == site_id, Zone.is_active.is_(True))
        ).all()
    )
    weights_sha256 = _compute_weights_sha256(settings.detector_weights_path)
    zone_rules = {
        zone.id: list(db.scalars(select(ZoneRule).where(ZoneRule.zone_id == zone.id, ZoneRule.is_active.is_(True))).all())
        for zone in zones
    }
    simulated = hint_detections is not None or recheck_detections is not None or force_ambiguous or recheck_fail
    gate, gate_ref = GateDecision(False, None, "OFF"), None
    if settings.change_gate_mode != "off" and allow_detection_reuse and not simulated:
        gate, gate_ref = _check_change_gate(
            db, camera=camera, zones=zones, image_bytes=image_bytes, captured_at=cap_utc, weights_sha256=weights_sha256
        )
        if gate.unchanged and any(
            is_alert_enabled_for_zone(db, z, cap_utc) and needs_real_detection(db, z, zone_rules[z.id]) for z in zones
        ):
            gate = GateDecision(False, gate.score, "PENDING_ALERT")

    detection_source = "DETECTOR"
    if gate.unchanged and settings.change_gate_mode == "on":
        # 추론만 생략한다. 아래의 구역 규칙 판정과 이벤트 처리는 똑같이 수행한다.
        detection_source = "REUSED"
        dets = [dict(d) for d in gate_ref.raw_detections_json]
        model_id, model_version = gate_ref.model_id, gate_ref.model_version
    else:
        detector = get_detector_adapter()
        dets = detector.detect(image_bytes, settings.detector_conf_threshold, hint_detections=hint_detections)
        model_id, model_version = detector.model_id, detector.model_version
        if gate.unchanged:
            detection_source = "SHADOW_MATCH" if _same_detections(gate_ref.raw_detections_json, dets) else "SHADOW_MISMATCH"
    raw_detections = None if simulated else [dict(d) for d in dets]
    stored_raw_bytes = image_bytes
    blur_applied = False
    if settings.face_blur_enabled:
        stored_raw_bytes, blur_applied = _apply_person_face_blur(image_bytes, dets)
    raw_asset = save_asset(db, site_id=site_id, kind="RAW", data=stored_raw_bytes, blur_applied=blur_applied)
    obs_status = _classify_observation(dets, force_ambiguous=force_ambiguous)

    recheck_attempted = False
    recheck_result = None
    recheck_asset_id = None
    if obs_status == "AMBIGUOUS":
        recheck_attempted = True
        recheck_asset = save_asset(db, site_id=site_id, kind="RECHECK", data=stored_raw_bytes, blur_applied=blur_applied)
        recheck_asset_id = recheck_asset.id
        if recheck_fail:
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
        weights_sha256=weights_sha256,
        conf_threshold=settings.detector_conf_threshold,
        raw_asset_id=raw_asset.id,
        recheck_asset_id=recheck_asset_id,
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

    if recheck_result in ("UNVERIFIABLE", "NEEDS_REVIEW") and zones:
        # 2단계 재확인 실패/모호 -> 절대 NORMAL 치환 금지!
        target_zone = zones[0]
        worst_global_verdict = recheck_result
        ev = _open_or_merge_event(
            db,
            site_id=site_id,
            zone=target_zone,
            rule=None,
            obj=None,
            insp=insp,
            verdict=recheck_result,
            alert_level="NEEDS_REVIEW",
            absence_subtype=None,
            detected_qty=None,
            expected_qty=None,
            title=f"{target_zone.name} 원본 재확인 {'불가' if recheck_result == 'UNVERIFIABLE' else '모호'}",
            summary="1차 AMBIGUOUS 이후 고해상도 재확인에서 확정되지 않아 담당자 확인이 필요합니다.",
            captured_at=cap_utc,
            calibration_missing=calibration_missing,
        )
        if ev:
            created_event_ids.append(ev.id)
    else:
        for zone in zones:
            zone_objs = list(
                db.scalars(
                    select(ObjectProfile).where(ObjectProfile.zone_id == zone.id, ObjectProfile.is_active.is_(True))
                ).all()
            )
            for rule in zone_rules[zone.id]:
                matched_obj = next((o for o in zone_objs if o.expected_qty and o.model_class_name in (rule.target_classes_json or [])), None)
                exp_qty = matched_obj.expected_qty if matched_obj else None
                res = evaluate_zone_detections(
                    rule_type=rule.rule_type,
                    zone_polygon_px=[(float(p[0]), float(p[1])) for p in zone.polygon_json],
                    target_classes=rule.target_classes_json or [],
                    detections=dets,
                    homography_matrix=h_matrix,
                    safety_margin_cm=rule.safety_margin_cm,
                    boundary_tolerance_cm=rule.boundary_tolerance_cm,
                    expected_qty=exp_qty,
                    is_priority_safety=zone.is_priority_safety,
                )
                for md in res["matched_detections"]:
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
                            quality_features_json={"source": source_resolution, "recheck": recheck_attempted},
                        )
                    )

                verdict = res["verdict"]
                streak = get_streak(db, rule)
                late = is_late(streak, cap_utc)
                if not late:
                    streak, confirmed = observe(
                        db,
                        zone=zone,
                        rule=rule,
                        streak=streak,
                        state=None if verdict == "NORMAL" else state_of(verdict, res["absence_subtype"]),
                        captured_at=cap_utc,
                        inspection_id=insp.id,
                        reused=detection_source == "REUSED",
                    )
                if verdict == "NORMAL":
                    if not late:
                        _handle_resolved_observation(db, site_id=site_id, zone=zone, rule=rule, captured_at=cap_utc)
                    continue

                if worst_global_verdict == "NORMAL" or verdict == "VIOLATION_CANDIDATE":
                    worst_global_verdict = verdict

                if not is_alert_enabled_for_zone(db, zone, cap_utc):
                    continue  # 일반 구역 비작업 시간 -> 기록만 저장, 알림 skip (Q21)
                if late:
                    continue  # 늦게 도착한 과거 사진 -> 기록만 저장

                observed = state_of(verdict, res["absence_subtype"])
                if confirmed != observed:
                    pending_alerts.append(
                        {
                            "rule_id": rule.id,
                            "zone_name": zone.name,
                            "state": observed,
                            "count": streak.counts_json[observed],
                            "required": required_count(zone, rule, observed),
                        }
                    )
                if confirmed is None:
                    continue  # 연속 횟수를 채우기 전 -> 기록만 저장 (A1, A4)

                # 관측은 이탈이어도 횟수를 채운 것이 걸침뿐이면 걸침으로 알린다
                ev_verdict, ev_subtype = verdict_of(confirmed)
                title, summary = _format_event_text(zone, rule, matched_obj, ev_verdict, ev_subtype, res["detected_qty"], exp_qty)
                ev = _open_or_merge_event(
                    db,
                    site_id=site_id,
                    zone=zone,
                    rule=rule,
                    obj=matched_obj,
                    insp=insp,
                    verdict=ev_verdict,
                    alert_level=alert_level_for(confirmed, zone.is_priority_safety),
                    absence_subtype=ev_subtype,
                    detected_qty=res["detected_qty"],
                    expected_qty=exp_qty,
                    title=title,
                    summary=summary,
                    captured_at=cap_utc,
                    calibration_missing=calibration_missing,
                    note=f"{streak.counts_json[confirmed]}회 연속 관측, 첫 감지 {ensure_utc(streak.first_seen_at).astimezone(KST):%Y-%m-%d %H:%M:%S} KST",
                )
                if ev:
                    created_event_ids.append(ev.id)

    insp.inspection_verdict = worst_global_verdict
    overlay_bytes = render_overlay(
        stored_raw_bytes,
        [{"name": z.name, "polygon_json": z.polygon_json, "is_priority_safety": z.is_priority_safety} for z in zones],
        all_overlay_dets if all_overlay_dets else dets,
        badge_text=f"VERDICT: {worst_global_verdict}" + (" [UNQUALIFIED]" if calibration_missing else ""),
    )
    overlay_asset = save_asset(db, site_id=site_id, kind="OVERLAY", data=overlay_bytes, blur_applied=blur_applied)
    insp.overlay_asset_id = overlay_asset.id

    db.add(
        DeviceHealth(
            site_id=site_id,
            camera_id=camera.id,
            status="ONLINE" if clock_skew_ms < settings.clock_skew_warn_sec * 1000 else "DEGRADED",
            last_success_at=cap_utc,
            latency_ms=42,
            clock_skew_ms=clock_skew_ms,
            error_detail="CLOCK_SKEW_WARNING" if clock_skew_ms >= settings.clock_skew_warn_sec * 1000 else None,
        )
    )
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
        "pending_alerts": pending_alerts,
    }


def _format_event_text(
    zone: Zone,
    rule: ZoneRule,
    obj: ObjectProfile | None,
    verdict: str,
    absence_subtype: str | None,
    detected_qty: int | None,
    expected_qty: int | None,
) -> tuple[str, str]:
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
    note: str | None = None,
) -> Event | None:
    stmt = select(Event).where(
        Event.site_id == site_id,
        Event.zone_id == zone.id,
        Event.action_status.in_(OPEN_STATUSES),
    )
    if rule is not None:
        stmt = stmt.where(Event.rule_id == rule.id)
    open_ev = db.scalar(stmt.order_by(Event.opened_at.desc()))

    if open_ev:
        # IN_USE / MOVING_WORK TTL 유효 중에는 등급 상향/중복 알림 억제 (Q21)
        valid_until = ensure_utc(open_ev.valid_until)
        if valid_until and valid_until > captured_at and open_ev.human_reason in ("IN_USE", "MOVING_WORK"):
            open_ev.last_seen_at = captured_at
            open_ev.occurrence_count += 1
            return None
        open_ev.last_seen_at = captured_at
        open_ev.occurrence_count += 1
        open_ev.inspection_id = insp.id
        open_ev.detected_qty = detected_qty
        open_ev.expected_qty = expected_qty
        # 주의(LOW_QUANTITY) -> 우선 확인(FULL_ABSENCE) 등 등급 상향 반영
        if LEVEL_ORDER.get(alert_level, 0) > LEVEL_ORDER.get(open_ev.alert_level, 0):
            open_ev.alert_level = alert_level
            open_ev.inspection_verdict = verdict
            open_ev.absence_subtype = absence_subtype
            open_ev.title = title
            open_ev.summary = summary
            _dispatch_notifications(db, open_ev, zone)
            broker.publish(site_id, "event.escalated", {"event_id": open_ev.id, "alert_level": alert_level, "title": title})
        return open_ev

    # 쿨다운 체크 (Q15: 우선 구역 0초 허용)
    last_closed = db.scalar(
        select(Event)
        .where(
            Event.site_id == site_id,
            Event.zone_id == zone.id,
            Event.rule_id == (rule.id if rule else None),
            Event.action_status.in_(["RESOLVED", "FALSE_POSITIVE"]),
        )
        .order_by(Event.resolved_at.desc())
    )
    if last_closed and last_closed.cooldown_until:
        cu = ensure_utc(last_closed.cooldown_until)
        if cu and cu > captured_at:
            return None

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
    _dispatch_notifications(db, ev, zone)
    broker.publish(
        site_id,
        "event.created",
        {"event_id": ev.id, "zone_id": zone.id, "alert_level": ev.alert_level, "title": ev.title, "verdict": ev.inspection_verdict},
    )
    return ev


def _handle_resolved_observation(
    db: Session,
    *,
    site_id: str,
    zone: Zone,
    rule: ZoneRule,
    captured_at: dt.datetime,
) -> None:
    """현장 해소 관측 시: '주의'(CAUTION) + allow_auto_resolve 만 자동 RESOLVED, 나머지는 POST_ACTION_PENDING (Q21)."""
    open_evs = list(
        db.scalars(
            select(Event).where(
                Event.site_id == site_id,
                Event.zone_id == zone.id,
                Event.rule_id == rule.id,
                Event.action_status.in_(["ALERT_OPEN", "ACKNOWLEDGED", "IN_PROGRESS"]),
            )
        ).all()
    )
    for ev in open_evs:
        old = ev.action_status
        if ev.alert_level == "CAUTION" and rule.allow_auto_resolve:
            ev.action_status = "RESOLVED"
            ev.resolved_at = captured_at
            ev.cooldown_until = captured_at + dt.timedelta(seconds=rule.cooldown_sec)
            note = "현장 해소 관측 — '주의' 등급 자동 종결 (Q21)"
        else:
            ev.action_status = "POST_ACTION_PENDING"
            note = "현장 해소 관측 — 사후 처리 및 결재 대기"
        db.add(EventStateHistory(site_id=site_id, event_id=ev.id, from_status=old, to_status=ev.action_status, note=note, changed_at=captured_at))
        broker.publish(site_id, "event.updated", {"event_id": ev.id, "action_status": ev.action_status})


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

    total_insp = len(insps)
    unavailable_cnt = sum(1 for i in insps if not i.is_available or i.inspection_verdict == "INSPECTION_UNAVAILABLE")
    boundary_cnt = sum(1 for i in insps if i.inspection_verdict == "BOUNDARY")
    normal_cnt = sum(1 for i in insps if i.is_available and i.inspection_verdict == "NORMAL")
    denom = total_insp - unavailable_cnt - boundary_cnt
    normal_rate = round((normal_cnt / denom) * 100.0, 2) if denom > 0 else None

    provisional_cnt = sum(1 for e in evs if e.is_provisional_alert and e.action_status not in ("RESOLVED", "FALSE_POSITIVE"))
    confirmed_violations = sum(1 for e in evs if e.human_reason == "MISPLACED_VIOLATION" or (e.alert_level == "PRIORITY" and e.action_status == "RESOLVED" and e.human_reason != "FALSE_POSITIVE"))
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

    by_day: dict[str, int] = {}
    for e in evs:
        day_key = ensure_utc(e.opened_at).astimezone(KST).strftime("%Y-%m-%d")  # type: ignore[union-attr]
        by_day[day_key] = by_day.get(day_key, 0) + 1

    return {
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "data_type": data_type,
        "total_inspections": total_insp,
        "normal_count": normal_cnt,
        "unavailable_count": unavailable_cnt,
        "boundary_count": boundary_cnt,
        "normal_rate_pct": normal_rate,  # denom == 0 -> None (UI 표시: N/A)
        "total_events": len(evs),
        "provisional_alerts": provisional_cnt,
        "confirmed_violations": confirmed_violations,
        "boundary_events_excluded_from_violations": boundary_events,
        "closed_events": closed_cnt,
        "closure_rate_pct": round((closed_cnt / len(evs)) * 100.0, 1) if evs else None,
        "avg_ack_minutes": round(sum(ack_secs) / len(ack_secs) / 60.0, 1) if ack_secs else None,
        "avg_resolve_minutes": round(sum(res_secs) / len(res_secs) / 60.0, 1) if res_secs else None,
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
    for ev in held:
        vu = ensure_utc(ev.valid_until)
        if vu is None or vu > now:
            continue
        old_status = ev.action_status
        old_reason = ev.human_reason
        ev.valid_until = None
        ev.human_reason = None
        if ev.action_status != "ALERT_OPEN":
            ev.action_status = "ALERT_OPEN"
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


def run_retention_sweep(db: Session, *, site_id: str, actor_user_id: str | None = None) -> dict[str, int]:
    """90일 만료 증거 삭제 (is_pinned=True 승인 보고서 증빙은 파기 제외, Q30)."""
    now = utcnow()
    storage = get_storage_adapter()
    candidates = list(
        db.scalars(
            select(EvidenceAsset).where(
                EvidenceAsset.site_id == site_id,
                EvidenceAsset.kind.in_(["RAW", "OVERLAY", "RECHECK"]),
                EvidenceAsset.is_pinned.is_(False),
                EvidenceAsset.deleted_at.is_(None),
                EvidenceAsset.expires_at.is_not(None),
            )
        ).all()
    )
    deleted = 0
    for asset in candidates:
        exp = ensure_utc(asset.expires_at)
        if exp and exp <= now:
            storage.delete(asset.storage_key, bucket=asset.bucket)
            asset.deleted_at = now
            deleted += 1
    write_audit(db, site_id=site_id, actor_user_id=actor_user_id, action="RETENTION_RUN", resource_type="EVIDENCE_ASSET", resource_id=None, after_json={"deleted_count": deleted, "pinned_excluded": True})
    return {"deleted_count": deleted, "checked_count": len(candidates)}
