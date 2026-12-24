"""이슈 51: 구역 담당자는 맡은 구역의 알림만 처리한다. 보는 것은 막지 않는다."""

from __future__ import annotations

import pytest
from sqlalchemy import delete, select

from app.core import database as db_mod
from app.models import ApprovalRequest, Assignment, Event, User
from conftest import get_demo_user_headers

API = "/api/v1"


@pytest.fixture()
def api(demo_client):
    def call(who, method, path, **kw):
        return demo_client.request(method, API + path, headers=get_demo_user_headers(demo_client, f"{who}@local"), **kw)

    return call


def event_without(*emails: str, everyone: bool = False) -> str:
    """알림 하나를 고르고 그 구역의 담당에서 사람을 뺀다."""
    with db_mod.SessionLocal() as db:
        e = db.scalar(select(Event).where(Event.alert_level != "PRIORITY").order_by(Event.id))
        e.action_status = "ALERT_OPEN"
        gone = delete(Assignment).where(Assignment.target_type == "ZONE", Assignment.target_id == e.zone_id)
        if not everyone:
            gone = gone.where(Assignment.user_id.in_(select(User.id).where(User.email.in_(emails))))
        db.execute(gone)
        db.commit()
        return e.id


def requests_for(eid: str) -> list[tuple[str, dict]]:
    return [
        (f"/events/{eid}/ack", {}),
        (f"/events/{eid}/verdict", {"json": {"human_reason": "IN_USE"}}),
        (f"/events/{eid}/verdict", {"json": {"human_reason": "FALSE_POSITIVE"}}),
        (f"/events/{eid}/actions", {"json": {"content": "치움"}}),
        (f"/events/{eid}/action-photo", {"files": {"file": ("a.jpg", b"x", "image/jpeg")}}),
        (f"/events/{eid}/resolve", {"json": {}}),
        (f"/events/{eid}/recheck", {}),
        ("/approvals", {"json": {"doc_type": "FALSE_POSITIVE", "target_type": "EVENT", "target_id": eid, "title": "우회"}}),
    ]


def test_assignee_cannot_handle_other_zones(api):
    eid = event_without("assignee@local")
    with db_mod.SessionLocal() as db:
        before = len(db.scalars(select(ApprovalRequest)).all())
    for path, kw in requests_for(eid):
        r = api("assignee", "POST", path, **kw)
        if path.endswith("action-photo"):
            assert r.status_code in (403, 415, 422), (path, r.text)  # 사진 검사가 먼저 걸릴 수 있다
        else:
            assert r.status_code == 403 and "맡은 구역" in r.json()["detail"], (path, r.text)
    bulk = api("assignee", "POST", "/events/bulk-in-use", json={"event_ids": [eid]}).json()
    assert bulk["updated"] == [] and bulk["skipped"][0]["reason"] == "맡은 구역이 아닙니다."
    detail = api("assignee", "GET", f"/events/{eid}").json()
    assert detail["event"]["action_status"] == "ALERT_OPEN" and detail["event"]["can_handle"] is False and detail["actions"] == []
    with db_mod.SessionLocal() as db:
        assert len(db.scalars(select(ApprovalRequest)).all()) == before


def test_own_zone_and_managers_still_work(api):
    eid = event_without()
    rows = {e["id"]: e["can_handle"] for e in api("assignee", "GET", "/events?tab=all").json()}
    assert rows[eid] is True
    assert api("assignee", "POST", f"/events/{eid}/ack").status_code == 200
    eid = event_without("assignee@local", "safety@local", "manager@local", "admin@local", everyone=False)
    for who in ("safety", "manager", "admin"):
        assert api(who, "POST", f"/events/{eid}/ack").status_code == 200, who
    assert api("viewer", "GET", f"/events/{eid}").json()["event"]["can_handle"] is False


def test_zone_without_anyone_is_open_to_assignees(api):
    eid = event_without(everyone=True)
    assert api("assignee", "GET", f"/events/{eid}").json()["event"]["can_handle"] is True
    assert api("assignee", "POST", f"/events/{eid}/ack").status_code == 200
    assert api("viewer", "POST", f"/events/{eid}/ack").status_code == 403


def test_zone_whose_only_person_is_suspended_is_open(api):
    eid = event_without("assignee@local", "manager@local", "admin@local")
    assert api("assignee", "POST", f"/events/{eid}/ack").status_code == 403
    with db_mod.SessionLocal() as db:
        db.scalar(select(User).where(User.email == "safety@local")).is_active = False
        db.commit()
    assert api("assignee", "POST", f"/events/{eid}/ack").status_code == 200


def test_returned_document_cannot_be_resubmitted_after_losing_the_zone(api):
    eid = event_without()
    made = api("assignee", "POST", f"/events/{eid}/verdict", json={"human_reason": "FALSE_POSITIVE"}).json()["approval_request_id"]
    assert api("assignee", "POST", f"/approvals/{made}/withdraw", json={}).status_code == 200
    event_without("assignee@local")
    assert api("assignee", "POST", f"/approvals/{made}/resubmit", json={"reason": "다시"}).status_code == 403
