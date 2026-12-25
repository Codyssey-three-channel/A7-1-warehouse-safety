"""연속 관측 횟수를 채운 뒤에만 알리는 규칙 (통합 명세 A1·A4, 5.1절).

규칙마다 상태별 연속 횟수를 센다. 더 심한 상태는 덜한 상태의 횟수에도 들어간다.
예) 걸침, 걸침, 이탈 -> 걸침 3회, 이탈 1회. 이탈은 이탈만으로 횟수를 채워야 알린다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - cho backend/app/judgment.py 197~222행 (커밋 108dc32): 이어서 본 횟수를 세고 채우면 확정하기. 횟수를 구역마다 다르게 하고 걸침과 이탈을 따로 센다.
# - cheol zonecheck/core/events.py 309~321행 (커밋 dd4f949): 사진 수를 채운 뒤에 처음 알리기.

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import ensure_utc, utcnow
from app.models import Event, ObjectProfile, RuleAlertStreak, Zone, ZoneRule
from app.services.geometry import alert_level_for

MIN_CONFIRM_COUNT = 2
ACTIVE_STATUSES = ("ALERT_OPEN", "ACKNOWLEDGED", "IN_PROGRESS", "EVENT_ENDED")
OPEN_STATUSES = (*ACTIVE_STATUSES, "POST_ACTION_PENDING")
LEVEL_ORDER = {"CAUTION": 1, "NEEDS_REVIEW": 2, "PRIORITY": 3}

AMBIGUOUS = "NEEDS_REVIEW"  # 신뢰도가 낮은 물건 때문에 구역 상태를 정하지 못함
_ABSENCE = ("LOW_QUANTITY", "FULL_ABSENCE")
# 덜한 상태 -> 심한 상태
_LADDERS = (("BOUNDARY", "VIOLATION_CANDIDATE"), _ABSENCE, ("OVER_QUANTITY",), ("WRONG_ITEM",), (AMBIGUOUS,))


def state_of(verdict: str, absence_subtype: str | None) -> str:
    return absence_subtype or verdict


def verdict_of(state: str) -> tuple[str, str | None]:
    """state_of의 역변환."""
    return ("ABSENCE_CANDIDATE", state) if state in _ABSENCE else (state, None)


def is_counted(o: ObjectProfile) -> bool:
    return bool(o.expected_qty) or o.max_qty is not None


def is_important_zone(db: Session, zone: Zone) -> bool:
    """중요 구역이거나, 중요한 물건이 등록된 구역 (A13)."""
    return zone.is_priority_safety or db.scalar(
        select(ObjectProfile.id).where(ObjectProfile.zone_id == zone.id, ObjectProfile.is_active.is_(True), ObjectProfile.importance == "HIGH").limit(1)
    ) is not None


@dataclass(frozen=True)
class RuleContext:
    """규칙 하나를 판정하고 알리는 데 필요한 값. 물건과 구역의 중요도가 다르면 높은 쪽을 쓴다 (A13)."""

    zone: Zone
    rule: ZoneRule
    interval_sec: int  # 카메라가 실제로 찍는 주기
    qty_object: ObjectProfile | None
    priority: bool
    item_margins_cm: dict[str, float]
    look_classes: tuple[str, ...] = ()  # 규칙의 대상은 아니지만 모습을 등록한 물건

    @classmethod
    def build(cls, zone: Zone, rule: ZoneRule, objects: list[ObjectProfile], interval_sec: int) -> RuleContext:
        targeted = [o for o in objects if o.model_class_name in (rule.target_classes_json or [])]
        # 모습을 등록한 물건은 규칙의 대상에 적혀 있지 않아도 그 구역의 물건으로 본다 (B10)
        looked = [o for o in objects if o.looks_json and o not in targeted] if rule.target_classes_json and rule.rule_type != "ABSENCE_WATCH" else []
        mine = targeted + looked
        return cls(
            zone=zone,
            rule=rule,
            interval_sec=interval_sec,
            qty_object=next((o for o in targeted if is_counted(o)), None),
            priority=zone.is_priority_safety or any(o.importance == "HIGH" for o in mine),
            item_margins_cm={o.model_class_name: o.safety_margin_cm for o in mine if o.safety_margin_cm},
            look_classes=tuple(sorted({o.model_class_name for o in looked})),
        )

    @property
    def target_classes(self) -> list[str]:
        """수량 규칙은 등록한 물건 하나만 센다. 다른 물건과 합쳐 세지 않는다 (B7)."""
        if self.rule.rule_type == "ABSENCE_WATCH" and self.qty_object:
            return [self.qty_object.model_class_name]
        return self.rule.target_classes_json or []

    def level(self, state: str) -> str:
        return alert_level_for(
            state,
            self.priority,
            counted=self.rule.rule_type == "ABSENCE_WATCH",
            hazardous=bool(self.qty_object and self.qty_object.is_hazardous),
        )

    def required_count(self, state: str) -> int:
        """N = 올림(시간 / 점검 주기) + 1, 최솟값 2. 중요 구역은 시간과 무관하게 고정값."""
        if self.priority:
            return max(MIN_CONFIRM_COUNT, get_settings().priority_confirm_count)
        seconds = self.rule.sustained_alert_sec if state in _ABSENCE else self.rule.violation_alert_sec
        return max(MIN_CONFIRM_COUNT, math.ceil(seconds / max(1, self.interval_sec)) + 1)

    def would_newly_alert(self, state: str, open_level: int) -> bool:
        return LEVEL_ORDER[self.level(state)] > open_level


def _included_states(state: str) -> tuple[str, ...]:
    ladder = next(steps for steps in _LADDERS if state in steps)
    return ladder[: ladder.index(state) + 1]


def _open_event_level(db: Session, rule: ZoneRule) -> int:
    levels = db.scalars(select(Event.alert_level).where(Event.rule_id == rule.id, Event.action_status.in_(ACTIVE_STATUSES)))
    return max((LEVEL_ORDER.get(level, 0) for level in levels), default=0)


def is_late(streak: RuleAlertStreak | None, captured_at: dt.datetime) -> bool:
    """이미 센 관측보다 먼저 찍힌 사진인가. 늦게 도착한 사진으로 횟수나 이벤트를 바꾸지 않는다."""
    return streak is not None and captured_at <= ensure_utc(streak.last_seen_at)


def get_streak(db: Session, rule: ZoneRule) -> RuleAlertStreak | None:
    return db.scalar(select(RuleAlertStreak).where(RuleAlertStreak.rule_id == rule.id).with_for_update())


def needs_real_detection(db: Session, ctx: RuleContext) -> bool:
    """다음 관측에서 새 알림이 나갈 수 있으면 True. 그 관측은 앞 사진의 결과를 다시 쓰지 않고 실제로 탐지한다."""
    streak = db.get(RuleAlertStreak, ctx.rule.id)
    due = [s for s, n in (streak.counts_json if streak else {}).items() if n + 1 >= ctx.required_count(s)]
    if not due:
        return False
    open_level = _open_event_level(db, ctx.rule)
    return any(ctx.would_newly_alert(s, open_level) for s in due)


# 참고: cho backend/app/judgment.py의 next_consecutive_count, is_confirmed(197~203행)를 참고했다. 코드는 새로 썼다.
def observe(
    db: Session,
    ctx: RuleContext,
    streak: RuleAlertStreak | None,
    *,
    state: str | None,
    captured_at: dt.datetime,
    inspection_id: str,
    reused: bool,
) -> tuple[RuleAlertStreak, str | None]:
    """관측 하나를 반영하고 (연속 기록, 횟수를 채운 상태)를 돌려준다. state가 None이면 정상이라 0으로 되돌린다.

    볼 수 없는 사진은 이 함수를 부르지 않는다. 그래서 횟수에 더해지지도, 되돌려지지도 않는다.
    애매한 관측(AMBIGUOUS)은 자기 횟수만 늘리고 다른 상태의 횟수는 그대로 둔다.
    """
    if streak is None:
        streak = RuleAlertStreak(rule_id=ctx.rule.id, site_id=ctx.rule.site_id, counts_json={}, last_seen_at=captured_at)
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
    if state == AMBIGUOUS:
        counts = {**streak.counts_json, **counts}
    if reused:
        # 다시 쓴 탐지 결과만으로는 새 알림을 내지 않는다. 한 번의 오탐이 N회로 늘어나는 것을 막는다
        open_level = _open_event_level(db, ctx.rule)
        for s, n in counts.items():
            need = ctx.required_count(s)
            if n >= need and ctx.would_newly_alert(s, open_level):
                counts[s] = need - 1
    streak.counts_json = counts
    confirmed = [s for s in _included_states(state) if counts[s] >= ctx.required_count(s)]
    return streak, confirmed[-1] if confirmed else None
