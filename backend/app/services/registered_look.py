"""등록한 모습으로 물건 찾기 (통합 명세 B10, 5.11절).

사람이 사진에서 고른 물건의 윤곽 안쪽을 저장해 두고, 점검 사진에서 그 모습과 짝이 맞는 특징점(SIFT)을 찾는다.
짝 가운데 한 물건의 이동·회전·확대로 함께 설명되는 것만 RANSAC으로 남기고, 충분히 남으면 그 자리에 있다고 본다.

같은 면이 비슷한 각도로 보일 때만 찾는다. 그래서 찾은 것은 믿되 찾지 못한 것을 "없다"로 읽지 않는다.
똑같은 물건이 여러 개면 보이는 만큼 찾는다. 놓친 것이 있을 수 있어 센 수는 "적어도 이만큼"이다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - cheol zonecheck/judge/aligned.py 163~184행 (커밋 dd4f949): 특징점 짝을 RANSAC으로 거르기. 사진 전체가 아니라 등록한 물건 하나를 맞춘다.

from __future__ import annotations

import io
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from app.services.adapters import DetectionResult

FOUND_BY = "REGISTERED_LOOK"
MAX_LOOKS = 5  # 물건 하나에 저장하는 모습(면)의 수
MIN_FEATURES = 50  # 모습에 특징점이 이보다 적으면 같은 면도 자주 놓친다. 등록할 때 알려 준다
MIN_MATCHES = 7  # 한 물건으로 설명되는 짝의 최소 수
_MIN_SHARE = 0.05  # 모습의 특징점 가운데 짝이 맞아야 하는 비율. 틈으로 비친 바탕만 맞은 것을 거른다
_RATIO = 0.8  # 가장 닮은 점이 둘째로 닮은 점보다 이만큼은 더 닮아야 짝으로 본다
_TOLERANCE_PX = 4.0
_SCALE = (0.4, 2.5)  # 등록할 때보다 이 범위 밖으로 작거나 크게 보이면 잘못 맞춘 것으로 본다
_MAX_SQUASH = 2.0  # 가로세로가 이보다 심하게 눌리면 다른 면이다
_SCENE_FEATURES = 8000
MAX_COPIES = 20  # 사진 한 장에서 한 모습으로 찾는 최대 개수
# 여러 개를 찾을 때는 사진의 점마다 닮은 곳을 찾으므로 우연히 맞는 짝이 많다. 더 많이 맞아야 물건으로 본다
_COPY_MATCHES = 12
_COPY_SHARE = 0.15
_EDGE_PX = 3  # 윤곽 바로 안쪽은 배경이 섞인다


class LookUnavailable(RuntimeError):
    """이 서버에서는 등록한 모습으로 찾을 수 없다."""


@dataclass(frozen=True)
class _Features:
    points: np.ndarray
    descriptors: np.ndarray | None
    outline: np.ndarray  # 물건의 바깥 모양


def _cv2() -> Any:
    try:
        import cv2
    except ImportError as exc:
        raise LookUnavailable("opencv가 설치되지 않아 등록한 모습으로 찾을 수 없습니다.") from exc
    return cv2


def cut_out(photo: bytes, polygon: list[list[float]]) -> bytes:
    """윤곽 안쪽만 남긴 PNG. 둘레의 사람이나 다른 물건은 저장하지 않는다."""
    img = Image.open(io.BytesIO(photo)).convert("RGB")
    points = [(float(x), float(y)) for x, y in polygon]
    left, top = (max(0, int(min(p[i] for p in points))) for i in (0, 1))
    right, bottom = (min(size, int(max(p[i] for p in points)) + 1) for i, size in enumerate(img.size))
    if len(points) < 3 or right - left < 8 or bottom - top < 8:
        raise ValueError("물건의 윤곽이 너무 작습니다.")
    inside = Image.new("L", img.size, 0)
    ImageDraw.Draw(inside).polygon(points, fill=255)
    box = (left, top, right, bottom)
    out = Image.new("RGB", (right - left, bottom - top))
    out.paste(img.crop(box), mask=inside.crop(box))
    out.putalpha(inside.crop(box))
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()


def _extract(gray: np.ndarray, mask: np.ndarray | None, limit: int) -> tuple[np.ndarray, np.ndarray | None]:
    cv2 = _cv2()
    found, descriptors = cv2.SIFT_create(nfeatures=limit, contrastThreshold=0.008).detectAndCompute(gray, mask)
    if descriptors is not None:  # 비율의 제곱근으로 견주면 밝기가 달라진 사진에서 짝을 더 잘 찾는다
        descriptors = np.sqrt(descriptors / np.maximum(descriptors.sum(axis=1, keepdims=True), 1e-9))
    return np.array([k.pt for k in found], dtype=np.float32).reshape(-1, 2), descriptors


@lru_cache(maxsize=128)
def _look_features(look: bytes) -> _Features:
    cv2 = _cv2()
    img = Image.open(io.BytesIO(look)).convert("RGBA")
    alpha = (np.asarray(img)[..., 3] > 0).astype(np.uint8)
    contours, _ = cv2.findContours(alpha, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    outline = cv2.convexHull(np.concatenate(contours))[:, 0].astype(np.float32)
    inner = cv2.erode(cv2.copyMakeBorder(alpha, 1, 1, 1, 1, cv2.BORDER_CONSTANT), np.ones((3, 3), np.uint8), iterations=_EDGE_PX)[1:-1, 1:-1]
    points, descriptors = _extract(np.asarray(img.convert("RGB").convert("L")), inner * 255, 0)
    return _Features(points, descriptors, outline)


def feature_count(look: bytes) -> int:
    return len(_look_features(look).points)


def _fit(look: _Features, src: np.ndarray, dst: np.ndarray, size: tuple[int, int], need: float) -> tuple[np.ndarray, int, np.ndarray] | None:
    """짝에서 물건 하나를 찾는다. (사진 속 바깥 모양, 맞은 짝의 수, 쓴 짝)"""
    cv2 = _cv2()
    if len(src) < need:
        return None
    cv2.setRNGSeed(0)  # 같은 사진에는 늘 같은 답을 낸다
    move, kept = cv2.estimateAffine2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=_TOLERANCE_PX)
    if move is None:
        return None
    # 여러 점이 사진의 한 점에 몰린 짝은 한 번만 센다
    used = kept.ravel() > 0
    count = min(len(np.unique(p[used].round(), axis=0)) for p in (src, dst))
    big, small = np.linalg.svd(move[:, :2], compute_uv=False)
    flipped = np.linalg.det(move[:, :2]) <= 0
    if count < need or flipped or small < _SCALE[0] or big > _SCALE[1] or big / small > _MAX_SQUASH:
        return None
    shape = look.outline @ move[:, :2].T + move[:, 2]
    shown = np.clip(shape, 0, np.array(size, dtype=np.float32))
    if np.ptp(shown, axis=0).prod() < 0.5 * np.ptp(shape, axis=0).prod():
        return None
    return shown, count, used


def _pairs(a: np.ndarray, b: np.ndarray) -> tuple[list[int], list[int]]:
    """a의 점마다 b에서 가장 닮은 점. 둘째로 닮은 점과 비슷하면 뺀다."""
    cv2 = _cv2()
    good = [p[0] for p in cv2.BFMatcher(cv2.NORM_L2).knnMatch(a, b, k=2) if len(p) == 2 and p[0].distance < _RATIO * p[1].distance]
    return [m.queryIdx for m in good], [m.trainIdx for m in good]


def _locate(look: _Features, scene: tuple[np.ndarray, np.ndarray | None], size: tuple[int, int]) -> list[tuple[np.ndarray, int]]:
    """찾은 물건마다 (사진 속 바깥 모양, 맞은 짝의 수)"""
    points, descriptors = scene
    if look.descriptors is None or descriptors is None or len(look.points) < MIN_MATCHES or len(points) < MIN_MATCHES:
        return []
    found: list[tuple[np.ndarray, int]] = []
    q, t = _pairs(look.descriptors, descriptors)
    if one := _fit(look, look.points[q], points[t], size, max(MIN_MATCHES, _MIN_SHARE * len(look.points))):
        found.append(one[:2])
    # 똑같은 물건이 둘이면 모습의 점마다 닮은 곳이 둘이라 위에서는 빠진다. 사진의 점에서 거꾸로 찾아 하나씩 떼어 낸다
    t, q = _pairs(descriptors, look.descriptors)
    src, dst = look.points[q], points[t]
    need = max(_COPY_MATCHES, _COPY_SHARE * len(look.points))
    for shape, _ in found:
        away = ~_inside(dst, shape)
        src, dst = src[away], dst[away]
    while len(found) < MAX_COPIES and (more := _fit(look, src, dst, size, need)):
        shape, count, used = more
        found.append((shape, count))
        away = ~(used | _inside(dst, shape))
        src, dst = src[away], dst[away]
    return found


def _inside(points: np.ndarray, shape: np.ndarray) -> np.ndarray:
    """사진 속 물건의 네모 안에 있는 점"""
    return ((points >= shape.min(axis=0)) & (points <= shape.max(axis=0))).all(axis=1) if len(points) else np.zeros(0, dtype=bool)


def _overlap(a: list[float], b: list[float]) -> float:
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - w * h)


def add_registered(found: list[DetectionResult], photo: bytes, looks: list[tuple[str, bytes]]) -> list[DetectionResult]:
    """모델이 찾은 것에 등록한 모습으로 찾은 것을 더한다. looks는 (물건 이름, 모습)이다.

    같은 자리의 같은 이름은 모델의 것을 그대로 두고, 이름이 다르면 사람이 등록한 이름을 쓴다.
    """
    if not looks:
        return found
    gray = np.asarray(Image.open(io.BytesIO(photo)).convert("L"))
    scene, size = _extract(gray, None, _SCENE_FEATURES), (gray.shape[1], gray.shape[0])
    hits = []
    for name, look in looks:
        for shape, count in _locate(_look_features(look), scene, size):
            box = [float(v) for v in (*shape.min(axis=0), *shape.max(axis=0))]
            hits.append((count, name, box, [[float(x), float(y)] for x, y in shape]))
    out = list(found)
    taken: list[list[float]] = []
    for count, name, box, shape in sorted(hits, key=lambda h: h[0], reverse=True):
        if any(_overlap(box, t) > 0.3 for t in taken):
            continue  # 같은 자리의 다른 면
        taken.append(box)
        same_spot = [d for d in out if d["class_name"] != "person" and _overlap(box, d["bbox_xyxy"]) > 0.5]
        if any(str(d["class_name"]).strip().lower() == name for d in same_spot):
            continue
        out = [d for d in out if not any(d is s for s in same_spot)]
        out.append({"class_name": name, "confidence": 1.0, "bbox_xyxy": box, "mask_polygon": shape, "found_by": FOUND_BY, "matches": count})  # type: ignore[typeddict-unknown-key]
    return out
