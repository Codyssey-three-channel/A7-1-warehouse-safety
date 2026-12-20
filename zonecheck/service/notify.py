"""알림 보내기. 점검 루프는 `Notifier` 약속만 안다. ref: D-12의 결정 5·11번

첫 구현은 화면이다. 알림을 저장해 두면 화면이 가져가서 배너, 소리, 열린 목록으로 보여 준다.
메신저나 메일은 같은 약속으로 나중에 끼운다(D-13).
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from zonecheck.core.types import VALUE_LABELS, Event, Notice, NoticeKind, Zone
from zonecheck.service.store import Store

NOTICE_KIND_LABELS = {
    NoticeKind.FIRST: "확인 필요",
    NoticeKind.REPEAT: "다시 알림",
}


@runtime_checkable
class Notifier(Protocol):
    """알림 하나를 전달한다. 구역이 지워졌거나 사건을 찾지 못하면 None이 온다."""

    name: str

    def send(self, notice: Notice, zone: Zone | None, event: Event | None) -> None: ...


class StoreNotifier:
    """저장만 한다. 화면이 알림 목록을 읽어 간다. ref: D-12의 결정 11번"""

    name = "screen"

    def __init__(self, store: Store) -> None:
        self._store = store
        self.last_id: int | None = None  # 마지막으로 저장한 알림의 id

    def send(self, notice: Notice, zone: Zone | None, event: Event | None) -> None:
        self.last_id = self._store.add_notice(notice)


def notice_text(notice: Notice, zone: Zone | None) -> str:
    """알림 한 줄. 예: '비상구 앞 · 물건 있음 · 확인 필요'"""
    name = zone.name if zone is not None else notice.zone_id
    return f"{name} · {VALUE_LABELS[notice.value]} · {NOTICE_KIND_LABELS[notice.kind]}"
