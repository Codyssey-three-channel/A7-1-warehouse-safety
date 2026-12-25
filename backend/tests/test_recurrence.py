"""조치 뒤 재발 (이슈 50)."""

from __future__ import annotations

import datetime as dt

import pytest

from app.core.security import ensure_utc
from app.models import Event, Inspection
from app.services.inspection_service import KST, compute_report_summary
from app.services.recurrence import find_recurrences
from tests.conftest import get_demo_user_headers
from tests.test_alert_confirm import INSIDE, OUT, Rig, db  # noqa: F401


def alert(rig, day, *, closed_after=None, reason=None, status="RESOLVED", verdict="VIOLATION_CANDIDATE", zone=None):
    """rig.t0에서 day일 뒤에 생긴 알림."""
    if not rig.n:
        rig.shoot(INSIDE)
    insp = rig.db.query(Inspection).filter(Inspection.camera_id == rig.cam.id).first()
    at = rig.t0 + dt.timedelta(days=day)
    e = Event(site_id=rig.cam.site_id, zone_id=(zone or rig.zone).id, rule_id=rig.rule.id, inspection_id=insp.id, title="시험", alert_level="NEEDS_REVIEW", inspection_verdict=verdict,
              action_status=status if closed_after is not None else "ALERT_OPEN", human_reason=reason, opened_at=at, last_seen_at=at,
              resolved_at=at + dt.timedelta(days=closed_after) if closed_after is not None else None)
    rig.db.add(e)
    rig.db.flush()
    return e


def test_same_problem_after_closing_is_a_recurrence(db):  # noqa: F811
    rig = Rig(db)
    first, second, third = alert(rig, 0, closed_after=1), alert(rig, 4, closed_after=1), alert(rig, 10)
    found = find_recurrences(db, [first, second, third])
    assert first.id not in found
    assert (found[second.id]["count"], found[second.id]["last_event_id"]) == (1, first.id)
    assert (found[third.id]["count"], found[third.id]["last_event_id"]) == (2, second.id)


@pytest.mark.parametrize("before", [
    {"closed_after": None},  # 아직 닫지 않았다
    {"closed_after": 1, "reason": "FALSE_POSITIVE", "status": "FALSE_POSITIVE"},
    {"closed_after": 1, "reason": "IN_USE"},
    {"closed_after": 1, "reason": "UNVERIFIABLE"},
    {"closed_after": 1, "verdict": "BOUNDARY"},  # 다른 판정
    {"closed_after": 6},  # 다시 생긴 뒤에 닫았다
])
def test_what_does_not_count(db, before):  # noqa: F811
    rig = Rig(db)
    alert(rig, 0, **before)
    now = alert(rig, 5)
    assert find_recurrences(db, [now]) == {}


def test_thirty_days_after_closing(db):  # noqa: F811
    rig = Rig(db)
    alert(rig, 0, closed_after=1)
    assert find_recurrences(db, [alert(rig, 31)])
    assert not find_recurrences(db, [alert(rig, 31.1)])


def test_another_zone_is_not_a_recurrence(db):  # noqa: F811
    one, other = Rig(db), Rig(db)
    alert(one, 0, closed_after=1)
    assert find_recurrences(db, [alert(other, 3)]) == {}


def test_real_photos_close_and_come_back(db, demo_client):  # noqa: F811
    rig = Rig(db)
    for _ in range(3):
        rig.shoot(OUT)
    first = rig.events()[0]
    first.action_status, first.resolved_at = "RESOLVED", rig.t0 + dt.timedelta(seconds=100)
    db.commit()
    for _ in range(4):
        rig.shoot(OUT)
    db.commit()
    second = rig.events()[-1]
    assert second.id != first.id
    headers = get_demo_user_headers(demo_client, "admin@local")
    detail = demo_client.get(f"/api/v1/events/{second.id}", headers=headers).json()["event"]["recurrence"]
    assert (detail["count"], detail["last_event_id"]) == (1, first.id)
    listed = {e["id"]: e["recurrence"] for e in demo_client.get("/api/v1/events", headers=headers, params={"tab": "all"}).json()}
    assert listed[second.id] == detail
    assert first.id not in listed or listed[first.id] is None
    day = ensure_utc(second.opened_at).astimezone(KST).date()
    summary = compute_report_summary(db, site_id=rig.zone.site_id, period_start=day - dt.timedelta(days=1), period_end=day, zone_id=rig.zone.id)
    assert summary["recurred_events"] == 1
    assert summary["recurred_zones"] == [{"zone_id": rig.zone.id, "zone_name": "시험 구역", "count": 1}]
