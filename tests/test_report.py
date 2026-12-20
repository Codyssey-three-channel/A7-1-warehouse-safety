"""리포트 계산 시험. 손으로 만든 관측과 사건으로 숫자를 맞춰 본다."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from zonecheck.core.types import Event, EventKind, EventState, Importance, Observation, UnseenReason, Value, Zone, ZoneKind
from zonecheck.service.report import NO_RECORD, RATE_NOTE, build_report, value_at, zone_report, zone_timeline

DAY = datetime(2026, 12, 21)


def t(hhmm: str) -> datetime:
    h, m = hhmm.split(":")
    return DAY + timedelta(hours=int(h), minutes=int(m))


def make_zone(zid="z-aisle", name="통로", interval=5) -> Zone:
    polygon = ((0.0, 0.0), (10.0, 0.0), (10.0, 10.0))
    return Zone(zid, name, ZoneKind.KEEP_CLEAR, Importance.NORMAL, polygon, timedelta(minutes=interval), timedelta(minutes=30))


def obs(hhmm: str, value: Value, zone_id="z-aisle", reason=None) -> Observation:
    return Observation(zone_id, t(hhmm), value, reason)


def event(eid, opened, closed, state, *, notified=None, zone_id="z-aisle", kind=EventKind.ABNORMAL, last_seen=None) -> Event:
    return Event(
        id=eid,
        zone_id=zone_id,
        kind=kind,
        state=state,
        opened_at=t(opened),
        last_seen_at=t(last_seen or opened),
        abnormal_count=2,
        history=[(t(opened), Value.UNSEEN if kind is EventKind.UNSEEN else Value.OBJECT_PRESENT)],
        notified_at=t(notified) if notified else None,
        closed_at=t(closed) if closed else None,
    )


HOUR = [
    obs("08:55", Value.NORMAL),  # 기간 전의 마지막 관측: 09:00의 값이 된다
    obs("09:05", Value.OBJECT_PRESENT),
    obs("09:10", Value.OBJECT_PRESENT),
    obs("09:15", Value.NORMAL),
    obs("09:20", Value.UNSEEN, reason=UnseenReason.OCCLUDED),
    obs("09:25", Value.NORMAL),
    obs("09:50", Value.NORMAL),  # 25분의 빈틈: 15분(점검 3번) 뒤부터 '사진 없음'
    obs("10:05", Value.OBJECT_PRESENT),  # 기간 뒤
]


def rows(segments):
    return [(f"{s.start:%H:%M}", f"{s.end:%H:%M}", s.value.value if s.value else NO_RECORD, s.photos) for s in segments]


def test_timeline_groups_values_into_segments():
    segments = zone_timeline(HOUR, t("09:00"), t("10:00"), timedelta(minutes=15))
    assert rows(segments) == [
        ("09:00", "09:05", "normal", 0),
        ("09:05", "09:15", "object_present", 2),
        ("09:15", "09:20", "normal", 1),
        ("09:20", "09:25", "unseen", 1),
        ("09:25", "09:40", "normal", 1),
        ("09:40", "09:50", "no_photo", 0),
        ("09:50", "10:00", "normal", 1),
    ]
    assert sum(s.seconds for s in segments) == 3600
    assert value_at(segments, t("09:07")) is Value.OBJECT_PRESENT
    assert value_at(segments, t("09:45")) is Value.NO_PHOTO
    assert value_at(segments, t("10:00")) is None  # 끝은 포함하지 않는다


def test_timeline_without_hold_keeps_last_value():
    segments = zone_timeline(HOUR, t("09:00"), t("10:00"))
    assert rows(segments)[-1] == ("09:25", "10:00", "normal", 2)


def test_zone_summary_numbers():
    report = zone_report(make_zone(), HOUR, [], t("09:00"), t("10:00"))
    assert report.seconds == {"normal": 2100.0, "abnormal": 600.0, "unseen": 300.0, "no_photo": 600.0, "no_record": 0.0}
    assert report.abnormal_seconds == 600.0
    assert report.seconds_by_value == {"normal": 2100.0, "object_present": 600.0, "unseen": 300.0, "no_photo": 600.0}
    # 정상률: 볼 수 없음과 사진 없음을 분모에서 뺀다
    assert report.normal_rate == pytest.approx(2100 / 2700)
    assert report.photos == {"total": 6, "normal": 3, "abnormal": 2, "unseen": 1}
    assert report.unseen_photo_ratio == pytest.approx(1 / 6)
    assert report.unseen_by_reason == {"occluded": 1}

    d = report.to_dict()
    assert d["zone_id"] == "z-aisle" and d["zone_name"] == "통로" and d["period_seconds"] == 3600
    assert d["normal_rate_basis"] == {
        "normal_seconds": 2100.0,
        "judged_seconds": 2700.0,
        "excluded_seconds": {"unseen": 300.0, "no_photo": 600.0, "no_record": 0.0},
        "note": RATE_NOTE,
    }
    first = d["timeline"][1]
    assert first == {
        "start": "2026-12-21T09:05:00",
        "end": "2026-12-21T09:15:00",
        "seconds": 600.0,
        "value": "object_present",
        "label": "물건 있음",
        "group": "abnormal",
        "photos": 2,
    }


def test_zone_without_observations_has_no_rate():
    report = zone_report(make_zone(), [], [], t("09:00"), t("10:00"))
    assert rows(report.timeline) == [("09:00", "10:00", NO_RECORD, 0)]
    assert report.seconds["no_record"] == 3600 and report.normal_rate is None and report.unseen_photo_ratio is None
    assert report.to_dict()["timeline"][0]["label"] == "기록 없음"


def test_record_starts_inside_period():
    report = zone_report(make_zone(), [obs("09:30", Value.NORMAL), obs("09:35", Value.NORMAL)], [], t("09:00"), t("10:00"))
    assert rows(report.timeline) == [
        ("09:00", "09:30", NO_RECORD, 0),
        ("09:30", "09:50", "normal", 2),
        ("09:50", "10:00", "no_photo", 0),
    ]
    assert report.normal_rate == 1.0  # 판정할 수 있었던 20분은 모두 정상
    assert report.to_dict()["normal_rate_basis"]["excluded_seconds"] == {"unseen": 0.0, "no_photo": 600.0, "no_record": 1800.0}


def test_stale_observation_before_period_means_no_photo():
    report = zone_report(make_zone(), [obs("08:00", Value.OBJECT_PRESENT), obs("09:30", Value.NORMAL)], [], t("09:00"), t("09:40"))
    assert rows(report.timeline) == [("09:00", "09:30", "no_photo", 0), ("09:30", "09:40", "normal", 1)]


def test_recorded_no_photo_lasts_until_next_photo():
    data = [obs("09:00", Value.NORMAL), Observation("z-aisle", t("09:15"), Value.NO_PHOTO, judge="loop"), obs("09:45", Value.NORMAL)]
    report = zone_report(make_zone(), data, [], t("09:00"), t("10:00"))
    assert rows(report.timeline) == [
        ("09:00", "09:15", "normal", 1),
        ("09:15", "09:45", "no_photo", 0),
        ("09:45", "10:00", "normal", 1),
    ]
    assert report.photos["total"] == 2  # '사진 없음' 기록은 사진으로 세지 않는다


def test_future_is_not_counted():
    report = zone_report(make_zone(), HOUR, [], t("09:00"), t("10:00"), now=t("09:12"))
    assert report.end == t("09:12") and report.period_seconds == 720
    assert report.seconds["abnormal"] == 420 and report.photos["total"] == 2
    empty = zone_report(make_zone(), HOUR, [], t("09:00"), t("10:00"), now=t("08:00"))
    assert empty.timeline == [] and empty.period_seconds == 0 and empty.normal_rate is None


def test_event_counts_and_longest():
    events = [
        event("e-before", "08:30", "08:50", EventState.BRIEF),  # 기간 밖
        event("e-cross", "08:50", "09:10", EventState.RESOLVED, notified="08:55"),  # 걸친 사건: 10분만 기간 안
        event("e-brief", "09:20", "09:25", EventState.BRIEF),
        event("e-open", "09:40", None, EventState.NEEDS_CHECK, notified="09:45", last_seen="09:55"),
        event("e-watch", "09:58", None, EventState.WATCHING),
        event("e-unseen", "09:30", "09:50", EventState.RESOLVED, notified="09:30", kind=EventKind.UNSEEN),
        event("e-after", "10:00", None, EventState.WATCHING),  # 끝 시각에 열린 사건은 기간 밖
        event("e-other", "09:00", "09:30", EventState.BRIEF, zone_id="z-other"),
    ]
    report = zone_report(make_zone(), [], events, t("09:00"), t("10:00"), now=t("11:00"))
    assert report.events == {"total": 5, "watching": 1, "needs_check": 1, "resolved": 2, "brief": 1, "notified": 3, "unseen_kind": 1}
    assert report.event_seconds == (10 + 5 + 20 + 2 + 20) * 60
    longest = report.longest_event
    assert longest["id"] == "e-open" and longest["open"] and longest["state"] == "needs_check"
    assert longest["seconds"] == 80 * 60  # 열려 있으면 지금(11:00)까지
    assert longest["seconds_in_period"] == 20 * 60
    assert longest["value_label"] == "물건 있음" and longest["closed_at"] is None

    closed_only = zone_report(make_zone(), [], events[:3], t("09:00"), t("10:00"), now=t("11:00"))
    assert closed_only.longest_event["id"] == "e-cross" and closed_only.longest_event["seconds"] == 20 * 60
    assert zone_report(make_zone(), [], [], t("09:00"), t("10:00")).longest_event is None


def test_build_report_totals_and_snapshot():
    a, b = make_zone("z-aisle", "통로"), make_zone("z-seat", "대차 자리", interval=10)
    data = HOUR + [obs("08:50", Value.EMPTY_HOME, "z-seat"), obs("09:30", Value.NORMAL, "z-seat"), obs("09:00", Value.NORMAL, "z-gone")]
    events = [
        event("e1", "09:05", "09:15", EventState.RESOLVED, notified="09:10"),
        event("e2", "08:50", "09:30", EventState.BRIEF, zone_id="z-seat"),
    ]
    report = build_report([a, b], data, events, t("09:00"), t("10:00"), now=t("12:00"))
    assert [z.zone.id for z in report.zones] == ["z-aisle", "z-seat"]  # 구역 목록의 순서 그대로, 없는 구역의 관측은 버린다
    seat = report.zones[1]
    # 대차 자리: 08:50의 '자리 비움'이 09:20(30분 뒤)까지 이어지고, 09:30까지 사진 없음, 그 뒤 정상
    assert rows(seat.timeline) == [
        ("09:00", "09:20", "empty_home", 0),
        ("09:20", "09:30", "no_photo", 0),
        ("09:30", "10:00", "normal", 1),
    ]
    totals = report.totals()
    assert totals["zones"] == 2
    assert totals["seconds"] == {"normal": 2100.0 + 1800, "abnormal": 600.0 + 1200, "unseen": 300.0, "no_photo": 600.0 + 600, "no_record": 0.0}
    assert totals["abnormal_seconds"] == 1800
    assert totals["normal_rate"] == pytest.approx(3900 / 5700)
    assert totals["normal_rate_basis"]["judged_seconds"] == 5700 and totals["normal_rate_basis"]["note"] == RATE_NOTE
    assert totals["photos"] == {"total": 7, "normal": 4, "abnormal": 2, "unseen": 1}
    assert totals["unseen_photo_ratio"] == pytest.approx(1 / 7)
    assert totals["events"]["total"] == 2 and totals["events"]["brief"] == 1 and totals["events"]["notified"] == 1

    snap = report.snapshot(t("09:07"))
    assert snap["in_period"] and [(r["zone_id"], r["label"]) for r in snap["zones"]] == [("z-aisle", "물건 있음"), ("z-seat", "자리 비움")]
    outside = report.snapshot(t("12:00"))
    assert not outside["in_period"] and {r["value"] for r in outside["zones"]} == {NO_RECORD}

    d = report.to_dict()
    assert d["start"] == "2026-12-21T09:00:00" and d["end"] == "2026-12-21T10:00:00" and d["period_seconds"] == 3600
    assert len(d["zones"]) == 2 and d["totals"]["zones"] == 2


def test_report_end_is_clipped_to_now_and_bad_period_is_rejected():
    report = build_report([make_zone()], HOUR, [], t("09:00"), t("10:00"), now=t("09:30"))
    assert report.end == t("09:30") and report.requested_end == t("10:00")
    assert report.to_dict()["period_seconds"] == 1800
    with pytest.raises(ValueError):
        build_report([make_zone()], [], [], t("10:00"), t("09:00"))
