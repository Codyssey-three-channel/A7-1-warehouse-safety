"""임계값과 설정을 한곳에 모은다. 값마다 근거가 된 결정 번호와 누가 정했는지를 적는다.

모두 사업장이 고칠 수 있는 설정값이고, 현장에서 확인한 값은 하나도 없다(A-12).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from zonecheck.core.types import Importance, ZoneKind


@dataclass(frozen=True)
class EventSettings:
    # 알림에 필요한 정상 아닌 사진 수. ref: D-10 (저장소 주인. 시제품의 헛경보가 모두 한 장짜리였다)
    min_abnormal_photos: int = 2
    # 닫힌 뒤 점검 몇 번 안에 다시 정상이 아니면 같은 사건으로 잇는가. ref: D-10 (AI 초기값)
    merge_within_checks: int = 3
    # 마지막 사진 뒤 점검 몇 번이 지나면 '사진 없음'으로 보는가. ref: D-10 (AI 초기값)
    no_photo_after_checks: int = 3
    # 중요 구역의 '볼 수 없음'을 알리는 때: 허용 시간과 이 값 중 큰 쪽. ref: D-10 (AI 초기값)
    unseen_notice_floor: timedelta = timedelta(minutes=10)
    # 중요 구역의 '확인 필요'를 다시 알리는 간격. ref: D-10 (간격은 AI 초기값, 다시 알리기로 한 것은 저장소 주인)
    renotify_every: timedelta = timedelta(hours=1)


@dataclass(frozen=True)
class ZoneDefaults:
    check_interval: timedelta
    grace: timedelta


# 구역을 등록할 때 채우는 초기값. ref: D-10의 초기값 표 (점검 주기는 모두 AI 초기값)
ZONE_DEFAULTS: dict[tuple[ZoneKind, Importance], ZoneDefaults] = {
    # 비상구 앞. 허용 시간 0은 AI 초기값
    (ZoneKind.KEEP_CLEAR, Importance.HIGH): ZoneDefaults(timedelta(minutes=1), timedelta(0)),
    # 통로. 30분은 저장소 주인의 회의 발언
    (ZoneKind.KEEP_CLEAR, Importance.NORMAL): ZoneDefaults(timedelta(minutes=5), timedelta(minutes=30)),
    # 소화기 자리. 통로의 값을 AI가 옮겨 썼다
    (ZoneKind.HOME, Importance.HIGH): ZoneDefaults(timedelta(minutes=5), timedelta(minutes=30)),
    # 대차, 통. 4시간은 회의에서 나온 예시
    (ZoneKind.HOME, Importance.NORMAL): ZoneDefaults(timedelta(minutes=10), timedelta(hours=4)),
}
