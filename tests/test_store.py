"""저장 부품 시험. 예시 자료는 모두 가짜 값이다."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import pytest

from zonecheck.core.types import (
    Event,
    EventKind,
    EventState,
    Expected,
    Importance,
    Notice,
    NoticeKind,
    Observation,
    UnseenReason,
    Value,
    Zone,
    ZoneKind,
)
from zonecheck.service.store import (
    EVIDENCE_CLOSED,
    EVIDENCE_NOTIFIED,
    EVIDENCE_OPENED,
    FEEDBACK_ACKNOWLEDGED,
    FEEDBACK_FALSE_ALARM,
    SqlStore,
    Store,
)

KST = timezone(timedelta(hours=9))
T0 = datetime(2026, 12, 21, 9, 0, tzinfo=KST)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


@pytest.fixture
def store():
    s = SqlStore("sqlite://")
    s.save_camera("cam-1", "가짜 카메라")
    yield s
    s.close()


@pytest.fixture
def db_url(tmp_path):
    return f"sqlite:///{(tmp_path / 'sub' / 'test.db').as_posix()}"


def make_zone(zid="z-aisle", **kw) -> Zone:
    base = dict(
        id=zid,
        name="통로 A",
        kind=ZoneKind.KEEP_CLEAR,
        importance=Importance.NORMAL,
        polygon=((10.5, 20.0), (200.0, 20.0), (200.0, 150.25), (10.5, 150.25)),
        check_interval=timedelta(minutes=5),
        grace=timedelta(minutes=30),
    )
    base.update(kw)
    return Zone(**base)


def make_event(eid="ev-1", **kw) -> Event:
    base = dict(
        id=eid,
        zone_id="z-aisle",
        kind=EventKind.ABNORMAL,
        state=EventState.WATCHING,
        opened_at=at(0),
        last_seen_at=at(5),
        abnormal_count=2,
        history=[(at(0), Value.OBJECT_PRESENT), (at(5), Value.EMPTY_HOME)],
    )
    base.update(kw)
    return Event(**base)


def test_sqlstore_meets_protocol(store):
    assert isinstance(store, Store)


# ---------------------------------------------------------------- 시각


def test_mixed_timezone_roundtrip(store):
    naive = datetime(2026, 12, 21, 9, 0, 0, 123456)
    aware = datetime(2026, 12, 21, 9, 0, 1, 654321, tzinfo=KST)
    utc = datetime(2026, 12, 21, 0, 0, 2, tzinfo=timezone.utc)
    store.add_observations(
        [Observation("z", t, Value.NORMAL) for t in (naive, aware, utc)]
    )
    got = [o.captured_at for o in store.list_observations("z")]
    # UTC로 견주면 aware(00:00:01) < utc(00:00:02) < naive(09:00, UTC로 본다)
    assert got == [aware, utc, naive]
    assert [t.utcoffset() for t in got] == [timedelta(hours=9), timedelta(0), None]


# ---------------------------------------------------------------- 카메라와 구역


def test_camera_roundtrip(store):
    store.save_camera("cam-2", "둘째")
    store.save_camera("cam-2", "둘째 고침")
    cams = store.list_cameras()
    assert [(c.id, c.name) for c in cams] == [("cam-1", "가짜 카메라"), ("cam-2", "둘째 고침")]
    assert store.get_camera("none") is None


def test_zone_roundtrip_update_delete(store):
    z1 = make_zone()
    z2 = make_zone(
        "z-cart",
        name="대차 자리",
        kind=ZoneKind.HOME,
        importance=Importance.HIGH,
        grace=timedelta(hours=4, microseconds=500),
        expected=Expected("cart", 1, 2),
    )
    store.save_zone("cam-1", z1)
    store.save_zone("cam-1", z2)
    assert store.list_zones("cam-1") == [z1, z2]
    assert store.get_zone("z-cart") == z2
    assert store.zone_camera("z-cart") == "cam-1"
    assert isinstance(store.get_zone("z-aisle").polygon, tuple)

    z1b = make_zone(name="통로 A 고침", grace=timedelta(0), expected=Expected("box"))
    store.save_zone("cam-1", z1b)
    assert store.list_zones() == [z1b, z2]  # 고쳐도 등록 순서는 그대로

    assert store.delete_zone("z-aisle") is True
    assert store.delete_zone("z-aisle") is False
    assert store.list_zones() == [z2]
    assert store.list_zones("cam-9") == []


def test_zone_needs_camera(store):
    with pytest.raises(KeyError):
        store.save_zone("cam-9", make_zone())


# ---------------------------------------------------------------- 기준 사진


def test_baseline_keeps_old_and_reverts(store):
    assert store.current_baseline("cam-1") is None
    b1 = store.add_baseline("cam-1", "photos/base/1.jpg", at(0), "처음")
    assert store.current_baseline("cam-1") == b1 and b1.active
    b2 = store.add_baseline("cam-1", "photos/base/2.jpg", at(60), "상자 있음")
    assert store.current_baseline("cam-1").id == b2.id

    listed = store.list_baselines("cam-1")
    assert [b.id for b in listed] == [b2.id, b1.id]  # 최근 것부터, 이전 것도 남는다
    assert [b.active for b in listed] == [True, False]
    assert listed[1].path == "photos/base/1.jpg" and listed[1].memo == "처음"
    assert listed[1].registered_at == at(0)

    back = store.activate_baseline(b1.id)
    assert back.active and store.current_baseline("cam-1").id == b1.id
    assert store.get_camera("cam-1").baseline_id == b1.id
    assert len(store.list_baselines("cam-1")) == 2

    with pytest.raises(KeyError):
        store.activate_baseline(999)
    with pytest.raises(KeyError):
        store.add_baseline("cam-9", "x.jpg", at(0))


# ---------------------------------------------------------------- 중복 사진


def test_duplicate_photo(store):
    assert store.photo_seen("cam-1", at(0), "h1") is False
    assert store.mark_photo_seen("cam-1", at(0), "h1") is True
    assert store.photo_seen("cam-1", at(0), "h1") is True
    assert store.mark_photo_seen("cam-1", at(0), "h1") is False
    # 같은 순간을 다른 시간대로 적어도 같은 사진이다
    assert store.photo_seen("cam-1", at(0).astimezone(timezone.utc), "h1") is True
    # 하나라도 다르면 다른 사진이다
    assert store.photo_seen("cam-1", at(0), "h2") is False
    assert store.photo_seen("cam-1", at(1), "h1") is False
    assert store.photo_seen("cam-2", at(0), "h1") is False
    assert store.mark_photo_seen("cam-1", at(0), "h2") is True


# ---------------------------------------------------------------- 관측


def test_observation_roundtrip_and_period(store):
    obs = [
        Observation("z-aisle", at(0), Value.NORMAL, judge="diff-v1"),
        Observation(
            "z-aisle",
            at(5),
            Value.UNSEEN,
            reason=UnseenReason.OCCLUDED,
            confidence=0.42,
            judge="diff-v1",
            evidence={"bbox": [1, 2, 3, 4], "note": "가짜", "nested": {"a": None}},
        ),
        Observation("z-aisle", at(10), Value.OBJECT_PRESENT, confidence=0.9),
        Observation("z-cart", at(5), Value.EMPTY_HOME),
    ]
    assert store.add_observations(obs) == 4
    assert store.add_observations([]) == 0
    assert store.list_observations("z-aisle") == obs[:3]
    assert store.list_observations() == [obs[0], obs[1], obs[3], obs[2]]
    # [start, end): 시작은 넣고 끝은 뺀다
    assert store.list_observations("z-aisle", start=at(5), end=at(10)) == [obs[1]]
    assert store.list_observations("z-aisle", start=at(5)) == obs[1:3]
    assert store.list_observations("z-aisle", end=at(5)) == [obs[0]]
    # 경계를 다른 시간대로 줘도 같은 순간이면 결과가 같다
    assert store.list_observations(
        "z-aisle", start=at(5).astimezone(timezone.utc), end=at(10).astimezone(timezone.utc)
    ) == [obs[1]]


# ---------------------------------------------------------------- 사건


def test_event_roundtrip(store):
    ev = make_event(
        state=EventState.NEEDS_CHECK,
        notified_at=at(30),
        renotified_at=[at(90), at(150)],
        acknowledged_at=at(160),
        related=["ev-0", "ev-9"],
    )
    store.upsert_event(ev)
    got = store.get_event("ev-1")
    assert got == ev
    assert isinstance(got.history[0], tuple) and got.history[1][1] is Value.EMPTY_HOME
    assert store.get_event("none") is None


def test_event_upsert_leaves_open_list(store):
    ev = make_event()
    store.upsert_event(ev)
    store.upsert_event(make_event("ev-2", zone_id="z-cart", opened_at=at(3)))
    assert [e.id for e in store.list_events(open_only=True)] == ["ev-1", "ev-2"]

    ev.state = EventState.NEEDS_CHECK
    ev.notified_at = at(30)
    store.upsert_event(ev)
    assert store.get_event("ev-1").state is EventState.NEEDS_CHECK
    assert [e.id for e in store.list_events(open_only=True)] == ["ev-1", "ev-2"]

    ev.state = EventState.RESOLVED
    ev.closed_at = at(40)
    ev.history.append((at(40), Value.NORMAL))
    store.upsert_event(ev)
    assert [e.id for e in store.list_events(open_only=True)] == ["ev-2"]
    assert store.get_event("ev-1") == ev
    assert len(store.list_events()) == 2
    assert [e.id for e in store.list_events(zone_id="z-cart")] == ["ev-2"]
    assert store.list_events(zone_id="z-aisle", open_only=True) == []


def test_event_period_boundaries(store):
    # ev-1: [0, 40) 닫힘, ev-2: [50, 열림)
    store.upsert_event(make_event("ev-1", state=EventState.BRIEF, closed_at=at(40)))
    store.upsert_event(make_event("ev-2", opened_at=at(50), last_seen_at=at(55)))

    def ids(start, end):
        return [e.id for e in store.list_events(start=start, end=end)]

    assert ids(at(0), at(1)) == ["ev-1"]  # 열린 순간 포함
    assert ids(at(-10), at(0)) == []  # end는 빼므로 열린 순간이 end면 안 겹친다
    assert ids(at(39), at(45)) == ["ev-1"]
    assert ids(at(40), at(50)) == []  # 닫힌 순간부터는 안 겹친다
    assert ids(at(40), at(51)) == ["ev-2"]
    assert ids(at(1000), None) == ["ev-2"]  # 닫히지 않은 사건은 끝이 열려 있다
    assert ids(None, None) == ["ev-1", "ev-2"]


# ---------------------------------------------------------------- 알림


def test_notices_recent_first_and_seen(store):
    n1 = Notice("ev-1", "z-aisle", at(30), NoticeKind.FIRST, Value.OBJECT_PRESENT)
    n2 = Notice("ev-1", "z-aisle", at(90), NoticeKind.REPEAT, Value.OBJECT_PRESENT)
    n3 = Notice("ev-2", "z-cart", at(60), NoticeKind.FIRST, Value.EMPTY_HOME)
    ids = [store.add_notice(n) for n in (n1, n2, n3)]
    got = store.list_notices()
    assert [r.notice for r in got] == [n2, n3, n1]
    assert not any(r.seen for r in got)
    assert [r.notice for r in store.list_notices(limit=2)] == [n2, n3]
    assert store.count_unseen_notices() == 3

    assert store.mark_notices_seen([ids[1]]) == 1
    assert store.mark_notices_seen([ids[1]]) == 0
    assert store.mark_notices_seen([]) == 0
    assert [r.notice for r in store.list_notices(unseen_only=True)] == [n3, n1]
    assert store.count_unseen_notices() == 2
    assert store.mark_notices_seen() == 2
    assert store.count_unseen_notices() == 0
    assert all(r.seen for r in store.list_notices())


# ---------------------------------------------------------------- 사건 규칙의 내부 상태


def test_rule_state(store):
    assert store.load_rule_state() is None
    state = {"zones": {"z-aisle": {"open": "ev-1", "count": 2}}, "last": "2026-12-21T09:00:00+09:00"}
    store.save_rule_state(state)
    assert store.load_rule_state() == state
    store.save_rule_state({"zones": {}})
    assert store.load_rule_state() == {"zones": {}}
    store.save_rule_state({"x": 1}, name="other")
    assert store.load_rule_state("other") == {"x": 1}
    assert store.load_rule_state() == {"zones": {}}
    with pytest.raises(TypeError):
        store.save_rule_state({"bad": object()})
    assert store.load_rule_state() == {"zones": {}}  # 실패한 저장은 되돌려진다


# ---------------------------------------------------------------- 증거 사진


def test_evidence_and_purge(store):
    old = datetime(2026, 11, 1, 9, 0, tzinfo=KST)
    e1 = store.add_evidence("ev-1", EVIDENCE_OPENED, "evidence/ev-1/open.jpg", old)
    store.add_evidence("ev-1", EVIDENCE_NOTIFIED, "evidence/ev-1/notify.jpg", old + timedelta(days=1))
    store.add_evidence("ev-1", EVIDENCE_CLOSED, "evidence/ev-1/close.jpg", at(0))
    got = store.list_evidence("ev-1")
    assert [r.kind for r in got] == [EVIDENCE_OPENED, EVIDENCE_NOTIFIED, EVIDENCE_CLOSED]
    assert got[0].id == e1 and got[0].captured_at == old and got[0].path == "evidence/ev-1/open.jpg"

    cutoff = old + timedelta(days=1)  # 이 순간보다 이른 것만 지운다
    assert store.purge_evidence(cutoff) == ["evidence/ev-1/open.jpg"]
    assert [r.kind for r in store.list_evidence("ev-1")] == [EVIDENCE_NOTIFIED, EVIDENCE_CLOSED]
    assert store.purge_evidence(cutoff) == []
    assert store.purge_evidence(at(0) - timedelta(days=30) + timedelta(days=60)) == [
        "evidence/ev-1/notify.jpg",
        "evidence/ev-1/close.jpg",
    ]
    assert store.list_evidence("ev-1") == []


# ---------------------------------------------------------------- 담당자의 입력


def test_feedback(store):
    f1 = store.add_feedback("ev-1", FEEDBACK_ACKNOWLEDGED, at(35))
    store.add_feedback("ev-1", FEEDBACK_FALSE_ALARM, at(36), "그림자였음(가짜 메모)")
    store.add_feedback("ev-2", "occlusion_only", at(10))
    got = store.list_feedback("ev-1")
    assert [(r.kind, r.at, r.memo) for r in got] == [
        (FEEDBACK_ACKNOWLEDGED, at(35), ""),
        (FEEDBACK_FALSE_ALARM, at(36), "그림자였음(가짜 메모)"),
    ]
    assert got[0].id == f1
    assert [r.event_id for r in store.list_feedback()] == ["ev-2", "ev-1", "ev-1"]
    assert [r.event_id for r in store.list_feedback(kind="occlusion_only")] == ["ev-2"]


# ---------------------------------------------------------------- 파일과 스레드


def test_persists_after_reopen(db_url):
    s = SqlStore(db_url)
    s.save_camera("cam-1", "가짜 카메라")
    z = make_zone()
    s.save_zone("cam-1", z)
    b = s.add_baseline("cam-1", "photos/base/1.jpg", at(0))
    s.mark_photo_seen("cam-1", at(0), "h1")
    o = Observation("z-aisle", at(0), Value.OBJECT_PRESENT, evidence={"k": 1})
    s.add_observations([o])
    ev = make_event(notified_at=at(30))
    s.upsert_event(ev)
    n = Notice("ev-1", "z-aisle", at(30), NoticeKind.FIRST, Value.OBJECT_PRESENT)
    s.add_notice(n)
    s.save_rule_state({"a": [1, 2]})
    s.add_evidence("ev-1", EVIDENCE_OPENED, "evidence/1.jpg", at(0))
    s.add_feedback("ev-1", FEEDBACK_ACKNOWLEDGED, at(35))
    s.close()

    s2 = SqlStore(db_url)
    assert s2.list_zones("cam-1") == [z]
    assert s2.current_baseline("cam-1") == b
    assert s2.photo_seen("cam-1", at(0), "h1")
    assert s2.list_observations() == [o]
    assert s2.get_event("ev-1") == ev
    assert [r.notice for r in s2.list_notices()] == [n]
    assert s2.load_rule_state() == {"a": [1, 2]}
    assert [r.path for r in s2.list_evidence("ev-1")] == ["evidence/1.jpg"]
    assert [r.kind for r in s2.list_feedback()] == [FEEDBACK_ACKNOWLEDGED]
    s2.close()


@pytest.mark.parametrize("use_file", [True, False])
def test_two_threads_write(use_file, db_url):
    s = SqlStore(db_url if use_file else "sqlite://")
    n = 150
    errors: list[BaseException] = []
    claimed: dict[str, int] = {"a": 0, "b": 0}
    barrier = threading.Barrier(2)

    def work(name: str) -> None:
        try:
            barrier.wait()
            for i in range(n):
                s.add_observations([Observation(f"z-{name}", at(i), Value.NORMAL)])
                s.add_notice(Notice(f"ev-{name}", f"z-{name}", at(i), NoticeKind.FIRST, Value.EMPTY_HOME))
                s.upsert_event(make_event(f"ev-{name}", zone_id=f"z-{name}", abnormal_count=i))
                # 두 스레드가 같은 사진을 차지하려 한다. 한쪽만 이겨야 한다
                if s.mark_photo_seen("cam-1", at(i), "same"):
                    claimed[name] += 1
                s.list_events(open_only=True)
        except BaseException as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=work, args=(k,)) for k in ("a", "b")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert len(s.list_observations("z-a")) == n and len(s.list_observations("z-b")) == n
    assert len(s.list_notices(limit=10_000)) == 2 * n
    assert s.get_event("ev-a").abnormal_count == n - 1
    assert claimed["a"] + claimed["b"] == n
    s.close()
