"""SSE 실시간 푸시 인메모리 브로커 (운영 시 Redis Pub/Sub 교체 슬롯)."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/services/pubsub.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from typing import Any


class EventBroker:
    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[str]]] = defaultdict(set)
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self, site_id: str) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=100)
        self._subscribers[site_id].add(q)
        return q

    def unsubscribe(self, site_id: str, q: asyncio.Queue[str]) -> None:
        self._subscribers[site_id].discard(q)

    def publish(self, site_id: str, event_type: str, payload: dict[str, Any]) -> None:
        msg = json.dumps({"type": event_type, "data": payload}, ensure_ascii=False, default=str)
        queues = list(self._subscribers.get(site_id, ()))
        for q in queues:
            if self._loop and self._loop.is_running():
                def _put(queue=q, data=msg) -> None:
                    try:
                        queue.put_nowait(data)
                    except asyncio.QueueFull:
                        pass
                self._loop.call_soon_threadsafe(_put)
            else:
                try:
                    q.put_nowait(msg)
                except asyncio.QueueFull:
                    pass


broker = EventBroker()
