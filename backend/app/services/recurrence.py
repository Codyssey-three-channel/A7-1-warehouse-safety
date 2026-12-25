"""조치 뒤 재발 (이슈 50). 종결한 알림 뒤에 같은 문제가 다시 생겼는지 조회로 이어 본다. 새 표는 두지 않는다.

같은 문제: 같은 구역, 같은 물건, 같은 판정. 종결한 때부터 다시 생긴 때까지 `RECURRENCE_DAYS`(30일) 안이다.
오탐, 사용 중, 이동 중, 확인 불가로 끝난 알림은 조치한 것이 아니므로 세지 않는다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - A7-1-cho backend/app/services.py 91~99행(커밋 108dc32): 조치 뒤 다시 생겼는지 남긴다는 생각(follow_up). 코드는 새로 썼다.
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import ensure_utc
from app.models import Event

NOT_FIXED = ("FALSE_POSITIVE", "IN_USE", "MOVING_WORK", "UNVERIFIABLE")


def _same(e: Event) -> tuple[str, str | None, str]:
    return e.zone_id, e.object_profile_id, e.inspection_verdict


def find_recurrences(db: Session, events: list[Event]) -> dict[str, dict[str, Any]]:
    """재발한 알림만 담는다. {알림 id: {"count": 앞서 종결한 횟수, "last_event_id", "last_resolved_at"}}"""
    if not events:
        return {}
    window = dt.timedelta(days=get_settings().recurrence_days)
    opened = {e.id: ensure_utc(e.opened_at) for e in events}
    closed: dict[tuple[str, str | None, str], list[Event]] = {}
    for p in db.scalars(
        select(Event).where(
            Event.site_id.in_({e.site_id for e in events}),
            Event.zone_id.in_({e.zone_id for e in events}),
            Event.action_status == "RESOLVED",
            or_(Event.human_reason.is_(None), Event.human_reason.not_in(NOT_FIXED)),
            Event.resolved_at >= min(opened.values()) - window,  # type: ignore[type-var, operator]
            Event.resolved_at <= max(opened.values()),  # type: ignore[type-var]
        ).order_by(Event.resolved_at)
    ):
        closed.setdefault(_same(p), []).append(p)
    out = {}
    for e in events:
        at = opened[e.id]
        before = [p for p in closed.get(_same(e), []) if p.id != e.id and at - window <= ensure_utc(p.resolved_at) <= at]  # type: ignore[operator]
        if before:
            out[e.id] = {"count": len(before), "last_event_id": before[-1].id, "last_resolved_at": ensure_utc(before[-1].resolved_at).isoformat()}  # type: ignore[union-attr]
    return out
