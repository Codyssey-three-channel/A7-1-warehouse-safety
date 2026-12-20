"""점검 기록을 저장하는 부품.

다른 부품은 `Store` 약속만 안다. 데이터베이스를 다루는 코드는 이 파일 안에만 둔다. ref: D-12의 결정 4·5번

저장 방식
- SQLAlchemy 2.x로 쓴다. 접속 주소만 바꾸면 PostgreSQL로 옮길 수 있게 SQLite 전용 문법을 쓰지 않는다.
- 표가 없으면 처음 열 때 만든다. 사진은 파일로 두고 경로만 적는다. 사진 파일을 쓰고 지우는 일은 부르는 쪽이 한다.
- 메서드마다 세션을 열고 닫는다. 점검 스레드와 웹 요청 스레드가 함께 써도 된다.
  SQLite에서는 쓰기가 한 번에 하나만 되므로 프로세스 안의 잠금으로 한 줄로 세운다.

시각
- 시각 하나를 두 칸에 나눠 적는다. `<이름>` 칸에는 UTC로 바꾼 시간대 없는 값을, `<이름>_off` 칸에는
  UTC와의 차이(초)를 적는다. 시간대가 없는 값은 그대로 적고 차이 칸을 비운다.
- 읽을 때 차이 칸이 비었으면 시간대 없는 값으로, 있으면 그 차이의 고정 시간대를 붙여 되돌린다.
  넣은 값과 같고(==), 시간대 유무와 UTC와의 차이도 같다. 시간대의 이름(예: Asia/Seoul)은 남지 않는다.
- 정렬과 기간 조회는 UTC 값으로 한다. 시간대 없는 값은 UTC로 보고 견준다.
  그래서 한 서비스 안에서는 둘 중 한 가지만 쓰는 것이 좋다.
- JSON 안의 시각(사건의 history, renotified_at)은 ISO 8601 문자열로 적는다. 시간대 유무와 차이가 그대로 남는다.
- 기간 조회는 모두 [start, end) 이다. start는 포함하고 end는 뺀다. 비워 두면 그쪽 끝을 열어 둔다.
"""
from __future__ import annotations

import json
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    delete,
    func,
    or_,
    select,
    update,
)
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool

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

DEFAULT_URL = "sqlite:///zonecheck.db"

# 열린 사건으로 보는 상태. 해소와 잠깐은 닫힌 사건이다. ref: D-10의 결정 1번
OPEN_STATES = frozenset({EventState.WATCHING, EventState.NEEDS_CHECK})

# 증거 사진의 종류. ref: D-12의 결정 8번
EVIDENCE_OPENED = "opened"  # 열릴 때
EVIDENCE_NOTIFIED = "notified"  # 알릴 때 (다시 알릴 때 포함)
EVIDENCE_CLOSED = "closed"  # 닫힐 때

# 담당자 입력의 종류 예. 문자열이면 무엇이든 받는다. ref: D-10의 결정 6·8번
FEEDBACK_ACKNOWLEDGED = "acknowledged"  # 확인함
FEEDBACK_FALSE_ALARM = "false_alarm"  # 잘못 잡음
FEEDBACK_CONFIRMED = "confirmed"  # 실제로 맞음
FEEDBACK_OCCLUSION_ONLY = "occlusion_only"  # 가림일 뿐


# ---------------------------------------------------------------- 돌려주는 기록


@dataclass(frozen=True)
class CameraRecord:
    id: str
    name: str
    baseline_id: int | None  # 지금 쓰는 기준 사진의 id


@dataclass(frozen=True)
class BaselineRecord:
    id: int
    camera_id: str
    path: str
    registered_at: datetime
    memo: str
    active: bool  # 지금 쓰는 기준인가


@dataclass(frozen=True)
class NoticeRecord:
    id: int
    notice: Notice
    seen: bool  # 화면에서 본 알림인가


@dataclass(frozen=True)
class EvidenceRecord:
    id: int
    event_id: str
    kind: str
    path: str
    captured_at: datetime


@dataclass(frozen=True)
class FeedbackRecord:
    id: int
    event_id: str
    kind: str
    at: datetime
    memo: str


# ---------------------------------------------------------------- 약속


@runtime_checkable
class Store(Protocol):
    """저장소 약속. 시각과 기간의 규칙은 모듈 문서 문자열에 있다."""

    # 카메라
    def save_camera(self, camera_id: str, name: str) -> None: ...
    def get_camera(self, camera_id: str) -> CameraRecord | None: ...
    def list_cameras(self) -> list[CameraRecord]: ...

    # 구역
    def save_zone(self, camera_id: str, zone: Zone) -> None: ...
    def get_zone(self, zone_id: str) -> Zone | None: ...
    def list_zones(self, camera_id: str | None = None) -> list[Zone]: ...
    def zone_camera(self, zone_id: str) -> str | None: ...
    def delete_zone(self, zone_id: str) -> bool: ...

    # 기준 사진
    def add_baseline(
        self, camera_id: str, path: str, registered_at: datetime, memo: str = ""
    ) -> BaselineRecord: ...
    def current_baseline(self, camera_id: str) -> BaselineRecord | None: ...
    def list_baselines(self, camera_id: str) -> list[BaselineRecord]: ...
    def activate_baseline(self, baseline_id: int) -> BaselineRecord: ...

    # 받은 사진의 중복 방지
    def photo_seen(self, camera_id: str, captured_at: datetime, content_hash: str) -> bool: ...
    def mark_photo_seen(self, camera_id: str, captured_at: datetime, content_hash: str) -> bool: ...

    # 관측
    def add_observations(self, observations: Iterable[Observation]) -> int: ...
    def list_observations(
        self,
        zone_id: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[Observation]: ...

    # 사건
    def upsert_event(self, event: Event) -> None: ...
    def get_event(self, event_id: str) -> Event | None: ...
    def list_events(
        self,
        zone_id: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        open_only: bool = False,
    ) -> list[Event]: ...

    # 알림
    def add_notice(self, notice: Notice) -> int: ...
    def list_notices(self, limit: int = 50, unseen_only: bool = False) -> list[NoticeRecord]: ...
    def mark_notices_seen(self, notice_ids: Iterable[int] | None = None) -> int: ...
    def count_unseen_notices(self) -> int: ...

    # 사건 규칙의 내부 상태
    def save_rule_state(self, state: dict, name: str = "events") -> None: ...
    def load_rule_state(self, name: str = "events") -> dict | None: ...

    # 증거 사진의 기록
    def add_evidence(self, event_id: str, kind: str, path: str, captured_at: datetime) -> int: ...
    def list_evidence(self, event_id: str) -> list[EvidenceRecord]: ...
    def purge_evidence(self, before: datetime) -> list[str]: ...

    # 담당자의 입력
    def add_feedback(self, event_id: str, kind: str, at: datetime, memo: str = "") -> int: ...
    def list_feedback(
        self, event_id: str | None = None, kind: str | None = None
    ) -> list[FeedbackRecord]: ...

    def close(self) -> None: ...


# ---------------------------------------------------------------- 시각 변환


def _split(dt: datetime | None) -> tuple[datetime | None, int | None]:
    """시각을 (UTC로 바꾼 시간대 없는 값, UTC와의 차이 초)로 나눈다. 시간대가 없으면 차이는 None."""
    if dt is None:
        return None, None
    offset = dt.utcoffset()
    if offset is None:
        return dt.replace(tzinfo=None), None
    return (dt - offset).replace(tzinfo=None), int(offset.total_seconds())


def _join(key: datetime | None, off: int | None) -> datetime | None:
    """_split의 반대."""
    if key is None:
        return None
    if off is None:
        return key
    return (key + timedelta(seconds=off)).replace(tzinfo=timezone(timedelta(seconds=off)))


def _key(dt: datetime) -> datetime:
    """정렬과 기간 조회에 쓰는 값."""
    return _split(dt)[0]  # type: ignore[return-value]


def _set_time(row: Any, name: str, dt: datetime | None) -> None:
    key, off = _split(dt)
    setattr(row, name, key)
    setattr(row, name + "_off", off)


def _get_time(row: Any, name: str) -> datetime | None:
    return _join(getattr(row, name), getattr(row, name + "_off"))


def _check_json(value: Any) -> Any:
    """JSON으로 바꿀 수 없으면 저장 전에 TypeError를 낸다."""
    json.dumps(value)
    return value


# ---------------------------------------------------------------- 표


class _Base(DeclarativeBase):
    pass


class _CameraRow(_Base):
    __tablename__ = "cameras"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    baseline_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class _ZoneRow(_Base):
    __tablename__ = "zones"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)  # 등록 순서
    zone_id: Mapped[str] = mapped_column(String(64), unique=True)
    camera_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(32))
    importance: Mapped[str] = mapped_column(String(32))
    polygon: Mapped[list] = mapped_column(JSON)
    check_interval_s: Mapped[float] = mapped_column(Float)
    grace_s: Mapped[float] = mapped_column(Float)
    expected: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    baseline_occupied: Mapped[bool] = mapped_column(Boolean, default=False)


class _BaselineRow(_Base):
    __tablename__ = "baselines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_id: Mapped[str] = mapped_column(String(64), index=True)
    path: Mapped[str] = mapped_column(Text)
    registered_at: Mapped[datetime] = mapped_column(DateTime)
    registered_at_off: Mapped[int | None] = mapped_column(Integer, nullable=True)
    memo: Mapped[str] = mapped_column(Text, default="")


class _SeenPhotoRow(_Base):
    __tablename__ = "seen_photos"
    __table_args__ = (UniqueConstraint("camera_id", "captured_at", "content_hash"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_id: Mapped[str] = mapped_column(String(64))
    captured_at: Mapped[datetime] = mapped_column(DateTime)
    captured_at_off: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content_hash: Mapped[str] = mapped_column(String(128))


class _ObservationRow(_Base):
    __tablename__ = "observations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    zone_id: Mapped[str] = mapped_column(String(64), index=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    captured_at_off: Mapped[int | None] = mapped_column(Integer, nullable=True)
    value: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    judge: Mapped[str] = mapped_column(String(200), default="")
    evidence: Mapped[dict] = mapped_column(JSON)


class _EventRow(_Base):
    __tablename__ = "events"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    zone_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    state: Mapped[str] = mapped_column(String(32))
    is_open: Mapped[bool] = mapped_column(Boolean, index=True)  # 조회용. state에서 계산한다
    opened_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    opened_at_off: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime)
    last_seen_at_off: Mapped[int | None] = mapped_column(Integer, nullable=True)
    abnormal_count: Mapped[int] = mapped_column(Integer)
    history: Mapped[list] = mapped_column(JSON)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    notified_at_off: Mapped[int | None] = mapped_column(Integer, nullable=True)
    renotified_at: Mapped[list] = mapped_column(JSON)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    acknowledged_at_off: Mapped[int | None] = mapped_column(Integer, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_at_off: Mapped[int | None] = mapped_column(Integer, nullable=True)
    related: Mapped[list] = mapped_column(JSON)


class _NoticeRow(_Base):
    __tablename__ = "notices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), index=True)
    zone_id: Mapped[str] = mapped_column(String(64))
    at: Mapped[datetime] = mapped_column(DateTime, index=True)
    at_off: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kind: Mapped[str] = mapped_column(String(32))
    value: Mapped[str] = mapped_column(String(32))
    seen: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class _RuleStateRow(_Base):
    __tablename__ = "rule_states"
    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    state: Mapped[dict] = mapped_column(JSON)


class _EvidenceRow(_Base):
    __tablename__ = "evidence_photos"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    path: Mapped[str] = mapped_column(Text)
    captured_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    captured_at_off: Mapped[int | None] = mapped_column(Integer, nullable=True)


class _FeedbackRow(_Base):
    __tablename__ = "feedback"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(64))
    at: Mapped[datetime] = mapped_column(DateTime)
    at_off: Mapped[int | None] = mapped_column(Integer, nullable=True)
    memo: Mapped[str] = mapped_column(Text, default="")


# ---------------------------------------------------------------- 행 ↔ 자료 구조


def _zone_from_row(r: _ZoneRow) -> Zone:
    exp = r.expected
    return Zone(
        id=r.zone_id,
        name=r.name,
        kind=ZoneKind(r.kind),
        importance=Importance(r.importance),
        polygon=tuple((p[0], p[1]) for p in r.polygon),
        check_interval=timedelta(seconds=r.check_interval_s),
        grace=timedelta(seconds=r.grace_s),
        expected=None if exp is None else Expected(exp["item"], exp.get("min_count"), exp.get("max_count")),
        baseline_occupied=bool(r.baseline_occupied),
    )


def _fill_zone_row(r: _ZoneRow, camera_id: str, z: Zone) -> None:
    r.zone_id = z.id
    r.camera_id = camera_id
    r.name = z.name
    r.kind = ZoneKind(z.kind).value
    r.importance = Importance(z.importance).value
    r.polygon = [[p[0], p[1]] for p in z.polygon]
    r.check_interval_s = z.check_interval.total_seconds()
    r.grace_s = z.grace.total_seconds()
    e = z.expected
    r.expected = None if e is None else {"item": e.item, "min_count": e.min_count, "max_count": e.max_count}
    r.baseline_occupied = z.baseline_occupied


def _observation_row(o: Observation) -> _ObservationRow:
    r = _ObservationRow(
        zone_id=o.zone_id,
        value=Value(o.value).value,
        reason=None if o.reason is None else UnseenReason(o.reason).value,
        confidence=o.confidence,
        judge=o.judge,
        evidence=_check_json(dict(o.evidence)),
    )
    _set_time(r, "captured_at", o.captured_at)
    return r


def _observation_from_row(r: _ObservationRow) -> Observation:
    return Observation(
        zone_id=r.zone_id,
        captured_at=_get_time(r, "captured_at"),  # type: ignore[arg-type]
        value=Value(r.value),
        reason=None if r.reason is None else UnseenReason(r.reason),
        confidence=r.confidence,
        judge=r.judge,
        evidence=dict(r.evidence or {}),
    )


def _fill_event_row(r: _EventRow, e: Event) -> None:
    state = EventState(e.state)
    r.zone_id = e.zone_id
    r.kind = EventKind(e.kind).value
    r.state = state.value
    r.is_open = state in OPEN_STATES
    r.abnormal_count = e.abnormal_count
    r.history = [[t.isoformat(), Value(v).value] for t, v in e.history]
    r.renotified_at = [t.isoformat() for t in e.renotified_at]
    r.related = list(e.related)
    for name in ("opened_at", "last_seen_at", "notified_at", "acknowledged_at", "closed_at"):
        _set_time(r, name, getattr(e, name))


def _event_from_row(r: _EventRow) -> Event:
    return Event(
        id=r.id,
        zone_id=r.zone_id,
        kind=EventKind(r.kind),
        state=EventState(r.state),
        opened_at=_get_time(r, "opened_at"),  # type: ignore[arg-type]
        last_seen_at=_get_time(r, "last_seen_at"),  # type: ignore[arg-type]
        abnormal_count=r.abnormal_count,
        history=[(datetime.fromisoformat(t), Value(v)) for t, v in r.history],
        notified_at=_get_time(r, "notified_at"),
        renotified_at=[datetime.fromisoformat(t) for t in r.renotified_at],
        acknowledged_at=_get_time(r, "acknowledged_at"),
        closed_at=_get_time(r, "closed_at"),
        related=list(r.related),
    )


def _notice_from_row(r: _NoticeRow) -> NoticeRecord:
    n = Notice(
        event_id=r.event_id,
        zone_id=r.zone_id,
        at=_get_time(r, "at"),  # type: ignore[arg-type]
        kind=NoticeKind(r.kind),
        value=Value(r.value),
    )
    return NoticeRecord(id=r.id, notice=n, seen=bool(r.seen))


# ---------------------------------------------------------------- 구현


class SqlStore:
    """SQLAlchemy로 쓰는 `Store`의 구현.

    url 예: `sqlite:///zonecheck.db`(파일), `sqlite://`(메모리, 시험용),
    `postgresql+psycopg://user:pw@host/db`(드라이버는 따로 깔아야 한다).
    """

    def __init__(self, url: str = DEFAULT_URL) -> None:
        u = make_url(url)
        kwargs: dict[str, Any] = {}
        self._lock: Any = None
        if u.get_backend_name() == "sqlite":
            db = u.database
            if not db or db == ":memory:":
                # 메모리 DB는 연결마다 따로 생기므로 연결 하나를 모든 스레드가 함께 쓴다
                kwargs = {"poolclass": StaticPool, "connect_args": {"check_same_thread": False}}
            else:
                Path(db).parent.mkdir(parents=True, exist_ok=True)
                kwargs = {"connect_args": {"check_same_thread": False}}
            # SQLite는 쓰기가 한 번에 하나다. 스레드 사이의 'database is locked'를 막는다
            self._lock = threading.RLock()
        self._engine = create_engine(u, **kwargs)
        _Base.metadata.create_all(self._engine)
        self._sessions = sessionmaker(self._engine, expire_on_commit=False)

    @contextmanager
    def _tx(self) -> Iterator[Session]:
        """호출마다 세션 하나를 열고, 끝나면 커밋하고 닫는다. 오류가 나면 되돌린다."""
        with self._lock if self._lock is not None else nullcontext():
            with self._sessions.begin() as s:
                yield s

    def close(self) -> None:
        self._engine.dispose()

    # ------------------------------------------------------------ 카메라

    def save_camera(self, camera_id: str, name: str) -> None:
        """카메라를 넣거나 이름을 고친다."""
        with self._tx() as s:
            r = s.get(_CameraRow, camera_id)
            if r is None:
                s.add(_CameraRow(id=camera_id, name=name, baseline_id=None))
            else:
                r.name = name

    def get_camera(self, camera_id: str) -> CameraRecord | None:
        with self._tx() as s:
            r = s.get(_CameraRow, camera_id)
            return None if r is None else CameraRecord(r.id, r.name, r.baseline_id)

    def list_cameras(self) -> list[CameraRecord]:
        with self._tx() as s:
            rows = s.scalars(select(_CameraRow).order_by(_CameraRow.id)).all()
            return [CameraRecord(r.id, r.name, r.baseline_id) for r in rows]

    @staticmethod
    def _require_camera(s: Session, camera_id: str) -> _CameraRow:
        r = s.get(_CameraRow, camera_id)
        if r is None:
            raise KeyError(f"등록하지 않은 카메라: {camera_id}")
        return r

    # ------------------------------------------------------------ 구역

    def save_zone(self, camera_id: str, zone: Zone) -> None:
        """구역을 넣거나 고친다(구역 id 기준). 카메라가 먼저 있어야 한다."""
        with self._tx() as s:
            self._require_camera(s, camera_id)
            r = s.scalars(select(_ZoneRow).where(_ZoneRow.zone_id == zone.id)).one_or_none()
            if r is None:
                r = _ZoneRow()
                s.add(r)
            _fill_zone_row(r, camera_id, zone)

    def get_zone(self, zone_id: str) -> Zone | None:
        with self._tx() as s:
            r = s.scalars(select(_ZoneRow).where(_ZoneRow.zone_id == zone_id)).one_or_none()
            return None if r is None else _zone_from_row(r)

    def list_zones(self, camera_id: str | None = None) -> list[Zone]:
        """등록한 순서대로 돌려준다."""
        with self._tx() as s:
            q = select(_ZoneRow).order_by(_ZoneRow.seq)
            if camera_id is not None:
                q = q.where(_ZoneRow.camera_id == camera_id)
            return [_zone_from_row(r) for r in s.scalars(q).all()]

    def zone_camera(self, zone_id: str) -> str | None:
        """구역이 속한 카메라의 id."""
        with self._tx() as s:
            return s.scalars(select(_ZoneRow.camera_id).where(_ZoneRow.zone_id == zone_id)).one_or_none()

    def delete_zone(self, zone_id: str) -> bool:
        """구역만 지운다. 그 구역의 관측, 사건, 알림은 기록으로 남긴다. 지웠으면 True."""
        with self._tx() as s:
            res = s.execute(delete(_ZoneRow).where(_ZoneRow.zone_id == zone_id))
            return res.rowcount > 0

    # ------------------------------------------------------------ 기준 사진

    @staticmethod
    def _baseline_record(r: _BaselineRow, active_id: int | None) -> BaselineRecord:
        return BaselineRecord(
            id=r.id,
            camera_id=r.camera_id,
            path=r.path,
            registered_at=_get_time(r, "registered_at"),  # type: ignore[arg-type]
            memo=r.memo,
            active=r.id == active_id,
        )

    def add_baseline(
        self, camera_id: str, path: str, registered_at: datetime, memo: str = ""
    ) -> BaselineRecord:
        """새 기준 사진을 등록하고 지금 쓰는 기준으로 삼는다. 이전 기준은 지우지 않는다. ref: D-10의 결정 8번"""
        with self._tx() as s:
            cam = self._require_camera(s, camera_id)
            r = _BaselineRow(camera_id=camera_id, path=path, memo=memo)
            _set_time(r, "registered_at", registered_at)
            s.add(r)
            s.flush()
            cam.baseline_id = r.id
            return self._baseline_record(r, r.id)

    def current_baseline(self, camera_id: str) -> BaselineRecord | None:
        with self._tx() as s:
            cam = s.get(_CameraRow, camera_id)
            if cam is None or cam.baseline_id is None:
                return None
            r = s.get(_BaselineRow, cam.baseline_id)
            return None if r is None else self._baseline_record(r, cam.baseline_id)

    def list_baselines(self, camera_id: str) -> list[BaselineRecord]:
        """그 카메라의 기준 사진 기록 전부. 최근에 등록한 것부터."""
        with self._tx() as s:
            cam = s.get(_CameraRow, camera_id)
            active_id = None if cam is None else cam.baseline_id
            rows = s.scalars(
                select(_BaselineRow)
                .where(_BaselineRow.camera_id == camera_id)
                .order_by(_BaselineRow.registered_at.desc(), _BaselineRow.id.desc())
            ).all()
            return [self._baseline_record(r, active_id) for r in rows]

    def activate_baseline(self, baseline_id: int) -> BaselineRecord:
        """보관한 기준 사진 하나를 다시 지금 쓰는 기준으로 삼는다(되돌리기)."""
        with self._tx() as s:
            r = s.get(_BaselineRow, baseline_id)
            if r is None:
                raise KeyError(f"없는 기준 사진: {baseline_id}")
            cam = self._require_camera(s, r.camera_id)
            cam.baseline_id = r.id
            return self._baseline_record(r, r.id)

    # ------------------------------------------------------------ 받은 사진의 중복 방지

    def photo_seen(self, camera_id: str, captured_at: datetime, content_hash: str) -> bool:
        """같은 카메라, 같은 촬영 시각, 같은 내용 해시의 사진을 이미 기록했는가."""
        with self._tx() as s:
            q = select(_SeenPhotoRow.id).where(
                _SeenPhotoRow.camera_id == camera_id,
                _SeenPhotoRow.captured_at == _key(captured_at),
                _SeenPhotoRow.content_hash == content_hash,
            )
            return s.scalars(q).first() is not None

    def mark_photo_seen(self, camera_id: str, captured_at: datetime, content_hash: str) -> bool:
        """처리한 사진으로 기록한다. 새로 기록했으면 True, 이미 있었으면 False.

        유일 제약으로 판별하므로 두 스레드가 같은 사진을 동시에 넣어도 한쪽만 True를 받는다.
        """
        r = _SeenPhotoRow(camera_id=camera_id, content_hash=content_hash)
        _set_time(r, "captured_at", captured_at)
        try:
            with self._tx() as s:
                s.add(r)
        except IntegrityError:
            return False
        return True

    # ------------------------------------------------------------ 관측

    def add_observations(self, observations: Iterable[Observation]) -> int:
        """관측 여러 개를 한 번에 저장한다. 저장한 수를 돌려준다. evidence는 JSON으로 바꿀 수 있어야 한다."""
        rows = [_observation_row(o) for o in observations]
        if not rows:
            return 0
        with self._tx() as s:
            s.add_all(rows)
        return len(rows)

    def list_observations(
        self,
        zone_id: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[Observation]:
        """촬영 시각이 [start, end)인 관측. 촬영 시각, 넣은 순서로 늘어놓는다."""
        with self._tx() as s:
            q = select(_ObservationRow).order_by(_ObservationRow.captured_at, _ObservationRow.id)
            if zone_id is not None:
                q = q.where(_ObservationRow.zone_id == zone_id)
            if start is not None:
                q = q.where(_ObservationRow.captured_at >= _key(start))
            if end is not None:
                q = q.where(_ObservationRow.captured_at < _key(end))
            return [_observation_from_row(r) for r in s.scalars(q).all()]

    # ------------------------------------------------------------ 사건

    def upsert_event(self, event: Event) -> None:
        """사건을 id 기준으로 넣거나 통째로 고친다."""
        with self._tx() as s:
            r = s.get(_EventRow, event.id)
            if r is None:
                r = _EventRow(id=event.id)
                s.add(r)
            _fill_event_row(r, event)

    def get_event(self, event_id: str) -> Event | None:
        with self._tx() as s:
            r = s.get(_EventRow, event_id)
            return None if r is None else _event_from_row(r)

    def list_events(
        self,
        zone_id: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        open_only: bool = False,
    ) -> list[Event]:
        """사건 목록. 열린 시각 순.

        기간은 사건의 구간 [opened_at, closed_at)이 [start, end)와 겹치는 것을 고른다.
        닫히지 않은 사건은 끝이 열려 있다고 본다. 열린 사건은 상태가 지켜보는 중이나 확인 필요인 것이다.
        """
        with self._tx() as s:
            q = select(_EventRow).order_by(_EventRow.opened_at, _EventRow.id)
            if zone_id is not None:
                q = q.where(_EventRow.zone_id == zone_id)
            if open_only:
                q = q.where(_EventRow.is_open.is_(True))
            if end is not None:
                q = q.where(_EventRow.opened_at < _key(end))
            if start is not None:
                q = q.where(or_(_EventRow.closed_at.is_(None), _EventRow.closed_at > _key(start)))
            return [_event_from_row(r) for r in s.scalars(q).all()]

    # ------------------------------------------------------------ 알림

    def add_notice(self, notice: Notice) -> int:
        """알림을 저장하고 id를 돌려준다. 처음에는 '안 본 알림'이다."""
        r = _NoticeRow(
            event_id=notice.event_id,
            zone_id=notice.zone_id,
            kind=NoticeKind(notice.kind).value,
            value=Value(notice.value).value,
            seen=False,
        )
        _set_time(r, "at", notice.at)
        with self._tx() as s:
            s.add(r)
            s.flush()
            return r.id

    def list_notices(self, limit: int = 50, unseen_only: bool = False) -> list[NoticeRecord]:
        """최근 알림부터(알린 시각, 같으면 나중에 넣은 것 먼저) 최대 limit개."""
        with self._tx() as s:
            q = select(_NoticeRow).order_by(_NoticeRow.at.desc(), _NoticeRow.id.desc()).limit(limit)
            if unseen_only:
                q = q.where(_NoticeRow.seen.is_(False))
            return [_notice_from_row(r) for r in s.scalars(q).all()]

    def mark_notices_seen(self, notice_ids: Iterable[int] | None = None) -> int:
        """알림을 '본 알림'으로 표시한다. notice_ids가 None이면 전부. 바꾼 수를 돌려준다."""
        with self._tx() as s:
            q = update(_NoticeRow).where(_NoticeRow.seen.is_(False))
            if notice_ids is not None:
                ids = list(notice_ids)
                if not ids:
                    return 0
                q = q.where(_NoticeRow.id.in_(ids))
            return s.execute(q.values(seen=True)).rowcount

    def count_unseen_notices(self) -> int:
        with self._tx() as s:
            return s.scalar(select(func.count()).select_from(_NoticeRow).where(_NoticeRow.seen.is_(False))) or 0

    # ------------------------------------------------------------ 사건 규칙의 내부 상태

    def save_rule_state(self, state: dict, name: str = "events") -> None:
        """내용을 모르는 dict 하나를 이름 하나에 덮어쓴다. JSON으로 바꿀 수 있어야 한다(아니면 TypeError)."""
        _check_json(state)
        with self._tx() as s:
            r = s.get(_RuleStateRow, name)
            if r is None:
                s.add(_RuleStateRow(name=name, state=state))
            else:
                r.state = state

    def load_rule_state(self, name: str = "events") -> dict | None:
        """저장한 적이 없으면 None."""
        with self._tx() as s:
            r = s.get(_RuleStateRow, name)
            return None if r is None else r.state

    # ------------------------------------------------------------ 증거 사진의 기록

    def add_evidence(self, event_id: str, kind: str, path: str, captured_at: datetime) -> int:
        """증거 사진 하나의 기록을 넣고 id를 돌려준다. kind 예: EVIDENCE_OPENED."""
        r = _EvidenceRow(event_id=event_id, kind=kind, path=path)
        _set_time(r, "captured_at", captured_at)
        with self._tx() as s:
            s.add(r)
            s.flush()
            return r.id

    def list_evidence(self, event_id: str) -> list[EvidenceRecord]:
        """그 사건의 증거 사진 기록. 촬영 시각 순."""
        with self._tx() as s:
            rows = s.scalars(
                select(_EvidenceRow)
                .where(_EvidenceRow.event_id == event_id)
                .order_by(_EvidenceRow.captured_at, _EvidenceRow.id)
            ).all()
            return [
                EvidenceRecord(r.id, r.event_id, r.kind, r.path, _get_time(r, "captured_at"))  # type: ignore[arg-type]
                for r in rows
            ]

    def purge_evidence(self, before: datetime) -> list[str]:
        """촬영 시각이 before보다 이른 기록을 지우고 그 경로를 돌려준다. 파일은 부르는 쪽이 지운다.

        before는 부르는 쪽이 '지금 - 보관 기간'으로 계산한다(초기값 30일). ref: D-12의 결정 8번
        """
        with self._tx() as s:
            cond = _EvidenceRow.captured_at < _key(before)
            paths = list(s.scalars(select(_EvidenceRow.path).where(cond).order_by(_EvidenceRow.id)).all())
            if paths:
                s.execute(delete(_EvidenceRow).where(cond))
            return paths

    # ------------------------------------------------------------ 담당자의 입력

    def add_feedback(self, event_id: str, kind: str, at: datetime, memo: str = "") -> int:
        """담당자의 입력을 넣고 id를 돌려준다. 사건 자체는 고치지 않는다. kind 예: FEEDBACK_ACKNOWLEDGED."""
        r = _FeedbackRow(event_id=event_id, kind=kind, memo=memo)
        _set_time(r, "at", at)
        with self._tx() as s:
            s.add(r)
            s.flush()
            return r.id

    def list_feedback(self, event_id: str | None = None, kind: str | None = None) -> list[FeedbackRecord]:
        """입력 시각, 넣은 순서로 늘어놓는다."""
        with self._tx() as s:
            q = select(_FeedbackRow).order_by(_FeedbackRow.at, _FeedbackRow.id)
            if event_id is not None:
                q = q.where(_FeedbackRow.event_id == event_id)
            if kind is not None:
                q = q.where(_FeedbackRow.kind == kind)
            return [
                FeedbackRecord(r.id, r.event_id, r.kind, _get_time(r, "at"), r.memo)  # type: ignore[arg-type]
                for r in s.scalars(q).all()
            ]
