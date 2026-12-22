"""연속 관측 횟수를 채운 뒤에만 알리는 규칙 (통합 명세 A1·A4, 5.1절 임시값).

규칙마다 상태별 연속 횟수를 센다. 더 심한 상태는 덜한 상태의 횟수에도 들어간다.
예) 걸침, 걸침, 이탈 -> 걸침 3회, 이탈 1회. 이탈은 이탈만으로 횟수를 채워야 알린다.
"""

from __future__ import annotations

import datetime as dt
import math

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import ensure_utc, utcnow
from app.models import Event, RuleAlertStreak, Zone, ZoneRule
from app.services.geometry import alert_level_for

MIN_CONFIRM_COUNT = 2
OPEN_STATUSES = ("ALERT_OPEN", "ACKNOWLEDGED", "IN_PROGRESS", "EVENT_ENDED", "POST_ACTION_PENDING")
LEVEL_ORDER = {"CAUTION": 1, "NEEDS_REVIEW": 2, "PRIORITY": 3}

# 덜한 상태 -> 심한 상태
_LADDERS = (("BOUNDARY", "VIOLATION_CANDIDATE"), ("LOW_QUANTITY", "FULL_ABSENCE"))


def state_of(verdict: str, absence_subtype: str | None) -> str:
    return absence_subtype or verdict


def verdict_of(state: str) -> tuple[str, str | None]:
    """state_of의 역변환."""
    return ("ABSENCE_CANDIDATE", state) if state in _LADDERS[1] else (state, None)


def required_count(zone: Zone, rule: ZoneRule, state: str) -> int:
    """N = 올림(시간 / 점검 주기) + 1, 최솟값 2. 중요 구역은 시간과 무관하게 고정값."""
    if zone.is_priority_safety:
        return max(MIN_CONFIRM_COUNT, get_settings().priority_confirm_count)
    seconds = rule.sustained_alert_sec if state in _LADDERS[1] else rule.violation_alert_sec
    return max(MIN_CONFIRM_COUNT, math.ceil(seconds / max(1, rule.check_interval_sec)) + 1)


def _included_states(state: str) -> tuple[str, ...]:
    ladder = next(steps for steps in _LADDERS if state in steps)
    return ladder[: ladder.index(state) + 1]


def _open_event_level(db: Session, rule: ZoneRule) -> int:
    levels = db.scalars(select(Event.alert_level).where(Event.rule_id == rule.id, Event.action_status.in_(OPEN_STATUSES)))
    return max((LEVEL_ORDER.get(level, 0) for level in levels), default=0)


def _would_newly_alert(zone: Zone, state: str, open_level: int) -> bool:
    return LEVEL_ORDER[alert_level_for(state, zone.is_priority_safety)] > open_level


def is_late(streak: RuleAlertStreak | None, captured_at: dt.datetime) -> bool:
    """이미 센 관측보다 먼저 찍힌 사진인가. 늦게 도착한 사진으로 횟수나 이벤트를 바꾸지 않는다."""
    return streak is not None and captured_at <= ensure_utc(streak.last_seen_at)


def get_streak(db: Session, rule: ZoneRule) -> RuleAlertStreak | None:
    return db.scalar(select(RuleAlertStreak).where(RuleAlertStreak.rule_id == rule.id).with_for_update())


def needs_real_detection(db: Session, zone: Zone, rules: list[ZoneRule]) -> bool:
    """다음 관측에서 새 알림이 나갈 수 있으면 True. 그 관측은 앞 사진의 결과를 다시 쓰지 않고 실제로 탐지한다."""
    for rule in rules:
        streak = db.get(RuleAlertStreak, rule.id)
        if streak is None:
            continue
        open_level = None
        for state, count in streak.counts_json.items():
            if count + 1 < required_count(zone, rule, state):
                continue
            if open_level is None:
                open_level = _open_event_level(db, rule)
            if _would_newly_alert(zone, state, open_level):
                return True
    return False


def observe(
    db: Session,
    *,
    zone: Zone,
    rule: ZoneRule,
    streak: RuleAlertStreak | None,
    state: str | None,
    captured_at: dt.datetime,
    inspection_id: str,
    reused: bool,
) -> tuple[RuleAlertStreak, str | None]:
    """관측 하나를 반영하고 (연속 기록, 횟수를 채운 상태)를 돌려준다. state가 None이면 정상이라 0으로 되돌린다.

    볼 수 없는 사진은 이 함수를 부르지 않는다. 그래서 횟수에 더해지지도, 되돌려지지도 않는다.
    """
    if streak is None:
        streak = RuleAlertStreak(rule_id=rule.id, site_id=rule.site_id, counts_json={}, last_seen_at=captured_at)
        db.add(streak)
    # 카메라 시계가 앞서 있어도 이후 사진이 '늦은 사진'으로 버려지지 않게 서버 시각을 넘기지 않는다
    streak.last_seen_at = min(captured_at, utcnow())
    if state is None:
        streak.counts_json = {}
        streak.first_seen_at = streak.first_inspection_id = None
        return streak, None

    if not streak.counts_json:
        streak.first_seen_at, streak.first_inspection_id = captured_at, inspection_id
    counts = {s: streak.counts_json.get(s, 0) + 1 for s in _included_states(state)}
    if reused:
        # 다시 쓴 탐지 결과만으로는 새 알림을 내지 않는다. 한 번의 오탐이 N회로 늘어나는 것을 막는다
        open_level = _open_event_level(db, rule)
        for s, n in counts.items():
            need = required_count(zone, rule, s)
            if n >= need and _would_newly_alert(zone, s, open_level):
                counts[s] = need - 1
    streak.counts_json = counts
    confirmed = [s for s, n in counts.items() if n >= required_count(zone, rule, s)]
    return streak, confirmed[-1] if confirmed else None
