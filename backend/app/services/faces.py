"""얼굴 전용 모델(YuNet)로 얼굴을 찾는다. 밖으로 나가는 사진을 가릴 때와 사람이 있는 사진을 거를 때 쓴다 (B2).

판정 모델은 창고에서 온몸이 나온 사람만 배워, 가까이 찍힌 사람을 거의 찾지 못한다. 잰 결과: docs/face_blur_check.md
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.

from __future__ import annotations

import math
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.config import get_settings

BLUR_SCORE = 0.3  # 가릴 때. 놓치는 것보다 더 가리는 편이 낫다
PERSON_SCORE = 0.8  # 사람이 있다고 거절할 때. 헛것으로 사진을 막지 않게 높게 둔다
SIZES = (640, 1280)  # 긴 변의 길이. 작은 얼굴과 큰 얼굴을 모두 찾으려고 두 번 본다
MARGIN = 0.2  # 얼굴 네모를 사방으로 넓히는 비율
_LOCK = threading.Lock()


MAX_BOXES = 20  # 담당자가 사진 한 장에 직접 그릴 수 있는 네모 수


def check_boxes(boxes: list[list[float]]) -> list[list[float]]:
    """담당자가 그린 네모 [x1, y1, x2, y2](픽셀)인지 본다. 잘못된 값을 조용히 넘기면 얼굴이 안 가려진 채 나간다."""
    for b in boxes:
        if len(b) != 4 or not all(math.isfinite(v) and v >= 0 for v in b) or b[2] - b[0] < 1 or b[3] - b[1] < 1:
            raise ValueError("가릴 네모가 올바르지 않습니다.")
    return boxes


class FaceModelMissing(Exception):
    """사용자에게 보여 줄 말을 담는다."""


@lru_cache(maxsize=1)
def _load(path: str) -> Any:
    import cv2

    return cv2.FaceDetectorYN.create(path, "", (320, 320), BLUR_SCORE, 0.3, 500)


def find_faces(image_bytes: bytes, min_score: float) -> list[list[float]]:
    """조금 넓힌 얼굴 네모 [x1, y1, x2, y2]의 목록. 모의 탐지기로 도는 시연에서는 합성 장면만 쓰므로 찾지 않는다."""
    settings = get_settings()
    path = settings.face_model_path
    if not path and settings.detector_backend.lower() == "mock":
        return []
    if not path or not Path(path).is_file():
        raise FaceModelMissing("얼굴 찾기 모델이 없어 사진에 얼굴이 있는지 확인할 수 없습니다. 관리자에게 FACE_MODEL_PATH 설정을 요청하세요.")
    try:
        import cv2
        import numpy as np
    except ImportError as exc:
        raise FaceModelMissing("얼굴 찾기에 필요한 OpenCV가 서버에 없습니다. WITH_DETECTOR=1로 이미지를 다시 만드세요.") from exc

    frame = cv2.imdecode(np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        raise ValueError("사진을 읽을 수 없습니다.")
    boxes = []
    model = _load(path)
    for size in SIZES:
        scale = size / max(frame.shape[:2])
        resized = cv2.resize(frame, None, fx=scale, fy=scale)
        with _LOCK:  # 사진 크기를 모델에 먼저 알려 주어야 해서 한 번에 한 장만 본다
            model.setInputSize((resized.shape[1], resized.shape[0]))
            _, rows = model.detect(resized)
        for row in [] if rows is None else rows:
            if row[-1] >= min_score:
                x, y, w, h = (float(v) / scale for v in row[:4])
                boxes.append([x - w * MARGIN, y - h * MARGIN, x + w * (1 + MARGIN), y + h * (1 + MARGIN)])
    return boxes
