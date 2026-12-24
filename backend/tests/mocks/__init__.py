"""TDD용 Mock 드라이브 · Mock 데이터 · Mock 모듈 패키지.

실제 외부 의존성(MinIO, RTSP/NVR, YOLOv8/ONNX, MobileSAM, Ollama, Slack/SMTP, HTTP)을
완전히 대체하며, 장애 주입(fault injection)과 호출 이력 검증을 지원합니다.
"""

from .drives import (
    MockCameraDrive,
    MockDetectorDriver,
    MockHttpTransport,
    MockLLMDriver,
    MockNotifierDriver,
    MockSegmenterDriver,
    MockStorageDrive,
)

__all__ = [
    "MockCameraDrive",
    "MockDetectorDriver",
    "MockHttpTransport",
    "MockLLMDriver",
    "MockNotifierDriver",
    "MockSegmenterDriver",
    "MockStorageDrive",
]
