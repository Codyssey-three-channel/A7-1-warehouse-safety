"""알린 뒤의 규칙: 재알림, 재발, 볼 수 없음, 사용 중, 수량, 사진 보관 (통합 명세 A5·A9·B3·B4·B7·B9·C4)."""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import func, select

from app.core.security import ensure_utc, utcnow
from app.models import EvidenceAsset, Inspection, NotificationDelivery, NotificationPolicy, PlannedUse, User, UserRole, Zone
from app.services.inspection_service import expire_in_use_holds, run_retention_sweep, save_asset
from app.services.reminders import run_reminders
from app.services.unseen import check_unseen
from tests.conftest import get_demo_user_headers
from tests.test_alert_confirm import INSIDE, OUT, STRADDLE, Rig, db  # noqa: F401

INSIDE_2 = [320, 100, 390, 200]


def alerted(db, **kw) -> tuple[Rig, object]:  # noqa: F811
    rig = Rig(db, **kw)
    for _ in range(3):
        rig.shoot(OUT)
    (ev,) = rig.events()
    return rig, ev


def later(ev, minutes: float) -> dt.datetime:
    return ensure_utc(ev.opened_at) + dt.timedelta(minutes=minutes)


def sent(db, ev) -> int:  # noqa: F811
    return db.scalar(select(func.count(func.distinct(NotificationDelivery.attempt_no))).where(NotificationDelivery.event_id == ev.id))


# ---- B9 재알림 ----


def test_priority_is_reminded_every_5_minutes_and_escalated_after_third(db):  # noqa: F811
    rig, ev = alerted(db, priority=True)
    ev.last_notified_at = ev.opened_at
    base = later(ev, 0)
    counts = []
    for minute in (4, 5, 6, 10, 15, 20):
        run_reminders(db, rig.zone.site_id, base + dt.timedelta(minutes=minute))
        counts.append((ev.remind_count, ev.escalated_at is not None))
    assert counts == [(0, False), (1, False), (1, False), (2, False), (3, True), (4, True)]
    db.flush()
    managers = set(db.scalars(select(User.id).join(UserRole, UserRole.user_id == User.id).where(UserRole.role_code == "FIELD_MANAGER")))
    got = set(db.scalars(select(NotificationDelivery.recipient_user_id).where(NotificationDelivery.event_id == ev.id)))
    assert managers and managers <= got


def test_general_alerts_three_times_then_only_counts(db):  # noqa: F811
    rig, ev = alerted(db)
    ev.last_notified_at = ev.opened_at
    first = sent(db, ev)
    base = later(ev, 0)
    for minute in range(0, 241, 10):
        run_reminders(db, rig.zone.site_id, base + dt.timedelta(minutes=minute))
    db.flush()
    assert (ev.alert_level, ev.remind_count, ev.escalated_at) == ("NEEDS_REVIEW", 8, None)
    assert sent(db, ev) - first == 3


def test_priority_keeps_alerting_until_someone_confirms(db):  # noqa: F811
    rig, ev = alerted(db, priority=True)
    ev.last_notified_at = ev.opened_at
    first = sent(db, ev)
    for minute in range(5, 101, 5):
        run_reminders(db, rig.zone.site_id, later(ev, minute))
    db.flush()
    assert ev.remind_count == 20 and sent(db, ev) - first == 20


def test_planned_time_pauses_reminders_of_an_open_alert(db):  # noqa: F811
    rig, ev = alerted(db)
    ev.last_notified_at = ev.opened_at
    db.add(PlannedUse(site_id=rig.zone.site_id, zone_id=rig.zone.id, kind="UNDER_REPAIR", target="대차", starts_at=ev.opened_at, ends_at=later(ev, 24 * 60), created_by=db.scalar(select(User.id))))
    db.flush()
    run_reminders(db, rig.zone.site_id, later(ev, 60))
    assert ev.remind_count == 0
    run_reminders(db, rig.zone.site_id, later(ev, 24 * 60 + 1))
    assert ev.remind_count == 1


def test_everyone_can_see_who_handled_the_alert(db, demo_client):  # noqa: F811
    _, ev = alerted(db)
    db.commit()
    seen_by = get_demo_user_headers(demo_client, "admin@local")

    def handled():
        rows = {e["id"]: e for e in demo_client.get("/api/v1/events?tab=all", headers=seen_by).json()}
        assert demo_client.get(f"/api/v1/events/{ev.id}", headers=seen_by).json()["event"]["handled"] == rows[ev.id]["handled"]
        return rows[ev.id]["handled"]

    assert handled() is None
    demo_client.post(f"/api/v1/events/{ev.id}/ack", headers=get_demo_user_headers(demo_client, "assignee@local"))
    assert handled()["by"].startswith("김구역")
    demo_client.post(f"/api/v1/events/{ev.id}/resolve", headers=get_demo_user_headers(demo_client, "safety@local"), json={"note": "치움"})
    assert handled()["by"].startswith("박안전")


@pytest.mark.parametrize("status", ["ACKNOWLEDGED", "IN_PROGRESS", "POST_ACTION_PENDING", "RESOLVED"])
def test_handled_event_is_not_reminded(db, status):  # noqa: F811
    rig, ev = alerted(db, priority=True)
    ev.action_status, ev.last_notified_at = status, ev.opened_at
    db.flush()
    run_reminders(db, rig.zone.site_id, later(ev, 60))
    assert ev.remind_count == 0


def test_disabled_policy_stops_reminders(db):  # noqa: F811
    rig, ev = alerted(db, priority=True)
    for p in db.scalars(select(NotificationPolicy).where(NotificationPolicy.alert_level == "PRIORITY")):
        p.is_enabled = False
    ev.last_notified_at = ev.opened_at
    db.flush()
    run_reminders(db, rig.zone.site_id, later(ev, 60))
    assert ev.remind_count == 0


# ---- A9 정상 복귀와 재발 ----


def test_relapse_alerts_again_on_same_event(db):  # noqa: F811
    rig, ev = alerted(db)
    rig.shoot(INSIDE)
    assert ev.action_status == "POST_ACTION_PENDING"
    before = db.scalar(select(func.count()).select_from(NotificationDelivery).where(NotificationDelivery.event_id == ev.id))
    rig.shoot(OUT)
    rig.shoot(OUT)
    assert ev.action_status == "POST_ACTION_PENDING"  # 재발도 횟수를 채워야 한다
    rig.shoot(OUT)
    db.flush()
    after = db.scalar(select(func.count()).select_from(NotificationDelivery).where(NotificationDelivery.event_id == ev.id))
    assert (len(rig.events()), ev.action_status) == (1, "ALERT_OPEN") and after > before


def test_relapse_opens_new_event_while_closing_is_under_approval(db):  # noqa: F811
    rig, ev = alerted(db, priority=True)
    rig.shoot(INSIDE)
    ev.pending_approval_request_id = "x"
    rig.shoot(OUT)
    rig.shoot(OUT)
    assert [e.action_status for e in rig.events()] == ["POST_ACTION_PENDING", "ALERT_OPEN"]


# ---- B4 볼 수 없음 ----


def dark(rig, at):
    return rig.shoot(at=at, force_ambiguous=True, recheck_fail=True)


@pytest.mark.parametrize("priority", [True, False])
def test_obscured_alerts_priority_zone_after_10_minutes(db, priority):  # noqa: F811
    rig = Rig(db, priority=priority)
    rig.shoot(INSIDE, at=0)
    for i in range(1, 21):  # 첫 가려짐부터 9분 30초
        dark(rig, i)
    assert rig.events() == []
    dark(rig, 21)
    assert [(e.alert_level, e.inspection_verdict) for e in rig.events()] == ([("NEEDS_REVIEW", "UNVERIFIABLE")] if priority else [])
    rig.shoot(INSIDE, at=22)
    assert all(e.action_status == "POST_ACTION_PENDING" for e in rig.events())


def test_seeing_again_restarts_the_10_minutes(db):  # noqa: F811
    rig = Rig(db, priority=True)
    rig.shoot(INSIDE, at=0)
    for i in range(1, 40):
        rig.shoot(INSIDE, at=i) if i == 20 else dark(rig, i)
    assert rig.events() == []


@pytest.mark.parametrize(("interval", "seconds"), [(30, 90), (60, 180)])
def test_lost_camera_alerts_after_longer_of_90s_and_three_checks(db, interval, seconds):  # noqa: F811
    rig = Rig(db, priority=True, check_interval_sec=interval)
    rig.shoot(INSIDE, at=0)
    assert check_unseen(db, rig.cam, rig.t0 + dt.timedelta(seconds=seconds - 1)) == []
    assert check_unseen(db, rig.cam, rig.t0 + dt.timedelta(seconds=seconds))
    assert [e.inspection_verdict for e in rig.events()] == ["INSPECTION_UNAVAILABLE"]


def test_never_connected_camera_is_silent(db):  # noqa: F811
    assert check_unseen(db, Rig(db, priority=True).cam, utcnow()) == []


def test_ambiguous_object_far_from_zone_does_not_hide_the_zone(db):  # noqa: F811
    """KEEP_OUT 구역 밖의 흐릿한 물건은 구역 상태를 바꾸지 않는다."""
    rig = Rig(db, rule_type="KEEP_OUT", priority=True)
    far = [1000, 100, 1100, 200]
    assert rig.shoot(far, conf=0.4)["verdict"] == "NORMAL"
    assert rig.shoot(INSIDE, conf=0.4)["verdict"] == "NEEDS_REVIEW"


# ---- A5 사용 중 ----


def test_in_use_hold_is_capped_for_priority_and_ends_as_needs_review(db, demo_client):  # noqa: F811
    headers = get_demo_user_headers(demo_client, "manager@local")
    for priority, minutes in ((True, 30), (False, 120)):
        rig, ev = alerted(db, priority=priority)
        db.commit()
        r = demo_client.post(f"/api/v1/events/{ev.id}/verdict", headers=headers, json={"human_reason": "IN_USE", "valid_hours": 2})
        left = dt.datetime.fromisoformat(r.json()["valid_until"]) - utcnow()
        assert abs(ensure_minutes(left) - minutes) < 1
    rig = Rig(db)
    for _ in range(3):
        rig.shoot(STRADDLE)
    (ev,) = rig.events()
    ev.human_reason, ev.action_status, ev.valid_until = "IN_USE", "ACKNOWLEDGED", utcnow() - dt.timedelta(minutes=1)
    db.flush()
    expire_in_use_holds(db, rig.zone.site_id)
    assert (ev.alert_level, ev.action_status, ev.human_reason) == ("NEEDS_REVIEW", "ALERT_OPEN", None)


def ensure_minutes(delta: dt.timedelta) -> float:
    return delta.total_seconds() / 60


def test_planned_use_silences_general_zone_only_during_that_time(db):  # noqa: F811
    rig = Rig(db)
    user = db.scalar(select(User.id))
    db.add(PlannedUse(site_id=rig.zone.site_id, zone_id=rig.zone.id, target="대차", starts_at=rig.t0, ends_at=rig.t0 + dt.timedelta(minutes=5), created_by=user))
    db.flush()
    for i in range(1, 10):
        rig.shoot(OUT, at=i)
    assert rig.events() == []
    rig.shoot(OUT, at=10)  # 5분 뒤. 그대로면 바로 알린다
    assert len(rig.events()) == 1


def test_planned_use_api_rules(db, demo_client):  # noqa: F811
    headers = get_demo_user_headers(demo_client, "manager@local")
    zones = {z.is_priority_safety: z.id for z in db.scalars(select(Zone))}
    now = utcnow()
    ok = {"target": "대차 2대", "starts_at": now.isoformat(), "ends_at": (now + dt.timedelta(hours=3)).isoformat()}
    url = "/api/v1/zones/{}/planned-uses"
    assert demo_client.post(url.format(zones[True]), headers=headers, json=ok).status_code == 422
    for bad in ({"target": ""}, {"ends_at": (now - dt.timedelta(hours=1)).isoformat()}, {"ends_at": (now + dt.timedelta(hours=25)).isoformat()}, {"starts_at": now.replace(tzinfo=None).isoformat()}):
        assert demo_client.post(url.format(zones[False]), headers=headers, json={**ok, **bad}).status_code == 422
    use = demo_client.post(url.format(zones[False]), headers=headers, json=ok)
    assert use.status_code == 201
    assert len(demo_client.get(url.format(zones[False]), headers=headers).json()) == 1
    assert demo_client.delete(f"{url.format(zones[False])}/{use.json()['id']}", headers=headers).status_code == 200
    assert demo_client.get(url.format(zones[False]), headers=headers).json() == []
    for days, status in ((3, 201), (8, 422)):  # 고장 수리 중은 며칠까지 된다
        repair = {**ok, "kind": "UNDER_REPAIR", "ends_at": (now + dt.timedelta(days=days)).isoformat()}
        assert demo_client.post(url.format(zones[False]), headers=headers, json=repair).status_code == status
    shown = {z["id"]: z["planned"] for f in demo_client.get("/api/v1/facilities", headers=headers).json() for ln in f["lines"] for z in ln["zones"]}
    assert shown[zones[False]] == "UNDER_REPAIR" and shown[zones[True]] is None


# ---- B7 수량, C4 다른 물건 ----


@pytest.mark.parametrize(
    ("boxes", "obj", "level", "state"),
    [
        ([], {}, "PRIORITY", "FULL_ABSENCE"),
        ([INSIDE], {}, "CAUTION", "LOW_QUANTITY"),
        ([INSIDE, INSIDE_2, [500, 100, 560, 200], [500, 300, 560, 400]], {}, "CAUTION", "OVER_QUANTITY"),
        ([INSIDE, INSIDE_2, [500, 100, 560, 200], [500, 300, 560, 400]], {"is_hazardous": True}, "NEEDS_REVIEW", "OVER_QUANTITY"),
        ([INSIDE, INSIDE_2], {}, None, None),
    ],
)
def test_quantity_levels(db, boxes, obj, level, state):  # noqa: F811
    rig = Rig(db, rule_type="ABSENCE_WATCH", expected_qty=2, obj={"max_qty": 3, **obj}, sustained_alert_sec=60)
    for _ in range(3):
        rig.shoot(*boxes)
    assert [(e.alert_level, e.absence_subtype or e.inspection_verdict) for e in rig.events()] == ([(level, state)] if level else [])


def test_other_kind_of_item_in_designated_spot(db):  # noqa: F811
    rig = Rig(db, check_other_items=True)
    for _ in range(3):
        rig.shoot(INSIDE, cls="jerrycan")
    (ev,) = rig.events()
    assert (ev.inspection_verdict, ev.alert_level) == ("WRONG_ITEM", "NEEDS_REVIEW") and "jerrycan" in ev.summary


def test_person_is_not_an_other_item(db):  # noqa: F811
    rig = Rig(db, check_other_items=True)
    assert rig.shoot(INSIDE, cls="person")["verdict"] == "NORMAL"


# ---- 5.8 원본, B3 보관 ----


def days_kept(db, inspection_id) -> float:  # noqa: F811
    asset = db.get(EvidenceAsset, db.get(Inspection, inspection_id).raw_asset_id)
    return (ensure_utc(asset.expires_at) - utcnow()).total_seconds() / 86400


def test_only_first_alert_and_recovery_photos_are_kept_long(db):  # noqa: F811
    rig = Rig(db)
    ids = [rig.shoot(b)["inspection_id"] for b in (INSIDE, OUT)]
    assert days_kept(db, ids[0]) < 0.1 and 0.9 < days_kept(db, ids[1]) <= 1  # 알림이 될지 모르는 처음 감지는 24시간
    ids += [rig.shoot(b)["inspection_id"] for b in (OUT, OUT, OUT, INSIDE, INSIDE)]
    assert [days_kept(db, i) > 29 for i in ids] == [False, True, False, True, False, True, False]


def test_retention_deletes_cited_after_a_year_but_never_reference(db):  # noqa: F811
    site_id = db.scalar(select(Zone.site_id))
    assets = {}
    for name, kind, pinned, age in (("old", "RAW", False, 31), ("cited", "RAW", True, 300), ("cited_old", "RAW", True, 366), ("ref", "REF", True, 800)):
        a = save_asset(db, site_id=site_id, kind=kind, data=name.encode())
        a.is_pinned, a.created_at = pinned, utcnow() - dt.timedelta(days=age)
        if a.expires_at:
            a.expires_at = a.created_at + dt.timedelta(days=30)
        assets[name] = a
    db.flush()
    run_retention_sweep(db, site_id=site_id)
    assert {n for n, a in assets.items() if a.deleted_at} == {"old", "cited_old"}


def test_alert_remembers_which_object_caused_it(db):  # noqa: F811
    rig = Rig(db)
    for _ in range(3):
        rig.shoot(OUT, INSIDE)
    assert [e.object_classes for e in rig.events()] == [",cardboard_box,"]
    other = Rig(db, check_other_items=True)
    for _ in range(3):
        other.shoot(INSIDE, cls="jerrycan")
    assert [e.object_classes for e in other.events()] == [",jerrycan,"]


def test_old_demo_db_gets_new_columns(tmp_path):
    from sqlalchemy import inspect, text

    from app.core import database as db_mod

    before = str(db_mod.engine.url)
    db_mod.reconfigure_database(f"sqlite:///{tmp_path}/old.db")
    try:
        db_mod.init_db()
        with db_mod.engine.begin() as conn:
            conn.execute(text("DROP VIEW v_llm_events"))
            conn.execute(text("ALTER TABLE events DROP COLUMN object_classes"))
            conn.execute(text("ALTER TABLE planned_uses DROP COLUMN kind"))
        db_mod.init_db()
        assert "object_classes" in {c["name"] for c in inspect(db_mod.engine).get_columns("v_llm_events")}
        assert "kind" in {c["name"] for c in inspect(db_mod.engine).get_columns("planned_uses")}
    finally:
        db_mod.reconfigure_database(before)
