"""바닥 위치를 가르는 판정 자리. ref: D-08의 결정 3·6번, D-09의 결정 1·2번

비스듬히 내려다보는 카메라에서는 구역 밖에 세운 키 큰 물건도 화면에서 구역을 가린다.
물건이 바닥에 닿는 곳은 달라진 덩어리의 맨 아래 경계에 있으므로, 그 경계가 구역 안인지로 가른다.

- 아래 경계: 덩어리의 열마다 가장 아래에 있는 화소.
- 접지 화소: 아래 경계에서 사진 아래 가장자리에 닿은 열(잘림)과 기울기가 가파른 열(물건의 옆 윤곽)을 뺀 것.
- 접지 화소는 구역 선까지의 거리로 '안', '밖', '선 위'(마진 안)로 나눈다.

같은 파일의 ScreenJudge는 화면 기준(구역이 달라졌으면 곧 물건 있음)이고 평가에서 견주는 데만 쓴다.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from zonecheck.core.geometry import polygon_mask, signed_distance
from zonecheck.core.types import UnseenReason, Value, Zone, ZoneKind
from zonecheck.judge.base import Change, Question, Verdict
from zonecheck.judge.params import FloorParams, ScreenParams


@dataclass(frozen=True)
class _Blob:
    """구역과 겹친 달라진 덩어리 하나. 길이와 넓이는 계산 크기의 화소다."""

    area: int
    overlap: int  # 구역과 겹친 넓이
    box: tuple[int, int, int, int]  # x0, y0, x1, y1 (끝 포함)
    edge: int  # 아래 경계의 화소 수(덩어리의 열 수)
    cut: int  # 사진 아래 가장자리에 닿은 열
    steep: int  # 기울기가 가팔라 뺀 열
    inside: int
    on_line: int
    outside: int

    @property
    def contact(self) -> int:
        return self.inside + self.on_line + self.outside

    def ratio(self, count: int) -> float:
        return count / self.contact if self.contact else 0.0


def _shrink_mask(mask: np.ndarray, work_width: int) -> tuple[np.ndarray, float]:
    """달라진 화소의 지도를 계산 너비로 줄인다. (지도, 줄인 비율)을 돌려준다."""
    h, w = mask.shape[:2]
    small = mask.astype(np.uint8)
    if w <= work_width:
        return small, 1.0
    scale = work_width / w
    return cv2.resize(small, (work_width, round(h * scale)), interpolation=cv2.INTER_NEAREST), scale


def _slopes(bottom: np.ndarray, window: int) -> np.ndarray:
    """아래 경계의 열마다 기울기(세로/가로)의 크기."""
    n = len(bottom)
    index = np.arange(n)
    lo, hi = np.maximum(index - window, 0), np.minimum(index + window, n - 1)
    return np.abs(bottom[hi] - bottom[lo]) / np.maximum(hi - lo, 1)


def _fill_columns(mask: np.ndarray) -> np.ndarray:
    """덩어리마다 열의 맨 위 화소와 맨 아래 화소 사이를 채운다.

    물건의 색이 바닥과 비슷한 곳은 달라진 화소가 비어 구멍이 나고, 구멍 속의 조각이 따로 떨어진 덩어리가 된다.
    채우면 그런 조각이 제 덩어리에 붙는다. 열마다 가장 아래 화소는 그대로다.
    """
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    filled = mask.copy()
    for label in range(1, count):
        x0, y0, w, h, _ = (int(v) for v in stats[label])
        if h < 3:
            continue
        part = labels[y0 : y0 + h, x0 : x0 + w] == label
        top = np.argmax(part, axis=0)
        bottom = h - 1 - np.argmax(part[::-1], axis=0)
        rows = np.arange(h)[:, None]
        filled[y0 : y0 + h, x0 : x0 + w] |= ((rows >= top) & (rows <= bottom)).astype(np.uint8)
    return filled


def find_blobs(mask: np.ndarray, zone: Zone, params: FloorParams) -> tuple[list[_Blob], float, float]:
    """구역과 겹친 덩어리들, 덩어리가 덮은 구역의 비율, 줄인 비율을 돌려준다."""
    small, scale = _shrink_mask(mask, params.work_width)
    polygon = np.asarray(zone.polygon, float) * scale
    inside_zone = polygon_mask(polygon, small.shape)
    zone_area = int(inside_zone.sum())
    if zone_area == 0:
        return [], 0.0, scale
    count, labels, stats, _ = cv2.connectedComponentsWithStats(_fill_columns(small), connectivity=8)
    overlaps = np.bincount(labels[inside_zone], minlength=count)
    least = max(1.0, params.min_blob_ratio * zone_area)
    bottom_row = small.shape[0] - 1
    blobs, covered = [], 0
    for label in range(1, count):
        if overlaps[label] < least:
            continue
        x0, y0, w, h, area = (int(v) for v in stats[label])
        part = labels[y0 : y0 + h, x0 : x0 + w] == label
        bottom = y0 + h - 1 - np.argmax(part[::-1], axis=0)  # 열마다 가장 아래 화소의 y
        cut = bottom >= bottom_row
        steep = (_slopes(bottom.astype(float), params.slope_window) > params.max_slope) & ~cut
        keep = ~cut & ~steep
        distance = signed_distance(polygon, np.column_stack([x0 + np.flatnonzero(keep), bottom[keep]]))
        blobs.append(
            _Blob(
                area=area,
                overlap=int(overlaps[label]),
                box=(x0, y0, x0 + w - 1, y0 + h - 1),
                edge=w,
                cut=int(cut.sum()),
                steep=int(steep.sum()),
                inside=int((distance >= params.margin_px).sum()),
                on_line=int((np.abs(distance) < params.margin_px).sum()),
                outside=int((distance <= -params.margin_px).sum()),
            )
        )
        covered += int(overlaps[label])
    return blobs, covered / zone_area, scale


def _unseen(change: Change) -> Verdict:
    return Verdict(Value.UNSEEN, change.reason or UnseenReason.UNDECIDED, None, {"note": "거름망이 비교하지 못했다"})


class BottomEdgeJudge:
    """달라진 덩어리의 아래 경계가 구역 안인지로 판정한다(바닥 기준)."""

    name = "bottom-edge"
    version = "1"
    answers = frozenset({Question.FLOOR_INSIDE, Question.SEAT_EMPTY})

    def __init__(self, params: FloorParams | None = None):
        self.params = params or FloorParams()

    def judge(self, reference: np.ndarray, image: np.ndarray, zone: Zone, change: Change, question: Question) -> Verdict:
        if question not in self.answers:
            raise ValueError(f"{self.name}은 이 질문에 답하지 않는다: {question.value}")
        if not change.usable:
            return _unseen(change)
        if question is Question.SEAT_EMPTY:
            return self._seat_empty(change)
        if not change.changed:
            return Verdict(Value.NORMAL, None, _clear_confidence(change), {"note": "달라진 곳이 없다"})
        if change.mask is None:
            return Verdict(Value.UNSEEN, UnseenReason.UNDECIDED, None, {"note": "달라진 화소의 지도가 없다"})
        blobs, covered, scale = find_blobs(change.mask, zone, self.params)
        if zone.kind is ZoneKind.HOME:
            return self._over_line(blobs, covered, scale)
        return self._floor_inside(blobs, covered, scale)

    # ---- 질문별 규칙 ----

    def _seat_empty(self, change: Change) -> Verdict:
        """지정석의 기준은 빈 바닥이다. 달라지지 않았으면 비었고, 달라졌으면 무언가 있다."""
        evidence = {"score": round(change.score, 4)}
        if not change.changed:
            return Verdict(Value.EMPTY_HOME, None, _clear_confidence(change), {**evidence, "note": "빈 바닥과 같다"})
        return Verdict(Value.NORMAL, None, round(0.5 + 0.5 * min(1.0, change.score), 3), {**evidence, "note": "빈 바닥과 다르다"})

    def _floor_inside(self, blobs: list[_Blob], covered: float, scale: float) -> Verdict:
        """비워 둘 곳: 물건의 바닥이 조금이라도 들어와 있는가."""
        p = self.params
        base = {"blobs": len(blobs), "covered": round(covered, 3)}
        entered = [b for b in blobs if b.inside >= p.min_contact_px and b.ratio(b.inside) >= p.min_inside_ratio]
        if entered:
            blob = max(entered, key=lambda b: b.ratio(b.inside))
            evidence = {**base, **_describe(blob, scale), "note": "물건의 바닥이 구역 안에 있다"}
            return Verdict(Value.OBJECT_PRESENT, None, round(0.5 + 0.5 * blob.ratio(blob.inside), 3), evidence)
        if not blobs:
            return Verdict(Value.UNSEEN, UnseenReason.UNDECIDED, None, {**base, "note": "달라졌지만 덩어리를 이루지 않는다"})
        cut = [b for b in blobs if b.cut >= max(1, p.min_cut_ratio * b.edge)]
        if cut:
            blob = max(cut, key=lambda b: b.overlap)
            evidence = {**base, **_describe(blob, scale), "cut": True, "note": "덩어리가 사진 아래에서 잘려 바닥을 볼 수 없다"}
            return Verdict(Value.UNSEEN, UnseenReason.OCCLUDED, None, evidence)
        # 안이라고 하기엔 모자라지만 선 위의 화소까지 치면 들어온 것일 수 있는 덩어리, 접지 화소가 남지 않은 덩어리
        vague = [
            b
            for b in blobs
            if b.contact < p.min_contact_px
            or (b.inside + b.on_line >= p.min_contact_px and b.ratio(b.inside + b.on_line) >= p.min_inside_ratio)
        ]
        if vague:
            blob = max(vague, key=lambda b: b.overlap)
            evidence = {**base, **_describe(blob, scale), "note": "바닥이 구역 선에 걸려 안인지 밖인지 가를 수 없다"}
            return Verdict(Value.UNSEEN, UnseenReason.UNDECIDED, None, evidence)
        blob = max(blobs, key=lambda b: b.overlap)
        evidence = {**base, **_describe(blob, scale), "occluding": True}
        if covered > p.max_occluded_ratio:
            evidence["note"] = "가림: 구역 밖에 선 물건이 구역을 많이 가려 바닥을 볼 수 없다"
            return Verdict(Value.UNSEEN, UnseenReason.OCCLUDED, None, evidence)
        evidence["note"] = "가림: 물건은 구역 밖에 서 있고 화면에서만 구역을 가린다"
        confidence = min(b.ratio(b.outside) for b in blobs)
        return Verdict(Value.NORMAL, None, round(0.5 + 0.5 * confidence, 3), evidence)

    def _over_line(self, blobs: list[_Blob], covered: float, scale: float) -> Verdict:
        """지정석: 놓인 물건의 바닥이 선 밖으로 나가 있는가."""
        p = self.params
        base = {"blobs": len(blobs), "covered": round(covered, 3)}
        if not blobs:
            return Verdict(Value.UNSEEN, UnseenReason.UNDECIDED, None, {**base, "note": "달라졌지만 덩어리를 이루지 않는다"})

        # 바닥이 선 밖에 충분히 나간 덩어리가 하나라도 있으면 선 걸침이다. 자리 앞에 선 다른 물건과는 가르지 못한다.
        out = [b for b in blobs if b.outside >= p.min_contact_px and b.ratio(b.outside) >= p.min_outside_ratio]
        if out:
            blob = max(out, key=lambda b: b.ratio(b.outside))
            evidence = {**base, **_describe(blob, scale), "note": "물건의 바닥이 선 밖으로 나가 있다"}
            return Verdict(Value.OVER_LINE, None, round(0.5 + 0.5 * blob.ratio(blob.outside), 3), evidence)
        cut = [b for b in blobs if b.cut >= max(1, p.min_cut_ratio * b.edge)]
        if cut:
            blob = max(cut, key=lambda b: b.overlap)
            evidence = {**base, **_describe(blob, scale), "cut": True, "note": "덩어리가 사진 아래에서 잘려 바닥을 볼 수 없다"}
            return Verdict(Value.UNSEEN, UnseenReason.OCCLUDED, None, evidence)
        seated = [b for b in blobs if b.inside + b.on_line >= p.min_contact_px]
        if not seated:
            blob = max(blobs, key=lambda b: b.overlap)
            evidence = {**base, **_describe(blob, scale), "note": "바닥에 닿은 곳을 찾지 못했다"}
            return Verdict(Value.UNSEEN, UnseenReason.UNDECIDED, None, evidence)
        blob = max(seated, key=lambda b: b.overlap)
        evidence = {**base, **_describe(blob, scale), "note": "물건의 바닥이 선 안에 있다"}
        return Verdict(Value.NORMAL, None, round(1.0 - 0.5 * blob.ratio(blob.outside), 3), evidence)


class ScreenJudge:
    """화면 기준(비교용): 구역이 화면에서 달라졌으면 곧 물건이 있는 것으로 본다. ref: D-09의 버린 안"""

    name = "screen"
    version = "1"
    answers = frozenset({Question.FLOOR_INSIDE, Question.SEAT_EMPTY})

    def __init__(self, params: ScreenParams | None = None):
        self.params = params or ScreenParams()

    def judge(self, reference: np.ndarray, image: np.ndarray, zone: Zone, change: Change, question: Question) -> Verdict:
        if question not in self.answers:
            raise ValueError(f"{self.name}은 이 질문에 답하지 않는다: {question.value}")
        if not change.usable:
            return _unseen(change)
        evidence = {"score": round(change.score, 4)}
        present = round(0.5 + 0.5 * min(1.0, change.score), 3)
        if question is Question.SEAT_EMPTY:
            if change.changed:
                return Verdict(Value.NORMAL, None, present, evidence)
            return Verdict(Value.EMPTY_HOME, None, _clear_confidence(change), evidence)
        if not change.changed:
            return Verdict(Value.NORMAL, None, _clear_confidence(change), evidence)
        if zone.kind is ZoneKind.KEEP_CLEAR:
            return Verdict(Value.OBJECT_PRESENT, None, present, evidence)
        if change.mask is None:
            return Verdict(Value.UNSEEN, UnseenReason.UNDECIDED, None, {**evidence, "note": "달라진 화소의 지도가 없다"})
        # 지정석: 구역에 걸친 덩어리가 화면에서 구역 밖으로 얼마나 나갔는가
        small, scale = _shrink_mask(change.mask, self.params.work_width)
        inside_zone = polygon_mask(np.asarray(zone.polygon, float) * scale, small.shape)
        _, labels = cv2.connectedComponents(small, connectivity=8)
        touching = np.unique(labels[inside_zone & (small > 0)])
        blob = np.isin(labels, touching[touching > 0])
        total = int(blob.sum())
        spill = float((blob & ~inside_zone).sum()) / total if total else 0.0
        evidence["spill"] = round(spill, 3)
        if spill >= self.params.spill_ratio:
            return Verdict(Value.OVER_LINE, None, round(0.5 + 0.5 * spill, 3), evidence)
        return Verdict(Value.NORMAL, None, round(1.0 - 0.5 * spill, 3), evidence)


def _clear_confidence(change: Change) -> float:
    """달라지지 않았다는 답의 확신. 달라진 비율을 1에서 뺀 값이다."""
    return round(1.0 - min(1.0, change.score), 3)


def _describe(blob: _Blob, scale: float) -> dict:
    """사람이 결과를 믿을 근거. 좌표와 넓이는 원래 사진의 화소로 되돌린다."""
    back = 1.0 / scale
    return {
        "inside_ratio": round(blob.ratio(blob.inside), 3),
        "outside_ratio": round(blob.ratio(blob.outside), 3),
        "on_line_ratio": round(blob.ratio(blob.on_line), 3),
        "contact_px": blob.contact,
        "edge_px": blob.edge,
        "steep_px": blob.steep,
        "cut_px": blob.cut,
        "blob_area": round(blob.area * back * back),
        "blob_box": [round(v * back) for v in blob.box],
    }
