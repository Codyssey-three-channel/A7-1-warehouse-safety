"""바닥 위치를 가르는 판정 자리. ref: D-08의 결정 3·6번, D-09의 결정 1·2번

비스듬히 내려다보는 카메라에서는 구역 밖에 세운 키 큰 물건도 화면에서 구역을 가린다.
물건이 바닥에 닿는 곳은 달라진 덩어리의 맨 아래 경계에 있으므로, 그 경계가 구역 안인지로 가른다.

- 아래 경계: 덩어리의 열마다 가장 아래에 있는 화소.
- 접지 화소: 아래 경계에서 사진 아래 가장자리에 닿은 열(잘림)과 기울기가 가파른 열(물건의 옆 윤곽)을 뺀 것.
- 접지 화소는 구역 선까지의 거리로 '안', '밖', '선 위'(마진 안)로 나눈다.
- 토막: 접지 화소가 끊기지 않고 이어진 구간. 물건 하나의 바닥 선은 한 토막으로 이어지므로,
  화면에서 붙어 한 덩어리가 된 여러 물건을 토막으로 다시 가른다.

지정석은 토막으로 읽는다. 한 토막이 선 안에서 밖으로 이어지면 물건이 선에 걸친 것이다. 밖에만 있는 토막은
선 바로 앞(카메라 쪽)에 붙어 있으면 앞으로 밀려 나온 물건이고, 멀리 있으면 다른 물건이 화면에서만 자리를 가린 것이다.
카메라 반대쪽으로 넘어간 바닥은 물건 자신에 가려 보이지 않는다(이 방법의 한계).

같은 파일의 ScreenJudge는 화면 기준(구역이 달라졌으면 곧 물건 있음)이고 평가에서 견주는 데만 쓴다.

기준 사진에서 물건이 놓여 있던 지정석(Zone.baseline_occupied)은 "기준과 같다"가 "물건이 그대로 있다"는 뜻이다.
달라졌을 때는 물건이 있던 자리가 지금 구역 둘레의 바닥처럼 보이는지로 비었는지를 가른다(occupied_seat_empty).
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from zonecheck.core.geometry import polygon_area, polygon_mask, signed_distance
from zonecheck.core.types import Importance, UnseenReason, Value, Zone, ZoneKind
from zonecheck.judge.base import Change, Question, Verdict
from zonecheck.judge.params import FloorParams, ScreenParams, SeatParams


@dataclass(frozen=True)
class _Run:
    """아래 경계에서 끊기지 않고 이어진 접지 화소의 한 토막. 물건 하나의 바닥 선은 한 토막으로 이어진다."""

    x0: int  # 토막이 차지한 열의 범위(끝 포함)
    x1: int
    inside: int
    on_line: int
    outside: int
    front: int  # 밖 화소 가운데 같은 열의 위쪽에 구역이 있는 것(카메라 쪽에서 구역 앞에 선 바닥)
    reach: float  # 밖 화소가 선에서 가장 멀리 나간 거리(화소)

    @property
    def size(self) -> int:
        return self.inside + self.on_line + self.outside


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
    runs: tuple[_Run, ...] = ()

    @property
    def contact(self) -> int:
        return self.inside + self.on_line + self.outside

    def ratio(self, count: int) -> float:
        return count / self.contact if self.contact else 0.0


@dataclass
class _SeatView:
    """지정석에 걸친 덩어리들의 토막을 뜻에 따라 나눈 것. 항목은 (덩어리, 토막)이다."""

    cross: list  # 선 안에서 밖으로 이어진 토막: 물건이 선에 걸쳤다
    seated: list  # 안에 닿은 토막(cross 포함)
    front: list  # 안에는 닿지 않고 자리 앞쪽 선 바로 밖에 붙은 토막: 앞으로 밀려 나온 물건
    line: list  # 선 위에만 있는 토막
    away: list  # 자리에서 떨어진 곳의 토막: 다른 물건
    cut: list  # 사진 아래에서 잘린 덩어리


def _shrink_mask(mask: np.ndarray, work_width: int) -> tuple[np.ndarray, float]:
    """달라진 화소의 지도를 계산 너비로 줄인다. (지도, 줄인 비율)을 돌려준다."""
    h, w = mask.shape[:2]
    small = mask.astype(np.uint8)
    if w <= work_width:
        return small, 1.0
    scale = work_width / w
    return cv2.resize(small, (work_width, round(h * scale)), interpolation=cv2.INTER_NEAREST), scale


def _slopes(bottom: np.ndarray, window: int) -> np.ndarray:
    """아래 경계의 열마다 기울기(세로/가로). 오른쪽으로 갈수록 화면 아래로 내려가면 양수다."""
    n = len(bottom)
    index = np.arange(n)
    lo, hi = np.maximum(index - window, 0), np.minimum(index + window, n - 1)
    return (bottom[hi] - bottom[lo]) / np.maximum(hi - lo, 1)


def _side_outline(bottom: np.ndarray, x0: int, center: float, params: FloorParams) -> np.ndarray:
    """아래 경계에서 바닥에 닿은 곳이 아니라 물건의 옆 윤곽(세로 모서리)일 수 있는 열.

    세로 모서리는 화면에서 카메라 바로 아래 점(화면 가운데 열의 아래쪽)에서 멀어지는 방향으로 선다.
    그래서 위로 갈수록 화면 가운데에서 멀어지는 가파른 경계만 옆 윤곽일 수 있고,
    위로 갈수록 가운데로 다가오는 경계는 아무리 가팔라도 바닥에 닿은 선(물건의 옆 변)이다.
    카메라가 옆으로 기울지 않았다고 본다.
    """
    slope = _slopes(bottom.astype(float), params.slope_window)
    right = x0 + np.arange(len(bottom)) > center
    outward = np.where(right, slope < 0, slope > 0)  # 위로 갈수록 가운데에서 멀어진다
    return (np.abs(slope) > params.max_slope) & outward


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


def _runs(columns: np.ndarray, rows: np.ndarray, distance: np.ndarray, front: np.ndarray, params: FloorParams) -> tuple[_Run, ...]:
    """접지 화소를 이어진 토막으로 나눈다. 열이 건너뛰거나 높이가 갑자기 바뀌는 곳에서 끊는다."""
    if len(columns) == 0:
        return ()
    # 높이가 한 번에 뛰는 곳은 다른 물건의 바닥이다. 가파른 변은 이웃한 열도 비슷하게 오르내리므로 뛴 곳과 가를 수 있다
    step = np.abs(np.diff(rows)).astype(float)
    usual = np.zeros_like(step)
    if len(step) > 1:
        n = len(step)
        pad = np.pad(step, 2, mode="edge")
        near = np.sort(np.stack([pad[0:n], pad[1 : n + 1], pad[3 : n + 3], pad[4 : n + 4]]), axis=0)  # 양옆 두 칸씩
        usual = (near[1] + near[2]) / 2  # 중앙값
    jump = (step > params.max_step_px) & (step > 2 * usual + 1)
    breaks = (np.diff(columns) > 1) | jump
    runs = []
    for part in np.split(np.arange(len(columns)), np.flatnonzero(breaks) + 1):
        d = distance[part]
        out = d <= -params.margin_px
        runs.append(
            _Run(
                x0=int(columns[part[0]]),
                x1=int(columns[part[-1]]),
                inside=int((d >= params.margin_px).sum()),
                on_line=int((np.abs(d) < params.margin_px).sum()),
                outside=int(out.sum()),
                front=int((out & front[part]).sum()),
                reach=float(-d[out].min()) if out.any() else 0.0,
            )
        )
    return tuple(runs)


def find_blobs(mask: np.ndarray, zone: Zone, params: FloorParams) -> tuple[list[_Blob], float, float]:
    """구역과 겹친 덩어리들, 덩어리가 덮은 구역의 비율, 줄인 비율을 돌려준다."""
    small, scale = _shrink_mask(mask, params.work_width)
    polygon = np.asarray(zone.polygon, float) * scale
    inside_zone = polygon_mask(polygon, small.shape)
    zone_area = int(inside_zone.sum())
    if zone_area == 0:
        return [], 0.0, scale
    # 열마다 구역의 가장 아래 화소. 접지 화소가 이보다 아래면 카메라 쪽에서 구역 앞에 선 것이다
    zone_bottom = np.where(inside_zone.any(axis=0), small.shape[0] - 1 - np.argmax(inside_zone[::-1], axis=0), -1)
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
        steep = _side_outline(bottom, x0, (small.shape[1] - 1) / 2, params) & ~cut
        keep = ~cut & ~steep
        columns, rows = x0 + np.flatnonzero(keep), bottom[keep]
        # 달라진 화소는 물건의 바닥 선보다 조금 아래까지 번져 있다. 그만큼 올려서 잰다
        distance = signed_distance(polygon, np.column_stack([columns, rows - params.contact_lift_px]))
        front = (zone_bottom[columns] >= 0) & (rows > zone_bottom[columns])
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
                runs=_runs(columns, rows, distance, front, params),
            )
        )
        covered += int(overlaps[label])
    return blobs, covered / zone_area, scale


def _unseen(change: Change) -> Verdict:
    return Verdict(Value.UNSEEN, change.reason or UnseenReason.UNDECIDED, None, {"note": "거름망이 비교하지 못했다"})


# ---- 기준 사진에서 물건이 놓여 있던 지정석 ----


def _is_occupied_seat(zone: Zone) -> bool:
    return zone.kind is ZoneKind.HOME and zone.baseline_occupied


def _reseated_is_normal(zone: Zone, seat: SeatParams) -> bool:
    """달라졌지만 비지도 선을 넘지도 않은 지정석을 정상으로 읽는가. 중요 구역은 따로 정한다. ref: D-08의 결정 3번"""
    if zone.importance is Importance.HIGH:
        return seat.reseated_is_normal and seat.reseated_is_normal_in_high
    return seat.reseated_is_normal


def _unchanged_evidence(zone: Zone) -> dict:
    if _is_occupied_seat(zone):
        return {"branch": "unchanged", "note": "기준 사진과 같다: 물건이 그대로 있다"}
    return {"note": "달라진 곳이 없다"}


def _shrink_photo(image: np.ndarray, work_width: int) -> np.ndarray:
    h, w = image.shape[:2]
    if w <= work_width:
        return image
    return cv2.resize(image, (work_width, round(h * work_width / w)), interpolation=cv2.INTER_AREA)


def _ellipse(size: int) -> np.ndarray:
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


def _seat_regions(zone_mask: np.ndarray, seat: SeatParams) -> tuple[np.ndarray, np.ndarray]:
    """(구역 안쪽, 구역 둘레의 띠). 선 양쪽의 테이프 폭은 둘 다에서 뺀다.

    띠에서 구역 위쪽(먼 쪽)은 뺀다. 구역 안에 선 물건이 화면에서 덮는 곳이라 바닥이라고 믿을 수 없다.
    """
    solid = zone_mask.astype(np.uint8)
    tape = _ellipse(2 * seat.tape_px + 1)
    width = max(seat.min_ring_width, round(seat.ring_ratio * float(np.sqrt(solid.sum()))))
    inner = cv2.erode(solid, tape) > 0
    ring = (cv2.dilate(solid, _ellipse(2 * (seat.tape_px + width) + 1)) > 0) & ~(cv2.dilate(solid, tape) > 0)
    above = np.flip(np.maximum.accumulate(np.flip(solid, 0), 0), 0) > 0  # 같은 열의 아래쪽에 구역이 있는 화소
    return inner, ring & ~above


def _not_floor(photo: np.ndarray, floor: np.ndarray, seat: SeatParams) -> np.ndarray:
    """바닥(floor로 표시한 화소)과 밝기나 색이 다른 화소. 줄눈처럼 가는 선은 지운다.

    밝기는 로그, 색은 비율로 보고, 바닥의 중앙값에서 바닥의 퍼짐보다 훨씬 멀면 다른 것으로 본다.
    같은 사진 안에서 견주므로 전체 밝기와 색온도의 변화는 상쇄된다.
    """
    img = cv2.GaussianBlur(photo, (0, 0), 1).astype(np.float32) + 8
    total = img.sum(axis=2)
    features = np.stack([np.log(total), img[..., 2] / total, img[..., 0] / total], -1)
    sample = features[floor]
    middle = np.median(sample, axis=0)
    spread = 1.4826 * np.median(np.abs(sample - middle), axis=0)
    least = np.array([seat.min_spread_light, seat.min_spread_chroma, seat.min_spread_chroma], np.float32)
    off = (np.abs(features - middle) > seat.spread_k * np.maximum(spread, least)).any(axis=-1)
    return cv2.morphologyEx(off.astype(np.uint8), cv2.MORPH_OPEN, _ellipse(seat.line_px)) > 0


def _item_still_there(reference, image, zone: Zone, change: Change, seat: SeatParams) -> Verdict | None:
    """기준 사진에서 물건이 놓여 있던 지정석에서, 물건이 있던 자리가 그대로면 그 판정을 돌려준다. 아니면 None."""
    verdict = occupied_seat_empty(reference, image, zone, change, seat)
    return verdict if verdict.evidence.get("branch") == "item_unchanged" else None


def occupied_seat_empty(reference: np.ndarray | None, image: np.ndarray | None, zone: Zone, change: Change, seat: SeatParams) -> Verdict:
    """기준 사진에서 물건이 놓여 있던 지정석이 비었는가.

    달라지지 않았으면 물건이 그대로 있다. 달라졌으면 기준 사진에서 물건이 있던 자리(구역 안에서 둘레의 바닥과 달랐던 화소)가
    지금 사진에서는 둘레의 바닥처럼 보이는지를 본다. 정상은 '비지 않았다'는 뜻이고, 선을 넘었는지는 다음 질문에서 본다.
    """
    evidence: dict = {"baseline": "occupied", "score": round(change.score, 4)}
    if not change.changed:
        note = "기준 사진과 같다: 물건이 그대로 있다"
        return Verdict(Value.NORMAL, None, _clear_confidence(change), {**evidence, "branch": "unchanged", "note": note})

    def undecided(note: str) -> Verdict:
        return Verdict(Value.UNSEEN, UnseenReason.UNDECIDED, None, {**evidence, "branch": "no_floor_reference", "note": note})

    photo = change.aligned if change.aligned is not None else image
    if photo is None:
        return undecided("지금 사진이 없다")
    now = _shrink_photo(photo, seat.work_width)
    scale = now.shape[1] / photo.shape[1]
    zone_mask = polygon_mask(np.asarray(zone.polygon, float) * scale, now.shape)
    inner, ring = _seat_regions(zone_mask, seat)
    changed = np.zeros(now.shape[:2], bool)
    if change.mask is not None:
        changed = _shrink_mask(change.mask, seat.work_width)[0] > 0
    clean_ring = ring & ~(cv2.dilate(changed.astype(np.uint8), _ellipse(3)) > 0)  # 달라진 곳은 바닥의 표본에서 뺀다
    evidence["ring_px"] = int(clean_ring.sum())
    if not inner.any() or evidence["ring_px"] < seat.min_ring_pixels:
        return undecided("구역 둘레에서 견줄 바닥을 얻지 못했다")
    # 물건이 있던 자리: 기준 사진의 구역 안에서 둘레의 바닥과 달랐던 화소
    where, basis = None, "changed"
    if reference is not None and int(ring.sum()) >= seat.min_ring_pixels:
        before = _shrink_photo(reference, seat.work_width)
        if before.shape == now.shape:
            item = inner & _not_floor(before, ring, seat)
            if item.sum() >= seat.min_item_ratio * inner.sum():
                where, basis = item, "reference_item"
    if where is None:  # 물건의 색이 바닥과 비슷했다. 달라진 화소를 대신 본다
        where = inner & changed
    evidence.update(basis=basis, item_px=int(where.sum()))
    if where.sum() < seat.min_item_ratio * inner.sum():
        return undecided("물건이 있던 자리를 찾지 못했다")
    if basis == "reference_item":
        # 구역은 달라졌지만 물건이 있던 자리와 그 가장자리는 그대로다. 옆자리의 물건이 치워져 뒤가 드러난 경우다.
        # 물건이 조금 밀려났으면 물건의 색이 고르더라도 가장자리에 새로 덮인 띠가 생기므로 가장자리를 함께 본다
        # 기준 사진에서 바닥이 아니던 화소에는 화면에서 구역을 덮던 옆자리 물건도 섞여 있다. 덩어리로 나눠 가장 큰 것을 이 자리의 물건으로 본다
        count, labels, stats, _ = cv2.connectedComponentsWithStats(where.astype(np.uint8), connectivity=8)
        biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA])) if count > 1 else 0
        body = labels == biggest if biggest else where
        moved = float(changed[body].mean())
        edge = (cv2.dilate(body.astype(np.uint8), _ellipse(5)) > 0) & ~body
        edge_moved = float(changed[edge].mean()) if edge.any() else 0.0
        evidence.update(item_changed=round(moved, 3), item_edge_changed=round(edge_moved, 3))
        whole = body.sum() >= seat.min_body_ratio * where.sum()
        if whole and moved < seat.max_item_changed and edge_moved < seat.max_item_changed:
            note = "구역의 다른 곳이 달라졌고 물건이 있던 자리는 그대로다: 물건이 그대로 있다"
            return Verdict(Value.NORMAL, None, round(1.0 - moved, 3), {**evidence, "branch": "item_unchanged", "note": note})
    similarity = 1.0 - float(_not_floor(now, clean_ring, seat)[where].mean())
    evidence["floor_similarity"] = round(similarity, 3)
    if similarity >= seat.min_floor_ratio:
        note = "물건이 있던 자리가 둘레의 바닥과 비슷하다"
        return Verdict(Value.EMPTY_HOME, None, round(similarity, 3), {**evidence, "branch": "floor_like", "note": note})
    note = "물건이 있던 자리가 바닥과 다르다: 비지 않았다"
    return Verdict(Value.NORMAL, None, round(1.0 - similarity, 3), {**evidence, "branch": "not_floor", "note": note})


class BottomEdgeJudge:
    """달라진 덩어리의 아래 경계가 구역 안인지로 판정한다(바닥 기준)."""

    name = "bottom-edge"
    version = "1"
    answers = frozenset({Question.FLOOR_INSIDE, Question.SEAT_EMPTY})

    def __init__(self, params: FloorParams | None = None, seat: SeatParams | None = None):
        self.params = params or FloorParams()
        self.seat = seat or SeatParams()

    def judge(self, reference: np.ndarray, image: np.ndarray, zone: Zone, change: Change, question: Question) -> Verdict:
        if question not in self.answers:
            raise ValueError(f"{self.name}은 이 질문에 답하지 않는다: {question.value}")
        if not change.usable:
            return _unseen(change)
        if question is Question.SEAT_EMPTY:
            if _is_occupied_seat(zone):
                return occupied_seat_empty(reference, image, zone, change, self.seat)
            return self._seat_empty(change, zone)
        if not change.changed:
            return Verdict(Value.NORMAL, None, _clear_confidence(change), _unchanged_evidence(zone))
        if change.mask is None:
            return Verdict(Value.UNSEEN, UnseenReason.UNDECIDED, None, {"note": "달라진 화소의 지도가 없다"})
        if _is_occupied_seat(zone):
            still = _item_still_there(reference, image, zone, change, self.seat)
            if still is not None:
                return still
        blobs, covered, scale = find_blobs(change.mask, zone, self.params)
        if _is_occupied_seat(zone):
            return self._moved_out(blobs, covered, scale, zone)
        if zone.kind is ZoneKind.HOME:
            return self._over_line(blobs, covered, scale, zone)
        return self._floor_inside(blobs, covered, scale)

    # ---- 질문별 규칙 ----

    def _seat_empty(self, change: Change, zone: Zone) -> Verdict:
        """지정석의 기준은 빈 바닥이다. 달라지지 않았으면 비었다.

        달라졌어도 달라진 덩어리의 바닥이 모두 자리에서 떨어진 곳에 있으면, 다른 물건이 화면에서만 자리를 가린 것이므로 비었다.
        """
        evidence = {"score": round(change.score, 4)}
        if not change.changed:
            return Verdict(Value.EMPTY_HOME, None, _clear_confidence(change), {**evidence, "note": "빈 바닥과 같다"})
        present = Verdict(Value.NORMAL, None, round(0.5 + 0.5 * min(1.0, change.score), 3), {**evidence, "note": "빈 바닥과 다르다"})
        if change.mask is None:
            return present
        blobs, covered, scale = find_blobs(change.mask, zone, self.params)
        view = self._seat_view(blobs, zone, scale)
        if not view.away or view.cross or view.front or view.seated or view.line or view.cut:
            return present
        blob = max((b for b, _ in view.away), key=lambda b: b.overlap)
        evidence.update({"blobs": len(blobs), "covered": round(covered, 3), **_describe(blob, scale), "occluding": True})
        if covered > self.params.max_occluded_ratio:
            evidence["note"] = "가림: 자리 밖에 선 물건이 자리를 많이 가려 바닥을 볼 수 없다"
            return Verdict(Value.UNSEEN, UnseenReason.OCCLUDED, None, evidence)
        evidence["note"] = "가림: 물건은 자리에서 떨어진 곳에 서 있고 화면에서만 자리를 가린다. 자리는 비었다"
        return Verdict(Value.EMPTY_HOME, None, round(1.0 - covered, 3), evidence)

    def _seat_view(self, blobs: list[_Blob], zone: Zone, scale: float) -> _SeatView:
        """지정석에 걸친 덩어리들의 토막을 뜻에 따라 나눈다."""
        p = self.params
        size = float(np.sqrt(polygon_area(zone.polygon))) * scale  # 구역의 크기(넓이의 제곱근, 계산 크기의 화소)
        view = _SeatView([], [], [], [], [], [b for b in blobs if b.cut >= max(1, p.min_cut_ratio * b.edge)])
        for blob in blobs:
            for run in blob.runs:
                if run.inside >= p.min_contact_px:
                    view.seated.append((blob, run))
                    if run.outside >= p.min_cross_px:
                        view.cross.append((blob, run))
                elif run.front >= p.min_contact_px and run.reach <= p.max_reach_ratio * size:
                    view.front.append((blob, run))
                elif run.on_line >= p.min_contact_px:
                    view.line.append((blob, run))
                elif run.outside >= p.min_contact_px:
                    view.away.append((blob, run))
        return view

    def _floor_inside(self, blobs: list[_Blob], covered: float, scale: float) -> Verdict:
        """비워 둘 곳: 물건의 바닥이 조금이라도 들어와 있는가."""
        p = self.params
        base = {"blobs": len(blobs), "covered": round(covered, 3)}
        runs = [(blob, run) for blob in blobs for run in blob.runs]

        def told(pairs, note: str, **more) -> dict:
            blob, run = pairs[0]
            return {**base, **_describe(blob, scale), "run": _describe_run(run), **more, "note": note}

        # 토막 하나라도 안에 닿았으면 들어온 것이다. 덩어리 전체의 비율로 보면 화면에서 붙은 다른 물건의 바닥에 묻힌다
        entered = sorted((pair for pair in runs if pair[1].inside >= p.min_contact_px), key=lambda pair: -pair[1].inside)
        if entered:
            run = entered[0][1]
            evidence = told(entered, "물건의 바닥이 구역 안에 있다")
            return Verdict(Value.OBJECT_PRESENT, None, round(0.5 + 0.5 * run.inside / run.size, 3), evidence)
        if not blobs:
            return Verdict(Value.UNSEEN, UnseenReason.UNDECIDED, None, {**base, "note": "달라졌지만 덩어리를 이루지 않는다"})
        cut = [b for b in blobs if b.cut >= max(1, p.min_cut_ratio * b.edge)]
        if cut:
            blob = max(cut, key=lambda b: b.overlap)
            evidence = {**base, **_describe(blob, scale), "cut": True, "note": "덩어리가 사진 아래에서 잘려 바닥을 볼 수 없다"}
            return Verdict(Value.UNSEEN, UnseenReason.OCCLUDED, None, evidence)
        # 선 위에만 닿은 토막: 선에 걸친 바닥이거나, 바닥과 색이 비슷한 물건이 선을 가린 자국이다. 어느 쪽인지 알 수 없다
        on_line = sorted((pair for pair in runs if pair[1].on_line >= p.min_contact_px), key=lambda pair: -pair[1].on_line)
        if on_line:
            evidence = told(on_line, "바닥이 구역 선에 걸려 안인지 밖인지 가를 수 없다")
            return Verdict(Value.UNSEEN, UnseenReason.UNDECIDED, None, evidence)
        outside = sorted((pair for pair in runs if pair[1].outside >= p.min_contact_px), key=lambda pair: -pair[1].outside)
        if not outside:
            blob = max(blobs, key=lambda b: b.overlap)
            evidence = {**base, **_describe(blob, scale), "note": "바닥에 닿은 곳을 찾지 못했다"}
            return Verdict(Value.UNSEEN, UnseenReason.UNDECIDED, None, evidence)
        evidence = told(outside, "", occluding=True)
        if covered > p.max_occluded_ratio:
            evidence["note"] = "가림: 구역 밖에 선 물건이 구역을 많이 가려 바닥을 볼 수 없다"
            return Verdict(Value.UNSEEN, UnseenReason.OCCLUDED, None, evidence)
        evidence["note"] = "가림: 물건은 구역 밖에 서 있고 화면에서만 구역을 가린다"
        return Verdict(Value.NORMAL, None, round(1.0 - covered, 3), evidence)

    def _over_line(self, blobs: list[_Blob], covered: float, scale: float, zone: Zone) -> Verdict:
        """지정석: 놓인 물건의 바닥이 선 밖으로 나가 있는가."""
        p = self.params
        base = {"blobs": len(blobs), "covered": round(covered, 3)}
        if not blobs:
            return Verdict(Value.UNSEEN, UnseenReason.UNDECIDED, None, {**base, "note": "달라졌지만 덩어리를 이루지 않는다"})
        view = self._seat_view(blobs, zone, scale)

        def told(pairs, note: str, **more) -> dict:
            blob, run = max(pairs, key=lambda pair: pair[1].size)
            return {**base, **_describe(blob, scale), "run": _describe_run(run), **more, "note": note}

        if view.cross:  # 한 물건의 바닥 선이 선 안에서 밖으로 이어진다
            blob, run = max(view.cross, key=lambda pair: pair[1].outside)
            evidence = {**base, **_describe(blob, scale), "run": _describe_run(run), "note": "물건의 바닥이 선 안에서 밖으로 이어져 있다"}
            return Verdict(Value.OVER_LINE, None, round(0.5 + 0.5 * min(1.0, run.outside / max(run.inside, 1)), 3), evidence)
        if view.front:
            # 선 바로 앞(카메라 쪽)에 붙은 바닥이고 그 위로 몸이 자리를 덮는다: 앞으로 밀려 나온 물건이다.
            # 자리 바로 앞에 붙여 세운 다른 물건과는 가르지 못한다
            evidence = told(view.front, "물건의 바닥이 자리 앞쪽 선 밖에 나와 있다")
            return Verdict(Value.OVER_LINE, None, 0.75, evidence)
        if view.cut:
            blob = max(view.cut, key=lambda b: b.overlap)
            evidence = {**base, **_describe(blob, scale), "cut": True, "note": "덩어리가 사진 아래에서 잘려 바닥을 볼 수 없다"}
            return Verdict(Value.UNSEEN, UnseenReason.OCCLUDED, None, evidence)
        if view.seated:
            blob, run = max(view.seated, key=lambda pair: pair[1].inside)
            evidence = {**base, **_describe(blob, scale), "run": _describe_run(run), "note": "물건의 바닥이 선 안에 있다"}
            return Verdict(Value.NORMAL, None, round(run.inside / run.size, 3), evidence)
        if view.line:
            # 바닥과 색이 비슷한 물건은 선을 가린 곳만 달라져 보인다. 바닥이 어디에 닿았는지는 알 수 없다
            evidence = told(view.line, "달라진 곳이 선 위뿐이라 바닥이 안인지 밖인지 가를 수 없다")
            return Verdict(Value.UNSEEN, UnseenReason.UNDECIDED, None, evidence)
        if view.away:
            evidence = told(view.away, "가림: 물건은 자리에서 떨어진 곳에 서 있고 화면에서만 자리를 가린다", occluding=True)
            if covered > p.max_occluded_ratio:
                return Verdict(Value.UNSEEN, UnseenReason.OCCLUDED, None, evidence)
            return Verdict(Value.NORMAL, None, round(1.0 - covered, 3), evidence)
        blob = max(blobs, key=lambda b: b.overlap)
        evidence = {**base, **_describe(blob, scale), "note": "바닥에 닿은 곳을 찾지 못했다"}
        return Verdict(Value.UNSEEN, UnseenReason.UNDECIDED, None, evidence)

    def _moved_out(self, blobs: list[_Blob], covered: float, scale: float, zone: Zone) -> Verdict:
        """기준 사진에서 물건이 놓여 있던 지정석이 달라졌고 비지는 않았다: 물건이 선 밖으로 밀려났는가.

        달라진 덩어리의 바닥이 선 밖에 충분히 있으면 선 걸침이다. 아니면 옮겨졌는지 다른 것이 놓였는지 가르지 않는다.
        """
        p = self.params
        base = {"blobs": len(blobs), "covered": round(covered, 3)}
        out = [b for b in blobs if b.outside >= p.min_contact_px and b.ratio(b.outside) >= p.min_outside_ratio]
        if out:
            blob = max(out, key=lambda b: b.ratio(b.outside))
            evidence = {**base, **_describe(blob, scale), "branch": "over_line", "note": "달라진 덩어리의 바닥이 선 밖에 있다"}
            return Verdict(Value.OVER_LINE, None, round(0.5 + 0.5 * blob.ratio(blob.outside), 3), evidence)
        evidence = {**base}
        if blobs:
            evidence.update(_describe(max(blobs, key=lambda b: b.overlap), scale))
        if _reseated_is_normal(zone, self.seat):
            evidence.update(branch="reseated", note="자리에 무언가 있고 선 밖으로 나간 바닥이 없다. 설정에 따라 정상으로 본다")
            return Verdict(Value.NORMAL, None, None, evidence)
        evidence.update(branch="undecided", note="기준 사진의 물건과 다르다. 자리 안에서 옮겨졌는지 다른 것이 놓였는지 가르지 않는다")
        return Verdict(Value.UNSEEN, UnseenReason.UNDECIDED, None, evidence)


class ScreenJudge:
    """화면 기준(비교용): 구역이 화면에서 달라졌으면 곧 물건이 있는 것으로 본다. ref: D-09의 버린 안"""

    name = "screen"
    version = "1"
    answers = frozenset({Question.FLOOR_INSIDE, Question.SEAT_EMPTY})

    def __init__(self, params: ScreenParams | None = None, seat: SeatParams | None = None):
        self.params = params or ScreenParams()
        self.seat = seat or SeatParams()

    def judge(self, reference: np.ndarray, image: np.ndarray, zone: Zone, change: Change, question: Question) -> Verdict:
        if question not in self.answers:
            raise ValueError(f"{self.name}은 이 질문에 답하지 않는다: {question.value}")
        if not change.usable:
            return _unseen(change)
        evidence = {"score": round(change.score, 4)}
        present = round(0.5 + 0.5 * min(1.0, change.score), 3)
        if question is Question.SEAT_EMPTY:
            if _is_occupied_seat(zone):
                return occupied_seat_empty(reference, image, zone, change, self.seat)
            if change.changed:
                return Verdict(Value.NORMAL, None, present, evidence)
            return Verdict(Value.EMPTY_HOME, None, _clear_confidence(change), evidence)
        if not change.changed:
            return Verdict(Value.NORMAL, None, _clear_confidence(change), {**evidence, **_unchanged_evidence(zone)})
        if zone.kind is ZoneKind.KEEP_CLEAR:
            return Verdict(Value.OBJECT_PRESENT, None, present, evidence)
        if change.mask is None:
            return Verdict(Value.UNSEEN, UnseenReason.UNDECIDED, None, {**evidence, "note": "달라진 화소의 지도가 없다"})
        if _is_occupied_seat(zone):
            still = _item_still_there(reference, image, zone, change, self.seat)
            if still is not None:
                return still
        # 지정석: 구역에 걸친 덩어리가 화면에서 구역 밖으로 얼마나 나갔는가
        small, scale = _shrink_mask(change.mask, self.params.work_width)
        inside_zone = polygon_mask(np.asarray(zone.polygon, float) * scale, small.shape)
        _, labels = cv2.connectedComponents(small, connectivity=8)
        touching = np.unique(labels[inside_zone & (small > 0)])
        blob = np.isin(labels, touching[touching > 0])
        total = int(blob.sum())
        spill = float((blob & ~inside_zone).sum()) / total if total else 0.0
        evidence["spill"] = round(spill, 3)
        if _is_occupied_seat(zone):
            evidence["branch"] = "over_line" if spill >= self.params.spill_ratio else "undecided"
        if spill >= self.params.spill_ratio:
            return Verdict(Value.OVER_LINE, None, round(0.5 + 0.5 * spill, 3), evidence)
        if _is_occupied_seat(zone) and _reseated_is_normal(zone, self.seat):
            evidence.update(branch="reseated", note="자리에 무언가 있고 화면에서 구역 밖으로 나가지 않았다. 설정에 따라 정상으로 본다")
            return Verdict(Value.NORMAL, None, None, evidence)
        if _is_occupied_seat(zone):  # 달라졌고 비지 않았는데 밖으로 나가지도 않았다: 가르지 않는다
            note = "기준 사진의 물건과 다르다. 자리 안에서 옮겨졌는지 다른 것이 놓였는지 가르지 않는다"
            return Verdict(Value.UNSEEN, UnseenReason.UNDECIDED, None, {**evidence, "note": note})
        return Verdict(Value.NORMAL, None, round(1.0 - 0.5 * spill, 3), evidence)


def _clear_confidence(change: Change) -> float:
    """달라지지 않았다는 답의 확신. 달라진 비율을 1에서 뺀 값이다."""
    return round(1.0 - min(1.0, change.score), 3)


def _describe_run(run: _Run) -> dict:
    """판정의 근거가 된 토막. 화소 수는 계산 크기의 것이다."""
    return {"inside": run.inside, "on_line": run.on_line, "outside": run.outside, "front": run.front, "reach": round(run.reach, 1)}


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
        "runs": len(blob.runs),
        "blob_area": round(blob.area * back * back),
        "blob_box": [round(v * back) for v in blob.box],
    }
