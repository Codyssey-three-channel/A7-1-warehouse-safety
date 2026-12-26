"""볼 수 없음: 가려짐·어두움이나 카메라 끊김이 이어지면 중요 구역을 알린다 (통합 명세 B4, 5.4절).

상태를 따로 저장하지 않고 점검 기록에서 "언제부터 못 봤는가"를 구한다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - cheol zonecheck/core/events.py 341~368행 (커밋 dd4f949): 중요 구역만 '볼 수 없음'을 알리기. 10분과 90초로 정했다.

from __future__ import annotations

import datetime as dt

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import ensure_utc
from app.models import Camera, Inspection, Zone
from app.services.alert_confirm import is_important_zone
from app.services.inspection_service import MODEL_CLASS_UNKNOWN, camera_interval_sec, open_unseen_event

UNSEEN_VERDICTS = ("UNVERIFIABLE", "INSPECTION_UNAVAILABLE")


def unseen_reason(db: Session, camera: Camera, now: dt.datetime) -> str | None:
    """알릴 만큼 오래 못 봤으면 그 이유(점검 판정값)를 돌려준다."""

    def edge(fn, *conditions) -> dt.datetime | None:
        return ensure_utc(db.scalar(select(fn(Inspection.captured_at)).where(Inspection.camera_id == camera.id, *conditions)))

    first = edge(func.min)
    if first is None:
        return None  # 한 번도 연결된 적이 없는 카메라
    lost_after = max(camera.heartbeat_timeout_sec, 3 * camera_interval_sec(db, camera))
    last_photo = edge(func.max, Inspection.is_available.is_(True)) or first
    if (now - last_photo).total_seconds() >= lost_after:
        return "INSPECTION_UNAVAILABLE"
    # 모델이 모르는 물건 때문에 판정하지 못한 사진은 화면이 가려진 것이 아니다
    last_good = edge(func.max, or_(Inspection.inspection_verdict.not_in(UNSEEN_VERDICTS), Inspection.error_code == MODEL_CLASS_UNKNOWN))
    # 끊긴 시간은 세지 않는다. 오래 끊겼다가 가려진 사진 한 장이 들어왔다고 바로 알리지 않는다
    since = edge(func.min, Inspection.is_available.is_(True), *([Inspection.captured_at > last_good] if last_good else []))
    if since and (now - since).total_seconds() >= get_settings().obscured_alert_sec:
        return "UNVERIFIABLE"
    return None


# 참고: cheol zonecheck/core/events.py의 _on_unseen(341행)을 참고했다.
def check_unseen(db: Session, camera: Camera, now: dt.datetime) -> list[str]:
    """중요 구역마다 '확인 필요' 알림을 연다. 일반 구역은 점검 기록만 남긴다."""
    reason = unseen_reason(db, camera, now)
    if reason is None:
        return []
    insp = db.scalar(select(Inspection).where(Inspection.camera_id == camera.id).order_by(Inspection.captured_at.desc()).limit(1))
    zones = db.scalars(select(Zone).where(Zone.camera_id == camera.id, Zone.is_active.is_(True))).all()
    events = [open_unseen_event(db, zone=z, insp=insp, verdict=reason, captured_at=now) for z in zones if is_important_zone(db, z)]
    return [e.id for e in events if e]
