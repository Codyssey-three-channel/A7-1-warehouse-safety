"""사건 규칙. (촬영 시각, 구역, 값)의 줄을 받아 사건과 알림을 만든다.

사진을 읽지 않고, 시스템 시계도 읽지 않는다. '지금'은 tick에 밖에서 넣어 준다. ref: D-10
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable

from zonecheck.core.config import EventSettings
from zonecheck.core.types import (
    Event,
    EventKind,
    EventState,
    Importance,
    Notice,
    NoticeKind,
    Observation,
    Value,
    Zone,
    is_abnormal,
)

STATE_VERSION = 1  # 내보낸 상태의 모양이 바뀌면 올린다


@dataclass
class Changes:
    """observe·tick 한 번으로 생긴 변화. 사건은 호출이 끝난 때의 사본이다."""

    opened: list[Event] = field(default_factory=list)  # 새로 열린 사건
    reopened: list[Event] = field(default_factory=list)  # 닫혔다가 이어 붙은 사건
    needs_check: list[Event] = field(default_factory=list)  # 이번에 '확인 필요'가 된 사건
    closed: list[Event] = field(default_factory=list)  # 닫힌 사건
    updated: list[Event] = field(default_factory=list)  # 그 밖에 기록만 바뀐 사건(사진 수, 값, 다시 알림)
    notices: list[Notice] = field(default_factory=list)
    no_photo_started: list[str] = field(default_factory=list)  # 이번에 '사진 없음'이 된 구역
    no_photo_ended: list[str] = field(default_factory=list)  # 사진이 다시 들어온 구역
    ignored: list[tuple[Observation, str]] = field(default_factory=list)  # 받지 않은 관측과 이유

    def touched(self) -> list[Event]:
        """바뀐 사건을 id마다 하나씩. 저장할 때 쓴다."""
        seen: dict[str, Event] = {}
        for group in (self.opened, self.reopened, self.needs_check, self.closed, self.updated):
            for ev in group:
                seen.setdefault(ev.id, ev)
        return list(seen.values())

    def is_empty(self) -> bool:
        return not (self.touched() or self.notices or self.no_photo_started or self.no_photo_ended or self.ignored)


@dataclass(frozen=True)
class ZoneStatus:
    """구역 하나의 지금 모습. 일반 구역의 '볼 수 없음'은 사건 없이 여기에만 남는다."""

    zone_id: str
    last_photo_at: datetime | None
    no_photo_since: datetime | None  # '사진 없음'이 된 때. 아니면 None
    unseen_since: datetime | None  # 이어지는 '볼 수 없음'의 첫 사진. 아니면 None
    unseen_count: int
    open_event_ids: tuple[str, ...]


@dataclass
class _ZoneState:
    seq: int = 0  # 사건 일련번호
    last_at: datetime | None = None  # 받아들인 마지막 관측의 촬영 시각(순서 확인용)
    last_photo_at: datetime | None = None  # 마지막으로 들어온 사진(볼 수 없음 포함)
    watch_from: datetime | None = None  # 사진이 한 장도 없을 때 '사진 없음'을 세는 기준
    no_photo_since: datetime | None = None
    unseen_since: datetime | None = None
    unseen_last_at: datetime | None = None
    unseen_count: int = 0
    open_ids: dict[str, str] = field(default_factory=dict)  # 사건 종류 -> 열린 사건 id
    last_closed_ids: dict[str, str] = field(default_factory=dict)  # 사건 종류 -> 마지막으로 닫힌 사건 id


class _Recorder:
    """호출 한 번 동안 바뀐 것을 모았다가 Changes로 만든다."""

    def __init__(self) -> None:
        self.ids: dict[str, list[str]] = {k: [] for k in ("opened", "reopened", "needs_check", "closed", "updated")}
        self.notices: list[Notice] = []
        self.no_photo_started: list[str] = []
        self.no_photo_ended: list[str] = []
        self.ignored: list[tuple[Observation, str]] = []

    def mark(self, group: str, event_id: str) -> None:
        if event_id not in self.ids[group]:
            self.ids[group].append(event_id)

    def build(self, events: dict[str, Event]) -> Changes:
        special = {i for g in ("opened", "reopened", "needs_check", "closed") for i in self.ids[g]}
        pick = lambda ids: [copy.deepcopy(events[i]) for i in ids]  # noqa: E731
        return Changes(
            opened=pick(self.ids["opened"]),
            reopened=pick(self.ids["reopened"]),
            needs_check=pick(self.ids["needs_check"]),
            closed=pick(self.ids["closed"]),
            updated=pick([i for i in self.ids["updated"] if i not in special]),
            notices=list(self.notices),
            no_photo_started=list(self.no_photo_started),
            no_photo_ended=list(self.no_photo_ended),
            ignored=list(self.ignored),
        )


class EventTracker:
    """구역 여러 개의 관측을 시간순으로 받아 사건을 연다·닫는다·알린다. ref: D-10"""

    def __init__(
        self,
        zones: Iterable[Zone],
        settings: EventSettings | None = None,
        started_at: datetime | None = None,
    ) -> None:
        self.settings = settings or EventSettings()
        self._zones: dict[str, Zone] = {}
        for z in zones:
            if z.id in self._zones:
                raise ValueError(f"구역 id가 겹친다: {z.id}")
            self._zones[z.id] = z
        self._state = {zid: _ZoneState(watch_from=started_at) for zid in self._zones}
        self._events: dict[str, Event] = {}

    # ---- 입력 ----

    def observe(self, obs: Observation) -> Changes:
        """관측 하나를 넣는다. 같은 구역에서 마지막 관측보다 이르거나 같은 시각이면 받지 않는다."""
        zone = self._zone(obs.zone_id)
        st = self._state[zone.id]
        rec = _Recorder()
        t = obs.captured_at
        if st.last_at is not None and t <= st.last_at:
            why = "같은 촬영 시각" if t == st.last_at else "시간 역순"
            rec.ignored.append((obs, f"{why}: 이 구역의 마지막 관측은 {st.last_at.isoformat()}"))
            return rec.build(self._events)
        st.last_at = t
        if obs.value is Value.NO_PHOTO:
            # 사진이 들어오지 않았다는 알림. 사건도 사진 수도 건드리지 않는다. ref: D-10의 결정 4번
            return rec.build(self._events)

        st.last_photo_at = t
        if st.no_photo_since is not None:
            st.no_photo_since = None
            rec.no_photo_ended.append(zone.id)

        if obs.value is Value.UNSEEN:
            self._on_unseen(zone, st, t, rec)
        else:
            self._end_unseen_run(st, t, rec)
            if is_abnormal(obs.value):
                self._on_abnormal(zone, st, t, obs.value, rec)
            else:
                self._on_normal(st, t, rec)
        return rec.build(self._events)

    def tick(self, now: datetime) -> Changes:
        """사진 없이 시간이 흘러 생기는 일: 시간이 차서 내는 첫 알림, 다시 알림, '사진 없음'. ref: D-10의 결정 7번"""
        rec = _Recorder()
        s = self.settings
        for zone in self._zones.values():
            st = self._state[zone.id]
            # 사진 없음: 마지막 사진 뒤 점검 n번이 지났다
            if st.watch_from is None and st.last_photo_at is None:
                st.watch_from = now
            ref = st.last_photo_at or st.watch_from
            due = ref + zone.check_interval * s.no_photo_after_checks
            if st.no_photo_since is None and now >= due:
                st.no_photo_since = due
                rec.no_photo_started.append(zone.id)
            # 허용 시간이 지나 알림 조건을 채운 사건
            ev = self._open(st, EventKind.ABNORMAL)
            if ev is not None:
                self._maybe_notify(zone, ev, now, rec)
            # 다시 알림: 중요 구역의 '확인 필요'만, '확인함' 전까지
            if zone.importance is not Importance.HIGH:
                continue
            for kind in (EventKind.ABNORMAL, EventKind.UNSEEN):
                ev = self._open(st, kind)
                if ev is None or ev.state is not EventState.NEEDS_CHECK or ev.acknowledged_at is not None:
                    continue
                last = ev.renotified_at[-1] if ev.renotified_at else ev.notified_at
                if last is not None and now > last and now - last >= s.renotify_every:
                    ev.renotified_at.append(now)
                    rec.notices.append(Notice(ev.id, zone.id, now, NoticeKind.REPEAT, _current_value(ev)))
                    rec.mark("updated", ev.id)
        return rec.build(self._events)

    def acknowledge(self, event_id: str, at: datetime) -> Event:
        """관리자의 '확인함'. 다시 알림만 멈추고 사건은 닫지 않는다. ref: D-10의 결정 6번

        알린 적 없는 사건은 받지 않는다. 이미 닫힌 사건은 누른 때만 적는다. 두 번째 누름은 무시한다.
        """
        ev = self._events[event_id]
        if ev.notified_at is None:
            raise ValueError(f"알린 적 없는 사건이다: {event_id}")
        if ev.acknowledged_at is None:
            ev.acknowledged_at = at
        return copy.deepcopy(ev)

    # ---- 조회 ----

    def event(self, event_id: str) -> Event:
        return copy.deepcopy(self._events[event_id])

    def open_events(self) -> list[Event]:
        return [copy.deepcopy(e) for e in self._events.values() if e.closed_at is None]

    def closed_events(self) -> list[Event]:
        return [copy.deepcopy(e) for e in self._events.values() if e.closed_at is not None]

    def zone_status(self, zone_id: str) -> ZoneStatus:
        self._zone(zone_id)
        st = self._state[zone_id]
        return ZoneStatus(
            zone_id=zone_id,
            last_photo_at=st.last_photo_at,
            no_photo_since=st.no_photo_since,
            unseen_since=st.unseen_since,
            unseen_count=st.unseen_count,
            open_event_ids=tuple(st.open_ids.values()),
        )

    # ---- 저장과 되살리기 ----

    def to_dict(self) -> dict[str, Any]:
        """사건 목록과 구역별 보조 상태를 JSON으로 옮길 수 있는 dict로 내보낸다. 구역과 설정은 담지 않는다."""
        return {
            "version": STATE_VERSION,
            "events": [_event_to_dict(e) for e in self._events.values()],
            "zones": {zid: _zone_state_to_dict(st) for zid, st in self._state.items()},
        }

    @classmethod
    def from_dict(
        cls, zones: Iterable[Zone], settings: EventSettings | None, data: dict[str, Any]
    ) -> EventTracker:
        """to_dict로 내보낸 상태를 되살린다. 저장 뒤에 새로 등록한 구역은 빈 상태로 시작한다."""
        if data.get("version") != STATE_VERSION:
            raise ValueError(f"상태의 판이 다르다: {data.get('version')}")
        tracker = cls(zones, settings)
        for raw in data["events"]:
            ev = _event_from_dict(raw)
            tracker._events[ev.id] = ev
        for zid, raw in data["zones"].items():
            if zid in tracker._state:  # 지운 구역의 보조 상태는 버린다. 사건 기록은 남는다
                tracker._state[zid] = _zone_state_from_dict(raw)
        return tracker

    # ---- 내부 ----

    def _zone(self, zone_id: str) -> Zone:
        try:
            return self._zones[zone_id]
        except KeyError:
            raise KeyError(f"등록하지 않은 구역이다: {zone_id}") from None

    def _open(self, st: _ZoneState, kind: EventKind) -> Event | None:
        eid = st.open_ids.get(kind.value)
        return self._events[eid] if eid else None

    def _new_event(self, zone: Zone, st: _ZoneState, kind: EventKind, opened_at: datetime, value: Value) -> Event:
        st.seq += 1
        ev = Event(
            id=f"{zone.id}#{st.seq}",
            zone_id=zone.id,
            kind=kind,
            state=EventState.WATCHING,
            opened_at=opened_at,
            last_seen_at=opened_at,
            history=[(opened_at, value)],
        )
        self._events[ev.id] = ev
        st.open_ids[kind.value] = ev.id
        return ev

    def _try_merge(self, zone: Zone, st: _ZoneState, kind: EventKind, t: datetime, rec: _Recorder) -> Event | None:
        """닫힌 뒤 점검 n번 안이면 마지막 사건을 다시 연다. 상태는 닫히기 전으로 돌린다. ref: D-10의 결정 3번"""
        eid = st.last_closed_ids.get(kind.value)
        if not eid:
            return None
        ev = self._events[eid]
        if ev.closed_at is None or t - ev.closed_at > zone.check_interval * self.settings.merge_within_checks:
            return None
        if kind is EventKind.ABNORMAL:
            ev.history.append((ev.closed_at, Value.NORMAL))  # 닫혔던 틈을 기록에 남긴다
        ev.closed_at = None
        ev.state = EventState.NEEDS_CHECK if ev.notified_at is not None else EventState.WATCHING
        if ev.notified_at is None:
            # 알리기 전에 '잠깐'으로 닫혔던 사건은 정상 아닌 사진 수를 처음부터 다시 센다. 시간은 처음 열린 때부터 그대로다
            # (3분 사이에 통로를 두 번 지나간 지게차가 알림이 되지 않게 한다). ref: D-10의 결정 3번
            ev.abnormal_count = 0
        st.open_ids[kind.value] = eid
        del st.last_closed_ids[kind.value]
        rec.mark("reopened", eid)
        return ev

    def _close(self, st: _ZoneState, ev: Event, t: datetime, rec: _Recorder) -> None:
        ev.closed_at = t
        ev.state = EventState.RESOLVED if ev.state is EventState.NEEDS_CHECK else EventState.BRIEF
        del st.open_ids[ev.kind.value]
        st.last_closed_ids[ev.kind.value] = ev.id
        rec.mark("closed", ev.id)

    def _maybe_notify(self, zone: Zone, ev: Event, now: datetime, rec: _Recorder) -> None:
        """알림 조건: 정상 아닌 사진 수와 허용 시간을 둘 다 채운다. ref: D-10의 결정 2번"""
        if ev.state is not EventState.WATCHING:
            return
        if ev.abnormal_count < self.settings.min_abnormal_photos or now - ev.opened_at < zone.grace:
            return
        self._notify_first(ev, now, rec)

    def _notify_first(self, ev: Event, now: datetime, rec: _Recorder) -> None:
        ev.state = EventState.NEEDS_CHECK
        ev.notified_at = now
        rec.notices.append(Notice(ev.id, ev.zone_id, now, NoticeKind.FIRST, _current_value(ev)))
        rec.mark("needs_check", ev.id)

    def _on_abnormal(self, zone: Zone, st: _ZoneState, t: datetime, value: Value, rec: _Recorder) -> None:
        ev = self._open(st, EventKind.ABNORMAL) or self._try_merge(zone, st, EventKind.ABNORMAL, t, rec)
        if ev is None:
            ev = self._new_event(zone, st, EventKind.ABNORMAL, t, value)
            rec.mark("opened", ev.id)
        else:
            if ev.history[-1][1] is not value:  # 사건 안에서 값이 바뀌면 적기만 한다. ref: D-10의 결정 5번
                ev.history.append((t, value))
            rec.mark("updated", ev.id)
        ev.abnormal_count += 1
        ev.last_seen_at = t
        self._maybe_notify(zone, ev, t, rec)

    def _on_normal(self, st: _ZoneState, t: datetime, rec: _Recorder) -> None:
        ev = self._open(st, EventKind.ABNORMAL)
        if ev is not None:
            self._close(st, ev, t, rec)

    def _on_unseen(self, zone: Zone, st: _ZoneState, t: datetime, rec: _Recorder) -> None:
        """'볼 수 없음' 사진. 정상 아님 사건은 건드리지 않는다. 중요 구역만 따로 사건을 연다. ref: D-10의 결정 4번"""
        if st.unseen_since is None:
            st.unseen_since, st.unseen_count = t, 0
        st.unseen_count += 1
        st.unseen_last_at = t
        if zone.importance is not Importance.HIGH:
            return  # 일반 구역은 구역 상태에 기록만 한다
        ev = self._open(st, EventKind.UNSEEN) or self._try_merge(zone, st, EventKind.UNSEEN, t, rec)
        if ev is not None:
            ev.last_seen_at = t
            rec.mark("updated", ev.id)
            return
        wait = max(zone.grace, self.settings.unseen_notice_floor)
        if st.unseen_count >= self.settings.min_abnormal_photos and t - st.unseen_since >= wait:
            ev = self._new_event(zone, st, EventKind.UNSEEN, st.unseen_since, Value.UNSEEN)
            ev.last_seen_at = t
            rec.mark("opened", ev.id)
            self._notify_first(ev, t, rec)

    def _end_unseen_run(self, st: _ZoneState, t: datetime, rec: _Recorder) -> None:
        """판정한 사진이 들어오면 '볼 수 없음'이 끝난다."""
        st.unseen_since, st.unseen_last_at, st.unseen_count = None, None, 0
        ev = self._open(st, EventKind.UNSEEN)
        if ev is not None:
            self._close(st, ev, t, rec)


def _current_value(ev: Event) -> Value:
    """사건의 지금 값: 기록에서 마지막으로 정상 아닌 값."""
    for _, v in reversed(ev.history):
        if v is not Value.NORMAL:
            return v
    return ev.history[-1][1]


# ---- dict 변환 ----


def _dt(x: datetime | None) -> str | None:
    return x.isoformat() if x is not None else None


def _pdt(x: str | None) -> datetime | None:
    return datetime.fromisoformat(x) if x is not None else None


def _event_to_dict(e: Event) -> dict[str, Any]:
    return {
        "id": e.id,
        "zone_id": e.zone_id,
        "kind": e.kind.value,
        "state": e.state.value,
        "opened_at": _dt(e.opened_at),
        "last_seen_at": _dt(e.last_seen_at),
        "abnormal_count": e.abnormal_count,
        "history": [[_dt(t), v.value] for t, v in e.history],
        "notified_at": _dt(e.notified_at),
        "renotified_at": [_dt(t) for t in e.renotified_at],
        "acknowledged_at": _dt(e.acknowledged_at),
        "closed_at": _dt(e.closed_at),
        "related": list(e.related),
    }


def _event_from_dict(d: dict[str, Any]) -> Event:
    return Event(
        id=d["id"],
        zone_id=d["zone_id"],
        kind=EventKind(d["kind"]),
        state=EventState(d["state"]),
        opened_at=_pdt(d["opened_at"]),
        last_seen_at=_pdt(d["last_seen_at"]),
        abnormal_count=d["abnormal_count"],
        history=[(_pdt(t), Value(v)) for t, v in d["history"]],
        notified_at=_pdt(d["notified_at"]),
        renotified_at=[_pdt(t) for t in d["renotified_at"]],
        acknowledged_at=_pdt(d["acknowledged_at"]),
        closed_at=_pdt(d["closed_at"]),
        related=list(d["related"]),
    )


_ZONE_TIMES = ("last_at", "last_photo_at", "watch_from", "no_photo_since", "unseen_since", "unseen_last_at")


def _zone_state_to_dict(st: _ZoneState) -> dict[str, Any]:
    d: dict[str, Any] = {k: _dt(getattr(st, k)) for k in _ZONE_TIMES}
    d.update(seq=st.seq, unseen_count=st.unseen_count, open_ids=dict(st.open_ids), last_closed_ids=dict(st.last_closed_ids))
    return d


def _zone_state_from_dict(d: dict[str, Any]) -> _ZoneState:
    st = _ZoneState(seq=d["seq"], unseen_count=d["unseen_count"])
    for k in _ZONE_TIMES:
        setattr(st, k, _pdt(d[k]))
    st.open_ids = dict(d["open_ids"])
    st.last_closed_ids = dict(d["last_closed_ids"])
    return st
