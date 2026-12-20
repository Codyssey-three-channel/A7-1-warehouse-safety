"""정렬·조명 보정 거름망. 이전 시제품의 방식을 거름망 약속에 맞춰 옮겼다. ref: D-08의 결정 2번

흔들림을 맞춘 뒤, 조명에 덜 흔들리는 특징 네 가지를 기준 사진과 비교한다.

- texture: 로그 밝기에서 주변 평균을 뺀 무늬. 완만한 그림자와 전체 밝기 변화가 사라진다.
- edge: 아주 좁은 범위의 밝기 차이. 물체의 또렷한 윤곽은 남고 경계가 흐린 그림자는 작아진다.
- chroma: 색의 비율. 그림자가 져도 거의 그대로다.
- light: 그림자나 햇빛으로 보기 어려울 만큼 큰 밝기 변화.

기준 사진마다 1화소 이웃의 최솟값과 최댓값을 구해 '정상 범위'로 삼고, 범위를 벗어난 만큼만 차이로 본다.
달라진 화소의 지도는 기준 사진의 좌표에 맞춰져 있어, 등록한 구역과 그대로 겹쳐 볼 수 있다.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import cv2
import numpy as np

from zonecheck.core.geometry import polygon_mask
from zonecheck.core.types import UnseenReason, Zone
from zonecheck.judge.base import Change
from zonecheck.judge.params import AlignedParams


def _ellipse(size: int) -> np.ndarray:
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


@dataclass
class _Frame:
    """사진 한 장에서 한 번만 계산해 구역마다 다시 쓰는 것."""

    usable: bool
    reason: UnseenReason | None
    detail: dict
    changed: np.ndarray | None = None  # 계산 크기의 달라진 화소
    valid: np.ndarray | None = None  # 맞춘 뒤에도 사진 안에 있는 화소
    mask: np.ndarray | None = None  # 사진 크기의 달라진 화소
    aligned: np.ndarray | None = None  # 기준 사진에 맞춘 지금 사진(사진 크기)


class AlignedFilter:
    """구역이 기준 사진과 달라졌는지 본다. fit(기준 사진들) 뒤에 check(사진, 구역)을 부른다."""

    name = "aligned"
    version = "1"

    def __init__(self, params: AlignedParams | None = None):
        self.params = params or AlignedParams()
        self._shape: tuple | None = None
        self._last: tuple | None = None  # (사진, 지문, 계산 결과)
        self.frames_computed = 0  # 정렬과 차이 계산을 한 횟수. 되풀이하지 않는지 확인하는 데 쓴다

    # ---- 약속 ----

    def fit(self, references: Sequence[np.ndarray]) -> None:
        """빈 상태의 기준 사진을 받는다. 첫 장이 정렬의 기준이다."""
        if not references:
            raise ValueError("기준 사진이 1장 이상 필요합니다.")
        if len({r.shape for r in references}) > 1:
            raise ValueError("기준 사진의 크기가 서로 다릅니다.")
        if references[0].ndim != 3 or references[0].shape[2] != 3:
            raise ValueError("사진은 BGR 3채널이어야 합니다.")
        self._shape = references[0].shape
        self._last = None
        small = [self._shrink(r) for r in references]
        self._anchor_gray = cv2.cvtColor(small[0], cv2.COLOR_BGR2GRAY)
        self._orb = cv2.ORB_create(self.params.orb_features)
        self._anchor_points = self._orb.detectAndCompute(self._anchor_gray, None)
        k = np.ones((3, 3), np.uint8)
        maps = [self._features(self._align(r)[0]) for r in small]
        self._low = [np.min([cv2.erode(m[i], k) for m in maps], axis=0) for i in range(5)]
        self._high = [np.max([cv2.dilate(m[i], k) for m in maps], axis=0) for i in range(5)]
        self._mid = [(a + b) / 2 for a, b in zip(self._low, self._high)]

    def check(self, image: np.ndarray, zone: Zone) -> Change:
        frame = self._frame(image)
        if not frame.usable:
            return Change(False, False, 0.0, None, frame.reason, dict(frame.detail))
        scale = frame.changed.shape[1] / image.shape[1]
        inside = polygon_mask(np.asarray(zone.polygon, float) * scale, frame.changed.shape)
        pixels = int(inside.sum())
        if pixels == 0:
            detail = {**frame.detail, "note": "구역이 사진 안에 없다"}
            return Change(False, False, 0.0, None, UnseenReason.UNDECIDED, detail)
        seen = float(frame.valid[inside].mean())
        detail = {**frame.detail, "zone_seen": round(seen, 3)}
        if seen < self.params.min_zone_valid:
            return Change(False, False, 0.0, None, UnseenReason.MISALIGNED, detail)
        score = float(frame.changed[inside].sum()) / pixels
        return Change(True, score >= self.params.area, score, frame.mask, None, detail, frame.aligned)

    # ---- 사진 한 장에 한 번 하는 계산 ----

    def _frame(self, image: np.ndarray) -> _Frame:
        if self._shape is None:
            raise RuntimeError("먼저 기준 사진으로 fit을 실행하세요.")
        if image.shape != self._shape:
            raise ValueError(f"사진 크기 {image.shape[:2]}가 기준 사진 {self._shape[:2]}와 다릅니다.")
        # 같은 배열이 다시 오면 앞의 결과를 쓴다. 그 사이 내용이 바뀌었는지는 듬성듬성 읽은 지문으로 본다.
        mark = hash(image[::31, ::37].tobytes())
        if self._last is not None and self._last[0] is image and self._last[1] == mark:
            return self._last[2]
        frame = self._analyze(self._shrink(image), image.shape)
        self.frames_computed += 1
        self._last = (image, mark, frame)
        return frame

    def _analyze(self, small: np.ndarray, full_shape: tuple) -> _Frame:
        p = self.params
        brightness = float(np.median(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)))
        if brightness < p.dark_level:
            return _Frame(False, UnseenReason.DARK, {"brightness": round(brightness, 1)})
        moved, valid, how = self._align(small)
        detail = {"brightness": round(brightness, 1), **how}
        if how["similarity"] < p.min_similarity or how.get("move", 0.0) > p.max_move:
            return _Frame(False, UnseenReason.MISALIGNED, detail)
        changed = self._decide(self._differences(moved, valid), valid)
        detail["frame_changed"] = round(float(changed.mean()), 4)
        mask = changed
        if changed.shape != full_shape[:2]:
            size = (full_shape[1], full_shape[0])
            mask = cv2.resize(changed.astype(np.uint8), size, interpolation=cv2.INTER_NEAREST) > 0
        mask.setflags(write=False)  # 구역 여러 개가 같은 배열을 나눠 쓴다
        aligned = moved.view()  # 판정 자리가 지금 사진을 구역 좌표에서 볼 수 있게 넘긴다
        if moved.shape != full_shape:
            aligned = cv2.resize(moved, (full_shape[1], full_shape[0]), interpolation=cv2.INTER_LINEAR)
        aligned.setflags(write=False)
        return _Frame(True, None, detail, changed, valid, mask, aligned)

    def _shrink(self, image: np.ndarray) -> np.ndarray:
        h, w = image.shape[:2]
        if w <= self.params.work_width:
            return image
        size = (self.params.work_width, round(h * self.params.work_width / w))
        return cv2.resize(image, size, interpolation=cv2.INTER_AREA)

    # ---- 정렬 ----

    def _align(self, image: np.ndarray) -> tuple[np.ndarray, np.ndarray, dict]:
        """새 사진을 첫 기준 사진에 맞춘다. 맞춘 결과가 더 비슷할 때만 쓴다."""
        p = self.params
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape
        everywhere = np.ones((h, w), bool)
        best, best_score = None, self._similarity(gray, everywhere)
        start = np.float32([[1, 0, 0], [0, 1, 0]])
        points, desc = self._orb.detectAndCompute(gray, None)
        if desc is not None and self._anchor_points[1] is not None:
            matches = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(self._anchor_points[1], desc)
            if len(matches) >= p.min_matches:
                a = np.float32([self._anchor_points[0][m.queryIdx].pt for m in matches])
                b = np.float32([points[m.trainIdx].pt for m in matches])
                cv2.setRNGSeed(0)
                m, inliers = cv2.estimateAffinePartial2D(
                    a, b, method=cv2.RANSAC, ransacReprojThreshold=p.ransac_threshold
                )
                if m is not None and inliers.sum() >= p.min_matches and self._plausible(m, w):
                    start = np.float32(m)
        for warp in (self._refine(gray, start), start):
            if warp is None or not self._plausible(warp, w):
                continue
            moved, valid = self._warp(gray, warp)
            score = self._similarity(moved, valid)
            if score > best_score + p.min_gain:
                best, best_score = warp, score
        how = {"similarity": round(best_score, 3), "aligned": best is not None}
        if best is None:
            return image, everywhere, how
        # 네 귀퉁이가 움직인 거리 가운데 가장 큰 것을 사진 너비에 대한 비율로 적는다.
        corners = np.float32([[0, 0, 1], [w, 0, 1], [w, h, 1], [0, h, 1]])
        how["move"] = round(float(np.hypot(*(corners @ best.T - corners[:, :2]).T).max()) / w, 4)
        return (*self._warp(image, best), how)

    def _refine(self, gray: np.ndarray, start: np.ndarray) -> np.ndarray | None:
        try:
            stop = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, self.params.ecc_iterations, 1e-5)
            return cv2.findTransformECC(self._anchor_gray, gray, start.copy(), cv2.MOTION_AFFINE, stop, None, 5)[1]
        except cv2.error:
            return None

    def _plausible(self, warp: np.ndarray, width: int) -> bool:
        """고정 카메라가 살짝 흔들린 정도를 넘는 변환은 잘못 맞춘 것으로 본다."""
        p = self.params
        return bool(np.abs(warp[:, :2] - np.eye(2)).max() < p.max_linear and np.abs(warp[:, 2]).max() < p.max_shift * width)

    @staticmethod
    def _warp(image: np.ndarray, warp: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        h, w = image.shape[:2]
        flags = cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
        moved = cv2.warpAffine(image, warp, (w, h), flags=flags, borderMode=cv2.BORDER_REPLICATE)
        valid = cv2.warpAffine(np.ones((h, w), np.uint8), warp, (w, h), flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP)
        return moved, valid > 0

    def _similarity(self, gray: np.ndarray, valid: np.ndarray) -> float:
        """밝기 기울기의 상관. 조명이 바뀌어도 쓸 수 있다."""

        def edges(g):
            g = cv2.GaussianBlur(g, (0, 0), 1).astype(np.float32)
            return np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))[valid]

        a, b = np.minimum(edges(gray), 200), np.minimum(edges(self._anchor_gray), 200)
        if a.size < 2 or a.std() == 0 or b.std() == 0:
            return 0.0
        return float(np.corrcoef(a, b)[0, 1])

    # ---- 차이 ----

    @staticmethod
    def _features(image: np.ndarray) -> list[np.ndarray]:
        img = cv2.GaussianBlur(image, (0, 0), 1).astype(np.float32) + 8
        total = img.sum(axis=2)
        log = np.log(total)
        size = max(9, image.shape[1] // 24) | 1
        return [
            log - cv2.blur(log, (size, size)),
            img[..., 2] / total,
            img[..., 0] / total,
            log,
            log - cv2.blur(log, (5, 5)),
        ]

    def _differences(self, moved: np.ndarray, valid: np.ndarray) -> list[np.ndarray]:
        """특징별로 정상 범위를 벗어난 크기."""
        feats = self._features(moved)
        # 화면 전체의 색온도와 밝기 변화는 중앙값 차이로 빼 준다.
        for i in (1, 2, 3):
            feats[i] = feats[i] - np.median((feats[i] - self._mid[i])[valid])
        return [np.maximum(np.maximum(f - hi, lo - f), 0) for f, lo, hi in zip(feats, self._low, self._high)]

    def _decide(self, over: list[np.ndarray], valid: np.ndarray) -> np.ndarray:
        p = self.params
        hit = (
            (over[0] > p.texture)
            | (np.maximum(over[1], over[2]) > p.chroma)
            | (over[3] > p.light)
            | (over[4] > p.edge)
        )
        hit = (hit & valid).astype(np.uint8)
        hit = cv2.morphologyEx(hit, cv2.MORPH_OPEN, _ellipse(3))
        return cv2.morphologyEx(hit, cv2.MORPH_CLOSE, _ellipse(7)) > 0
