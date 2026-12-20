"""'지금'을 알려 주는 시계.

사건의 시간은 사진의 촬영 시각으로 세고, '지금'이 필요한 곳에만 시계를 바깥에서 넣어 준다.
사진 묶음을 빠르게 재생할 때는 가상의 시각을 넣는다. ref: D-10의 결정 7번, D-12의 결정 5번

시각은 모두 시간대가 없는 현장 시각(이 PC의 지역 시각)으로 다룬다.
시간대가 붙은 시각이 들어오면 지역 시각으로 바꾼 뒤 시간대를 뗀다.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta
from typing import Callable, Protocol, runtime_checkable


def to_local_naive(at: datetime) -> datetime:
    """시간대가 붙은 시각을 이 PC의 지역 시각으로 바꾸고 시간대를 뗀다."""
    if at.tzinfo is None or at.utcoffset() is None:
        return at.replace(tzinfo=None)
    return at.astimezone().replace(tzinfo=None)


@runtime_checkable
class Clock(Protocol):
    """'지금'을 돌려주는 약속."""

    def now(self) -> datetime: ...


class SystemClock:
    """시스템 시각(지역 시각, 시간대 없음)."""

    def now(self) -> datetime:
        return datetime.now()


class VirtualClock:
    """손으로 움직이는 가상 시계. 앞으로만 간다."""

    def __init__(self, start: datetime):
        self._now = to_local_naive(start)
        self._lock = threading.Lock()

    def now(self) -> datetime:
        with self._lock:
            return self._now

    def advance(self, period: timedelta | float) -> datetime:
        """기간(timedelta 또는 초)만큼 앞으로 간다. 음수는 거부한다."""
        step = period if isinstance(period, timedelta) else timedelta(seconds=period)
        if step < timedelta(0):
            raise ValueError("시계를 뒤로 돌릴 수 없습니다.")
        with self._lock:
            self._now += step
            return self._now

    def set(self, at: datetime) -> datetime:
        """정한 시각으로 옮긴다. 지금보다 앞선 시각은 거부한다."""
        target = to_local_naive(at)
        with self._lock:
            if target < self._now:
                raise ValueError(f"시계를 뒤로 돌릴 수 없습니다: {target} < {self._now}")
            self._now = target
            return self._now


class ScaledClock:
    """실제 시간이 흐르는 만큼 가상 시각이 배속으로 흐른다.

    `ticker`는 초 단위로 늘기만 하는 실제 시계 함수다. 시험에서는 가짜로 바꿔 넣는다.
    """

    def __init__(
        self,
        start: datetime,
        speed: float = 1.0,
        ticker: Callable[[], float] = time.monotonic,
    ):
        _check_speed(speed)
        self._ticker = ticker
        self._lock = threading.Lock()
        self._base_virtual = to_local_naive(start)
        self._base_real = ticker()
        self._speed = float(speed)

    @property
    def speed(self) -> float:
        return self._speed

    def now(self) -> datetime:
        with self._lock:
            return self._at(self._ticker())

    def set_speed(self, speed: float) -> None:
        """배속을 바꾼다. 바꾸는 순간의 가상 시각은 이어진다."""
        _check_speed(speed)
        with self._lock:
            real = self._ticker()
            self._base_virtual = self._at(real)
            self._base_real = real
            self._speed = float(speed)

    def _at(self, real: float) -> datetime:
        at = self._base_virtual + timedelta(seconds=(real - self._base_real) * self._speed)
        # 실제 시계 함수가 뒤로 가더라도 돌려준 시각보다 앞서지 않는다.
        self._last = max(at, getattr(self, "_last", at))
        return self._last


def _check_speed(speed: float) -> None:
    if not speed > 0:
        raise ValueError("배속은 0보다 커야 합니다.")
