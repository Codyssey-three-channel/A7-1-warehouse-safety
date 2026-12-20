"""부품들이 함께 쓰는 자료 구조.

판정, 사건 규칙, 평가가 이 파일의 모양으로 주고받는다. 서버, 화면, 저장에 기대지 않는다. ref: D-12
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum

Point = tuple[float, float]


class ZoneKind(str, Enum):
    KEEP_CLEAR = "keep_clear"  # 비워 둘 곳 (통로, 비상구 앞)
    HOME = "home"  # 지정석 (대차 자리, 통 자리)


class Importance(str, Enum):
    HIGH = "high"  # 중요
    NORMAL = "normal"  # 일반


class Value(str, Enum):
    """사진 한 장에서 본 구역의 값. 이름은 본 것을 그대로 쓴다. ref: D-10"""

    NORMAL = "normal"  # 정상
    OBJECT_PRESENT = "object_present"  # 물건 있음: 비워 둘 곳에 물건의 바닥이 들어와 있다
    EMPTY_HOME = "empty_home"  # 자리 비움: 지정석에 있어야 할 물건이 없다
    OVER_LINE = "over_line"  # 선 걸침: 지정석의 물건이 선을 넘었다
    WRONG_ITEM = "wrong_item"  # 다른 물건: 지정석에 등록하지 않은 종류가 있다
    COUNT_MISMATCH = "count_mismatch"  # 수량 다름: 등록한 범위보다 적거나 많다
    UNSEEN = "unseen"  # 볼 수 없음: 판정하지 못했다
    NO_PHOTO = "no_photo"  # 사진 없음: 사진이 들어오지 않았다


VALUE_LABELS = {
    Value.NORMAL: "정상",
    Value.OBJECT_PRESENT: "물건 있음",
    Value.EMPTY_HOME: "자리 비움",
    Value.OVER_LINE: "선 걸침",
    Value.WRONG_ITEM: "다른 물건",
    Value.COUNT_MISMATCH: "수량 다름",
    Value.UNSEEN: "볼 수 없음",
    Value.NO_PHOTO: "사진 없음",
}

# 사건을 열지도 닫지도 않고 사진 수에도 세지 않는 값. ref: D-10의 결정 4번
BLIND_VALUES = frozenset({Value.UNSEEN, Value.NO_PHOTO})


def is_abnormal(value: Value) -> bool:
    """정상도 아니고 '볼 수 없음'·'사진 없음'도 아닌 값인가."""
    return value is not Value.NORMAL and value not in BLIND_VALUES


class UnseenReason(str, Enum):
    OCCLUDED = "occluded"  # 가려짐
    DARK = "dark"  # 어두움
    MISALIGNED = "misaligned"  # 화면 어긋남
    UNDECIDED = "undecided"  # 판단 못 함


class EventKind(str, Enum):
    ABNORMAL = "abnormal"  # 구역이 정상이 아닌 채 이어진 구간
    UNSEEN = "unseen"  # 중요 구역을 계속 볼 수 없는 구간


class EventState(str, Enum):
    WATCHING = "watching"  # 지켜보는 중: 알림 조건을 아직 채우지 않았다
    NEEDS_CHECK = "needs_check"  # 확인 필요: 알림 조건을 채웠다
    RESOLVED = "resolved"  # 해소: 확인 필요였다가 정상으로 돌아왔다
    BRIEF = "brief"  # 잠깐: 알림 조건을 채우기 전에 정상으로 돌아왔다


class NoticeKind(str, Enum):
    FIRST = "first"  # 첫 알림
    REPEAT = "repeat"  # 다시 알림


@dataclass(frozen=True)
class Expected:
    """지정석에 있어야 할 것. 종류 단위로 등록하고 수량은 최소와 최대로 둔다. ref: D-06"""

    item: str
    min_count: int | None = None
    max_count: int | None = None


@dataclass(frozen=True)
class Zone:
    id: str
    name: str
    kind: ZoneKind
    importance: Importance
    polygon: tuple[Point, ...]  # 사진의 화소 좌표. 바닥의 점은 따로 받지 않는다. ref: D-09의 결정 6번
    check_interval: timedelta
    grace: timedelta  # 허용 시간
    expected: Expected | None = None
    # 기준 사진을 찍을 때 이 지정석에 물건이 놓여 있었는가. 놓여 있었다면 "기준과 같다"는 "물건이 그대로 있다"는 뜻이다.
    # ref: D-08의 결정 3번 (AI 제안, 주인 미확인)
    baseline_occupied: bool = False


@dataclass(frozen=True)
class Observation:
    """사진 한 장에서 구역 하나를 본 결과. 사건 규칙의 입력이다."""

    zone_id: str
    captured_at: datetime  # 사진의 촬영 시각
    value: Value
    reason: UnseenReason | None = None
    confidence: float | None = None
    judge: str = ""  # 판정한 부품의 이름과 버전
    evidence: dict = field(default_factory=dict)


@dataclass
class Event:
    id: str
    zone_id: str
    kind: EventKind
    state: EventState
    opened_at: datetime  # 처음 정상이 아니었던 사진의 촬영 시각
    last_seen_at: datetime  # 이 사건에 속한 마지막 사진의 촬영 시각
    abnormal_count: int = 0  # 정상이 아닌 사진 수. 볼 수 없음과 사진 없음은 세지 않는다
    history: list[tuple[datetime, Value]] = field(default_factory=list)  # 사건 안에서 값이 바뀐 때
    notified_at: datetime | None = None
    renotified_at: list[datetime] = field(default_factory=list)
    acknowledged_at: datetime | None = None  # 관리자가 '확인함'을 누른 때
    closed_at: datetime | None = None
    related: list[str] = field(default_factory=list)  # 관련 사건의 id


@dataclass(frozen=True)
class Notice:
    event_id: str
    zone_id: str
    at: datetime
    kind: NoticeKind
    value: Value
