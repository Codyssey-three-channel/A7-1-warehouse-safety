"""기한이 지난 점검·조치 기록을 지운다 (B3, 5.5절). 사진과 PDF의 기한은 inspection_service.run_retention_sweep이 보고, 무엇을 지웠는지는 여기의 log_disposal로 남긴다.

지우지 않는 것: 아직 끝나지 않은 알림, 결재 문서와 잠근 보고서, 감사 로그.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import delete, exists, or_, select, text, update
from sqlalchemy.orm import Session, aliased

from app.core.config import get_settings
from app.core.security import utcnow
from app.models import (
    Camera,
    CameraCalibration,
    CustomDatasetSample,
    Detection,
    DeviceHealth,
    Event,
    EventAction,
    EventStateHistory,
    EvidenceAsset,
    Inspection,
    NotificationDelivery,
    ObjectProfile,
    PlannedUse,
    Site,
    TrainingRecord,
    User,
    UserRole,
    Zone,
)
from app.services.approval_service import write_audit

FILES_PER_LOG = 200  # 감사 기록 한 줄에 적는 파일 수
BATCH = 1000  # 1분마다 돈다. 한 번에 많이 지워 DB를 오래 잡지 않는다



def disposal_manager(db: Session, site_id: str) -> User | None:
    """사업장의 사진 파기 담당자. 정하지 않았거나 정지됐거나 관리자가 아니게 됐으면 None (B3)."""
    user_id = (db.scalar(select(Site.settings_json).where(Site.id == site_id)) or {}).get("disposal_manager_id")
    return db.scalar(
        select(User).join(UserRole, UserRole.user_id == User.id)
        .where(User.id == user_id, User.site_id == site_id, User.is_active.is_(True), UserRole.role_code == "SITE_ADMIN")
    ) if user_id else None


def log_disposal(db: Session, site_id: str, actor_user_id: str | None, counts: dict[str, int], files: list[str]) -> None:
    """지운 파일의 이름, 때, 담당자를 감사 기록에 남긴다 (표준 개인정보 보호지침 제42조제2항). 파일 이름에 사람 이름은 들어 있지 않다."""
    manager = disposal_manager(db, site_id)
    common = {"disposal_manager_id": manager.id if manager else None, "automatic": actor_user_id is None}
    for i in range(0, max(1, len(files)), FILES_PER_LOG):
        after = {**(counts if i == 0 else {}), **common, "files": files[i : i + FILES_PER_LOG]}
        write_audit(db, site_id=site_id, actor_user_id=actor_user_id, action="RETENTION_RUN", resource_type="EVIDENCE_ASSET", resource_id=None, after_json=after)


def _delete_history(db: Session, event_ids: list[str]) -> None:
    """운영 DB에서는 서비스 계정이 상태 이력을 지울 수 없다. 3년이 지난 것만 지우는 DB 함수를 부른다 (post_migrate_hardening.sql)."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT purge_event_history(CAST(:ids AS text[]))"), {"ids": event_ids})
    else:
        db.execute(delete(EventStateHistory).where(EventStateHistory.event_id.in_(event_ids)))


def _older(column: Any, group: Any, hazardous: Any, now: dt.datetime) -> Any:
    """유해화학물질 구역이면 더 긴 기한을 쓴다."""
    s = get_settings()
    general, hazmat = (now - dt.timedelta(days=d) for d in (s.record_retention_days, s.hazmat_record_retention_days))
    return (column < general) & (group.not_in(hazardous) | (column < hazmat))


def purge_old_records(db: Session, site_id: str, now: dt.datetime | None = None) -> dict[str, int]:
    now = now or utcnow()
    hazmat_zones = select(ObjectProfile.zone_id).where(ObjectProfile.is_hazardous.is_(True))
    # 점검 한 건이 카메라의 여러 구역을 본다. 유해화학물질 구역이 하나라도 있으면 그 카메라의 점검은 오래 둔다
    hazmat_cameras = select(Zone.camera_id).where(Zone.id.in_(hazmat_zones))
    floor = now - dt.timedelta(days=get_settings().record_retention_days)

    event_ids = list(db.scalars(
        select(Event.id).where(
            Event.site_id == site_id, Event.action_status.in_(("RESOLVED", "FALSE_POSITIVE")), _older(Event.resolved_at, Event.zone_id, hazmat_zones, now),
            ~exists().where(EventStateHistory.event_id == Event.id, EventStateHistory.changed_at >= floor),
        ).order_by(Event.resolved_at).limit(BATCH)
    ))
    if event_ids:
        db.execute(update(Event).where(Event.previous_event_id.in_(event_ids)).values(previous_event_id=None))
        db.execute(update(TrainingRecord).where(TrainingRecord.related_event_id.in_(event_ids)).values(related_event_id=None))
        photos = set(db.scalars(select(EventAction.evidence_asset_id).where(EventAction.event_id.in_(event_ids), EventAction.evidence_asset_id.is_not(None))))
        db.execute(delete(EventAction).where(EventAction.event_id.in_(event_ids)))
        _delete_photo_rows(db, photos)
        db.execute(delete(NotificationDelivery).where(NotificationDelivery.event_id.in_(event_ids)))
        _delete_history(db, event_ids)
        db.execute(delete(Event).where(Event.id.in_(event_ids)))

    inspections = db.execute(
        select(Inspection.id, Inspection.raw_asset_id, Inspection.overlay_asset_id, Inspection.recheck_asset_id)
        .where(Inspection.site_id == site_id, _older(Inspection.captured_at, Inspection.camera_id, hazmat_cameras, now), ~exists().where(Event.inspection_id == Inspection.id))
        .order_by(Inspection.captured_at).limit(BATCH)
    ).all()
    insp_ids = [r[0] for r in inspections]
    if insp_ids:
        db.execute(delete(Detection).where(Detection.inspection_id.in_(insp_ids)))
        db.execute(delete(Inspection).where(Inspection.id.in_(insp_ids)))
        _delete_photo_rows(db, {a for r in inspections for a in r[1:] if a})

    uses = db.execute(delete(PlannedUse).where(PlannedUse.site_id == site_id, _older(PlannedUse.ends_at, PlannedUse.zone_id, hazmat_zones, now)).execution_options(synchronize_session=False)).rowcount
    db.execute(delete(DeviceHealth).where(DeviceHealth.site_id == site_id, DeviceHealth.recorded_at < floor).execution_options(synchronize_session=False))
    out = {"deleted_events": len(event_ids), "deleted_inspections": len(insp_ids), "deleted_planned_uses": uses}
    if any(out.values()):
        write_audit(db, site_id=site_id, actor_user_id=None, action="RECORD_RETENTION_RUN", resource_type="SITE", resource_id=site_id, after_json=out)
    return out


def _delete_photo_rows(db: Session, asset_ids: set[str]) -> None:
    """파일은 이미 지운 사진의 기록. 다른 곳에서 가리키면 둔다."""
    other = aliased(Inspection)
    a = EvidenceAsset.id
    used = or_(
        exists().where(or_(other.raw_asset_id == a, other.overlay_asset_id == a, other.recheck_asset_id == a)),
        exists().where(Camera.ref_asset_id == a), exists().where(CameraCalibration.ref_asset_id == a),
        exists().where(EventAction.evidence_asset_id == a), exists().where(CustomDatasetSample.asset_id == a),
    )
    ids = list(db.scalars(select(a).where(a.in_(asset_ids), EvidenceAsset.deleted_at.is_not(None), ~used)))
    db.execute(delete(EvidenceAsset).where(a.in_(ids)))
