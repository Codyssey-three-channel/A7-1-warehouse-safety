"""구역 판정기: 모델을 바꿔 끼우는 단위 (통합 명세 A10).

사진과 구역을 받아 구역 상태, 물건 목록, 근거를 돌려준다. 두 단계로 나눈다.
- look: 사진에서 물건을 찾는다. 모델마다 다르고 비싸다. 결과를 저장해 두었다가 화면이 그대로면 다시 쓴다.
- judge: 찾은 물건을 구역 규칙에 대 본다. 모든 모델이 같은 규칙(app.services.geometry)을 쓴다.

look이 CannotInspect를 던지면 그 사진은 "볼 수 없음"이다. 정상으로 바꾸지 않는다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - cheol zonecheck/judge/base.py 74~79행 (커밋 dd4f949): 판정 방식을 바꿔 끼우는 틀. 물건 목록과 바닥 위치도 돌려준다.
# - cheol zonecheck/judge/floor.py 353~413행 (커밋 dd4f949): 빈 바닥 기준 사진과 비교하기. 탐지 모델에 더해서 쓴다.
# - cheol zonecheck/judge/detect.py 120~162행 (커밋 dd4f949): 다른 물건과 수량 다름.

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.core.config import get_settings
from app.services.adapters import DetectionResult, DetectorAdapter, get_detector_adapter, known_classes
from app.services.change_gate import changed_boxes, is_usable_photo
from app.services.geometry import UNKNOWN_OBJECT, evaluate_zone_detections, extract_footpoint_px, point_in_polygon


class CannotInspect(Exception):
    """이 사진으로는 판정할 수 없다. code는 점검 기록의 error_code가 된다."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ZoneSpec:
    rule_type: str
    polygon: list[tuple[float, float]]
    target_classes: list[str]
    homography: list[list[float]] | None = None
    safety_margin_cm: float = 0.0
    boundary_tolerance_cm: float = 10.0
    expected_qty: int | None = None
    max_qty: int | None = None
    check_other_items: bool = False
    is_priority: bool = False
    item_margins_cm: dict[str, float] = field(default_factory=dict)  # 물건별 안전 거리
    allowed_classes: frozenset[str] = frozenset()  # 이 구역에 등록된 다른 물건. "다른 물건"으로 알리지 않는다
    # 같은 화면의 다른 지정석: (구역, 그 자리에 둘 물건 종류). 거기 놓인 물건은 이 지정석의 이탈이 아니다
    other_homes: tuple[tuple[list[tuple[float, float]], frozenset[str]], ...] = ()


@dataclass(frozen=True)
class ZoneResult:
    verdict: str
    absence_subtype: str | None
    items: list[dict[str, Any]]  # 물건마다 상자, 발점, 선까지의 거리
    detected_qty: int
    other_items: list[str] = field(default_factory=list)
    offenders: list[str] = field(default_factory=list)  # 선을 넘거나 걸친 물건의 이름


def _at_other_home(d: DetectionResult, zone: ZoneSpec) -> bool:
    foot, name = extract_footpoint_px(d["bbox_xyxy"], d.get("mask_polygon")), str(d["class_name"]).strip().lower()
    if point_in_polygon(foot, zone.polygon):
        return False
    return any(name in classes and point_in_polygon(foot, polygon) for polygon, classes in zone.other_homes)


def judge(detections: Iterable[DetectionResult], zone: ZoneSpec) -> ZoneResult:
    if zone.rule_type == "KEEP_IN":
        detections = [d for d in detections if not _at_other_home(d, zone)]
    res = evaluate_zone_detections(
        rule_type=zone.rule_type,
        zone_polygon_px=zone.polygon,
        target_classes=zone.target_classes,
        detections=list(detections),
        homography_matrix=zone.homography,
        safety_margin_cm=zone.safety_margin_cm,
        boundary_tolerance_cm=zone.boundary_tolerance_cm,
        expected_qty=zone.expected_qty,
        max_qty=zone.max_qty,
        check_other_items=zone.check_other_items,
        is_priority_safety=zone.is_priority,
        item_margins_cm=zone.item_margins_cm,
        allowed_classes=zone.allowed_classes,
    )
    return ZoneResult(res["verdict"], res["absence_subtype"], res["matched_detections"], res["detected_qty"], res["other_items"], res["offenders"])


# 참고: cheol zonecheck/judge/base.py의 Inspector(74행)를 참고했다.
class ZoneInspector(Protocol):
    model_id: str
    model_version: str
    confidence: float

    def look(self, photo: bytes, *, hints: list[DetectionResult] | None = None) -> list[DetectionResult]: ...

    def cannot_find(self, zone: ZoneSpec) -> set[str]: ...


class DetectorInspector:
    """후보 ①②: 탐지 모델 하나로 물건을 찾는다."""

    def __init__(self, detector: DetectorAdapter, confidence: float) -> None:
        self._detector, self.confidence = detector, confidence
        self.model_id, self.model_version = detector.model_id, detector.model_version

    def cannot_find(self, zone: ZoneSpec) -> set[str]:
        """구역의 대상 중 모델이 배우지 않은 물건. 있으면 "안 보인다"를 "없다"로 읽을 수 없다."""
        known = known_classes(self._detector)
        return set() if known is None else {c.strip().lower() for c in zone.target_classes} - known

    def look(self, photo: bytes, *, hints: list[DetectionResult] | None = None) -> list[DetectionResult]:
        if hints is None and not is_usable_photo(photo):
            raise CannotInspect("LOW_QUALITY")
        return self._detector.detect(photo, self.confidence, hint_detections=hints)


# 참고: cheol zonecheck/judge/aligned.py와 floor.py의 기준 사진 비교를 참고했다.
class ReferenceInspector(DetectorInspector):
    """후보 ③: 탐지 모델에 더해, 빈 바닥 기준 사진과 달라진 곳을 '종류를 모르는 물건'으로 돌려준다.

    모델이 배우지 않은 물건도 비워 둘 곳에서는 놓치지 않으려는 방식이다. 지정석의 수량과 종류는 탐지 모델만 본다.
    """

    def __init__(self, detector: DetectorAdapter, confidence: float, load_reference: Callable[[], bytes | None]) -> None:
        super().__init__(detector, confidence)
        self.model_id = f"reference+{detector.model_id}"
        self._load_reference = load_reference

    def cannot_find(self, zone: ZoneSpec) -> set[str]:
        # 비워 둘 곳에서는 배우지 않은 물건도 바닥이 달라진 것으로 찾는다
        return set() if zone.rule_type == "KEEP_OUT" else super().cannot_find(zone)

    def look(self, photo: bytes, *, hints: list[DetectionResult] | None = None) -> list[DetectionResult]:
        found = super().look(photo, hints=hints)
        if hints is not None:
            return found
        reference = self._load_reference()
        if reference is None:
            raise CannotInspect("NO_REFERENCE_PHOTO")
        boxes, reason = changed_boxes(reference, photo)
        if boxes is None:
            raise CannotInspect(f"REFERENCE_{reason}")
        unknown: list[DetectionResult] = [
            {"class_name": UNKNOWN_OBJECT, "confidence": 1.0, "bbox_xyxy": box, "mask_polygon": None}
            for box in boxes
            if not any(_covered(box, d["bbox_xyxy"]) for d in found)
        ]
        return found + unknown


def _covered(box: list[float], by: list[float]) -> bool:
    """box의 절반 이상이 by 안에 있으면 같은 물건으로 본다."""
    w = min(box[2], by[2]) - max(box[0], by[0])
    h = min(box[3], by[3]) - max(box[1], by[1])
    return w > 0 and h > 0 and w * h >= 0.5 * (box[2] - box[0]) * (box[3] - box[1])


def get_zone_inspector(load_reference: Callable[[], bytes | None] = lambda: None) -> ZoneInspector:
    settings = get_settings()
    detector, confidence = get_detector_adapter(), settings.detector_confidence
    if settings.zone_inspector == "reference":
        return ReferenceInspector(detector, confidence, load_reference)
    return DetectorInspector(detector, confidence)
