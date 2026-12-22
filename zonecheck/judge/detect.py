"""물건을 찾는 탐지로 지정석의 종류와 개수에 답한다(질문 4·5). ref: D-08의 결정 4번

탐지 모델은 `Detector` 모양만 맞추면 바꿔 끼울 수 있다. 지금은 미리 계산해 저장한 결과를 읽는 것 하나다.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np

from zonecheck.core.types import Value, Zone
from zonecheck.judge.base import Change, Question, Verdict
from zonecheck.judge.params import DetectParams

DETECTIONS_FORMAT = "zonecheck-detections/1"

# 탐지할 종류와 화면에 쓰는 이름. 종류는 D-08의 결정 4번에 정한 넷이다
KIND_LABELS = {"box": "상자", "drum": "통", "cart": "대차", "pallet": "팔레트"}
# 관리자가 '있어야 할 것'에 적을 수 있는 다른 이름 (AI 초기값)
_ALIASES = {"박스": "box", "종이상자": "box", "골판지상자": "box", "드럼": "drum", "드럼통": "drum", "평대차": "cart", "파레트": "pallet"}


def kind_of(item: str) -> str | None:
    """등록한 이름을 탐지할 종류로 바꾼다. 모르는 이름(소화기 등)이면 None."""
    name = "".join(item.split()).lower()
    if name in KIND_LABELS:
        return name
    return next((k for k, label in KIND_LABELS.items() if label == name), _ALIASES.get(name))


@dataclass(frozen=True)
class Detection:
    kind: str
    box: tuple[float, float, float, float]  # 받은 사진의 화소 좌표 (x1, y1, x2, y2)
    score: float


class Detector(Protocol):
    name: str
    version: str
    precomputed: bool  # 사진을 받은 때 계산하지 않고 저장해 둔 결과를 읽는가. 화면에 밝힌다

    def detect(self, image: np.ndarray) -> Sequence[Detection] | None:
        """사진에서 찾은 물건들. 이 사진에 답할 수 없으면 None(하나도 못 찾은 것은 빈 목록)."""


def photo_key(image: np.ndarray) -> str:
    """사진의 화소로 만든 열쇠. 파일 이름과 촬영 시각을 바꿔 복사해도 같다."""
    return hashlib.sha256(repr(image.shape).encode() + np.ascontiguousarray(image).tobytes()).hexdigest()


class StoredDetector:
    """미리 계산해 저장한 탐지 결과를 화소가 같은 사진에 돌려준다. 저장하지 않은 사진에는 답하지 않는다."""

    version = "1"
    precomputed = True

    def __init__(self, model: str, photos: Mapping[str, Sequence[Detection]]):
        self.name = f"stored-{model}"
        self._photos = {k: tuple(v) for k, v in photos.items()}

    @classmethod
    def load(cls, path: Path) -> StoredDetector:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"저장된 탐지 결과를 읽지 못했습니다: {path} ({error})") from error
        if not isinstance(data, dict) or data.get("format") != DETECTIONS_FORMAT:
            raise ValueError(f"저장된 탐지 결과의 형식이 {DETECTIONS_FORMAT}이 아닙니다: {path}")
        photos = {
            key: [Detection(b["cls"], tuple(map(float, b["xyxy"])), float(b["score"])) for b in photo["boxes"]]
            for key, photo in data["photos"].items()
        }
        return cls(data["model"], photos)

    def detect(self, image: np.ndarray) -> Sequence[Detection] | None:
        return self._photos.get(photo_key(image))


class DetectionJudge:
    """지정석 안에 선 물건을 종류별로 세어 등록한 것과 견준다."""

    version = "1"
    answers = frozenset({Question.ITEM_KIND, Question.COUNT})

    def __init__(self, detector: Detector, params: DetectParams | None = None):
        self.detector = detector
        self.params = params or DetectParams()
        self.name = f"detect-{detector.name}"
        self._last: tuple | None = None  # (사진, 지문, 탐지 결과). 한 사진의 구역들이 나눠 쓴다

    def can_answer(self, zone: Zone) -> bool:
        return zone.expected is not None and kind_of(zone.expected.item) is not None

    def judge(self, reference: np.ndarray, image: np.ndarray, zone: Zone, change: Change, question: Question) -> Verdict:
        if question not in self.answers:
            raise ValueError(f"{self.name}은 이 질문에 답하지 않는다: {question.value}")
        kind = kind_of(zone.expected.item) if zone.expected is not None else None
        if kind is None:
            raise ValueError(f"구역 {zone.id}에 탐지할 종류가 등록되어 있지 않다")
        source = "미리 계산한 탐지 결과" if self.detector.precomputed else "탐지 결과"
        evidence: dict = {"detector": self.detector.name, "precomputed": self.detector.precomputed}
        found = self._detect(image)
        if found is None:
            # 답할 수 없다는 것을 정상으로 읽지 않게 표시한다. 어떻게 할지는 흐름(inspector)이 정한다
            return Verdict(Value.NORMAL, None, None, {**evidence, "answered": False, "note": "이 사진에는 저장된 탐지 결과가 없다"})
        inside = [d for d in found if d.score >= self.params.min_score and self._stands_in(d, zone, change)]
        counts = Counter(d.kind for d in inside)
        seen = ", ".join(f"{KIND_LABELS.get(k, k)} {n}개" for k, n in counts.items()) or "찾은 물건 없음"
        n, label = counts[kind], KIND_LABELS[kind]
        evidence |= {"answered": True, "counts": dict(counts), "note": f"{source}: {seen} (등록한 것은 {label})"}
        if question is Question.ITEM_KIND:
            if n:
                return Verdict(Value.NORMAL, None, self._confidence(inside, kind), evidence)
            confidence = round(max((d.score for d in inside), default=0.0), 3) if inside else None
            return Verdict(Value.WRONG_ITEM, None, confidence, evidence)
        low, high = zone.expected.min_count, zone.expected.max_count
        wanted = f"{low}개" if low == high else " ".join(t for t, v in ((f"최소 {low}개", low), (f"최대 {high}개", high)) if v is not None)
        evidence["note"] = f"{source}: {seen}" + (f" (등록한 것은 {label} {wanted})" if low is not None or high is not None else "")
        wrong = (low is not None and n < low) or (high is not None and n > high)
        return Verdict(Value.COUNT_MISMATCH if wrong else Value.NORMAL, None, self._confidence(inside, kind), evidence)

    def _detect(self, image: np.ndarray) -> Sequence[Detection] | None:
        mark = hash(image[::31, ::37].tobytes())
        if self._last is None or self._last[0] is not image or self._last[1] != mark:
            self._last = (image, mark, self.detector.detect(image))
        return self._last[2]

    def _stands_in(self, d: Detection, zone: Zone, change: Change) -> bool:
        """물건이 선 자리(아랫변 가운데에서 조금 위)가 구역 안인가."""
        polygon = np.asarray(zone.polygon, float)
        if change.warp is not None:  # 구역은 기준 사진의 좌표, 탐지는 받은 사진의 좌표에 있다
            polygon = polygon @ change.warp[:, :2].T + change.warp[:, 2]
        x1, y1, x2, y2 = d.box
        point = ((x1 + x2) / 2, y2 - self.params.foot_lift * (y2 - y1))
        return cv2.pointPolygonTest(polygon.astype(np.float32), point, False) >= 0

    @staticmethod
    def _confidence(inside: Sequence[Detection], kind: str) -> float | None:
        scores = [d.score for d in inside if d.kind == kind]
        return round(min(scores), 3) if scores else None
