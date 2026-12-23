"""처리되지 않은 알림을 다시 보내고, '우선 확인'은 상급자에게도 알린다 (통합 명세 B9, 5.10절)."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import ensure_utc, utcnow
from app.models import ApprovalDelegation, Event, EventStateHistory, User, UserRole, Zone
from app.services.alert_confirm import is_important_zone
from app.services.inspection_service import dispatch_notifications, is_alert_enabled_for_zone, notification_policy, planned_kinds
from app.services.pubsub import broker


def _superiors(db: Session, site_id: str, role: str, now: dt.datetime) -> list[str]:
    """해당 역할의 사용자와, 지금 유효한 그들의 대리인."""
    ids = list(
        db.scalars(
            select(User.id)
            .join(UserRole, UserRole.user_id == User.id)
            .where(User.site_id == site_id, User.is_active.is_(True), UserRole.role_code == role)
        )
    )
    delegates = db.scalars(
        select(ApprovalDelegation.delegate_user_id).where(
            ApprovalDelegation.site_id == site_id,
            ApprovalDelegation.delegator_user_id.in_(ids),
            ApprovalDelegation.is_active.is_(True),
            ApprovalDelegation.valid_from <= now,
            ApprovalDelegation.valid_to >= now,
        )
    )
    return list(dict.fromkeys([*ids, *delegates]))


def run_reminders(db: Session, site_id: str, now: dt.datetime | None = None) -> dict[str, int]:
    """아무도 확인하지 않은(ALERT_OPEN) 건만 다시 알린다. 확인, 조치, 정상 복귀는 재알림을 멈춘다.

    '우선 확인'은 확인할 때까지 계속하고, 나머지는 REMIND_MAX_COUNT번 뒤부터 횟수만 센다.
    """
    now = now or utcnow()
    out = {"reminded": 0, "event_escalated": 0}
    planned, limit = planned_kinds(db, site_id, now), get_settings().remind_max_count
    for ev in db.scalars(select(Event).where(Event.site_id == site_id, Event.action_status == "ALERT_OPEN")).all():
        zone = db.get(Zone, ev.zone_id)
        policy = notification_policy(db, ev)
        if policy is None or not (ev.alert_level == "PRIORITY" or is_important_zone(db, zone) or is_alert_enabled_for_zone(db, zone, now)):
            continue
        if zone.id in planned and not is_important_zone(db, zone):
            continue  # 사용 중이나 고장 수리 중으로 미리 입력한 시간 (A5)
        last = ensure_utc(ev.last_notified_at or ev.opened_at)
        if (now - last).total_seconds() < policy.remind_interval_sec:
            continue
        ev.remind_count += 1
        if ev.alert_level != "PRIORITY" and ev.remind_count > limit:
            ev.last_notified_at = now
            broker.publish(site_id, "event.updated", {"event_id": ev.id, "action_status": ev.action_status})
            continue
        dispatch_notifications(db, ev, zone, now=now, prefix=f"재알림 {ev.remind_count}회")
        out["reminded"] += 1
        overdue = ev.remind_count * policy.remind_interval_sec >= policy.escalate_after_sec
        if ev.alert_level == "PRIORITY" and ev.escalated_at is None and overdue:
            ev.escalated_at = now
            recipients = _superiors(db, site_id, policy.escalation_target_role, now)
            dispatch_notifications(db, ev, zone, now=now, prefix="상급자 알림", recipients=recipients)
            note = f"재알림 {ev.remind_count}회에도 처리되지 않아 {policy.escalation_target_role}에게 알림"
            db.add(EventStateHistory(site_id=site_id, event_id=ev.id, from_status=ev.action_status, to_status=ev.action_status, note=note, changed_at=now))
            out["event_escalated"] += 1
    return out
