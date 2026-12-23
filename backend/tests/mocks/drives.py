"""TDD용 가상 드라이브(Mock Drives) 및 외부 의존성 Mock 드라이버 모듈.

포함 항목:
- MockStorageDrive: 가상 디스크/MinIO 드라이브 (용량 상한 quota, 쓰기/읽기/삭제 장애 주입, 감사 로그)
- MockCameraDrive: 가상 RTSP/NVR 카메라 드라이브 (프레임 큐, 오프라인, 시계 드리프트, 고해상도 재확인 프레임)
- MockDetectorDriver: 시나리오 큐 기반 탐지기 (신뢰도/예외/호출 횟수 기록)
- MockSegmenterDriver: 결정론적 마스크 생성기 (예외 주입/호출 기록)
- MockNotifierDriver: Slack/SMTP/SSE 가상 수신함 (채널별 실패 주입)
- MockLLMDriver: 스크립트형 JSON 응답기 (재시도 검증, 악성 응답 시뮬레이션, egress=0 증명)
- MockHttpTransport: edge_outbox.flush() 소켓 없는 HTTP 전송 모의기
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from app.services.adapters import DetectionResult, image_size


# ---------------------------------------------------------------------------
# 1. 가상 스토리지 드라이브 (Mock Storage Drive)
# ---------------------------------------------------------------------------
@dataclass
class MockStorageDrive:
    """인메모리 가상 파일/객체 드라이브 (MinIO/로컬 디스크 대체, TDD 장애 주입 지원)."""

    max_bytes: int | None = None
    fail_on_save: Exception | None = None
    fail_on_read: Exception | None = None
    fail_on_delete: Exception | None = None
    objects: dict[str, bytes] = field(default_factory=dict)
    ops_log: list[tuple[str, str]] = field(default_factory=list)

    def used_bytes(self) -> int:
        return sum(len(v) for v in self.objects.values())

    def list_keys(self, prefix: str = "") -> list[str]:
        return sorted(k for k in self.objects if k.startswith(prefix))

    def save_bytes(self, storage_key: str, data: bytes, *, bucket: str | None = None) -> tuple[str, int, str]:
        _ = bucket
        norm = storage_key.lstrip("/")
        if self.fail_on_save is not None:
            self.ops_log.append(("save_error", norm))
            raise self.fail_on_save
        current = self.used_bytes() - len(self.objects.get(norm, b""))
        if self.max_bytes is not None and current + len(data) > self.max_bytes:
            self.ops_log.append(("save_quota_exceeded", norm))
            raise OSError(f"MockStorageDrive quota exceeded ({current + len(data)} > {self.max_bytes})")
        self.objects[norm] = bytes(data)
        self.ops_log.append(("save", norm))
        return norm, len(data), hashlib.sha256(data).hexdigest()

    def read_bytes(self, storage_key: str, *, bucket: str | None = None) -> bytes | None:
        _ = bucket
        norm = storage_key.lstrip("/")
        if self.fail_on_read is not None:
            self.ops_log.append(("read_error", norm))
            raise self.fail_on_read
        self.ops_log.append(("read", norm))
        return self.objects.get(norm)

    def delete(self, storage_key: str, *, bucket: str | None = None) -> bool:
        _ = bucket
        norm = storage_key.lstrip("/")
        if self.fail_on_delete is not None:
            self.ops_log.append(("delete_error", norm))
            raise self.fail_on_delete
        existed = norm in self.objects
        if existed:
            del self.objects[norm]
        self.ops_log.append(("delete" if existed else "delete_miss", norm))
        return existed

    def exists(self, storage_key: str, *, bucket: str | None = None) -> bool:
        _ = bucket
        return storage_key.lstrip("/") in self.objects

    def reset(self) -> None:
        self.objects.clear()
        self.ops_log.clear()
        self.fail_on_save = None
        self.fail_on_read = None
        self.fail_on_delete = None


# ---------------------------------------------------------------------------
# 2. 가상 카메라/NVR 드라이브 (Mock Camera Drive)
# ---------------------------------------------------------------------------
@dataclass
class MockCameraFrame:
    image_bytes: bytes
    captured_at: dt.datetime
    resolution: str = "640x360"
    is_available: bool = True
    error_code: str | None = None
    highres_bytes: bytes | None = None


class MockCameraDrive:
    """가상 RTSP/NVR 스트림 드라이버 (프레임 큐, 장애, 시계 드리프트, 원본 재확인 조회)."""

    def __init__(self, camera_id: str, frames: list[MockCameraFrame] | None = None) -> None:
        self.camera_id = camera_id
        self.frames: list[MockCameraFrame] = list(frames or [])
        self.pull_count = 0
        self.recheck_count = 0
        self.offline = False

    def push_frame(self, frame: MockCameraFrame) -> None:
        self.frames.append(frame)

    def pull_next_frame(self, *, clock_skew_sec: int = 0) -> MockCameraFrame:
        self.pull_count += 1
        now = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=clock_skew_sec)
        if self.offline:
            return MockCameraFrame(
                image_bytes=b"",
                captured_at=now,
                is_available=False,
                error_code="MOCK_CAMERA_OFFLINE",
            )
        if not self.frames:
            return MockCameraFrame(
                image_bytes=b"",
                captured_at=now,
                is_available=False,
                error_code="MOCK_FRAME_EMPTY",
            )
        return self.frames.pop(0)

    def fetch_highres_recheck(self, frame: MockCameraFrame) -> bytes | None:
        self.recheck_count += 1
        if self.offline:
            return None
        return frame.highres_bytes or frame.image_bytes or None


# ---------------------------------------------------------------------------
# 3. 가상 탐지기/세그멘터 드라이버
# ---------------------------------------------------------------------------
class MockDetectorDriver:
    """결과 큐·장애 주입·호출 로그를 지원하는 TDD 전용 탐지기."""

    def __init__(
        self,
        *,
        model_id: str = "mock-tdd-detector",
        model_version: str = "1.0.0-tdd",
        scripted_results: list[list[DetectionResult] | Exception] | None = None,
        default_results: list[DetectionResult] | None = None,
    ) -> None:
        self.model_id = model_id
        self.model_version = model_version
        self._queue: list[list[DetectionResult] | Exception] = list(scripted_results or [])
        self._default: list[DetectionResult] = list(default_results or [])
        self.calls: list[dict[str, Any]] = []

    def detect(
        self,
        image_bytes: bytes,
        conf_threshold: float,
        *,
        hint_detections: list[DetectionResult] | None = None,
    ) -> list[DetectionResult]:
        self.calls.append({"size": len(image_bytes), "conf": conf_threshold, "has_hint": hint_detections is not None})
        if self._queue:
            nxt = self._queue.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return [d for d in nxt if d["confidence"] >= conf_threshold or d["confidence"] >= 0.15]
        if hint_detections is not None:
            return [d for d in hint_detections if d["confidence"] >= conf_threshold or d["confidence"] >= 0.15]
        return list(self._default)


class MockSegmenterDriver:
    def __init__(self, *, model_id: str = "mock-tdd-mobilesam", fail_with: Exception | None = None) -> None:
        self.model_id = model_id
        self.fail_with = fail_with
        self.calls: list[tuple[int, int, tuple[float, float]]] = []

    def segment_from_point(self, image: bytes, point_xy: tuple[float, float]) -> list[list[float]]:
        width, height = image_size(image)
        self.calls.append((width, height, point_xy))
        if self.fail_with is not None:
            raise self.fail_with
        cx, cy = point_xy
        return [
            [max(0.0, cx - 25.0), max(0.0, cy - 30.0)],
            [min(float(width), cx + 25.0), max(0.0, cy - 30.0)],
            [min(float(width), cx + 25.0), min(float(height), cy + 30.0)],
            [max(0.0, cx - 25.0), min(float(height), cy + 30.0)],
        ]


# ---------------------------------------------------------------------------
# 4. 가상 알림 수신함 드라이버
# ---------------------------------------------------------------------------
class MockNotifierDriver:
    def __init__(self, *, fail_channels: set[str] | None = None) -> None:
        self.fail_channels = {c.upper() for c in (fail_channels or set())}
        self.sent_messages: list[dict[str, Any]] = []

    def send(self, channel: str, title: str, message: str, *, to: list[str] | None = None) -> tuple[str, str | None]:
        ch = channel.upper()
        self.sent_messages.append({"channel": ch, "title": title, "message": message, "to": to})
        if ch in self.fail_channels:
            return "FAILED", f"MOCK_CHANNEL_FAILURE:{ch}"
        return "SENT", None


# ---------------------------------------------------------------------------
# 5. 가상 LLM 드라이버
# ---------------------------------------------------------------------------
class MockLLMDriver:
    """외부 호출 0건을 보장하는 스크립트형 LLM 응답기."""

    def __init__(
        self,
        *,
        query_plans: list[tuple[dict[str, Any], str] | Exception] | None = None,
        config_drafts: list[tuple[dict[str, Any], str] | Exception] | None = None,
    ) -> None:
        self._query_plans = list(query_plans or [])
        self._config_drafts = list(config_drafts or [])
        self.query_prompts: list[str] = []
        self.draft_prompts: list[str] = []
        self.external_egress_bytes = 0

    def generate_query_plan(self, prompt: str, terms=()) -> tuple[dict[str, Any], str]:
        self.query_prompts.append(prompt)
        if self._query_plans:
            nxt = self._query_plans.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt
        return (
            {"table": "events", "filters": {"alert_level": "PRIORITY"}, "limit": 20, "summary_ko": "mock query"},
            "mock-tdd-llm",
        )

    def generate_config_draft(self, prompt: str) -> tuple[dict[str, Any], str]:
        self.draft_prompts.append(prompt)
        if self._config_drafts:
            nxt = self._config_drafts.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt
        return (
            {
                "doc_type": "RULE_CALIB_CHANGE",
                "target_type": "ZONE_RULE",
                "proposed_changes": {"safety_margin_cm": 75.0, "cooldown_sec": 300},
                "rationale": f"TDD draft: {prompt[:80]}",
            },
            "mock-tdd-llm",
        )


# ---------------------------------------------------------------------------
# 6. Edge Outbox 소켓 없는 HTTP Transport 모의기
# ---------------------------------------------------------------------------
class MockHttpTransport:
    def __init__(self, responses: list[int | Exception] | None = None) -> None:
        self._responses = list(responses or [])
        self.requests: list[dict[str, Any]] = []

    def __call__(self, url: str, body: bytes, headers: dict[str, str], timeout_sec: float) -> int:
        decoded: Any
        try:
            decoded = json.loads(body.decode("utf-8"))
        except Exception:
            decoded = None
        self.requests.append({"url": url, "headers": dict(headers), "payload": decoded, "timeout_sec": timeout_sec})
        if self._responses:
            nxt = self._responses.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return int(nxt)
        return 200
