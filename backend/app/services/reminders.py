"""처리되지 않은 알림을 다시 보내고, '우선 확인'은 상급자에게도 알린다 (통합 명세 B9, 5.10절)."""
# 참고한 원본 (표: docs/code_origins.md)
# - cheol zonecheck/core/events.py 111~321행 (커밋 dd4f949): 처리되지 않은 사건을 다시 알리기. 간격과 상급자 알림은 회의 값이다.

from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import ensure_utc, utcnow
from app.models import ApprovalDelegation, Event, EventStateHistory, SystemSetting, User, UserRole, Zone
from app.services.adapters import send_notification
from app.services.alert_confirm import LEVEL_ORDER, OPEN_STATUSES, is_important_zone
from app.services.approval_service import write_audit
from app.services.inspection_service import KST, PlannedTime, dispatch_notifications, is_alert_enabled_for_zone, notification_policy, planned_now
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


def _is_quiet(db: Session, planned: dict[str, PlannedTime], ev: Event, zone: Zone) -> bool:
    """사용 중이나 고장 수리 중으로 미리 입력한 시간 (A5)."""
    return zone.id in planned and planned[zone.id].quiets(important=is_important_zone(db, zone), absence=ev.absence_subtype is not None)


def _crossed(start: dt.datetime, last: dt.datetime, now: dt.datetime, every_min: int) -> bool:
    """start부터 every_min마다 오는 때가 last와 now 사이에 있었나."""
    step = max(1, every_min) * 60
    return (now - start).total_seconds() // step > (last - start).total_seconds() // step


def _reopen_unattended(db: Session, site_id: str, now: dt.datetime, planned: dict[str, PlannedTime]) -> int:
    """'우선 확인'을 확인만 하고 ACK_NO_ACTION_MIN분 동안 아무 기록이 없으면 다시 열고 알린다."""
    minutes, n = get_settings().ack_no_action_min, 0
    stmt = select(Event).where(
        Event.site_id == site_id, Event.action_status == "ACKNOWLEDGED", Event.alert_level == "PRIORITY",
        Event.pending_approval_request_id.is_(None), Event.valid_until.is_(None),
    )
    for ev in db.scalars(stmt).all():
        zone = db.get(Zone, ev.zone_id)
        last = db.scalar(select(func.max(EventStateHistory.changed_at)).where(EventStateHistory.event_id == ev.id)) or ev.opened_at
        if now - ensure_utc(last) < dt.timedelta(minutes=minutes) or notification_policy(db, ev) is None or _is_quiet(db, planned, ev, zone):
            continue
        ev.action_status, ev.remind_count, ev.escalated_at = "ALERT_OPEN", 0, None
        dispatch_notifications(db, ev, zone, now=now, prefix="확인 뒤 조치 없음")
        note = f"확인한 뒤 {minutes}분 동안 조치 기록이 없어 다시 알림"
        db.add(EventStateHistory(site_id=site_id, event_id=ev.id, from_status="ACKNOWLEDGED", to_status="ALERT_OPEN", note=note, changed_at=now))
        n += 1
    return n


_LEVELS = {"PRIORITY": "우선 확인", "NEEDS_REVIEW": "확인 필요", "CAUTION": "주의"}
_DIGEST_KEY = "daily_digest_last_date"
_DIGEST_WINDOW_H = 4  # 이보다 늦게 켜지면 그날은 보내지 않는다. 밤에 보내지 않기 위해서다


def send_daily_digest(db: Session, site_id: str, now: dt.datetime | None = None) -> int:
    """매일 아침 처리되지 않은 알림 목록을 현장 관리자에게 메일로 보낸다 (A8). 하루 한 번, 없으면 보내지 않는다. 보낸 건수를 돌려준다."""
    now, hour = now or utcnow(), get_settings().daily_digest_hour
    local = now.astimezone(KST)
    today, seen = local.date().isoformat(), db.get(SystemSetting, (site_id, _DIGEST_KEY))
    if hour < 0 or not hour <= local.hour < hour + _DIGEST_WINDOW_H or (seen and seen.value_json == today):
        return 0
    if seen:
        seen.value_json = today
    else:
        db.add(SystemSetting(site_id=site_id, key=_DIGEST_KEY, value_json=today))
    rows = db.execute(
        select(Event, Zone.name).join(Zone, Zone.id == Event.zone_id)
        .where(Event.site_id == site_id, Event.action_status.in_(OPEN_STATUSES)).order_by(Event.opened_at)
    ).all()
    if not rows:
        return 0
    rows.sort(key=lambda r: -LEVEL_ORDER.get(r[0].alert_level, 0))
    lines = [f"- [{_LEVELS.get(e.alert_level, e.alert_level)}] {name}: {e.title} ({ensure_utc(e.opened_at).astimezone(KST):%m-%d %H:%M} 발생, 재알림 {e.remind_count}회)" for e, name in rows[:50]]
    if len(rows) > 50:
        lines.append(f"- 그 밖에 {len(rows) - 50}건")
    emails = list(db.scalars(select(User.email).join(UserRole, UserRole.user_id == User.id).where(User.site_id == site_id, User.is_active.is_(True), UserRole.role_code == "FIELD_MANAGER")))
    title = f"처리되지 않은 안전 알림 {len(rows)}건 ({today})"
    status, error = send_notification("SMTP", title, "\n".join(lines), to=emails)
    write_audit(db, site_id=site_id, actor_user_id=None, action="DAILY_DIGEST", resource_type="SITE", resource_id=site_id, after_json={"date": today, "events": len(rows), "recipients": len(emails), "status": status, "error": error})
    broker.publish(site_id, "digest.daily", {"count": len(rows)})
    return len(rows)


# 참고: cheol zonecheck/core/events.py의 EventTracker.tick(161행)을 참고했다.
def run_reminders(db: Session, site_id: str, now: dt.datetime | None = None) -> dict[str, int]:
    """아무도 확인하지 않은(ALERT_OPEN) 건만 다시 알린다. 확인, 조치, 정상 복귀는 재알림을 멈춘다.

    '우선 확인'은 확인할 때까지 계속하고, 나머지는 REMIND_MAX_COUNT번 뒤부터 횟수만 센다.
    """
    now = now or utcnow()
    out = {"reminded": 0, "event_escalated": 0}
    settings, planned = get_settings(), planned_now(db, site_id, now)
    limit = settings.remind_max_count
    out["reminded"] += _reopen_unattended(db, site_id, now, planned)
    for ev in db.scalars(select(Event).where(Event.site_id == site_id, Event.action_status == "ALERT_OPEN")).all():
        zone = db.get(Zone, ev.zone_id)
        policy = notification_policy(db, ev)
        if policy is None or not (ev.alert_level == "PRIORITY" or is_important_zone(db, zone) or is_alert_enabled_for_zone(db, zone, now)):
            continue
        if _is_quiet(db, planned, ev, zone):
            continue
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
        if ev.alert_level != "PRIORITY" or not overdue:
            continue
        first = ev.escalated_at is None
        if first or _crossed(ensure_utc(ev.escalated_at), last, now, settings.superior_repeat_min):
            recipients = _superiors(db, site_id, policy.escalation_target_role, now)
            dispatch_notifications(db, ev, zone, now=now, prefix="상급자 알림", recipients=recipients)
        if first:
            ev.escalated_at = now
            note = f"재알림 {ev.remind_count}회에도 처리되지 않아 {policy.escalation_target_role}에게 알림"
            db.add(EventStateHistory(site_id=site_id, event_id=ev.id, from_status=ev.action_status, to_status=ev.action_status, note=note, changed_at=now))
            out["event_escalated"] += 1
    return out
