"""판정 부품이 지킬 약속. 거름망과 판정 자리는 이 모양만 맞추면 바꿔 끼울 수 있다. ref: D-08"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Protocol, Sequence

import numpy as np

from zonecheck.core.types import Observation, UnseenReason, Value, Zone


@dataclass(frozen=True)
class Change:
    """거름망의 답: 구역이 기준 사진과 달라졌는가."""

    usable: bool  # 비교할 수 있었는가. 화면이 어긋났거나 너무 어두우면 False
    changed: bool
    score: float  # 달라진 정도. 구역 넓이에 대한 달라진 화소의 비율
    mask: np.ndarray | None = None  # 달라진 화소. 사진과 같은 크기의 bool 배열. 판정 자리가 쓴다
    reason: UnseenReason | None = None  # usable이 False일 때의 이유
    detail: dict = field(default_factory=dict)
    # 기준 사진의 좌표에 맞춘 지금 사진(BGR, 사진과 같은 크기). 구역과 mask가 이 좌표에 있다.
    # 판정 자리가 지금 사진을 직접 볼 때 쓴다. 거름망이 맞추지 않으면 None이고, 그때는 받은 사진을 그대로 본다
    aligned: np.ndarray | None = None
    # 기준 사진의 좌표를 받은 사진의 좌표로 옮기는 2×3 행렬(사진 크기 기준). 맞추지 않았으면 None이다.
    # 받은 사진에서 찾은 물건의 자리를 구역과 견줄 때 쓴다
    warp: np.ndarray | None = None


class ChangeFilter(Protocol):
    """거름망. 구역이 기준과 달라졌는지만 본다."""

    name: str
    version: str

    def fit(self, references: Sequence[np.ndarray]) -> None:
        """빈 상태의 기준 사진을 받는다. 사진은 BGR 순서의 uint8 배열이다."""

    def check(self, image: np.ndarray, zone: Zone) -> Change: ...


class Question(str, Enum):
    FLOOR_INSIDE = "floor_inside"  # 달라진 것의 바닥이 구역 안에 있는가 (질문 1, 3)
    SEAT_EMPTY = "seat_empty"  # 지정석이 비었는가 (질문 2)
    ITEM_KIND = "item_kind"  # 놓인 것이 등록한 종류인가 (질문 4)
    COUNT = "count"  # 몇 개인가 (질문 5)
    LOCATE = "locate"  # 사라진 물건이 어디 있는가 (질문 6)


@dataclass(frozen=True)
class Verdict:
    """판정 자리의 답: 상태, 근거, 확신."""

    value: Value
    reason: UnseenReason | None = None
    confidence: float | None = None
    evidence: dict = field(default_factory=dict)


class SeatJudge(Protocol):
    """판정 자리. 달라진 구역에 대해 질문 하나에 답한다. 계산식, 공개 모델, 외부 범용 AI가 같은 자리에 들어간다."""

    name: str
    version: str
    answers: frozenset[Question]  # 이 부품이 답할 수 있는 질문

    def judge(
        self, reference: np.ndarray, image: np.ndarray, zone: Zone, change: Change, question: Question
    ) -> Verdict: ...


class Inspector(Protocol):
    """사진 한 장을 받아 구역마다 관측 하나를 낸다. 거름망과 판정 자리를 묶은 것이다."""

    def fit(self, references: Sequence[np.ndarray]) -> None: ...

    def inspect(self, image: np.ndarray, captured_at: datetime, zones: Sequence[Zone]) -> list[Observation]: ...
