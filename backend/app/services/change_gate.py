"""변화 감지 게이트: 마지막으로 실제 탐지한 프레임과 달라진 것이 없으면 탐지기 추론을 생략한다.

비교 대상은 '정상 기준 사진'이 아니라 **마지막으로 탐지기가 실제로 돈 프레임**이다.
따라서 "변화 없음"은 "정상"이 아니라 "그때의 탐지 결과가 아직 유효함"을 뜻하고,
구역 규칙 판정은 재사용한 탐지 결과로 매번 다시 수행한다(위반이 지속되면 계속 위반).

구역 안이 아니라 화면 전체를 비교한다. KEEP_IN 규칙은 구역 밖 물체를 위반으로,
KEEP_OUT 규칙은 구역 밖 안전 마진 안의 물체를 위반으로 보기 때문이다.

판단이 애매하면(어두움, 카메라 이동, 해상도 변경, 디코딩 실패) 항상 탐지기를 돌린다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - cheol zonecheck/judge/aligned.py 50~164행 (커밋 dd4f949): 달라졌을 때만 자세히 보기. 정상 기준 사진이 아니라 마지막으로 탐지한 사진과, 구역이 아니라 화면 전체를 비교한다.

from __future__ import annotations

import io
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from PIL import Image

_WIDTH = 320  # 비교 해상도(가로). 최소 탐지 면적 400px²(20x20 @1280)이 5px로 남는다.
_MAX_SHIFT_PX = 2  # 보정할 카메라 흔들림 한계(비교 해상도 기준). 넘으면 카메라 이동으로 본다.
_BLOB_GAP = 3  # 이 거리 안의 달라진 화소는 한 물건으로 묶는다
_TILES = (6, 8)  # 일부만 가려졌는지 볼 때 화면을 나누는 칸 (세로, 가로)
_FLAT = 1.5  # 칸의 세부 무늬가 이보다 작으면 아무것도 보이지 않는 칸이다
_MAX_FLAT_SHARE = 0.75  # 그런 칸이 이만큼이면 볼 수 없는 사진이다. 근거: docs/change_gate_and_zone_accuracy.md
_WINDOW = 5  # 이 크기 안의 평균 차이를 본다: 센서 잡음은 줄고 작은 물체는 남는다.

# 채널별 '변화 1.0'에 해당하는 차이. 근거: docs/change_gate_and_zone_accuracy.md
_TEXTURE_UNIT = 0.040  # 로그 밝기에서 주변 평균을 뺀 무늬
_LIGHT_UNIT = 0.080  # 화면 전체 밝기 변화를 뺀 로그 밝기
_CHROMA_UNIT = 0.020  # 색 비율(r, g)


@dataclass(frozen=True)
class GateDecision:
    unchanged: bool
    score: float | None  # 1.0 이상이면 변화로 본다. 비교 자체를 못 하면 None
    reason: str


def parse_ignore_rects(spec: str) -> list[tuple[float, float, float, float]]:
    """'x1,y1,x2,y2;...' (0~1 비율). CCTV 시각 표시처럼 늘 바뀌는 자막 영역용."""
    rects = []
    for part in filter(None, (p.strip() for p in spec.split(";"))):
        vals = tuple(float(v) for v in part.split(","))
        if len(vals) != 4 or not (0 <= vals[0] < vals[2] <= 1 and 0 <= vals[1] < vals[3] <= 1):
            raise ValueError(f"CHANGE_GATE_IGNORE_RECTS 형식 오류: {part!r} (0~1 비율 x1,y1,x2,y2)")
        rects.append(vals)
    return rects


def _slide(a: np.ndarray, size: int) -> np.ndarray:
    """세로 방향 이동 평균. 행을 더하고 빼는 누적합이라 창 크기와 무관하게 빠르다."""
    c = np.cumsum(a, axis=0, dtype=np.float32)
    out = c[size - 1 :].copy()
    out[1:] -= c[:-size]
    return out / size


def _window_mean(a: np.ndarray, size: int) -> np.ndarray:
    return _slide(_slide(a, size).T, size).T


def _blur(a: np.ndarray, radius: int) -> np.ndarray:
    return _window_mean(np.pad(a, radius, mode="edge"), 2 * radius + 1)


def _shift(ref: np.ndarray, cur: np.ndarray) -> tuple[int, int]:
    """위상 상관으로 구한 정수 화소 이동량 (dy, dx). cur를 (-dy, -dx)만큼 밀면 ref에 맞는다."""
    # 세로 이동은 가운데 띠로도 구할 수 있어 2의 거듭제곱 크기만 잘라 쓴다.
    h, w = (1 << int(np.log2(n)) for n in ref.shape)
    top, left = (ref.shape[0] - h) // 2, (ref.shape[1] - w) // 2
    ref, cur = (a[top : top + h, left : left + w] for a in (ref, cur))
    win = np.outer(np.hanning(h), np.hanning(w)).astype(np.float32)
    cross = np.fft.rfft2(cur * win) * np.conj(np.fft.rfft2(ref * win))
    corr = np.fft.irfft2(cross / (np.abs(cross) + 1e-9), s=ref.shape)
    dy, dx = np.unravel_index(int(np.argmax(corr)), corr.shape)
    return (int(dy) - h if dy > h // 2 else int(dy), int(dx) - w if dx > w // 2 else int(dx))


def _region(rect: tuple[float, float, float, float], h: int, w: int) -> tuple[slice, slice]:
    x1, y1, x2, y2 = rect
    return slice(int(y1 * h), int(np.ceil(y2 * h))), slice(int(x1 * w), int(np.ceil(x2 * w)))


@dataclass(frozen=True)
class _Frame:
    size: tuple[int, int]
    usable: bool
    light: np.ndarray
    texture: np.ndarray
    red: np.ndarray
    green: np.ndarray


def _flat_share(detail: np.ndarray) -> float:
    """무늬가 거의 없는 칸의 비율. 일부만 가려진 화면은 빛이 샌 자리의 무늬 때문에 평균만으로는 걸러지지 않는다."""
    (rows, cols), (h, w) = _TILES, detail.shape
    th, tw = h // rows, w // cols
    tiles = detail[: th * rows, : tw * cols].reshape(rows, th, cols, tw).mean(axis=(1, 3))
    return float((tiles < _FLAT).mean())


@lru_cache(maxsize=32)  # 기준 프레임은 여러 번 쓰인다. 한 장 약 1MB.
def _load(data: bytes, ignore: tuple[tuple[float, float, float, float], ...] = ()) -> _Frame:
    img = Image.open(io.BytesIO(data))
    size = img.size
    h = max(32, round(size[1] * _WIDTH / size[0]))
    img.draft("RGB", (_WIDTH * 2, h * 2))  # JPEG는 축소 해상도로 바로 디코딩
    rgb = np.array(img.convert("RGB").resize((_WIDTH, h), Image.Resampling.BOX), dtype=np.float32)
    for region in ignore:  # 주변 평균을 구할 때 번지지 않게 먼저 지운다
        rgb[_region(region, *rgb.shape[:2])] = rgb.mean(axis=(0, 1))
    total = rgb.sum(axis=2)
    gray = total / 3
    # 어둡거나 하얗게 날아간 화면에서는 물체가 와도 차이가 작다 -> 재사용 금지
    # 가까운 물건에 가려진 화면은 명암이 은은하게 남아도 세부 무늬가 없다. 시각이 찍히는 위아래 끝은 빼고 본다
    # (실제 사진 231장은 1.27 이상, 가려진 화면은 0.6)
    detail = np.abs(gray - _blur(gray, 6))[int(h * 0.08) : int(h * 0.92)]
    usable = bool(25 <= gray.mean() <= 235 and gray.std() >= 5 and detail.mean() >= 1.0 and _flat_share(detail) < _MAX_FLAT_SHARE)
    total += 30.0
    light = np.log(total)
    return _Frame(size, usable, light, light - _blur(light, 6), (rgb[..., 0] + 10) / total, (rgb[..., 1] + 10) / total)


def is_usable_photo(data: bytes) -> bool:
    """가려지거나 너무 어둡거나 하얗게 날아가 물건을 볼 수 없으면 False. 읽지 못하는 파일도 False."""
    try:
        return _load(data).usable
    except Exception:
        return False


def closest_light(references: list[bytes], photo: bytes) -> bytes | None:
    """기준 사진 여러 장 가운데 점검 사진과 밝기가 가장 비슷한 것. 읽을 수 없거나 크기가 다른 사진은 고르지 않는다.

    화소마다 밝기 차이를 구해 가운데 값을 본다. 물건이 놓여 달라진 곳은 화면의 일부라 고르는 데 거의 영향이 없다.
    """
    if len(references) < 2:
        return references[0] if references else None

    def gap(reference: bytes) -> float:
        ref = _load(reference)
        return float(np.median(np.abs(ref.light - cur.light))) if ref.usable and ref.size == cur.size else float("inf")

    try:
        cur = _load(photo)
        return min(references, key=gap)
    except Exception:
        return references[0]


def _outside_range(ref: np.ndarray, cur: np.ndarray) -> np.ndarray:
    """기준 화소의 3x3 이웃 범위를 벗어난 만큼만 차이로 본다(1px 미만 흔들림 흡수)."""
    p = np.pad(ref, 1, mode="edge")
    lo, hi = p, p
    for axis in (0, 1):  # 가로·세로로 나눠 3x3 최소/최대를 구한다
        n = lo.shape[axis]
        parts = [np.take(lo, range(i, n - 2 + i), axis) for i in range(3)], [np.take(hi, range(i, n - 2 + i), axis) for i in range(3)]
        lo, hi = np.minimum.reduce(parts[0]), np.maximum.reduce(parts[1])
    return np.maximum(cur - hi, 0) + np.maximum(lo - cur, 0)


def _difference(
    reference: bytes, current: bytes, ignore_rects: list[tuple[float, float, float, float]] | None
) -> tuple[np.ndarray | None, str]:
    """비교 해상도의 차이 지도(1.0 이상이면 변화). 비교할 수 없으면 (None, 이유)."""
    try:
        ignore = tuple(ignore_rects or ())
        ref, cur = _load(reference, ignore), _load(current, ignore)
    except Exception:
        return None, "DECODE_FAILED"
    if ref.size != cur.size:
        return None, "SIZE_CHANGED"
    if not (ref.usable and cur.usable):
        return None, "LOW_QUALITY"

    dy, dx = _shift(ref.texture, cur.texture)
    if max(abs(dy), abs(dx)) > _MAX_SHIFT_PX:
        return None, "CAMERA_MOVED"

    def excess(name: str, *, remove_global: bool) -> np.ndarray:
        r, c = getattr(ref, name), getattr(cur, name)
        if dy or dx:
            c = np.roll(c, (-dy, -dx), axis=(0, 1))
        # 화면 전체가 함께 밝아지거나 색온도가 바뀐 몫은 뺀다.
        return _outside_range(r + np.median((c - r)[::4, ::4]) if remove_global else r, c)

    channels = [
        excess("texture", remove_global=False) / _TEXTURE_UNIT,
        excess("light", remove_global=True) / _LIGHT_UNIT,
        (excess("red", remove_global=True) + excess("green", remove_global=True)) / _CHROMA_UNIT,
    ]

    h, w = ref.light.shape
    keep = np.ones((h, w), dtype=bool)
    for region in ignore:
        keep[_region(region, h, w)] = False
    m = _MAX_SHIFT_PX  # 이동 보정으로 반대편에서 밀려 들어온 가장자리 제외
    return np.maximum.reduce([_window_mean((c * keep)[m:-m, m:-m], _WINDOW) for c in channels]), "OK"


# 참고: cheol zonecheck/judge/aligned.py의 AlignedFilter.check(92행)를 참고했다. 코드는 새로 썼다.
def compare_frames(
    reference: bytes,
    current: bytes,
    ignore_rects: list[tuple[float, float, float, float]] | None = None,
) -> GateDecision:
    if reference == current:
        return GateDecision(True, 0.0, "IDENTICAL")
    diff, reason = _difference(reference, current, ignore_rects)
    if diff is None:
        return GateDecision(False, None, reason)
    score = float(diff.max())
    return GateDecision(score < 1.0, round(score, 3), "UNCHANGED" if score < 1.0 else "CHANGED")


def changed_boxes(
    reference: bytes,
    current: bytes,
    ignore_rects: list[tuple[float, float, float, float]] | None = None,
) -> tuple[list[list[float]] | None, str]:
    """달라진 덩어리마다 원본 화소 좌표의 상자 [x1, y1, x2, y2]. 비교할 수 없으면 (None, 이유)."""
    diff, reason = _difference(reference, current, ignore_rects)
    if diff is None:
        return None, reason
    todo = {(int(y), int(x)) for y, x in np.argwhere(diff >= 1.0)}
    width, _ = _load(current, tuple(ignore_rects or ())).size
    scale = width / _WIDTH
    margin = _MAX_SHIFT_PX + _WINDOW // 2  # 차이 지도의 (0, 0)이 화면에서 놓인 자리
    boxes = []
    while todo:
        stack, blob = [todo.pop()], []
        while stack:
            y, x = stack.pop()
            blob.append((y, x))
            near = {(y + j, x + i) for j in range(-_BLOB_GAP, _BLOB_GAP + 1) for i in range(-_BLOB_GAP, _BLOB_GAP + 1)} & todo
            todo -= near
            stack += near
        ys, xs = [p[0] for p in blob], [p[1] for p in blob]
        # 평균 창이 덩어리를 창 크기의 절반만큼 부풀리므로 그만큼 줄인다
        x1, y1, x2, y2 = min(xs) + 2, min(ys) + 2, max(xs) - 1, max(ys) - 1
        if x2 > x1 and y2 > y1:
            boxes.append([round(v * scale, 1) for v in (x1 + margin, y1 + margin, x2 + margin, y2 + margin)])
    return sorted(boxes), "OK"
