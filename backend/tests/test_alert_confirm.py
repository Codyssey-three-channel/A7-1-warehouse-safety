"""연속 관측 뒤 알림 규칙 (통합 명세 A1·A4, 5.1절 임시값)."""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import func, select

from app.core import config as cfg_mod
from app.core import database as db_mod
from app.core.security import ensure_utc, utcnow
from app.models import (
    Camera,
    Event,
    EventStateHistory,
    Inspection,
    NotificationDelivery,
    ObjectProfile,
    RuleAlertStreak,
    Zone,
    ZoneRule,
    ZoneSchedule,
)
from app.services import adapters
from app.services.alert_confirm import RuleContext, observe
from app.services.inspection_service import ingest_frame_and_evaluate
from app.services.scene_renderer import render_warehouse_scene

IMAGE = render_warehouse_scene("CAM-01", "normal")
OUT, STRADDLE, INSIDE = [100, 100, 200, 200], [560, 100, 660, 200], [400, 100, 500, 200]


class Rig:
    """2px = 1cm인 카메라에 구역 하나. 정사각 구역 x 300~620, 사진은 30초 간격."""

    def __init__(self, db, *, priority=False, rule_type="KEEP_IN", expected_qty=None, obj=None, **rule):
        site_id = db.scalar(select(Camera.site_id))
        line_id = db.scalar(select(Zone.line_id))
        self.db, self.t0, self.n = db, utcnow() - dt.timedelta(hours=2), 0
        self.cam = Camera(site_id=site_id, line_id=line_id, name="CAM-T")
        db.add(self.cam)
        db.flush()
        self.zone = Zone(
            site_id=site_id, line_id=line_id, camera_id=self.cam.id, name="시험 구역", is_priority_safety=priority,
            polygon_json=[[300, 0], [620, 0], [620, 600], [300, 600]],
        )
        db.add(self.zone)
        db.flush()
        self.rule = ZoneRule(
            site_id=site_id, zone_id=self.zone.id, rule_type=rule_type, target_classes_json=["cardboard_box"],
            cooldown_sec=0, **{"safety_margin_cm": 0.0, **rule},
        )
        db.add(self.rule)
        if expected_qty or obj:
            db.add(ObjectProfile(site_id=site_id, zone_id=self.zone.id, label="상자", model_class_name="cardboard_box", expected_qty=expected_qty, **(obj or {})))
        db.flush()

    def shoot(self, *boxes, at=None, hints=True, cls="cardboard_box", conf=0.9, **kw):
        self.n += 1
        if hints and "is_available" not in kw:
            kw["hint_detections"] = [{"class_name": cls, "confidence": conf, "bbox_xyxy": b} for b in boxes]
        return ingest_frame_and_evaluate(
            self.db, site_id=self.cam.site_id, camera=self.cam, image_bytes=IMAGE,
            captured_at=self.t0 + dt.timedelta(seconds=30 * (self.n if at is None else at)),
            idempotency_key=f"rig-{self.cam.id}-{self.n}", **kw,
        )

    def ctx(self):
        objects = list(self.db.scalars(select(ObjectProfile).where(ObjectProfile.zone_id == self.zone.id)))
        return RuleContext.build(self.zone, self.rule, objects, self.rule.check_interval_sec or 30)

    def need(self, state):
        return self.ctx().required_count(state)

    def events(self):
        return list(self.db.scalars(select(Event).where(Event.zone_id == self.zone.id).order_by(Event.created_at)))


@pytest.fixture()
def db(demo_client):
    with db_mod.SessionLocal() as session:
        yield session


def test_required_count_follows_time_and_interval(db):
    general = Rig(db)
    assert general.need("VIOLATION_CANDIDATE") == 3
    assert general.need("BOUNDARY") == 3
    assert general.need("FULL_ABSENCE") == 61
    general.rule.check_interval_sec = 45
    assert general.need("VIOLATION_CANDIDATE") == 3  # 올림(60/45) + 1
    general.rule.check_interval_sec, general.rule.violation_alert_sec = 300, 0
    assert general.need("VIOLATION_CANDIDATE") == 2
    priority = Rig(db, priority=True, check_interval_sec=5)
    assert priority.need("FULL_ABSENCE") == 2


def test_priority_zone_alerts_on_second_observation_only(db):
    rig = Rig(db, priority=True)
    first = rig.shoot(OUT)
    assert first["verdict"] == "VIOLATION_CANDIDATE" and first["events_created"] == []
    assert [(p["count"], p["required"]) for p in first["pending_alerts"]] == [(1, 2)]
    assert rig.events() == []

    second = rig.shoot(OUT)
    (ev,) = rig.events()
    assert second["events_created"] == [ev.id] and second["pending_alerts"] == []
    assert (ev.alert_level, ev.is_provisional_alert) == ("PRIORITY", False)
    assert db.scalar(select(func.count()).select_from(NotificationDelivery).where(NotificationDelivery.event_id == ev.id)) >= 1
    assert "2회 연속 관측" in db.scalar(select(EventStateHistory.note).where(EventStateHistory.event_id == ev.id))


def test_general_zone_alerts_on_third_and_normal_resets(db):
    rig = Rig(db)
    for box in (OUT, OUT, INSIDE, OUT, OUT):
        rig.shoot(box)
    assert rig.events() == []
    rig.shoot(OUT)
    assert [e.alert_level for e in rig.events()] == ["NEEDS_REVIEW"]


def test_unseen_photo_neither_counts_nor_resets(db):
    rig = Rig(db)
    rig.shoot(OUT)
    rig.shoot(OUT)
    rig.shoot(is_available=False, error_code="TEST")
    rig.shoot(OUT, force_ambiguous=True, recheck_fail=True)
    assert db.get(RuleAlertStreak, rig.rule.id).counts_json["VIOLATION_CANDIDATE"] == 2
    rig.shoot(OUT)
    assert [e.inspection_verdict for e in rig.events() if e.rule_id] == ["VIOLATION_CANDIDATE"]


def test_straddle_then_violation_needs_its_own_count(db):
    rig = Rig(db)
    rig.shoot(STRADDLE)
    rig.shoot(STRADDLE)
    res = rig.shoot(OUT)  # 비정상은 3회째지만 이탈은 처음이라 '걸침'으로만 알린다
    (ev,) = rig.events()
    assert (ev.alert_level, ev.inspection_verdict) == ("CAUTION", "BOUNDARY")
    assert res["pending_alerts"][0]["count"] == 1
    rig.shoot(OUT)
    assert ev.alert_level == "CAUTION"
    rig.shoot(OUT)
    assert (ev.alert_level, ev.inspection_verdict, len(rig.events())) == ("NEEDS_REVIEW", "VIOLATION_CANDIDATE", 1)


def test_empty_general_spot_waits_30_minutes_and_does_not_lend_count(db):
    rig = Rig(db, expected_qty=1, sustained_alert_sec=120)  # 5회
    for _ in range(4):
        rig.shoot()
    rig.shoot(OUT)  # 빈 상태의 횟수를 이탈이 이어받지 않는다
    assert rig.events() == []
    for _ in range(5):
        rig.shoot()
    assert [e.absence_subtype for e in rig.events()] == ["FULL_ABSENCE"]


def test_late_photo_does_not_change_count_or_event(db):
    rig = Rig(db, priority=True)
    rig.shoot(OUT, at=10)
    rig.shoot(OUT, at=5)
    assert rig.events() == []
    rig.shoot(OUT, at=11)
    rig.shoot(INSIDE, at=6)
    assert [e.action_status for e in rig.events()] == ["ALERT_OPEN"]


def test_fast_camera_clock_does_not_block_later_photos(db):
    rig = Rig(db, priority=True)
    rig.shoot(OUT, at=100_000)
    assert ensure_utc(db.get(RuleAlertStreak, rig.rule.id).last_seen_at) <= utcnow()


def test_outside_work_hours_records_only_then_alerts(db):
    rig = Rig(db)
    local = rig.t0.astimezone(dt.timezone(dt.timedelta(hours=9)))
    sched = ZoneSchedule(site_id=rig.zone.site_id, zone_id=rig.zone.id, day_of_week=(local.weekday() + 3) % 7, start_time="00:00", end_time="23:59", mode="ALERT_ON")
    db.add(sched)
    db.flush()
    for _ in range(4):
        assert rig.shoot(OUT)["pending_alerts"] == []
    assert rig.events() == []
    db.delete(sched)
    db.flush()
    rig.shoot(OUT)
    assert len(rig.events()) == 1


@pytest.fixture()
def detector(monkeypatch):
    class Counting:
        model_id, model_version, calls = "mock-counting", "1", 0
        boxes = [OUT]

        def detect(self, image_bytes, conf_threshold, *, hint_detections=None):
            self.calls += 1
            return [{"class_name": "cardboard_box", "confidence": 0.9, "bbox_xyxy": b, "mask_polygon": None} for b in self.boxes]

    monkeypatch.setenv("CHANGE_GATE_MODE", "on")
    cfg_mod.get_settings.cache_clear()
    d = Counting()
    adapters.set_detector_adapter(d)
    yield d
    adapters.reset_adapters()


def test_change_gate_runs_detector_right_before_alert(db, detector):
    rig = Rig(db)
    got = []
    for _ in range(5):
        res = rig.shoot(hints=False)
        got.append((res["detection_source"], res["change_gate_reason"], len(rig.events())))
    assert [g[0] for g in got] == ["DETECTOR", "REUSED", "DETECTOR", "REUSED", "REUSED"]
    assert got[2][1] == "PENDING_ALERT"
    assert [g[2] for g in got] == [0, 0, 1, 1, 1]


def test_single_false_detection_is_not_multiplied_by_reuse(db, detector):
    rig = Rig(db, priority=True)
    rig.shoot(hints=False)
    detector.boxes = [INSIDE]  # 첫 탐지가 오탐이었다. 화면은 그대로다
    assert rig.shoot(hints=False)["verdict"] == "NORMAL"
    assert rig.events() == [] and detector.calls == 2


def test_reused_result_never_opens_alert_by_itself(db, detector):
    """횟수 기준을 낮춘 직후처럼 미리 탐지를 요구하지 못한 경우에도 재사용 결과로는 알리지 않는다."""
    rig = Rig(db, violation_alert_sec=300)
    for _ in range(3):
        rig.shoot(hints=False)
    rig.rule.violation_alert_sec = 90
    streak = db.get(RuleAlertStreak, rig.rule.id)
    _, confirmed = observe(db, rig.ctx(), streak, state="VIOLATION_CANDIDATE", captured_at=utcnow(), inspection_id="x", reused=True)
    assert confirmed is None and streak.counts_json["VIOLATION_CANDIDATE"] == 3
    assert db.scalar(select(func.count()).select_from(Inspection).where(Inspection.camera_id == rig.cam.id)) == 3
