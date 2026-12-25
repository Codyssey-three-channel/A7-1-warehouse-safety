"""명세와 코드의 차이를 맞춘 것 (docs/gap_plan_2026-12-22.md). 시험 이름 앞의 번호는 그 문서의 번호다."""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import utcnow
from app.models import ApprovalRequest, Assignment, Camera, EvidenceAsset, Inspection, NotificationPolicy, ObjectProfile, Report, Zone, ZoneRule, ZoneSchedule
from app.services import adapters
from app.services.alert_confirm import is_important_zone
from app.services.geometry import UNKNOWN_OBJECT, evaluate_zone_detections
from app.services.inspection_service import compute_report_summary, run_retention_sweep, save_asset
from conftest import get_demo_user_headers
from tests.mocks.drives import MockNotifierDriver
from tests.test_alert_confirm import INSIDE, OUT, Rig, db  # noqa: F401

SQUARE = [[100, 100], [500, 100], [500, 400], [100, 400]]


def days_ago(n):
    return utcnow() - dt.timedelta(days=n)


def as_user(client, who):
    return get_demo_user_headers(client, who)


def approve_all(client, request_id):
    """결재선을 끝까지 승인한다. 마지막 응답을 돌려준다."""
    for _ in range(4):
        for who in ("manager@local", "safety@local", "admin@local"):
            r = client.post(f"/api/v1/approvals/{request_id}/approve", json={"comment": "확인"}, headers=as_user(client, who))
            if r.status_code == 200 and r.json()["status"] == "APPROVED":
                return r
            assert r.status_code in (200, 400, 403), r.text
    raise AssertionError("승인되지 않았습니다.")


def submit(client, method, path, body=None, who="manager@local"):
    r = client.request(method, f"/api/v1{path}", json=body, headers=as_user(client, who))
    assert r.status_code < 300, r.text
    return r.json()["approval_request_id"]


# ---- 1. 보고서 PDF 3년 ----


def test_01_report_pdf_is_deleted_after_three_years_and_record_stays(demo_client, db):  # noqa: F811
    site_id = db.scalar(select(Zone.site_id))
    pdfs = {}
    for days in (1094, 1096):
        asset = save_asset(db, site_id=site_id, kind="REPORT_PDF", data=b"%PDF" + str(days).encode(), ext="pdf", mime_type="application/pdf", is_pinned=True)
        asset.created_at = days_ago(days)
        rep = Report(site_id=site_id, granularity="DAILY", data_type="INTERNAL_5S", period_start=days_ago(days).date(), period_end=days_ago(days).date(), title=f"{days}일 전", summary_json={"total_inspections": 7}, status="APPROVED", pdf_asset_id=asset.id)
        db.add(rep)
        db.flush()
        pdfs[days] = (asset.id, rep.id)
    db.commit()
    run_retention_sweep(db, site_id=site_id)
    db.commit()
    db.expire_all()
    assert db.get(EvidenceAsset, pdfs[1094][0]).deleted_at is None
    old = db.get(EvidenceAsset, pdfs[1096][0])
    assert old.deleted_at and adapters.get_storage_adapter().read_bytes(old.storage_key, bucket=old.bucket) is None
    headers = as_user(demo_client, "admin@local")
    assert demo_client.get(f"/api/v1/reports/{pdfs[1094][1]}/pdf", headers=headers).status_code == 200
    assert demo_client.get(f"/api/v1/reports/{pdfs[1096][1]}/pdf", headers=headers).status_code == 410
    assert db.get(Report, pdfs[1096][1]).summary_json == {"total_inspections": 7}


# ---- 2. 미결 건 사진 ----


def aged_alert(rig, db, days):  # noqa: F811
    for _ in range(3):
        rig.shoot(OUT, hints=True)
    event = rig.events()[0]
    raw = db.get(EvidenceAsset, db.get(Inspection, event.inspection_id).raw_asset_id)
    raw.created_at, raw.expires_at = days_ago(days), days_ago(days - 30)
    db.flush()
    return event, raw


def test_02_open_case_photo_becomes_a_blurred_copy(db, monkeypatch):  # noqa: F811
    rig = Rig(db)
    event, raw = aged_alert(rig, db, 40)
    storage, old_key = adapters.get_storage_adapter(), raw.storage_key
    monkeypatch.setattr("app.services.inspection_service.blurred_event_photo", lambda *_: b"blurred")
    assert run_retention_sweep(db, site_id=event.site_id)["blurred_count"] == 1
    assert raw.blur_applied and raw.deleted_at is None
    assert storage.read_bytes(raw.storage_key, bucket=raw.bucket) == b"blurred"
    assert storage.read_bytes(old_key, bucket=raw.bucket) is None
    assert run_retention_sweep(db, site_id=event.site_id)["blurred_count"] == 0  # 다시 가리지 않는다
    event.action_status = "RESOLVED"
    db.flush()
    run_retention_sweep(db, site_id=event.site_id)
    assert raw.deleted_at


@pytest.mark.parametrize("days, error, deleted", [(366, None, True), (40, "unavailable", True), (40, "crash", False)])
def test_02_open_case_photo_limits(db, monkeypatch, days, error, deleted):  # noqa: F811
    from app.services.inspection_service import PhotoUnavailable

    rig = Rig(db)
    event, raw = aged_alert(rig, db, days)

    def blur(*_):
        if error == "unavailable":
            raise PhotoUnavailable("사람을 찾지 못하는 모델")
        if error == "crash":
            raise RuntimeError("모델을 못 불러옴")
        return b"blurred"

    monkeypatch.setattr("app.services.inspection_service.blurred_event_photo", blur)
    out = run_retention_sweep(db, site_id=event.site_id)
    assert bool(raw.deleted_at) is deleted and not raw.blur_applied
    assert out["blur_failed_count"] == (error == "crash")


# ---- 3, 5. 운영 첫 설치와 등록 ----


def test_03_05_production_can_be_set_up_from_empty(prod_client, prod_env):
    boot = {"site_name": "시범 창고", "email": "boss@site.test", "name": "관리자", "password": "long-enough-password"}
    r = prod_client.post("/api/v1/system/bootstrap-admin", json=boot, headers={"X-Bootstrap-Token": prod_env["BOOTSTRAP_ADMIN_TOKEN"]})
    assert r.status_code == 201, r.text

    def login(email):
        r = prod_client.post("/api/v1/auth/login", json={"email": email, "password": "long-enough-password"})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    boss = login("boss@site.test")
    policies = prod_client.get("/api/v1/notification-policies", headers=boss).json()
    assert {p["alert_level"] for p in policies} == {"CAUTION", "NEEDS_REVIEW", "PRIORITY"}

    ids = {}
    for email, role in (("field@site.test", "FIELD_MANAGER"), ("safe@site.test", "SAFETY_OFFICER"), ("zone@site.test", "ZONE_ASSIGNEE")):
        r = prod_client.post("/api/v1/users", json={"email": email, "name": role, "password": "long-enough-password", "roles": [role]}, headers=boss)
        assert r.status_code == 201, r.text
        ids[email] = r.json()["id"]
    assert prod_client.post("/api/v1/users", json={"email": "FIELD@site.test", "name": "중복", "password": "long-enough-password", "roles": ["VIEWER"]}, headers=boss).status_code == 409
    people = [login("field@site.test"), login("safe@site.test"), boss]
    assert prod_client.post("/api/v1/users", json={"email": "x@site.test", "name": "x", "password": "long-enough-password", "roles": ["VIEWER"]}, headers=people[0]).status_code == 403

    def run(path, body):
        r = prod_client.post(f"/api/v1{path}", json=body, headers=people[0])
        assert r.status_code == 201, r.text
        for _ in range(4):
            for who in people:
                done = prod_client.post(f"/api/v1/approvals/{r.json()['approval_request_id']}/approve", json={"comment": "확인"}, headers=who)
                if done.status_code == 200 and done.json()["status"] == "APPROVED":
                    return
        raise AssertionError(done.text)

    run("/cameras", {"facility_name": "1동", "line_name": "A라인", "name": "입구 카메라"})
    cam = prod_client.get("/api/v1/cameras", headers=boss).json()[0]
    run("/zones", {"camera_id": cam["id"], "name": "소화기 앞", "polygon_json": SQUARE, "is_priority_safety": True, "rule_type": "KEEP_OUT", "target_classes": ["cardboard_box"], "safety_margin_cm": 50, "assignee_user_id": ids["zone@site.test"]})
    zone = prod_client.get("/api/v1/zones", headers=boss).json()[0]
    detail = prod_client.get(f"/api/v1/zones/{zone['id']}", headers=boss).json()
    assert detail["rules"][0]["rule_type"] == "KEEP_OUT" and detail["rules"][0]["cooldown_sec"] == 0
    assert detail["assignments"] == [{"user_id": ids["zone@site.test"], "user_name": "ZONE_ASSIGNEE", "role": "PRIMARY"}]

    r = prod_client.patch(f"/api/v1/users/{ids['zone@site.test']}", json={"is_active": False}, headers=boss)
    assert r.status_code == 200
    assert prod_client.post("/api/v1/auth/login", json={"email": "zone@site.test", "password": "long-enough-password"}).status_code != 200


# ---- 4. 메일 받는 사람 ----


def test_04_mail_goes_to_primary_assignee(db, monkeypatch):  # noqa: F811
    from app.models import User

    driver = MockNotifierDriver()
    monkeypatch.setattr(adapters, "get_notifier_driver", lambda: driver)
    rig = Rig(db)
    user = db.scalar(select(User).where(User.email == "assignee@local"))
    db.add(Assignment(site_id=rig.zone.site_id, target_type="ZONE", target_id=rig.zone.id, user_id=user.id, assignment_role="PRIMARY"))
    for p in db.scalars(select(NotificationPolicy)):
        p.channels_json = ["SMTP"]
    db.flush()
    for _ in range(3):
        rig.shoot(OUT)
    assert [m["to"] for m in driver.sent_messages] == [["assignee@local"]]


def test_04_mail_without_recipient_is_a_failure(monkeypatch):
    for k, v in {"smtp_host": "mail.test", "smtp_from": "from@site.test", "enable_external_notifications": True}.items():
        if hasattr(get_settings(), k):
            monkeypatch.setattr(get_settings(), k, v)
    status, _ = adapters.send_notification("SMTP", "제목", "내용", to=[])
    assert status != "SENT"


def test_04_test_address_takes_every_mail_but_not_in_production(monkeypatch):
    from contextlib import nullcontext

    settings, sent = get_settings(), []
    for k, v in {"smtp_host": "mail.test", "smtp_from": "from@site.test", "smtp_test_to": "me@site.test"}.items():
        monkeypatch.setattr(settings, k, v)

    class Server:
        def send_message(self, msg, *_a, **_k):
            sent.append(msg["To"])

        def __getattr__(self, _name):
            return lambda *_a, **_k: None

    monkeypatch.setattr(adapters, "_open_smtp", lambda *_a, **_k: nullcontext(Server()))
    driver = adapters.DefaultNotifierDriver()
    assert driver.send("SMTP", "제목", "내용", to=["manager@local"])[0] == "SENT"
    monkeypatch.setattr(type(settings), "is_production", property(lambda _s: True))
    driver.send("SMTP", "제목", "내용", to=["manager@local"])
    assert sent == ["me@site.test", "manager@local"]


# ---- 6. 기준 사진 ----


def test_06_reference_photo_is_changed_by_approval(demo_client, db):  # noqa: F811
    cam = db.scalar(select(Camera).order_by(Camera.name))
    adapters.get_detector_adapter()
    detector_people = []
    import app.services.photos as reg

    class Fake:
        def detect(self, *_a, **_k):
            return detector_people

    original = reg.get_detector_adapter
    reg.get_detector_adapter = lambda: Fake()
    try:
        old_id = cam.ref_asset_id
        detector_people.append({"class_name": "person", "bbox_xyxy": [0, 0, 1, 1], "confidence": 0.2})
        r = demo_client.post(f"/api/v1/cameras/{cam.id}/reference-photo", headers=as_user(demo_client, "manager@local"))
        assert r.status_code == 409 and "사람" in r.json()["detail"]
        detector_people.clear()
        r = demo_client.post(f"/api/v1/cameras/{cam.id}/reference-photo", headers=as_user(demo_client, "manager@local"))
        assert r.status_code == 201, r.text
    finally:
        reg.get_detector_adapter = original
    approve_all(demo_client, r.json()["approval_request_id"])
    db.expire_all()
    new = db.get(EvidenceAsset, db.get(Camera, cam.id).ref_asset_id)
    assert new.id == r.json()["asset_id"] != old_id and new.is_pinned and new.expires_at is None
    if old_id:
        assert not db.get(EvidenceAsset, old_id).is_pinned  # 30일 뒤 지운다


def test_06_reference_photo_for_other_light(demo_client, db, monkeypatch):  # noqa: F811
    import app.api.registration as reg

    monkeypatch.setattr(reg, "person_problem", lambda _data: None)
    cam = db.scalar(select(Camera).where(Camera.ref_asset_id.is_not(None)).order_by(Camera.name))
    main, url, h = cam.ref_asset_id, f"/api/v1/cameras/{cam.id}/reference-photo", as_user(demo_client, "manager@local")

    def approved(path):
        r = demo_client.post(path, headers=h)
        assert r.status_code == 201, r.text
        approve_all(demo_client, r.json()["approval_request_id"])
        db.expire_all()
        return r.json()["asset_id"]

    night = approved(url + "?other_light=true")
    assert (cam.ref_asset_id, cam.ref_extra_ids_json) == (main, [night])  # 첫 기준 사진은 그대로다
    assert all(db.get(EvidenceAsset, i).is_pinned for i in (main, night))
    shown = next(c for c in demo_client.get("/api/v1/cameras", headers=h).json() if c["id"] == cam.id)
    assert shown["ref_extra_ids"] == [night]

    monkeypatch.setattr(reg, "MAX_OTHER_LIGHTS", 1)
    assert demo_client.post(url + "?other_light=true", headers=h).status_code == 409
    monkeypatch.undo()
    monkeypatch.setattr(reg, "person_problem", lambda _data: None)
    monkeypatch.setattr(reg, "is_usable_photo", lambda _data: False)
    assert "어둡" in demo_client.post(url + "?other_light=true", headers=h).json()["detail"]

    new = approved(url)  # 기준 사진을 바꾸면 더한 사진은 모두 뺀다
    assert (cam.ref_asset_id, cam.ref_extra_ids_json) == (new, [])
    assert not any(db.get(EvidenceAsset, i).is_pinned for i in (main, night))


# ---- 7. 승인하면 반영되는 결재 ----


def test_07_assignment_and_schedule_changes_apply(demo_client, db):  # noqa: F811
    from app.models import User

    zone = db.scalar(select(Zone).where(Zone.is_priority_safety.is_(False)))
    viewer = db.scalar(select(User).where(User.email == "assignee@local"))
    approve_all(demo_client, submit(demo_client, "PUT", f"/zones/{zone.id}/assignments", {"assignments": [{"user_id": viewer.id, "role": "PRIMARY"}]}))
    approve_all(demo_client, submit(demo_client, "PUT", f"/zones/{zone.id}/schedules", {"schedules": [{"day_of_week": 0, "start_time": "09:00", "end_time": "18:00"}]}))
    db.expire_all()
    assert [(a.user_id, a.assignment_role) for a in db.scalars(select(Assignment).where(Assignment.target_id == zone.id))] == [(viewer.id, "PRIMARY")]
    assert [(s.day_of_week, s.start_time) for s in db.scalars(select(ZoneSchedule).where(ZoneSchedule.zone_id == zone.id))] == [(0, "09:00")]


@pytest.mark.parametrize("body", [
    {"doc_type": "RULE_CALIB_CHANGE", "target_type": "ZONE_RULE"},  # 대상 없음
    {"doc_type": "OBJECT_CHANGE", "target_type": "EVENT", "target_id": "x"},
    {"doc_type": "SECTOR_CHANGE", "target_type": "SOMETHING", "target_id": "x"},
    {"doc_type": "SECTOR_CHANGE", "target_type": "ZONE", "draft_payload_json": {"name": "점 없음"}},
    {"doc_type": "SECTOR_CHANGE", "target_type": "ZONE", "draft_payload_json": {"name": "n", "camera_id": "c", "polygon_json": SQUARE, "rule": {"site_id": "x"}}},
])
def test_07_documents_that_cannot_apply_are_refused(demo_client, body):
    r = demo_client.post("/api/v1/approvals", json={"title": "t", "draft_payload_json": {"name": "x"}, **body}, headers=as_user(demo_client, "manager@local"))
    assert r.status_code == 422, r.text


# ---- 8. 변경 전 값 ----


def test_08_before_values_are_complete(demo_client, db):  # noqa: F811
    busy = select(ApprovalRequest.target_id).where(ApprovalRequest.status == "PENDING", ApprovalRequest.target_id.is_not(None))
    rule = db.scalar(select(ZoneRule).where(ZoneRule.id.not_in(busy)))
    rid = submit(demo_client, "PATCH", f"/zones/{rule.zone_id}/rules/{rule.id}", {"violation_alert_sec": 90, "sustained_alert_sec": 2000})
    detail = demo_client.get(f"/api/v1/approvals/{rid}", headers=as_user(demo_client, "manager@local")).json()
    diff = detail["request"]["diff"]
    assert diff == {"violation_alert_sec": {"before": rule.violation_alert_sec, "after": 90}, "sustained_alert_sec": {"before": rule.sustained_alert_sec, "after": 2000}}


# ---- 9, 10. 중요도 ----


def test_09_zone_assignee_can_request_importance_for_own_zone_only(demo_client, db):  # noqa: F811
    from app.models import User

    me = db.scalar(select(User).where(User.email == "assignee@local"))
    mine = set(db.scalars(select(Assignment.target_id).where(Assignment.user_id == me.id)))
    zones = list(db.scalars(select(Zone)))
    own = next(z for z in zones if z.id in mine)
    rid = submit(demo_client, "PATCH", f"/zones/{own.id}", {"is_priority_safety": not own.is_priority_safety}, who="assignee@local")
    assert rid
    headers = as_user(demo_client, "assignee@local")
    assert demo_client.patch(f"/api/v1/zones/{own.id}", json={"name": "새 이름"}, headers=headers).status_code == 403
    db.execute(Assignment.__table__.delete().where(Assignment.user_id == me.id))
    db.commit()
    assert demo_client.patch(f"/api/v1/zones/{own.id}", json={"is_priority_safety": True}, headers=headers).status_code == 403


def test_10_important_object_makes_zone_important(db):  # noqa: F811
    rig = Rig(db)
    assert not is_important_zone(db, rig.zone)
    db.add(ObjectProfile(site_id=rig.zone.site_id, zone_id=rig.zone.id, label="소화기", model_class_name="fire_extinguisher", importance="HIGH"))
    db.flush()
    assert is_important_zone(db, rig.zone)


# ---- 11. 물건별 안전 거리 ----


def test_11_larger_margin_wins_per_item():
    polygon = [(0, 0), (100, 0), (100, 100), (0, 100)]

    def verdict(cls, rule_margin, margins):
        return evaluate_zone_detections(
            detections=[{"class_name": cls, "confidence": 0.9, "bbox_xyxy": [130, 40, 150, 60]}], zone_polygon_px=polygon, rule_type="KEEP_OUT",
            target_classes=["cart", "drum"], safety_margin_cm=rule_margin, boundary_tolerance_cm=0, homography_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            item_margins_cm=margins,
        )["verdict"]

    assert verdict("cart", 10, {}) == "NORMAL"
    assert verdict("cart", 10, {"drum": 50}) == "NORMAL"
    assert verdict("drum", 10, {"drum": 50}) == "VIOLATION_CANDIDATE"
    assert verdict("drum", 50, {"drum": 10}) == "VIOLATION_CANDIDATE"
    assert verdict(UNKNOWN_OBJECT, 10, {"drum": 50}) != "NORMAL"  # 무엇인지 모르면 엄격하게


# ---- 12. 수량 ----


def quantity_rules(db, zone_id):  # noqa: F811
    db.expire_all()
    rows = db.scalars(select(ZoneRule).where(ZoneRule.zone_id == zone_id, ZoneRule.rule_type == "ABSENCE_WATCH", ZoneRule.is_active.is_(True)))
    return sorted((r.target_classes_json for r in rows), key=str)


def test_12_quantity_creates_one_rule_per_item(demo_client, db):  # noqa: F811
    rig = Rig(db)
    db.commit()
    path = f"/zones/{rig.zone.id}/objects"
    approve_all(demo_client, submit(demo_client, "POST", path, {"label": "약품통", "model_class_name": "jerrycan", "expected_qty": 3, "max_qty": 5}))
    approve_all(demo_client, submit(demo_client, "POST", path, {"label": "대차", "model_class_name": "hand_cart", "expected_qty": 1}))
    assert quantity_rules(db, rig.zone.id) == [["hand_cart"], ["jerrycan"]]
    headers = as_user(demo_client, "manager@local")
    r = demo_client.post(f"/api/v1{path}", json={"label": "약품통 2", "model_class_name": "jerrycan", "expected_qty": 1}, headers=headers)
    assert r.status_code == 422 and "이미" in r.json()["detail"]
    cart = db.scalar(select(ObjectProfile).where(ObjectProfile.zone_id == rig.zone.id, ObjectProfile.model_class_name == "hand_cart"))
    assert demo_client.patch(f"/api/v1/objects/{cart.id}", json={"max_qty": 0}, headers=headers).status_code == 422
    approve_all(demo_client, submit(demo_client, "PATCH", f"/objects/{cart.id}", {"expected_qty": None}))
    assert quantity_rules(db, rig.zone.id) == [["jerrycan"]]


def test_12_shared_quantity_rule_counts_only_its_own_item(db):  # noqa: F811
    rig = Rig(db)
    rig.rule.rule_type, rig.rule.target_classes_json = "ABSENCE_WATCH", ["cardboard_box", "hand_cart"]
    db.add(ObjectProfile(site_id=rig.zone.site_id, zone_id=rig.zone.id, label="상자", model_class_name="cardboard_box", expected_qty=2))
    db.flush()
    rig.shoot(INSIDE)
    assert rig.ctx().target_classes == ["cardboard_box"]


# ---- 14~16. 보고서 ----


def test_14_15_16_report_counts(db):  # noqa: F811
    rig = Rig(db)
    other = Zone(site_id=rig.zone.site_id, line_id=rig.zone.line_id, camera_id=rig.cam.id, name="옆 구역", polygon_json=[[0, 0], [5, 0], [5, 5], [0, 5]])
    db.add(other)
    db.flush()
    db.add(ZoneRule(site_id=other.site_id, zone_id=other.id, rule_type="KEEP_OUT", target_classes_json=["cardboard_box"], safety_margin_cm=0))
    db.flush()
    for box in (INSIDE, OUT, OUT, OUT):
        rig.shoot(box)
    start, end = (rig.t0 - dt.timedelta(days=2)).date(), (rig.t0 + dt.timedelta(days=2)).date()

    def summary(zone):
        return compute_report_summary(db, site_id=zone.site_id, period_start=start, period_end=end, data_type="INTERNAL_5S", zone_id=zone.id)

    assert summary(other)["normal_rate_pct"] == 100 and summary(rig.zone)["normal_rate_pct"] == 25
    assert summary(other)["zone_name"] == "옆 구역"
    insp = db.scalar(select(Inspection).where(Inspection.camera_id == rig.cam.id).order_by(Inspection.captured_at.desc()))
    insp.zone_verdicts_json = {rig.zone.id: "UNVERIFIABLE", other.id: "UNVERIFIABLE"}
    db.flush()
    assert summary(other)["unavailable_count"] == 1 and summary(other)["normal_rate_pct"] == 100

    event = rig.events()[0]
    event.alert_level, event.action_status = "PRIORITY", "RESOLVED"
    for reason, count in (("IN_USE", 0), ("MOVING_WORK", 0), ("UNVERIFIABLE", 0), ("CORRECTED", 1)):
        event.human_reason = reason
        db.flush()
        assert summary(rig.zone)["confirmed_violations"] == count, reason
    # 일반 구역의 걸침은 어떤 사유를 골라도 위반으로 세지 않는다 (A3)
    event.human_reason = "MISPLACED_VIOLATION"
    for level, verdict, count in (("CAUTION", "BOUNDARY", 0), ("NEEDS_REVIEW", "VIOLATION_CANDIDATE", 1), ("PRIORITY", "BOUNDARY", 1)):
        event.alert_level, event.inspection_verdict = level, verdict
        db.flush()
        assert summary(rig.zone)["confirmed_violations"] == count, (level, verdict)


def test_15_official_report_for_one_zone(demo_client, db):  # noqa: F811
    zone = db.scalar(select(Zone))
    headers = as_user(demo_client, "manager@local")
    r = demo_client.post("/api/v1/reports/submit-official", json={"granularity": "YEARLY", "year": utcnow().year, "data_type": "INTERNAL_5S", "zone_id": zone.id}, headers=headers)
    assert r.status_code == 200, r.text
    rep = db.scalar(select(Report).order_by(Report.created_at.desc()))
    assert rep.summary_json["zone_name"] == zone.name and zone.name in rep.title
    assert demo_client.get("/api/v1/reports/summary?zone_id=nope", headers=headers).status_code == 404
    csv = demo_client.get(f"/api/v1/reports/export.csv?zone_id={zone.id}", headers=headers)
    assert zone.name in csv.content.decode("utf-8-sig")
