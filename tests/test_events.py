"""사건 규칙 시험. (촬영 시각, 구역, 값)의 줄을 넣고 사건과 알림을 본다. ref: D-10, evaluation.md '사건을 어떻게 확인하는가'"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from zonecheck.core.config import EventSettings
from zonecheck.core.events import Changes, EventTracker
from zonecheck.core.types import (
    EventKind,
    EventState,
    Importance,
    NoticeKind,
    Observation,
    Value,
    Zone,
    ZoneKind,
)

T0 = datetime(2026, 12, 21, 8, 0)
OBJ = Value.OBJECT_PRESENT
OK = Value.NORMAL
UNSEEN = Value.UNSEEN

# 시험이 설정 초기값의 변경에 흔들리지 않게 값을 여기서 정한다(값은 D-10의 초기값과 같다)
SETTINGS = EventSettings(
    min_abnormal_photos=2,
    merge_within_checks=3,
    no_photo_after_checks=3,
    unseen_notice_floor=timedelta(minutes=10),
    renotify_every=timedelta(hours=1),
)


def m(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def make_zone(zid: str, kind: ZoneKind, importance: Importance, interval_min: int, grace_min: int) -> Zone:
    return Zone(
        id=zid,
        name=zid,
        kind=kind,
        importance=importance,
        polygon=((0, 0), (10, 0), (10, 10), (0, 10)),
        check_interval=timedelta(minutes=interval_min),
        grace=timedelta(minutes=grace_min),
    )


# D-10 초기값 표의 네 가지 구역
EXIT = make_zone("exit", ZoneKind.KEEP_CLEAR, Importance.HIGH, 1, 0)  # 비상구 앞
AISLE = make_zone("aisle", ZoneKind.KEEP_CLEAR, Importance.NORMAL, 5, 30)  # 통로
EXT = make_zone("ext", ZoneKind.HOME, Importance.HIGH, 5, 30)  # 소화기 자리
CART = make_zone("cart", ZoneKind.HOME, Importance.NORMAL, 10, 240)  # 대차 자리
ALL_ZONES = (EXIT, AISLE, EXT, CART)


def tracker(*zones: Zone) -> EventTracker:
    return EventTracker(zones or ALL_ZONES, SETTINGS, started_at=T0)


def obs(zone: Zone, minute: float, value: Value) -> Observation:
    return Observation(zone_id=zone.id, captured_at=m(minute), value=value)


def feed(tr: EventTracker, zone: Zone, rows: list[tuple[float, Value]]) -> list[Changes]:
    return [tr.observe(obs(zone, t, v)) for t, v in rows]


def notices(changes: list[Changes]):
    return [n for c in changes for n in c.notices]


def only_event(tr: EventTracker, zone: Zone):
    evs = [e for e in tr.open_events() + tr.closed_events() if e.zone_id == zone.id]
    assert len(evs) == 1, evs
    return evs[0]


# ---- 열기, 알리기, 닫기 ----


def test_passing_person_one_photo_is_brief_without_notice():
    """지나가는 사람 한 장: 알림 없이 '잠깐'으로 닫힌다."""
    tr = tracker(EXIT)
    ch = feed(tr, EXIT, [(0, OBJ), (1, OK)])
    assert ch[0].opened and ch[0].opened[0].state is EventState.WATCHING
    assert notices(ch) == []
    ev = only_event(tr, EXIT)
    assert ev.state is EventState.BRIEF
    assert ev.closed_at == m(1)
    assert ev.abnormal_count == 1


def test_zero_grace_zone_notifies_on_second_photo():
    """허용 시간 0인 구역은 두 번째 사진에서 알린다."""
    tr = tracker(EXIT)
    first = tr.observe(obs(EXIT, 0, OBJ))
    assert first.notices == []
    second = tr.observe(obs(EXIT, 1, OBJ))
    assert [(n.kind, n.at, n.value) for n in second.notices] == [(NoticeKind.FIRST, m(1), OBJ)]
    assert second.needs_check[0].state is EventState.NEEDS_CHECK
    assert second.needs_check[0].notified_at == m(1)


def test_grace_30_enough_photos_but_not_enough_time():
    """허용 시간 30분: 사진 수는 채웠지만 시간이 모자라면 알리지 않는다."""
    tr = tracker(AISLE)
    ch = feed(tr, AISLE, [(0, OBJ), (5, OBJ), (25, OBJ)])
    ch.append(tr.tick(m(29)))
    assert notices(ch) == []
    assert tr.open_events()[0].state is EventState.WATCHING


def test_grace_30_photos_and_time_both_met_by_photo():
    """허용 시간 30분: 30분째 사진에서 두 조건을 모두 채워 알린다."""
    tr = tracker(AISLE)
    ch = feed(tr, AISLE, [(t, OBJ) for t in range(0, 35, 5)])
    ns = notices(ch)
    assert [(n.kind, n.at) for n in ns] == [(NoticeKind.FIRST, m(30))]


def test_grace_30_time_met_by_tick_without_new_photo():
    """허용 시간 30분: 사진 수를 채운 뒤 새 사진 없이 시간이 차면 tick이 알린다."""
    tr = tracker(AISLE)
    feed(tr, AISLE, [(0, OBJ), (5, OBJ)])
    assert tr.tick(m(29)).notices == []
    ch = tr.tick(m(30))
    assert [(n.kind, n.at) for n in ch.notices] == [(NoticeKind.FIRST, m(30))]
    assert tr.tick(m(31)).notices == []  # 한 번만


def test_grace_30_time_met_but_only_one_photo():
    """허용 시간 30분: 시간은 지났어도 정상 아닌 사진이 한 장이면 알리지 않는다."""
    tr = tracker(AISLE)
    tr.observe(obs(AISLE, 0, OBJ))
    feed(tr, AISLE, [(t, UNSEEN) for t in range(5, 45, 5)])
    assert tr.tick(m(45)).notices == []
    ch = tr.observe(obs(AISLE, 45, OBJ))  # 두 번째 장에서 곧바로 알린다
    assert [(n.kind, n.at) for n in ch.notices] == [(NoticeKind.FIRST, m(45))]


def test_object_returned_within_grace_is_brief():
    """허용 시간 안에 돌아온 물건: 알림 없이 '잠깐'."""
    tr = tracker(AISLE)
    ch = feed(tr, AISLE, [(0, OBJ), (5, OBJ), (10, OBJ), (25, OBJ), (30, OK)])
    ch += [tr.tick(m(t)) for t in range(0, 61)]
    assert notices(ch) == []
    ev = only_event(tr, AISLE)
    assert ev.state is EventState.BRIEF
    assert ev.closed_at == m(30)
    assert ev.abnormal_count == 4


def test_needs_check_then_one_normal_photo_resolves():
    """'확인 필요' 뒤 정상 한 장이면 '해소'로 닫히고, 닫힌 시각은 그 사진의 촬영 시각이다."""
    tr = tracker(EXIT)
    feed(tr, EXIT, [(0, OBJ), (1, OBJ), (2, OBJ)])
    ch = tr.observe(obs(EXIT, 3, OK))
    assert ch.closed[0].state is EventState.RESOLVED
    assert ch.closed[0].closed_at == m(3)
    assert ch.closed[0].last_seen_at == m(2)
    assert tr.open_events() == []


# ---- 이어 붙이기 ----


def test_reopen_within_merge_window_keeps_event_and_does_not_renotify():
    """닫힌 뒤 점검 3번 안에 다시 정상이 아니면 같은 사건으로 잇고 다시 알리지 않는다."""
    tr = tracker(EXIT)
    ch = feed(tr, EXIT, [(0, OBJ), (1, OBJ), (2, OK)])
    eid = ch[1].needs_check[0].id
    re = tr.observe(obs(EXIT, 5, OBJ))  # 닫힌 지 3분 = 점검 3번
    assert [e.id for e in re.reopened] == [eid]
    assert re.reopened[0].state is EventState.NEEDS_CHECK
    assert re.reopened[0].closed_at is None
    assert re.notices == []
    ev = tr.event(eid)
    assert ev.opened_at == m(0)  # 처음 시각을 그대로 둔다
    assert ev.abnormal_count == 3
    assert ev.history == [(m(0), OBJ), (m(2), OK), (m(5), OBJ)]  # 닫혔던 틈이 기록에 남는다


def test_reopen_outside_merge_window_opens_new_event():
    """닫힌 뒤 점검 3번이 넘으면 새 사건을 연다."""
    tr = tracker(EXIT)
    ch = feed(tr, EXIT, [(0, OBJ), (1, OBJ), (2, OK)])
    old = ch[1].needs_check[0].id
    new = tr.observe(obs(EXIT, 6, OBJ))  # 닫힌 지 4분
    assert new.reopened == []
    assert len(new.opened) == 1 and new.opened[0].id != old
    assert new.opened[0].state is EventState.WATCHING
    assert tr.event(old).state is EventState.RESOLVED


def test_reopened_brief_event_recounts_photos_but_keeps_start_time():
    """'잠깐'으로 닫힌 사건을 이어 붙이면 정상 아닌 사진 수는 처음부터 다시 세고, 처음 시각은 그대로 둔다(주인, 2026-12-21).
    그래서 허용 시간 0인 구역에서 3분 안에 지나간 사람 둘은 알림이 되지 않고, 이어서 한 장 더 보이면 알린다."""
    tr = tracker(EXIT)
    ch = feed(tr, EXIT, [(0, OBJ), (1, OK), (3, OBJ), (4, OBJ)])
    assert ch[2].reopened and ch[2].reopened[0].abnormal_count == 1 and ch[2].notices == []
    ev = tr.event("exit#1")
    assert ev.opened_at == m(0) and ev.abnormal_count == 2
    assert [(n.kind, n.at) for n in ch[3].notices] == [(NoticeKind.FIRST, m(4))]


def test_reopened_notified_event_is_not_recounted():
    """이미 알린 사건은 이어 붙여도 다시 알리지 않는다. 사진 수는 그대로 이어 간다."""
    tr = tracker(EXIT)
    ch = feed(tr, EXIT, [(0, OBJ), (1, OBJ), (2, OK), (3, OBJ)])
    assert ch[1].notices and ch[3].reopened[0].abnormal_count == 3 and ch[3].notices == []


def test_flicker_inside_long_event_does_not_restart_grace():
    """긴 사건 중에 정상으로 한 장 잘못 보여도 이어 붙여 허용 시간을 처음부터 다시 세지 않는다."""
    tr = tracker(AISLE)
    ch = feed(tr, AISLE, [(0, OBJ), (5, OBJ), (10, OK), (15, OBJ), (20, OBJ), (25, OBJ), (30, OBJ)])
    assert [(n.kind, n.at) for n in notices(ch)] == [(NoticeKind.FIRST, m(30))]
    assert len(tr.open_events() + tr.closed_events()) == 1


# ---- 볼 수 없음, 사진 없음 ----


def test_unseen_neither_opens_nor_closes_and_is_not_counted():
    """'볼 수 없음'은 사건을 열지도 닫지도 않고 사진 수에 세지 않는다."""
    tr = tracker(AISLE)
    ch = feed(tr, AISLE, [(0, UNSEEN), (5, UNSEEN)])
    assert all(c.touched() == [] for c in ch)
    tr.observe(obs(AISLE, 10, OBJ))
    ch = feed(tr, AISLE, [(15, UNSEEN), (20, UNSEEN)])
    assert all(c.closed == [] for c in ch)
    ev = tr.open_events()[0]
    assert ev.abnormal_count == 1
    assert ev.last_seen_at == m(10)


def test_time_keeps_running_while_unseen():
    """볼 수 없는 동안에도 열린 사건의 시간은 흘러, 사진 수를 채웠으면 tick이 알린다."""
    tr = tracker(AISLE)
    feed(tr, AISLE, [(0, OBJ), (5, OBJ)] + [(t, UNSEEN) for t in range(10, 35, 5)])
    ch = tr.tick(m(30))
    assert [(n.kind, n.at, n.value) for n in ch.notices] == [(NoticeKind.FIRST, m(30), OBJ)]


def test_high_zone_continuous_unseen_opens_unseen_event():
    """중요 구역이 계속 '볼 수 없음'이면 허용 시간과 10분 중 큰 값이 지났을 때 '확인 필요(볼 수 없음)'를 연다."""
    tr = tracker(EXIT)
    ch = feed(tr, EXIT, [(t, UNSEEN) for t in range(0, 10)])
    assert notices(ch) == [] and tr.open_events() == []
    c = tr.observe(obs(EXIT, 10, UNSEEN))
    assert len(c.opened) == 1
    ev = c.opened[0]
    assert ev.kind is EventKind.UNSEEN and ev.state is EventState.NEEDS_CHECK
    assert ev.opened_at == m(0) and ev.abnormal_count == 0
    assert [(n.kind, n.at, n.value) for n in c.notices] == [(NoticeKind.FIRST, m(10), UNSEEN)]
    closed = tr.observe(obs(EXIT, 12, OK)).closed
    assert closed[0].id == ev.id and closed[0].state is EventState.RESOLVED


def test_high_zone_unseen_waits_for_grace_when_grace_is_larger():
    """중요 구역의 허용 시간이 10분보다 길면(소화기 30분) 허용 시간을 기다린다."""
    tr = tracker(EXT)
    ch = feed(tr, EXT, [(t, UNSEEN) for t in range(0, 30, 5)])
    assert notices(ch) == []
    c = tr.observe(obs(EXT, 30, UNSEEN))
    assert [(n.kind, n.at) for n in c.notices] == [(NoticeKind.FIRST, m(30))]


def test_normal_zone_continuous_unseen_is_only_recorded():
    """일반 구역은 오래 '볼 수 없음'이어도 사건을 열지 않고 구역 상태에만 남는다."""
    tr = tracker(AISLE)
    ch = feed(tr, AISLE, [(t, UNSEEN) for t in range(0, 125, 5)])
    ch += [tr.tick(m(t)) for t in range(0, 125, 5)]
    assert notices(ch) == [] and tr.open_events() == [] and tr.closed_events() == []
    st = tr.zone_status(AISLE.id)
    assert st.unseen_since == m(0) and st.unseen_count == 25
    tr.observe(obs(AISLE, 125, OK))
    assert tr.zone_status(AISLE.id).unseen_since is None


def test_no_photo_after_three_checks_without_touching_events():
    """마지막 사진 뒤 점검 3번이 지나면 '사진 없음'. 사건은 열리지도 닫히지도 않는다."""
    tr = tracker(AISLE)
    feed(tr, AISLE, [(0, OBJ), (5, OBJ)])
    assert tr.tick(m(19)).no_photo_started == []
    ch = tr.tick(m(20))
    assert ch.no_photo_started == [AISLE.id]
    assert tr.zone_status(AISLE.id).no_photo_since == m(20)
    assert ch.closed == [] and tr.open_events()[0].closed_at is None
    assert tr.tick(m(25)).no_photo_started == []  # 한 번만 알린다
    assert [n.at for n in tr.tick(m(30)).notices] == [m(30)]  # 사진이 없어도 시간은 흐른다
    back = tr.observe(obs(AISLE, 40, OBJ))
    assert back.no_photo_ended == [AISLE.id]
    assert tr.zone_status(AISLE.id).no_photo_since is None


def test_no_photo_for_zone_that_never_sent_a_photo():
    """사진이 한 장도 없던 구역은 시작 시각부터 센다."""
    tr = tracker(EXIT)
    assert tr.tick(m(2)).no_photo_started == []
    assert tr.tick(m(3)).no_photo_started == [EXIT.id]


def test_no_photo_does_not_count_toward_unseen_event():
    """해석: '사진 없음'은 중요 구역의 '볼 수 없음' 사건에 세지 않는다."""
    tr = tracker(EXIT)
    tr.observe(obs(EXIT, 0, UNSEEN))
    ch = [tr.tick(m(t)) for t in range(0, 30)]
    assert notices(ch) == [] and tr.open_events() == []
    c = tr.observe(obs(EXIT, 30, UNSEEN))  # 두 번째 볼 수 없음 사진. 첫 장부터 30분
    assert [n.value for n in c.notices] == [UNSEEN]


def test_explicit_no_photo_observation_changes_nothing():
    """'사진 없음' 값의 관측은 사건도 사진 수도 건드리지 않는다."""
    tr = tracker(EXIT)
    tr.observe(obs(EXIT, 0, OBJ))
    c = tr.observe(obs(EXIT, 1, Value.NO_PHOTO))
    assert c.is_empty()
    assert tr.open_events()[0].abnormal_count == 1


# ---- 사건 안의 변화, 다시 알림 ----


def test_value_change_inside_event_is_recorded_without_new_notice():
    """사건 안에서 값이 바뀌면(수량 다름 → 자리 비움) 기록만 하고 새로 알리지 않는다."""
    tr = tracker(EXT)
    rows = [(0, Value.COUNT_MISMATCH), (5, Value.COUNT_MISMATCH), (30, Value.COUNT_MISMATCH), (35, Value.EMPTY_HOME)]
    ch = feed(tr, EXT, rows)
    ns = notices(ch)
    assert [(n.kind, n.value) for n in ns] == [(NoticeKind.FIRST, Value.COUNT_MISMATCH)]
    ev = only_event(tr, EXT)
    assert ev.history == [(m(0), Value.COUNT_MISMATCH), (m(35), Value.EMPTY_HOME)]
    assert ch[3].updated and ch[3].updated[0].id == ev.id
    rep = tr.tick(m(90))
    assert [n.value for n in rep.notices] == [Value.EMPTY_HOME]  # 다시 알림은 지금 값을 싣는다


def test_renotify_for_high_zone_until_acknowledged():
    """중요 구역의 '확인 필요'는 1시간마다 다시 알리고, '확인함' 뒤에는 멈춘다. 사건은 열린 채다."""
    tr = tracker(EXIT)
    feed(tr, EXIT, [(0, OBJ), (1, OBJ)])
    eid = tr.open_events()[0].id
    assert tr.tick(m(60)).notices == []
    r1 = tr.tick(m(61)).notices
    assert [(n.kind, n.at) for n in r1] == [(NoticeKind.REPEAT, m(61))]
    assert tr.tick(m(100)).notices == []
    assert [n.at for n in tr.tick(m(121)).notices] == [m(121)]
    acked = tr.acknowledge(eid, m(130))
    assert acked.acknowledged_at == m(130) and acked.closed_at is None
    ch = [tr.tick(m(t)) for t in range(130, 400, 10)]
    assert notices(ch) == []
    assert tr.event(eid).state is EventState.NEEDS_CHECK
    assert tr.event(eid).renotified_at == [m(61), m(121)]
    assert tr.observe(obs(EXIT, 400, OK)).closed[0].state is EventState.RESOLVED


def test_renotify_once_per_tick_even_after_long_gap():
    """tick이 오래 비었어도 다시 알림은 한 번만 낸다."""
    tr = tracker(EXIT)
    feed(tr, EXIT, [(0, OBJ), (1, OBJ)])
    assert len(tr.tick(m(300)).notices) == 1


def test_normal_zone_notifies_only_once():
    """일반 구역은 한 번만 알리고 열린 목록에 둔다."""
    tr = tracker(AISLE)
    ch = feed(tr, AISLE, [(t, OBJ) for t in range(0, 35, 5)])
    ch += [tr.tick(m(t)) for t in range(30, 600, 5)]
    assert [n.kind for n in notices(ch)] == [NoticeKind.FIRST]
    assert tr.open_events()[0].state is EventState.NEEDS_CHECK


def test_acknowledge_rules():
    """알린 적 없는 사건은 '확인함'을 받지 않고, 두 번째 누름은 처음 시각을 지킨다."""
    tr = tracker(EXIT)
    tr.observe(obs(EXIT, 0, OBJ))
    eid = tr.open_events()[0].id
    with pytest.raises(ValueError):
        tr.acknowledge(eid, m(0))
    tr.observe(obs(EXIT, 1, OBJ))
    tr.acknowledge(eid, m(2))
    assert tr.acknowledge(eid, m(5)).acknowledged_at == m(2)
    with pytest.raises(KeyError):
        tr.acknowledge("nope#1", m(5))


def test_acknowledge_survives_reopen():
    """해석: '확인함'을 누른 사건이 닫혔다가 이어 붙어도 다시 알림은 멈춘 채다."""
    tr = tracker(EXIT)
    feed(tr, EXIT, [(0, OBJ), (1, OBJ)])
    eid = tr.open_events()[0].id
    tr.acknowledge(eid, m(2))
    feed(tr, EXIT, [(3, OK), (4, OBJ)])
    assert tr.event(eid).closed_at is None
    assert tr.tick(m(200)).notices == []


# ---- 여러 구역, 순서, 저장 ----


def test_two_zones_do_not_mix():
    """구역이 둘이면 서로의 사진이 사건을 열거나 닫지 않는다."""
    tr = tracker(EXIT, AISLE)
    tr.observe(obs(EXIT, 0, OBJ))
    tr.observe(obs(AISLE, 0, OK))
    c = tr.observe(obs(AISLE, 1, OBJ))
    assert c.opened[0].zone_id == AISLE.id
    c = tr.observe(obs(EXIT, 1, OBJ))
    assert [n.zone_id for n in c.notices] == [EXIT.id]
    c = tr.observe(obs(AISLE, 5, OK))
    assert [e.zone_id for e in c.closed] == [AISLE.id]
    opened = tr.open_events()
    assert [(e.zone_id, e.abnormal_count) for e in opened] == [(EXIT.id, 2)]
    assert {e.id for e in tr.open_events() + tr.closed_events()} == {"exit#1", "aisle#1"}


def test_out_of_order_or_duplicate_observation_is_ignored_and_reported():
    """같은 구역에서 마지막 관측보다 이르거나 같은 촬영 시각의 관측은 받지 않고 이유를 돌려준다."""
    tr = tracker(EXIT, AISLE)
    tr.observe(obs(EXIT, 5, OBJ))
    late = tr.observe(obs(EXIT, 3, OK))
    assert len(late.ignored) == 1 and "역순" in late.ignored[0][1]
    dup = tr.observe(obs(EXIT, 5, OBJ))
    assert len(dup.ignored) == 1 and "같은 촬영 시각" in dup.ignored[0][1]
    assert tr.open_events()[0].abnormal_count == 1
    assert tr.observe(obs(AISLE, 3, OK)).ignored == []  # 다른 구역의 순서와는 따로 본다


def test_unknown_zone_raises():
    """등록하지 않은 구역의 관측은 오류로 알린다."""
    tr = tracker(EXIT)
    with pytest.raises(KeyError):
        tr.observe(Observation(zone_id="ghost", captured_at=m(0), value=OBJ))


def test_export_and_restore_then_continue():
    """상태를 JSON으로 내보냈다가 되살린 뒤에도 그대로 이어서 동작한다."""
    tr = tracker(EXIT, AISLE)
    feed(tr, EXIT, [(0, OBJ), (1, OBJ)])
    feed(tr, AISLE, [(0, OBJ), (5, OK)])  # 잠깐으로 닫힘. 이어 붙일 후보
    tr.observe(obs(EXIT, 2, UNSEEN))
    tr.acknowledge("exit#1", m(2))
    data = json.loads(json.dumps(tr.to_dict()))
    back = EventTracker.from_dict((EXIT, AISLE), SETTINGS, data)
    assert back.to_dict() == tr.to_dict()
    # 되살린 쪽에서 이어 붙이기, 순서 확인, 다음 id가 그대로 동작한다
    assert back.observe(obs(AISLE, 10, OBJ)).reopened[0].id == "aisle#1"
    back.observe(obs(AISLE, 15, OBJ))  # 이어 붙인 뒤 두 번째 장
    assert back.observe(obs(EXIT, 1, OK)).ignored
    later = back.tick(m(200)).notices
    assert [n.event_id for n in later if n.zone_id == EXIT.id] == []  # 확인함이 남아 있다
    assert [(n.event_id, n.kind) for n in later] == [("aisle#1", NoticeKind.FIRST)]  # 이어 붙인 뒤 조건을 채움
    back.observe(obs(EXIT, 201, OK))
    assert back.observe(obs(EXIT, 210, OBJ)).opened[0].id == "exit#2"


# ---- 하루치 각본 ----

# 각 구역의 정답과 판정. 판정은 정답에 지나가는 사람, 가림, 잘못 본 정상 한 장, 사진 끊김을 섞었다.
# 값이 없는 분은 정상이다. ref: evaluation.md '사건을 어떻게 확인하는가' (합성 시간표)
DAY_END = 600  # 08:00부터 10시간


def _day_judged() -> dict[str, dict[int, Value]]:
    exit_ = {t: OBJ for t in (30, 95, 200, 300, 302)}  # 지나가는 사람. 300·302는 3분 안의 두 명
    exit_.update({t: OBJ for t in range(400, 420)})  # 상자가 비상구 앞에
    exit_.update({t: UNSEEN for t in (405, 406, 407)})  # 그 사이 지게차가 가림
    exit_.update({t: OBJ for t in range(450, 460)})  # 두 번째 상자
    exit_[451] = UNSEEN  # 두 번째 장을 판정하지 못함 → 알림이 한 번 늦다
    exit_.update({t: UNSEEN for t in range(500, 521)})  # 지게차가 21분 세워 둠
    aisle = {t: OBJ for t in range(60, 150, 5)}  # 팔레트
    aisle[100] = OK  # 한 장을 정상으로 잘못 봄
    aisle.update({t: OBJ for t in (250, 255, 260, 265)})  # 잠깐 둔 대차
    aisle[330] = OBJ  # 지나가는 사람
    ext = {t: Value.EMPTY_HOME for t in range(180, 330, 5)}  # 소화기를 가져감
    ext[240] = UNSEEN
    cart = {t: Value.COUNT_MISMATCH for t in range(60, 130, 10)}
    cart.update({t: Value.EMPTY_HOME for t in range(130, 410, 10)})
    return {"exit": exit_, "aisle": aisle, "ext": ext, "cart": cart}


DAY_MISSING = {"ext": set(range(400, 445, 5))}  # 소화기 카메라가 40분 끊김

# 정답 구간: (구역, 시작, 끝(그 분은 정상), 종류, 정답에서 알림 조건을 채운 분 또는 None)
DAY_TRUTH = [
    ("exit", 400, 420, "abnormal", 401),
    ("exit", 450, 460, "abnormal", 451),
    ("exit", 500, 521, "unseen", None),
    ("aisle", 60, 150, "abnormal", 90),
    ("aisle", 250, 270, "abnormal", None),  # 허용 시간 안에 돌아옴
    ("ext", 180, 330, "abnormal", 210),
    ("cart", 60, 410, "abnormal", 300),
]


def _run_day(restore_at: int | None = None):
    judged = _day_judged()
    tr = tracker()
    all_changes: list[Changes] = []
    for t in range(0, DAY_END + 1):
        if restore_at is not None and t == restore_at:
            tr = EventTracker.from_dict(ALL_ZONES, SETTINGS, json.loads(json.dumps(tr.to_dict())))
        for z in ALL_ZONES:
            step = int(z.check_interval.total_seconds() // 60)
            if t % step or t in DAY_MISSING.get(z.id, ()):
                continue
            all_changes.append(tr.observe(obs(z, t, judged[z.id].get(t, OK))))
        all_changes.append(tr.tick(m(t)))
    return tr, all_changes


def _day_metrics(tr: EventTracker, changes: list[Changes]) -> dict:
    events = tr.open_events() + tr.closed_events()
    end = m(DAY_END + 1)

    def overlaps(ev, z, s, e):
        return ev.zone_id == z and ev.opened_at < m(e) and (ev.closed_at or end) > m(s)

    caught, delays, split = [], {}, []
    for z, s, e, kind, cond in DAY_TRUTH:
        if kind != "abnormal":
            continue
        mine = [ev for ev in events if ev.kind is EventKind.ABNORMAL and overlaps(ev, z, s, e)]
        if len(mine) > 1:
            split.append((z, s))
        if cond is None:
            continue
        hit = [ev for ev in mine if ev.notified_at is not None and m(s) <= ev.notified_at < m(e)]
        if hit:
            caught.append((z, s))
            delays[(z, s)] = int((hit[0].notified_at - m(cond)).total_seconds() // 60)
    false_alarms = []
    for ev in events:
        if ev.notified_at is None:
            continue
        kinds = ("abnormal",) if ev.kind is EventKind.ABNORMAL else ("unseen",)
        if not any(k in kinds and overlaps(ev, z, s, e) for z, s, e, k, _ in DAY_TRUTH):
            false_alarms.append((ev.id, ev.opened_at))
    ns = [n for c in changes for n in c.notices]
    return {
        "caught": caught,
        "false_alarms": false_alarms,
        "split": split,
        "delay_min": delays,
        "first_notices": sum(n.kind is NoticeKind.FIRST for n in ns),
        "repeat_notices": sum(n.kind is NoticeKind.REPEAT for n in ns),
        "open_at_end": len(tr.open_events()),
        "no_photo": [(z, c_.no_photo_started) for c_ in changes for z in c_.no_photo_started],
    }


def test_day_scenario_matches_event_check_table():
    """하루치 각본(합성 시간표): 잡은 사건, 헛알림, 쪼개짐, 알림 지연을 센다."""
    tr, changes = _run_day()
    got = _day_metrics(tr, changes)
    assert got["caught"] == [("exit", 400), ("exit", 450), ("aisle", 60), ("ext", 180), ("cart", 60)]
    # 3분 안에 지나간 두 사람은 '잠깐' 사건에 이어 붙지만 사진 수를 다시 세므로 알림이 되지 않는다(주인, 2026-12-21)
    assert got["false_alarms"] == []
    assert got["split"] == []  # 팔레트 사이의 잘못 본 정상 한 장은 이어 붙여 쪼개지지 않았다
    # 두 번째 상자는 두 번째 장을 판정하지 못해 점검 한 번(1분) 늦었다
    assert got["delay_min"] == {("exit", 400): 0, ("exit", 450): 1, ("aisle", 60): 0, ("ext", 180): 0, ("cart", 60): 0}
    # 첫 알림: 비상구 3(볼 수 없음 1 포함), 통로 1, 소화기 1, 대차 1. 다시 알림: 소화기 1
    assert got["first_notices"] == 6
    assert got["repeat_notices"] == 1
    assert got["open_at_end"] == 0  # 입력 없이 모두 닫혔다
    assert [z for z, _ in got["no_photo"]] == ["ext"]

    cart = [e for e in tr.closed_events() if e.zone_id == "cart"]
    assert len(cart) == 1
    assert [v for _, v in cart[0].history] == [Value.COUNT_MISMATCH, Value.EMPTY_HOME]
    assert cart[0].notified_at == m(300) and cart[0].closed_at == m(410)
    unseen = [e for e in tr.closed_events() if e.kind is EventKind.UNSEEN]
    assert [(e.zone_id, e.opened_at, e.notified_at, e.closed_at) for e in unseen] == [("exit", m(500), m(510), m(521))]


def test_day_scenario_same_after_restore_midway():
    """하루 중간에 상태를 저장했다가 되살려도 끝 결과가 같다."""
    tr_a, ch_a = _run_day()
    tr_b, ch_b = _run_day(restore_at=303)
    assert tr_b.to_dict() == tr_a.to_dict()
    assert [n for c in ch_b for n in c.notices] == [n for c in ch_a for n in c.notices]
