"""화면 이슈 12·14·21·22·23·25·28·29: 거르기, 조치 사진, 교육 날짜, 학습 사진, 결재선, 알림 정책, 감사 기록."""

from __future__ import annotations

import datetime as dt
import io

import pytest
from PIL import Image
from sqlalchemy import select

from app.core import database as db_mod
from app.core.security import ensure_utc, utcnow
from app.models import ApprovalStep, AuditLog, Event, EventAction, EvidenceAsset, TrainingRecord, User
from app.services import photos
from app.services.date_range import KST
from app.services.record_retention import purge_old_records
from conftest import get_demo_user_headers

API = "/api/v1"


@pytest.fixture()
def api(demo_client):
    heads = {}

    def call(who, method, path, **kw):
        heads.setdefault(who, get_demo_user_headers(demo_client, f"{who}@local"))
        return demo_client.request(method, API + path, headers=heads[who], **kw)

    return call


def jpeg(color=(10, 20, 30), exif=False) -> bytes:
    out, img = io.BytesIO(), Image.new("RGB", (64, 32), color)
    data = Image.Exif()
    data[0x0112], data[0x010E] = 6, "창고 위치"  # 옆으로 찍은 사진, 설명
    img.save(out, "JPEG", **({"exif": data} if exif else {}))
    return out.getvalue()


def approve(api, request_id):
    for who in ("safety", "manager", "admin"):
        if api(who, "POST", f"/approvals/{request_id}/approve", json={}).json().get("status") == "APPROVED":
            return
    raise AssertionError("승인되지 않았다")


def an_event(**values) -> str:
    with db_mod.SessionLocal() as db:
        e = db.scalar(select(Event).order_by(Event.id))
        for k, v in values.items():
            setattr(e, k, v)
        db.commit()
        return e.id


# --- 알림 목록 거르기 (이슈 22) -------------------------------------------------
def test_events_filter_by_assignee_and_korean_days(api):
    # 한국 시간 3월 2일 00:30 = UTC 3월 1일 15:30
    eid = an_event(opened_at=dt.datetime(2026, 3, 1, 15, 30, tzinfo=dt.timezone.utc))
    ids = lambda q: {e["id"] for e in api("viewer", "GET", f"/events?tab=all&{q}").json()}  # noqa: E731
    assert ids("date_from=2026-03-02&date_to=2026-03-02") == {eid}
    assert ids("date_from=2026-03-01&date_to=2026-03-01") == set()
    assert eid not in ids("date_from=2026-03-03")
    everything = api("viewer", "GET", "/events?tab=all").json()
    users = {u["name"]: u["id"] for u in api("viewer", "GET", "/users").json()}
    for name in {e["primary_assignee"] for e in everything} - {""}:
        assert ids(f"assignee_id={users[name]}") == {e["id"] for e in everything if e["primary_assignee"] == name}
    assert ids("assignee_id=nobody") == set()
    assert api("viewer", "GET", "/events?date_from=2026-03-02&date_to=2026-03-01").status_code == 422
    assert api("viewer", "GET", "/events?date_to=9999-12-31").status_code == 422


# --- 조치 사진 (이슈 23) --------------------------------------------------------
def test_action_photo_is_cleaned_shown_and_expires(api):
    eid = an_event(action_status="ALERT_OPEN")
    files = {"file": ("a.jpg", jpeg(exif=True), "image/jpeg")}
    assert api("viewer", "POST", f"/events/{eid}/action-photo", files=files).status_code == 403
    assert api("assignee", "POST", "/events/none/action-photo", files=files).status_code == 404
    r = api("assignee", "POST", f"/events/{eid}/action-photo", files=files, data={"content": "상자를 옮겼다"})
    assert r.status_code == 200 and r.json()["action_status"] == "IN_PROGRESS"
    act = api("viewer", "GET", f"/events/{eid}").json()["actions"][-1]
    assert act["content"] == "상자를 옮겼다"
    got = api("viewer", "GET", f"/assets/{act['photo_asset_id']}/content")
    img = Image.open(io.BytesIO(got.content))
    assert img.size == (32, 64) and not img.getexif()  # 방향을 바로잡고 촬영 정보를 지웠다
    with db_mod.SessionLocal() as db:
        asset = db.get(EvidenceAsset, act["photo_asset_id"])
        assert 29 <= (ensure_utc(asset.expires_at) - utcnow()).days <= 30
        asset.expires_at = utcnow() - dt.timedelta(days=1)
        db.commit()
    api("admin", "POST", "/retention/run")
    assert api("viewer", "GET", f"/assets/{act['photo_asset_id']}/content").status_code == 410


@pytest.mark.parametrize("data", [b"", b"not a photo", b"<svg xmlns='http://www.w3.org/2000/svg'/>"])
def test_action_photo_rejects_other_files(api, data):
    eid = an_event(action_status="ALERT_OPEN")
    assert api("assignee", "POST", f"/events/{eid}/action-photo", files={"file": ("a.jpg", data, "image/jpeg")}).status_code == 422
    assert not [a for a in api("viewer", "GET", f"/events/{eid}").json()["actions"] if a["photo_asset_id"]]


def test_photo_size_limits(api, monkeypatch):
    eid = an_event()
    monkeypatch.setattr(photos, "MAX_PIXELS", 100)
    assert api("assignee", "POST", f"/events/{eid}/action-photo", files={"file": ("a.jpg", jpeg(), "image/jpeg")}).status_code == 413


def test_old_event_with_action_photo_can_be_purged(api):
    eid = an_event(action_status="ALERT_OPEN")
    api("assignee", "POST", f"/events/{eid}/action-photo", files={"file": ("a.jpg", jpeg(), "image/jpeg")})
    long_ago = utcnow() - dt.timedelta(days=365 * 6)
    with db_mod.SessionLocal() as db:
        from app.models import EventStateHistory

        asset_id = db.scalar(select(EventAction.evidence_asset_id).where(EventAction.event_id == eid, EventAction.evidence_asset_id.is_not(None)))
        db.get(EvidenceAsset, asset_id).deleted_at = long_ago
        e = db.get(Event, eid)
        e.action_status, e.resolved_at = "RESOLVED", long_ago
        for h in db.scalars(select(EventStateHistory).where(EventStateHistory.event_id == eid)):
            h.changed_at = long_ago
        db.commit()
        assert purge_old_records(db, e.site_id)["deleted_events"] == 1
        db.commit()
        assert db.get(EvidenceAsset, asset_id) is None


# --- 교육 (이슈 12, 25) ---------------------------------------------------------
def test_training_keeps_day_and_event(api):
    eid = an_event()
    body = {"target_group": "야간조", "summary": "통로 비우기", "related_event_id": eid, "trained_on": "2026-03-02"}
    assert api("safety", "POST", "/training-records", json=body).status_code == 200
    row = next(r for r in api("viewer", "GET", "/training-records").json() if r["target_group"] == "야간조")
    assert row["related_event_id"] == eid and row["related_event_title"]
    assert dt.datetime.fromisoformat(row["trained_at"]).astimezone(KST).date() == dt.date(2026, 3, 2)
    tomorrow = (utcnow().astimezone(KST).date() + dt.timedelta(days=1)).isoformat()
    assert api("safety", "POST", "/training-records", json=body | {"trained_on": tomorrow}).status_code == 422
    assert api("safety", "POST", "/training-records", json=body | {"related_event_id": "none"}).status_code == 404
    with db_mod.SessionLocal() as db:
        rec = db.scalar(select(TrainingRecord).where(TrainingRecord.target_group == "야간조"))
        assert db.scalar(select(AuditLog).where(AuditLog.resource_id == rec.id)).after_json["related_event_id"] == eid


# --- 학습 사진 (이슈 14, 21) ----------------------------------------------------
def test_dataset_photos_save_good_ones_and_explain_the_rest(api, monkeypatch):
    ds = api("safety", "POST", "/custom-datasets", json={"name": "소화기"}).json()["id"]
    path = f"/custom-datasets/{ds}/photos"
    red, blue, person = jpeg((200, 0, 0)), jpeg((0, 0, 200)), jpeg((0, 200, 0))
    monkeypatch.setattr("app.api.auth_hierarchy.person_problem", lambda data: "사진에 사람이 있습니다." if Image.open(io.BytesIO(data)).getpixel((5, 5))[1] > 150 else None)
    up = lambda who, items, **form: api(who, "POST", path, files=[("files", (n, d, "image/jpeg")) for n, d in items], data={"split": "train", "label": "fire_extinguisher"} | form)  # noqa: E731
    r = up("safety", [("red.jpg", red), ("again.jpg", red), ("person.jpg", person), ("x.jpg", b"x"), ("blue.jpg", blue)]).json()
    assert r["saved"] == 2 and [s["name"] for s in r["skipped"]] == ["again.jpg", "person.jpg", "x.jpg"]
    # 학습에 쓴 사진은 평가용으로 다시 올릴 수 없다
    assert up("safety", [("red.jpg", red)], split="test").json()["skipped"][0]["reason"] == "이미 train에 있는 사진입니다."
    assert up("safety", [("new.jpg", jpeg((9, 9, 9)))], split="test", is_synthetic="true").status_code == 422
    assert up("safety", [(f"{i}.jpg", jpeg((i, 0, 0))) for i in range(21)]).status_code == 422
    assert up("viewer", [("red.jpg", red)]).status_code == 403
    out = api("safety", "GET", f"/custom-datasets/{ds}/export").json()
    assert out["total"] == 2 and all(s["asset_id"] and s["annotation_json"] == {"label": "fire_extinguisher"} for s in out["samples"])
    with db_mod.SessionLocal() as db:  # 기한이 없어 정리할 때 지워지지 않는다
        assert db.get(EvidenceAsset, out["samples"][0]["asset_id"]).expires_at is None


def test_person_check_fails_closed(monkeypatch):
    class Model:
        class_names = ["cardboard_box"]

        def detect(self, data, conf):
            return [{"class_name": "Person", "confidence": 0.12}]

    model = Model()
    monkeypatch.setattr(photos, "get_detector_adapter", lambda: model)
    assert "확인할 수 없습니다" in photos.person_problem(b"")  # 사람을 배우지 않은 모델
    model.class_names = ["person"]
    assert photos.person_problem(b"") == "사진에 사람이 있습니다."


# --- 결재선과 대리 결재 (이슈 28) -----------------------------------------------
def step(kind, role, due=24, up="SITE_ADMIN"):
    return {"step_type": kind, "assignee_ref": role, "due_hours": due, "escalate_to_ref": up}


def test_template_change_needs_approval_and_spares_running_requests(api):
    tmpl = next(t for t in api("manager", "GET", "/approval-templates").json() if t["doc_type"] == "SCHEDULE_CHANGE")
    zones = api("manager", "GET", "/zones").json()
    schedule = {"schedules": [{"day_of_week": 0, "start_time": "09:00", "end_time": "18:00"}]}
    running = api("admin", "PUT", f"/zones/{zones[0]['id']}/schedules", json=schedule).json()["approval_request_id"]
    path, new = f"/approval-templates/{tmpl['id']}", [step("REVIEW", "SAFETY_OFFICER", 5), step("CC", "ZONE_ASSIGNEE", up=None), step("FINAL_APPROVE", "SITE_ADMIN", 10)]
    assert api("safety", "PUT", path, json={"steps": new}).status_code == 403
    rid = api("manager", "PUT", path, json={"steps": new}).json()["approval_request_id"]
    current = lambda: next(t for t in api("manager", "GET", "/approval-templates").json() if t["id"] == tmpl["id"])  # noqa: E731
    assert current()["steps"] == tmpl["steps"]  # 승인 전에는 그대로다
    diff = api("admin", "GET", f"/approvals/{rid}").json()
    assert "steps" in str(diff)
    approve(api, rid)
    assert [(s["step_type"], s["assignee_ref"], s["due_hours"], s["step_order"]) for s in current()["steps"]] == [
        ("REVIEW", "SAFETY_OFFICER", 5, 1), ("FINAL_APPROVE", "SITE_ADMIN", 10, 2), ("CC", "ZONE_ASSIGNEE", 24, 99),
    ]
    later = api("manager", "PUT", f"/zones/{zones[1]['id']}/schedules", json=schedule).json()["approval_request_id"]
    with db_mod.SessionLocal() as db:
        kinds = lambda r: {s.step_type for s in db.scalars(select(ApprovalStep).where(ApprovalStep.request_id == r))}  # noqa: E731
        assert "CC" not in kinds(running) and "CC" in kinds(later)


@pytest.mark.parametrize("steps", [
    [],
    [step("CC", "SAFETY_OFFICER")],
    [step("REVIEW", "SAFETY_OFFICER")],
    [step("FINAL_APPROVE", "FIELD_MANAGER"), step("REVIEW", "SAFETY_OFFICER")],
    [step("FINAL_APPROVE", "FIELD_MANAGER"), step("FINAL_APPROVE", "SITE_ADMIN")],
    [step("FINAL_APPROVE", "VIEWER")],
    [step("FINAL_APPROVE", "FIELD_MANAGER", 0)],
    [step("DELEGATED_FINAL", "FIELD_MANAGER"), step("FINAL_APPROVE", "SITE_ADMIN")],
    [step("REVIEW", "SAFETY_OFFICER")] * 5 + [step("FINAL_APPROVE", "SITE_ADMIN")],
])
def test_template_rejects_lines_that_cannot_finish(api, steps):
    tmpl = api("manager", "GET", "/approval-templates").json()[0]
    assert api("manager", "PUT", f"/approval-templates/{tmpl['id']}", json={"steps": steps}).status_code == 422
    # 일반 결재 주소로 돌아서 올려도 막는다
    body = {"doc_type": "POLICY_CHANGE", "target_type": "APPROVAL_TEMPLATE", "target_id": tmpl["id"], "title": "t", "draft_payload_json": {"steps": steps}}
    assert api("manager", "POST", "/approvals", json=body).status_code == 422


def test_template_rejects_role_without_user(api):
    with db_mod.SessionLocal() as db:
        db.scalar(select(User).where(User.email == "safety@local")).is_active = False
        db.commit()
    tmpl = api("manager", "GET", "/approval-templates").json()[0]
    r = api("manager", "PUT", f"/approval-templates/{tmpl['id']}", json={"steps": [step("REVIEW", "SAFETY_OFFICER"), step("FINAL_APPROVE", "SITE_ADMIN")]})
    assert r.status_code == 422 and "SAFETY_OFFICER" in r.json()["detail"]


def test_delegation_limits_document_and_can_end_early(api):
    users = {u["email"]: u["id"] for u in api("admin", "GET", "/users").json()}
    now = utcnow()
    body = {"delegate_user_id": users["admin@local"], "doc_type": "REPORT_OFFICIAL", "valid_from": (now - dt.timedelta(hours=1)).isoformat(), "valid_to": (now + dt.timedelta(days=9)).isoformat()}
    doc = next(d for d in api("safety", "GET", "/approvals?tab=inbox").json() if d["doc_type"] != "REPORT_OFFICIAL")
    first = api("safety", "POST", "/approval-delegations", json=body).json()["id"]
    assert api("admin", "POST", f"/approvals/{doc['id']}/approve", json={}).status_code == 403  # 맡긴 종류가 아니다
    second = api("safety", "POST", "/approval-delegations", json=body | {"doc_type": doc["doc_type"]}).json()["id"]
    assert api("manager", "POST", f"/approval-delegations/{second}/end").status_code == 403
    assert api("safety", "POST", f"/approval-delegations/{second}/end").json()["is_active"] is False
    assert api("admin", "POST", f"/approvals/{doc['id']}/approve", json={}).status_code == 403
    assert api("admin", "POST", f"/approval-delegations/{first}/end").status_code == 200
    for bad in ({"doc_type": "NOPE"}, {"valid_to": (now - dt.timedelta(minutes=1)).isoformat()}, {"valid_from": "2026-03-01"}):
        assert api("safety", "POST", "/approval-delegations", json=body | bad).status_code == 422


# --- 알림 정책과 감사 기록 (이슈 29) --------------------------------------------
def test_policy_change_applies_after_approval(api):
    find = lambda level: next(p for p in api("manager", "GET", "/notification-policies").json() if p["alert_level"] == level)  # noqa: E731
    p = find("PRIORITY")
    path = f"/notification-policies/{p['id']}"
    for bad in ({"channels_json": ["SLACK"]}, {"remind_interval_sec": 5}, {"escalate_after_sec": 60}, {"escalation_target_role": "VIEWER"}, {"channels_json": ["SSE", "FAX"]}, {}):
        assert api("manager", "PATCH", path, json=bad).status_code == 422, bad
    off = {"doc_type": "POLICY_CHANGE", "target_type": "NOTIFICATION_POLICY", "target_id": p["id"], "title": "t", "draft_payload_json": {"is_enabled": False}}
    assert api("assignee", "POST", "/approvals", json=off).status_code == 422  # '우선 확인'은 끌 수 없다
    assert api("assignee", "PATCH", path, json={"remind_interval_sec": 600}).status_code == 403
    rid = api("manager", "PATCH", path, json={"remind_interval_sec": 600, "channels_json": ["SSE", "SMTP"]}).json()["approval_request_id"]
    assert find("PRIORITY") == p
    approve(api, rid)
    after = find("PRIORITY")
    assert (after["remind_interval_sec"], after["channels_json"], after["escalate_after_sec"], after["version"]) == (600, ["SSE", "SMTP"], p["escalate_after_sec"], p["version"] + 1)


def test_audit_filters(api):
    users = {u["email"]: u["id"] for u in api("admin", "GET", "/users").json()}
    api("admin", "PATCH", f"/users/{users['viewer@local']}", json={"is_active": False})
    today = utcnow().astimezone(KST).date()
    logs = lambda q="": api("admin", "GET", f"/audit-logs?{q}").json()  # noqa: E731
    mine = logs(f"actor_id={users['admin@local']}&date_from={today}&date_to={today}")
    changed = next(a for a in mine if a["action"] == "USER_UPDATED")
    assert changed["before_json"]["is_active"] is True and changed["after_json"]["is_active"] is False
    assert len({a["actor_name"] for a in mine}) == 1
    assert logs(f"date_to={today - dt.timedelta(days=1)}") == []
    assert all(a["actor_name"] == "시스템" for a in logs("actor_id=system"))
