"""코드로 그리는 합성 장면. 고정 카메라로 바닥의 테이프 구역을 비스듬히 내려다본 사진과 정답 사실을 만든다.

이전 시제품(projects/a7-1/prototype/tools/synthetic.py)의 카메라 투영 방식을 바탕으로 새로 썼다.

- 바닥 좌표(m): X 오른쪽, Y 카메라에서 멀어지는 쪽, Z 위. 카메라는 (0, 0, 높이)에 있다.
- 구역은 바닥 위의 사각형이고, 사각형의 변이 테이프(폭 5cm)의 가운데 선이다.
- 물건은 바닥에 놓인 직육면체다. 바닥면의 사실(겹침, 선 넘음)은 바닥 좌표에서 정확히 계산하고,
  화면의 사실(가림, 보이는 비율)은 실제로 그린 화소에서 센다.
- 같은 시드는 같은 장면과 같은 화소를 낸다. Windows의 numpy 2.5.5, OpenCV 4.14에서 프로세스와
  스레드 수를 바꿔 확인했다. 다른 운영체제·CPU(OpenCV의 SIMD 경로, JPEG)에서 화소가 같은지는 확인하지 않았다.
  정답 사실은 바닥 좌표에서 계산하므로 화소가 조금 달라도 거의 같다(가림 비율만 화소에 기댄다).

쓰는 법::

    scenes = make_scenes("practice", 20)          # 연습용 시드 앞쪽 20개
    scene = make_scene(20_001)                     # 시드 하나 (평가용)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterator, Sequence

import cv2
import numpy as np

from zonecheck.core.config import ZONE_DEFAULTS
from zonecheck.core.types import Expected, Importance, Zone, ZoneKind
from zonecheck.evalkit.dataset import ObjectFact, Photo, Scene, ZoneTruth, save_scene

# ---------------------------------------------------------------- 시드

# 연습용(부품 조정)과 평가용(채점) 시드. 장면 단위로 나뉜다(evaluation.md '나누기').
# 시제품은 시드 1(조정용)과 2026(평가용)을 썼다. 두 값은 아래 두 범위 어디에도 들지 않는다.
# 생성 방식도 시제품과 달라(_NAMESPACE를 섞는다) 같은 수를 넣어도 같은 장면이 나오지 않는다.
PRACTICE_SEEDS = range(10_000, 11_000)
EVALUATION_SEEDS = range(20_000, 21_000)
SPLITS = {"practice": PRACTICE_SEEDS, "evaluation": EVALUATION_SEEDS}
PROTOTYPE_SEEDS = frozenset({1, 2026})  # 시제품이 쓴 시드 (겹치지 않음을 시험한다)
_NAMESPACE = 0x20C4EC  # 이 생성기 전용 난수 흐름

DEFAULT_SIZE = (960, 540)  # 가로, 세로
_START = datetime(2026, 1, 5, 9, 0)
_PHOTO_EVERY = timedelta(minutes=5)


def split_of(seed: int) -> str:
    """시드가 연습용인지 평가용인지. 범위 밖이면 ValueError."""
    for name, seeds in SPLITS.items():
        if seed in seeds:
            return name
    raise ValueError(f"시드 {seed}는 연습용 {PRACTICE_SEEDS}도 평가용 {EVALUATION_SEEDS}도 아니다")


def _rng(seed: int, stream: int) -> np.random.Generator:
    return np.random.default_rng([_NAMESPACE, seed, stream])


# ---------------------------------------------------------------- 태그 (변화의 종류)

T_EMPTY_AISLE = "빈 통로"
T_INSIDE = "통로 안 상자"
T_CROSS = "통로 선 걸침"
T_COVER_NEAR = "가림(앞)"
T_COVER_SIDE = "가림(옆)"
T_OUT_FAR = "밖 물건(뒤)"
T_NEAR_MISS = "선 가까이 밖"
T_INSIDE_COVERED = "통로 안 상자+가림"
T_SEAT_PRESENT = "지정석 있음"
T_SEAT_EMPTY = "자리 비움"
T_SEAT_OVER = "지정석 선 걸침"
T_SEAT_AWAY = "물건이 자리 밖"
T_CLUTTER = "주변 잡동사니"
T_LIGHT_SMALL = "작은 변화"
T_LIGHT_GAIN = "밝기 변화"
T_LIGHT_SIDE = "한쪽 빛과 그림자"
T_SUN_PATCH = "햇빛 자국"
T_SHAKE = "흔들림"
T_NOISE = "잡음 큼"
T_TINT = "색온도"
T_FLOOR_LIKE = "바닥 비슷한 색"
T_FLOOR_HIT = "바닥 겹침"
T_SCREEN_ONLY = "화면에서만 가림"
T_SHADOW_IN = "그림자 들어옴"
T_NOTHING = "관련 물건 없음"
T_LIGHT_ONLY = "조명·흔들림만"

_AISLE_PLAN = (T_EMPTY_AISLE, T_INSIDE, T_CROSS, T_COVER_NEAR, T_COVER_SIDE, T_OUT_FAR, T_NEAR_MISS, T_INSIDE_COVERED)
_SEAT_PLAN = (T_SEAT_PRESENT, T_SEAT_PRESENT, T_SEAT_PRESENT, T_SEAT_EMPTY, T_SEAT_EMPTY, T_SEAT_EMPTY, T_SEAT_OVER, T_SEAT_OVER)
_LIGHT_PLAN = (T_LIGHT_SMALL, T_LIGHT_SMALL, T_LIGHT_GAIN, T_LIGHT_GAIN, T_LIGHT_SIDE, T_LIGHT_SIDE, T_SHAKE, T_SHAKE)


# ---------------------------------------------------------------- 카메라


@dataclass(frozen=True)
class Camera:
    """핀홀 카메라. 렌즈 왜곡은 없다."""

    height: float  # 바닥에서의 높이(m)
    tilt: float  # 수평에서 아래로 기운 각도(도)
    yaw: float = 0.0  # 오른쪽으로 돈 각도(도)
    hfov: float = 80.0  # 가로 화각(도)
    size: tuple[int, int] = DEFAULT_SIZE

    @property
    def focal(self) -> float:
        return (self.size[0] / 2) / math.tan(math.radians(self.hfov / 2))

    def project(self, pts, shake=(0.0, 0.0, 0.0)) -> np.ndarray:
        """바닥 좌표 (..., 3)을 화면 좌표 (..., 2)로. shake는 (좌우, 상하, 회전) 각도(도)."""
        w, h = self.size
        pts = np.asarray(pts, float)
        a = math.radians(self.yaw + shake[0])
        t = math.radians(self.tilt + shake[1])
        r = math.radians(shake[2])
        x = pts[..., 0] * math.cos(a) - pts[..., 1] * math.sin(a)
        y = pts[..., 0] * math.sin(a) + pts[..., 1] * math.cos(a)
        dz = pts[..., 2] - self.height
        depth = y * math.cos(t) - dz * math.sin(t)
        v = -y * math.sin(t) - dz * math.cos(t)
        f = self.focal
        px, py = f * x / depth, f * v / depth
        return np.stack([w / 2 + px * math.cos(r) - py * math.sin(r), h / 2 + px * math.sin(r) + py * math.cos(r)], -1)

    def ground_of_pixels(self, shake=(0.0, 0.0, 0.0)) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """화소마다 비친 바닥 좌표 (X, Y)와, 바닥이 비친 화소인지(지평선 아래)."""
        w, h = self.size
        a = math.radians(self.yaw + shake[0])
        t = math.radians(self.tilt + shake[1])
        r = math.radians(shake[2])
        f = self.focal
        u, v = np.meshgrid(np.arange(w, dtype=np.float64) - w / 2, np.arange(h, dtype=np.float64) - h / 2)
        px = u * math.cos(r) + v * math.sin(r)
        py = -u * math.sin(r) + v * math.cos(r)
        dx = px / f
        dy = -py / f * math.sin(t) + math.cos(t)
        dzz = -py / f * math.cos(t) - math.sin(t)
        ok = dzz < -1e-4
        s = np.where(ok, -self.height / np.where(ok, dzz, -1.0), 0.0)
        xr, yr = s * dx, s * dy
        gx = xr * math.cos(a) + yr * math.sin(a)
        gy = -xr * math.sin(a) + yr * math.cos(a)
        return gx, gy, ok

    def ground_rows(self) -> tuple[float, float]:
        """화면 아래 끝과 위 끝에 비친 바닥의 거리(Y, 흔들림·좌우 회전 없이). 위 끝이 지평선 위면 inf."""
        vhalf = math.degrees(math.atan((self.size[1] / 2) / self.focal))
        near = self.height / math.tan(math.radians(self.tilt + vhalf))
        far_angle = self.tilt - vhalf
        far = self.height / math.tan(math.radians(far_angle)) if far_angle > 0.5 else math.inf
        return near, far


# 카메라 몇 가지: (높이 m, 아래로 기운 각도, 가로 화각). 시제품의 네 배치를 바탕으로 했다.
CAMERA_PRESETS = ((2.6, 42.0, 80.0), (3.2, 35.0, 75.0), (3.6, 28.0, 70.0), (5.0, 40.0, 80.0))


# ---------------------------------------------------------------- 바닥의 사각형과 물건


Rect = tuple[float, float, float, float]  # x0, y0, x1, y1 (바닥, m)


def _rect_poly(r: Rect) -> np.ndarray:
    x0, y0, x1, y1 = r
    return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float)


@dataclass(frozen=True)
class Box:
    """바닥에 놓인 직육면체."""

    x: float  # 바닥면 중심(m)
    y: float
    w: float  # 가로(m)
    l: float  # 세로(m)
    h: float  # 높이(m)
    turn: float = 0.0  # 돈 각도(라디안)
    color: tuple[float, float, float] = (70.0, 120.0, 170.0)  # BGR
    color_name: str = "종이상자"
    item: str = "box"
    floor_like: bool = False
    role: str = ""  # 놓은 목적. 기준 구역의 태그가 된다
    anchor: str = ""  # 놓을 때 기준으로 삼은 구역 id

    def footprint(self) -> np.ndarray:
        c, s = math.cos(self.turn), math.sin(self.turn)
        pts = []
        for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            dx, dy = a * self.w / 2, b * self.l / 2
            pts.append([self.x + dx * c - dy * s, self.y + dx * s + dy * c])
        return np.array(pts, float)

    def vertices(self) -> np.ndarray:
        f = self.footprint()
        return np.concatenate([np.c_[f, np.zeros(4)], np.c_[f, np.full(4, self.h)]])


def _area(poly: np.ndarray) -> float:
    if len(poly) < 3:
        return 0.0
    x, y = poly[:, 0], poly[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def _clip_rect(poly: np.ndarray, r: Rect) -> np.ndarray:
    """볼록 다각형을 축에 나란한 사각형으로 자른다 (Sutherland–Hodgman)."""
    x0, y0, x1, y1 = r
    planes = ((0, x0, 1), (0, x1, -1), (1, y0, 1), (1, y1, -1))  # (축, 값, 안쪽 방향)
    out = [tuple(p) for p in poly]
    for axis, val, sign in planes:
        if not out:
            break
        src, out = out, []
        for i, cur in enumerate(src):
            prev = src[i - 1]
            ci = (cur[axis] - val) * sign >= 0
            pi = (prev[axis] - val) * sign >= 0
            if ci != pi:
                k = (val - prev[axis]) / (cur[axis] - prev[axis])
                out.append((prev[0] + k * (cur[0] - prev[0]), prev[1] + k * (cur[1] - prev[1])))
            if ci:
                out.append(cur)
    return np.array(out, float).reshape(-1, 2)


def _overlap(poly: np.ndarray, r: Rect) -> float:
    return _area(_clip_rect(poly, r))


def _intrusion(poly: np.ndarray, r: Rect) -> float:
    """바닥면이 선 안쪽으로 들어온 깊이: 사각형을 d만큼 줄여도 겹치는 가장 큰 d."""
    x0, y0, x1, y1 = r
    if _overlap(poly, r) <= 1e-12:
        return 0.0
    lo, hi = 0.0, min(x1 - x0, y1 - y0) / 2
    for _ in range(40):
        mid = (lo + hi) / 2
        if _overlap(poly, (x0 + mid, y0 + mid, x1 - mid, y1 - mid)) > 1e-12:
            lo = mid
        else:
            hi = mid
    return lo


def _outside(poly: np.ndarray, r: Rect) -> float:
    """바닥면이 선 바깥으로 나간 가장 먼 거리. 볼록 다각형이라 꼭짓점만 보면 된다."""
    x0, y0, x1, y1 = r
    dx = np.maximum.reduce([x0 - poly[:, 0], np.zeros(len(poly)), poly[:, 0] - x1])
    dy = np.maximum.reduce([y0 - poly[:, 1], np.zeros(len(poly)), poly[:, 1] - y1])
    return float(np.hypot(dx, dy).max())


def _seg_dist(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> float:
    ab = b - a
    k = float(np.clip(np.dot(p - a, ab) / max(float(np.dot(ab, ab)), 1e-12), 0, 1))
    return float(np.linalg.norm(p - (a + k * ab)))


def _poly_gap(p: np.ndarray, q: np.ndarray) -> float:
    """겹치지 않는 두 볼록 다각형 사이의 거리."""
    best = math.inf
    for P, Q in ((p, q), (q, p)):
        for pt in P:
            for i in range(len(Q)):
                best = min(best, _seg_dist(pt, Q[i], Q[(i + 1) % len(Q)]))
    return best


def _separated(p: np.ndarray, q: np.ndarray, clearance: float) -> bool:
    """두 볼록 다각형이 clearance 이상 떨어져 있는가 (분리축)."""
    for poly in (p, q):
        for i in range(len(poly)):
            e = poly[(i + 1) % len(poly)] - poly[i]
            n = np.array([-e[1], e[0]]) / max(float(np.hypot(*e)), 1e-12)
            a, b = p @ n, q @ n
            if a.max() + clearance <= b.min() or b.max() + clearance <= a.min():
                return True
    return False


# ---------------------------------------------------------------- 배치 (카메라, 구역, 바닥)


@dataclass(frozen=True)
class ZoneSpec:
    zone: Zone
    rect: Rect


@dataclass(frozen=True)
class Layout:
    """한 장면의 고정된 것: 카메라, 구역, 바닥 무늬, 등록할 물건."""

    seed: int
    camera: Camera
    zones: tuple[ZoneSpec, ...]
    arrangement: str  # side_by_side(통로 옆 지정석) / front_back(통로 뒤 지정석)
    texture: np.ndarray  # 위에서 본 바닥 (float32 BGR)
    floor_color: tuple[float, float, float]
    wall_color: tuple[float, float, float]
    cart: Box  # 지정석에 등록한 물건 (위치는 사진마다 다시 정한다)

    def spec(self, zone_id: str) -> ZoneSpec:
        for z in self.zones:
            if z.zone.id == zone_id:
                return z
        raise KeyError(zone_id)


_PX = 64  # 바닥 무늬 1m당 화소
_TEX_X = (-8.0, 8.0)
_TEX_Y = (0.0, 24.0)
_TAPE_M = 0.05
_YELLOW = (40.0, 200.0, 230.0)

_PALETTE = (
    ("종이상자", (70, 120, 170)),
    ("빨강", (55, 55, 185)),
    ("파랑", (160, 95, 40)),
    ("검정", (45, 45, 48)),
    ("흰색", (225, 225, 222)),
    ("초록", (60, 140, 60)),
    ("주황", (40, 120, 230)),
    ("짙은 회색", (85, 85, 88)),
)


def _floor_like(rng: np.random.Generator, floor: Sequence[float]) -> tuple[float, ...]:
    """바닥과 비슷한 밝은 회색. 시제품이 자주 놓친 경우다."""
    k = rng.uniform(0.97, 1.15)
    return tuple(float(np.clip(c * k + rng.uniform(-4, 4), 0, 255)) for c in floor)


def _pick_color(rng: np.random.Generator, floor, p_floor_like: float) -> tuple[tuple[float, ...], str, bool]:
    if rng.random() < p_floor_like:
        return _floor_like(rng, floor), "바닥 비슷한 회색", True
    name, bgr = _PALETTE[int(rng.integers(len(_PALETTE)))]
    return tuple(float(c) for c in bgr), name, False


def _make_zones(rng: np.random.Generator, cam: Camera) -> tuple[str, Rect, Rect]:
    near, far = cam.ground_rows()
    y0 = near + rng.uniform(0.9, 1.3)  # 앞쪽에 가리는 물건을 둘 자리를 남긴다
    arrangement = "side_by_side" if rng.random() < 0.6 else "front_back"
    if arrangement == "side_by_side":
        aw, al = rng.uniform(1.0, 1.4), rng.uniform(2.4, 3.2)
        sw, sl = rng.uniform(1.0, 1.25), rng.uniform(1.0, 1.3)
        gap = rng.uniform(0.6, 0.9)
        left = rng.random() < 0.5  # 통로가 왼쪽인가
        total = aw + gap + sw
        xs = -total / 2
        if left:
            aisle = (xs, y0, xs + aw, y0 + al)
            sx0 = xs + aw + gap
        else:
            sx0 = xs
            aisle = (xs + sw + gap, y0, xs + total, y0 + al)
        sy0 = y0 + rng.uniform(0.3, max(0.31, al - sl - 0.3))
        seat = (sx0, sy0, sx0 + sw, sy0 + sl)
    else:
        aw, al = rng.uniform(1.0, 1.3), rng.uniform(2.8, 3.4)  # 가로로 지나가는 통로
        sw, sl = rng.uniform(1.0, 1.25), rng.uniform(1.0, 1.3)
        aisle = (-al / 2, y0, al / 2, y0 + aw)
        sx0 = rng.uniform(-al / 2 + 0.1, al / 2 - sw - 0.1)
        sy0 = y0 + aw + rng.uniform(0.45, 0.7)
        seat = (sx0, sy0, sx0 + sw, sy0 + sl)
    # 좌우 회전이 있으면 구역 묶음을 화면 가운데 줄로 옮긴다
    yc = (min(aisle[1], seat[1]) + max(aisle[3], seat[3])) / 2
    shift = yc * math.tan(math.radians(cam.yaw))
    aisle = (aisle[0] + shift, aisle[1], aisle[2] + shift, aisle[3])
    seat = (seat[0] + shift, seat[1], seat[2] + shift, seat[3])
    return arrangement, aisle, seat


def _fits(cam: Camera, rects: Sequence[Rect], margin: float = 0.04) -> bool:
    w, h = cam.size
    near, far = cam.ground_rows()
    for r in rects:
        if r[3] > min(far - 1.0, _TEX_Y[1] - 4) or r[1] < near + 0.5:
            return False
        p = cam.project(np.c_[_rect_poly(r), np.zeros(4)])
        if (p[:, 0] < margin * w).any() or (p[:, 0] > (1 - margin) * w).any():
            return False
        if (p[:, 1] < margin * h).any() or (p[:, 1] > (1 - margin) * h).any():
            return False
    return True


def _noise(rng: np.random.Generator, shape: tuple[int, int], cell: int, amp: float) -> np.ndarray:
    small = rng.normal(0, amp, (shape[0] // cell + 2, shape[1] // cell + 2)).astype(np.float32)
    return cv2.resize(small, (shape[1], shape[0]), interpolation=cv2.INTER_CUBIC)


def _texture(rng: np.random.Generator, rects: Sequence[Rect], two_lines_aisle: bool) -> tuple[np.ndarray, tuple[float, ...]]:
    """위에서 본 바닥 무늬와 테이프. 바닥의 평균색을 함께 낸다."""
    H = int((_TEX_Y[1] - _TEX_Y[0]) * _PX)
    W = int((_TEX_X[1] - _TEX_X[0]) * _PX)
    if rng.random() < 0.2:  # 녹색 에폭시 바닥
        base_color = np.array([rng.uniform(95, 120), rng.uniform(130, 150), rng.uniform(85, 105)])
    else:  # 회색 콘크리트
        g = rng.uniform(105, 175)
        base_color = g * (1 + rng.uniform(-0.05, 0.05, 3))
    lum = 1 + (_noise(rng, (H, W), 96, 0.05) + _noise(rng, (H, W), 16, 0.03) + _noise(rng, (H, W), 3, 0.025))
    tex = lum[..., None] * base_color.astype(np.float32)[None, None, :]
    if rng.random() < 0.5:  # 타일 이음매
        step = int(rng.choice([0.5, 0.6, 1.0]) * _PX)
        tex[::step] *= 0.85
        tex[:, ::step] *= 0.85
    for _ in range(int(rng.integers(15, 40))):  # 긁힌 자국과 얼룩
        a = rng.uniform([0, 0], [W, H])
        b = a + rng.normal(0, 50, 2)
        k = rng.uniform(0.75, 0.92)
        cv2.line(tex, tuple(int(v) for v in a), tuple(int(v) for v in b), tuple(float(c * k) for c in base_color), 1)
    for _ in range(int(rng.integers(0, 4))):
        c = rng.uniform([0, 0], [W, H])
        cv2.circle(tex, tuple(int(v) for v in c), int(rng.uniform(6, 30)), tuple(float(x * rng.uniform(0.85, 0.95)) for x in base_color), -1)
    tex = cv2.GaussianBlur(tex, (0, 0), 0.8)

    def to_px(x, y):
        return (x - _TEX_X[0]) * _PX, (y - _TEX_Y[0]) * _PX

    tape = np.zeros((H, W), np.float32)
    thick = max(2, int(round(_TAPE_M * _PX)))
    for i, r in enumerate(rects):
        x0, y0 = to_px(r[0], r[1])
        x1, y1 = to_px(r[2], r[3])
        p0, p1 = (int(round(x0)), int(round(y0))), (int(round(x1)), int(round(y1)))
        if i == 0 and two_lines_aisle:  # 긴 두 변만 그은 통로
            if (r[2] - r[0]) < (r[3] - r[1]):
                cv2.line(tape, (p0[0], p0[1]), (p0[0], p1[1]), 1.0, thick)
                cv2.line(tape, (p1[0], p0[1]), (p1[0], p1[1]), 1.0, thick)
            else:
                cv2.line(tape, (p0[0], p0[1]), (p1[0], p0[1]), 1.0, thick)
                cv2.line(tape, (p0[0], p1[1]), (p1[0], p1[1]), 1.0, thick)
        else:
            cv2.rectangle(tape, p0, p1, 1.0, thick)
    if rng.random() < 0.3:  # 구역과 상관없는 흰 선
        xs = [r[0] for r in rects] + [r[2] for r in rects]
        x = (min(xs) - rng.uniform(0.7, 1.5)) if rng.random() < 0.5 else (max(xs) + rng.uniform(0.7, 1.5))
        px = int(round(to_px(x, 0)[0]))
        white = np.zeros_like(tape)
        cv2.line(white, (px, 0), (px, H - 1), 1.0, thick)
        white = cv2.GaussianBlur(white, (0, 0), 0.7)[..., None]
        tex = tex * (1 - white) + white * np.float32(215)
    wear = np.clip(1 - np.abs(_noise(rng, (H, W), 8, 0.25)), 0.55, 1)
    tape = cv2.GaussianBlur(tape, (0, 0), 0.7) * wear
    tint = np.array(_YELLOW, np.float32) * np.float32(rng.uniform(0.9, 1.05))
    tex = tex * (1 - tape[..., None]) + tape[..., None] * tint
    return tex.astype(np.float32), tuple(float(c) for c in base_color)


def make_layout(seed: int, size: tuple[int, int] = DEFAULT_SIZE) -> Layout:
    """시드에서 장면의 고정된 것을 만든다. 구역이 화면 안에 들어갈 때까지 다시 뽑는다."""
    rng = _rng(seed, 0)
    preset = CAMERA_PRESETS[seed % len(CAMERA_PRESETS)]
    for attempt in range(40):
        h, tilt, fov = preset
        yaw = rng.uniform(-30, 30) if attempt < 20 else 0.0  # 벽 모서리에서 비스듬히 보는 배치를 흉내 낸다
        cam = Camera(height=h + rng.uniform(-0.15, 0.15), tilt=tilt + rng.uniform(-3, 3), yaw=yaw, hfov=fov, size=size)
        arrangement, aisle, seat = _make_zones(rng, cam)
        if _fits(cam, (aisle, seat)):
            break
    else:
        raise RuntimeError(f"시드 {seed}: 구역이 화면 안에 들어가는 배치를 찾지 못했다")
    tex, floor = _texture(rng, (aisle, seat), two_lines_aisle=rng.random() < 0.4)
    wall = tuple(float(c) for c in rng.uniform(150, 200) * (1 + rng.uniform(-0.05, 0.05, 3)))

    def zone(zid, name, kind, rect, expected=None):
        poly = cam.project(np.c_[_rect_poly(rect), np.zeros(4)])
        d = ZONE_DEFAULTS[(kind, Importance.NORMAL)]
        return ZoneSpec(
            Zone(
                id=zid,
                name=name,
                kind=kind,
                importance=Importance.NORMAL,
                polygon=tuple((round(float(x), 1), round(float(y), 1)) for x, y in poly),
                check_interval=d.check_interval,
                grace=d.grace,
                expected=expected,
            ),
            rect,
        )

    cart_color, cart_name, cart_like = _pick_color(rng, floor, 0.25)
    sw, sl = seat[2] - seat[0], seat[3] - seat[1]
    cart = Box(
        x=0.0, y=0.0,
        w=float(min(sw - 0.25, rng.uniform(0.55, 0.8))),
        l=float(min(sl - 0.25, rng.uniform(0.55, 0.9))),
        h=float(rng.uniform(0.3, 1.0)),
        color=cart_color, color_name=cart_name, item="cart", floor_like=cart_like, anchor="seat",
    )
    zones = (
        zone("aisle", "통로", ZoneKind.KEEP_CLEAR, aisle),
        zone("seat", "대차 자리", ZoneKind.HOME, seat, Expected(item="cart", min_count=1, max_count=1)),
    )
    return Layout(seed, cam, zones, arrangement, tex, floor, wall, cart)


# ---------------------------------------------------------------- 물건 놓기

_SIDES = {"near": (np.array([0.0, -1.0]), 1), "far": (np.array([0.0, 1.0]), 3), "left": (np.array([-1.0, 0.0]), 0), "right": (np.array([1.0, 0.0]), 2)}


def _side_line(r: Rect, side: str) -> float:
    return r[_SIDES[side][1]]


def _inner_side(r: Rect) -> str:
    """키 큰 물건이 화면에서 구역 쪽으로 기우는 옆면.

    세운 물건은 화면에서 카메라 바로 아래 바닥 점(원점)에서 멀어지는 쪽으로 기운다.
    그래서 원점을 바라보는 옆면에 세운 물건이 구역을 가린다. 카메라가 비스듬할수록(yaw) 많이 가린다.
    """
    return "right" if (r[0] + r[2]) / 2 < 0 else "left"


def _at_side(box: Box, r: Rect, side: str, extreme: str, value: float, along: float) -> Box:
    """바닥면의 가장 바깥(extreme='max') 또는 가장 안쪽('min') 점이 side 선에서 바깥으로 value(m)에 오게 놓는다.

    along은 선을 따라 0–1 사이의 위치다(모서리 근처는 피한다).
    """
    n, _ = _SIDES[side]
    fp = replace(box, x=0.0, y=0.0).footprint()
    s = fp @ n
    off = value - (s.max() if extreme == "max" else s.min())
    line = _side_line(r, side)
    # 선에 수직인 축: 중심을 line + off·n 에 두면 극점이 선에서 value만큼 떨어진다 (n의 성분은 ±1)
    # 선과 나란한 축: 바닥면이 그 변의 범위 안에 들게 한다 (모서리에서 5cm 띄움)
    if side in ("near", "far"):
        lo, hi = r[0] - fp[:, 0].min() + 0.05, r[2] - fp[:, 0].max() - 0.05
        cx = lo + (hi - lo) * along if hi > lo else (r[0] + r[2]) / 2
        cy = line + off * n[1]
    else:
        lo, hi = r[1] - fp[:, 1].min() + 0.05, r[3] - fp[:, 1].max() - 0.05
        cy = lo + (hi - lo) * along if hi > lo else (r[1] + r[3]) / 2
        cx = line + off * n[0]
    return replace(box, x=float(cx), y=float(cy))


def _ok(box: Box, placed: Sequence[Box], forbid: Sequence[Rect], cam: Camera) -> bool:
    fp = box.footprint()
    if box.h > cam.height - 0.45:
        return False
    near, _ = cam.ground_rows()
    if fp[:, 1].min() < max(0.6, near - 0.8) or fp[:, 1].max() > _TEX_Y[1] - 3:
        return False
    if fp[:, 0].min() < _TEX_X[0] + 1 or fp[:, 0].max() > _TEX_X[1] - 1:
        return False
    if any(not _separated(fp, b.footprint(), 0.05) for b in placed):
        return False
    return all(_overlap(fp, r) <= 1e-9 for r in forbid)


class _Placer:
    def __init__(self, layout: Layout, rng: np.random.Generator):
        self.layout, self.rng = layout, rng
        self.placed: list[Box] = []

    def rects(self, but: str | None = None) -> list[Rect]:
        return [z.rect for z in self.layout.zones if z.zone.id != but]

    def box(self, tall: bool = False, role: str = "", anchor: str = "", p_floor_like: float = 0.3) -> Box:
        rng = self.rng
        color, name, like = _pick_color(rng, self.layout.floor_color, p_floor_like)
        if tall:
            dims = (rng.uniform(0.4, 0.8), rng.uniform(0.4, 0.8), rng.uniform(1.1, min(1.9, self.layout.camera.height - 0.5)))
        else:
            dims = (rng.uniform(0.3, 0.65), rng.uniform(0.3, 0.65), rng.uniform(0.2, 0.9))
        return Box(0.0, 0.0, *map(float, dims), turn=float(rng.uniform(0, math.pi)), color=color, color_name=name,
                   floor_like=like, role=role, anchor=anchor)

    def try_place(self, make, forbid: Sequence[Rect], check=None, tries: int = 60) -> Box | None:
        for _ in range(tries):
            b = make()
            if _ok(b, self.placed, forbid, self.layout.camera) and (check is None or check(b)):
                self.placed.append(b)
                return b
        return None


def _place_aisle(p: _Placer, plan: str) -> None:
    lay, rng = p.layout, p.rng
    r = lay.spec("aisle").rect
    others = p.rects(but="aisle")
    allz = p.rects()

    def inside(role):
        def make():
            b = p.box(role=role, anchor="aisle")
            fp = b.footprint()
            lo = np.array([r[0], r[1]]) - fp.min(0) + 0.03
            hi = np.array([r[2], r[3]]) - fp.max(0) - 0.03
            if (hi <= lo).any():
                return replace(b, x=(r[0] + r[2]) / 2, y=(r[1] + r[3]) / 2)
            c = lo + (hi - lo) * rng.random(2)
            return replace(b, x=float(c[0]), y=float(c[1]))

        return p.try_place(make, others, check=lambda b: _outside(b.footprint(), r) == 0)

    def outside(role, sides, tall, gap, along=(0.1, 0.9)):
        def make():
            b = p.box(tall=tall, role=role, anchor="aisle")
            side = sides[int(rng.integers(len(sides)))]
            return _at_side(b, r, side, "min", float(rng.uniform(*gap)), float(rng.uniform(*along)))

        return p.try_place(make, allz)

    inner = _inner_side(r)
    if plan in (T_INSIDE, T_INSIDE_COVERED):
        inside(T_INSIDE if plan == T_INSIDE else T_INSIDE_COVERED)
    if plan == T_CROSS:
        def make():
            b = p.box(role=T_CROSS, anchor="aisle")
            side = ("near", "far", "left", "right")[int(rng.integers(4))]
            return _at_side(b, r, side, "min", -float(rng.uniform(0.09, 0.3)), float(rng.uniform(0.1, 0.9)))

        p.try_place(make, others, check=lambda b: _outside(b.footprint(), r) > 0.08)
    if plan in (T_COVER_NEAR, T_INSIDE_COVERED):
        outside(T_COVER_NEAR, ("near",), True, (0.05, 0.35))
    if plan == T_COVER_SIDE:
        # 세운 물건은 카메라 아래 점에서 본 방향(방위각)을 따라 기울어, 옆면의 앞쪽 끝에 둬야 구역을 가린다
        outside(T_COVER_SIDE, (inner,), True, (0.05, 0.3), along=(0.0, 0.35))
    if plan == T_OUT_FAR:
        outside(T_OUT_FAR, ("far",), rng.random() < 0.5, (0.05, 0.4))
    if plan == T_NEAR_MISS:
        sides = ("near", "far", "left", "right")
        outside(T_NEAR_MISS, sides, False, (0.0, 0.15))


def _place_seat(p: _Placer, plan: str) -> None:
    lay, rng = p.layout, p.rng
    r = lay.spec("seat").rect
    forbid = p.rects(but="seat")
    cart0 = replace(lay.cart, role=plan)
    small_turn = lambda: float(rng.uniform(-0.15, 0.15))

    if plan == T_SEAT_PRESENT:
        def make():
            b = replace(cart0, turn=small_turn())
            fp = b.footprint()
            lo = np.array([r[0], r[1]]) - fp.min(0) + 0.02
            hi = np.array([r[2], r[3]]) - fp.max(0) - 0.02
            if (hi <= lo).any():
                return replace(b, x=(r[0] + r[2]) / 2, y=(r[1] + r[3]) / 2)
            c = lo + (hi - lo) * rng.random(2)
            return replace(b, x=float(c[0]), y=float(c[1]))

        p.try_place(make, forbid, check=lambda b: _outside(b.footprint(), r) == 0)
    elif plan == T_SEAT_OVER:
        def make():
            b = replace(cart0, turn=small_turn())
            side = ("near", "far", "left", "right")[int(rng.integers(4))]
            return _at_side(b, r, side, "max", float(rng.uniform(0.1, 0.28)), float(rng.uniform(0.15, 0.85)))

        p.try_place(make, forbid, check=lambda b: _overlap(b.footprint(), r) >= 0.6 * b.w * b.l)
    elif plan == T_SEAT_EMPTY and rng.random() < 0.3:  # 꺼내 간 물건이 다른 곳에 서 있다
        def make():
            b = replace(cart0, role=T_SEAT_AWAY, turn=float(rng.uniform(0, math.pi)))
            side = ("near", "far", "left", "right")[int(rng.integers(4))]
            return _at_side(b, r, side, "min", float(rng.uniform(0.3, 1.0)), float(rng.uniform(0.0, 1.0)))

        p.try_place(make, p.rects())


def _place_clutter(p: _Placer) -> None:
    rng = p.rng
    rects = p.rects()
    x0 = min(r[0] for r in rects) - 2.0
    x1 = max(r[2] for r in rects) + 2.0
    y0 = min(r[1] for r in rects) - 0.5
    y1 = max(r[3] for r in rects) + 2.0

    def make():
        b = p.box(tall=rng.random() < 0.3, role=T_CLUTTER, p_floor_like=0.15)
        return replace(b, x=float(rng.uniform(x0, x1)), y=float(rng.uniform(y0, y1)))

    def far_enough(b):
        fp = b.footprint()
        return all(_overlap(fp, r) == 0 and _poly_gap(fp, _rect_poly(r)) >= 0.6 for r in rects)

    p.try_place(make, rects, check=far_enough)


# ---------------------------------------------------------------- 조명과 흔들림


@dataclass(frozen=True)
class Conditions:
    """사진 한 장의 촬영 조건."""

    gain: float = 1.0  # 전체 밝기
    slope: float = 0.0  # 한쪽에서 드는 빛의 세기 (화면 한쪽 끝에서 1±slope 배)
    slope_angle: float = 0.0  # 빛이 드는 방향 (화면, 라디안)
    tint: tuple[float, float, float] = (1.0, 1.0, 1.0)  # BGR 배율
    sun: float = 200.0  # 그림자가 뻗는 방향 (바닥, 도)
    shadow_length: float = 0.4  # 물건 높이 1m당 그림자 길이(m)
    shadow_strength: float = 0.85  # 그림자 속 바닥 밝기 배율
    shadow_blur: float = 4.0
    patch: tuple[tuple[float, float], ...] | None = None  # 햇빛 자국 (바닥 다각형)
    patch_gain: float = 1.0
    shake: tuple[float, float, float] = (0.0, 0.0, 0.0)  # 카메라 흔들림 (좌우, 상하, 회전, 도)
    noise: float = 2.5  # 센서 잡음의 표준편차
    jpeg_quality: int | None = 85  # 카메라 압축. None이면 하지 않는다
    tags: tuple[str, ...] = ()


def _conditions(rng: np.random.Generator, plan: str, near_rects: Sequence[Rect]) -> Conditions:
    tags = [plan]
    c = Conditions(
        gain=float(rng.uniform(0.94, 1.06)),
        sun=float(rng.uniform(0, 360)),
        shadow_length=float(rng.uniform(0.2, 0.6)),
        shadow_strength=float(rng.uniform(0.75, 0.9)),
        shadow_blur=float(rng.uniform(3, 7)),
        shake=tuple(float(v) for v in rng.normal(0, 0.05, 3)),
        noise=float(rng.uniform(1.5, 3.5)),
        tint=tuple(float(v) for v in 1 + rng.uniform(-0.02, 0.02, 3)),
    )
    if plan == T_LIGHT_GAIN:
        g = rng.uniform(0.45, 0.7) if rng.random() < 0.5 else rng.uniform(1.3, 1.6)
        c = replace(c, gain=float(g))
    elif plan == T_LIGHT_SIDE:
        ang = float(rng.uniform(0, 2 * math.pi))
        c = replace(c, slope=float(rng.uniform(0.25, 0.45)), slope_angle=ang, shadow_length=float(rng.uniform(1.0, 1.8)),
                    shadow_strength=float(rng.uniform(0.45, 0.65)), shadow_blur=float(rng.uniform(2, 5)))
        if rng.random() < 0.5:
            r = near_rects[int(rng.integers(len(near_rects)))]
            x = rng.uniform(r[0] - 0.5, r[2] - 0.3)
            y = rng.uniform(r[1] - 0.5, r[3] - 0.3)
            dx, dy = rng.uniform(0.6, 1.2), rng.uniform(0.6, 1.2)
            sk = rng.uniform(-0.3, 0.3)
            patch = ((x, y), (x + dx, y + sk), (x + dx + sk, y + dy + sk), (x + sk, y + dy))
            c = replace(c, patch=tuple((float(a), float(b)) for a, b in patch), patch_gain=float(rng.uniform(1.3, 1.7)))
            tags.append(T_SUN_PATCH)
    elif plan == T_SHAKE:
        c = replace(c, shake=tuple(float(v) for v in rng.choice([-1, 1], 3) * rng.uniform(0.3, 1.0, 3)))
    if rng.random() < 0.25:
        c = replace(c, noise=float(rng.uniform(4.5, 7.0)))
        tags.append(T_NOISE)
    if rng.random() < 0.2:
        c = replace(c, tint=(float(rng.uniform(0.8, 0.9)), 1.0, float(rng.uniform(1.08, 1.18))))
        tags.append(T_TINT)
    return replace(c, tags=tuple(tags))


def _reference_conditions(rng: np.random.Generator) -> Conditions:
    return Conditions(
        gain=float(rng.uniform(0.96, 1.04)),
        shake=tuple(float(v) for v in rng.normal(0, 0.03, 3)),
        noise=float(rng.uniform(1.5, 3.0)),
        tags=("기준",),
    )


# ---------------------------------------------------------------- 그리기


def _shadow_hull(b: Box, c: Conditions) -> np.ndarray:
    v = b.vertices()
    d = np.array([math.cos(math.radians(c.sun)), math.sin(math.radians(c.sun))])
    tip = v[4:, :2] + d * b.h * c.shadow_length
    return cv2.convexHull(np.float32(np.concatenate([v[:4, :2], tip])))[:, 0].astype(float)


def _ground3(poly2: np.ndarray) -> np.ndarray:
    return np.c_[poly2, np.zeros(len(poly2))]


def _fill(mask: np.ndarray, pts: np.ndarray, value) -> None:
    cv2.fillPoly(mask, [np.round(pts).astype(np.int32)], value)


def render(layout: Layout, boxes: Sequence[Box], cond: Conditions, rng: np.random.Generator) -> tuple[np.ndarray, dict[str, ZoneTruth]]:
    """물건과 조건으로 사진 한 장을 그리고 구역별 정답 사실을 계산한다."""
    cam = layout.camera
    W, H = cam.size
    sh = cond.shake

    # 바닥: 화소마다 비친 바닥 점의 무늬를 읽는다
    gx, gy, ok = cam.ground_of_pixels(sh)
    mx = ((gx - _TEX_X[0]) * _PX).astype(np.float32)
    my = ((gy - _TEX_Y[0]) * _PX).astype(np.float32)
    mx[~ok] = -10
    my[~ok] = -10
    img = cv2.remap(layout.texture, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(-1, -1, -1))
    wall = img[..., 0] < 0
    if wall.any():
        ramp = np.linspace(0.75, 1.0, H, dtype=np.float32)[:, None, None]
        wall_img = ramp * np.array(layout.wall_color, np.float32)
        img = np.where(wall[..., None], np.broadcast_to(wall_img, img.shape), img)

    # 그림자와 햇빛 자국 (바닥에만)
    shade = np.zeros((H, W), np.float32)
    contact = np.zeros((H, W), np.float32)
    for b in boxes:
        _fill(shade, cam.project(_ground3(_shadow_hull(b, cond)), sh), 1.0)
        fp = b.footprint()
        grow = fp + (fp - fp.mean(0)) * (0.06 / max(min(b.w, b.l), 0.1))
        _fill(contact, cam.project(_ground3(grow), sh), 1.0)
    light = 1 - (1 - cond.shadow_strength) * cv2.GaussianBlur(shade, (0, 0), cond.shadow_blur)
    light *= 1 - 0.25 * cv2.GaussianBlur(contact, (0, 0), 2.0)
    if cond.patch is not None:
        sun = np.zeros((H, W), np.float32)
        _fill(sun, cam.project(_ground3(np.array(cond.patch)), sh), 1.0)
        light *= 1 + (cond.patch_gain - 1) * cv2.GaussianBlur(sun, (0, 0), 3.0)
    img = img * light[..., None]

    # 물건: 먼 것부터 그리고, 화면에서 보이는 부분을 기록한다
    order = sorted(range(len(boxes)), key=lambda i: -float(np.hypot(boxes[i].x, boxes[i].y)))
    sil = [np.zeros((H, W), np.uint8) for _ in boxes]
    vis = [np.zeros((H, W), bool) for _ in boxes]
    ld = np.array([math.cos(math.radians(cond.sun + 180)), math.sin(math.radians(cond.sun + 180))])
    for i in order:
        b = boxes[i]
        p = cam.project(b.vertices(), sh)
        hull = cv2.convexHull(np.round(p).astype(np.int32))
        cv2.fillPoly(sil[i], [hull], 1)
        fp = b.footprint()
        base = np.array(b.color, np.float32)
        for k in range(4):
            j = (k + 1) % 4
            mid = (fp[k] + fp[j]) / 2
            out = mid - fp.mean(0)
            out /= max(float(np.linalg.norm(out)), 1e-9)
            if np.dot(-mid, out) <= 0:  # 카메라(바닥의 원점 위)에서 안 보이는 면
                continue
            s = 0.6 + 0.22 * (float(np.dot(out, ld)) + 1) / 2
            cv2.fillPoly(img, [np.round(p[[k, j, j + 4, k + 4]]).astype(np.int32)], tuple(float(v) for v in base * s))
        top = np.round(p[4:]).astype(np.int32)
        cv2.fillPoly(img, [top], tuple(float(v) for v in base))
        if b.color_name == "종이상자":  # 뚜껑의 테이프
            cv2.line(img, tuple(((top[0] + top[1]) // 2).tolist()), tuple(((top[2] + top[3]) // 2).tolist()),
                     tuple(float(v) for v in base * 0.8), 2)
        cv2.polylines(img, [hull], True, tuple(float(v) for v in base * 0.55), 1)
        cur = sil[i].astype(bool)
        for m in vis:  # 앞서 그린 것(더 먼 것)은 이번 것에 가려진다
            m &= ~cur
        vis[i] = cur

    # 전체 조명, 색, 잡음, 압축
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    proj = ((xx - W / 2) * math.cos(cond.slope_angle) + (yy - H / 2) * math.sin(cond.slope_angle)) / (W / 2)
    gain = cond.gain * (1 + cond.slope * np.clip(proj, -1, 1))
    img = img * gain[..., None] * np.array(cond.tint, np.float32)
    img = img + rng.standard_normal(img.shape, dtype=np.float32) * np.float32(cond.noise)
    out = np.clip(np.round(img), 0, 255).astype(np.uint8)
    if cond.jpeg_quality is not None:
        out = cv2.imdecode(cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, int(cond.jpeg_quality)])[1], cv2.IMREAD_COLOR)

    return out, _truths(layout, boxes, cond, sil, vis)


def _truths(layout: Layout, boxes: Sequence[Box], cond: Conditions, sil, vis) -> dict[str, ZoneTruth]:
    cam = layout.camera
    W, H = cam.size
    out = {}
    union = np.zeros((H, W), bool)
    for m in sil:
        union |= m.astype(bool)
    for spec in layout.zones:
        r, zid = spec.rect, spec.zone.id
        zmask = np.zeros((H, W), np.uint8)
        _fill(zmask, cam.project(_ground3(_rect_poly(r)), cond.shake), 1)
        zmask = zmask.astype(bool)
        zpx = max(int(zmask.sum()), 1)
        zone_area = (r[2] - r[0]) * (r[3] - r[1])
        facts, outside_union = [], np.zeros((H, W), bool)
        tags: list[str] = []
        shadow_in = False
        for b, s, v in zip(boxes, sil, vis):
            fp = b.footprint()
            ov = _overlap(fp, r)
            on = ov > 1e-9
            cover = float((v & zmask).sum()) / zpx
            gap = 0.0 if on else _poly_gap(fp, _rect_poly(r))
            if not on:
                outside_union |= s.astype(bool)
                if cond.shadow_strength < 0.8 and _overlap(_shadow_hull(b, cond), r) > 0.01:
                    shadow_in = True
            if not (on or cover > 0 or gap <= 0.5):
                continue
            n_sil = int(s.sum())
            intr = _intrusion(fp, r) if on else 0.0
            outd = _outside(fp, r)
            facts.append(
                ObjectFact(
                    item=b.item,
                    inside_ratio=round(ov / (b.w * b.l), 4),
                    zone_ratio=round(ov / zone_area, 4),
                    intrusion_m=round(intr, 4),
                    outside_m=round(outd, 4),
                    gap_m=round(gap, 4),
                    crosses_line=bool(on and outd > 1e-6),
                    screen_cover=round(cover, 4),
                    visible_ratio=round(float(v.sum()) / n_sil, 4) if n_sil else 0.0,
                    height_m=round(b.h, 3),
                    color=b.color_name,
                    floor_like=b.floor_like,
                    role=b.role,
                )
            )
            if b.anchor == zid and b.role:
                tags.append(b.role)
        screen_only = float((outside_union & zmask).sum()) / zpx
        occluded = float((union & zmask).sum()) / zpx
        relevant = [f for f in facts if f.on_floor or (f.screen_cover or 0) > 0]
        if any(f.on_floor for f in facts):
            tags.append(T_FLOOR_HIT)
        if screen_only > 0.02:
            tags.append(T_SCREEN_ONLY)
        if any(f.floor_like for f in relevant):
            tags.append(T_FLOOR_LIKE)
        if shadow_in:
            tags.append(T_SHADOW_IN)
        if not relevant:
            tags.append(T_NOTHING)
            if any(t != T_LIGHT_SMALL for t in cond.tags):
                tags.append(T_LIGHT_ONLY)
        out[zid] = ZoneTruth(
            zone_id=zid,
            objects=tuple(facts),
            screen_only_cover=round(screen_only, 4),
            occluded_ratio=round(occluded, 4),
            tags=tuple(dict.fromkeys(tags)),
        )
    return out


# ---------------------------------------------------------------- 장면 만들기


def _plan(rng: np.random.Generator, plan: Sequence[str], n: int) -> list[str]:
    out: list[str] = []
    while len(out) < n:
        out.extend(plan[i] for i in rng.permutation(len(plan)))
    return out[:n]


def make_scene(
    seed: int,
    *,
    size: tuple[int, int] = DEFAULT_SIZE,
    photos: int = 8,
    references: int = 3,
    write_to: str | Path | None = None,
) -> Scene:
    """시드 하나로 장면 하나(기준 사진과 점검 사진 photos장)를 만든다.

    사진마다 통로·지정석·촬영 조건을 계획표(_AISLE_PLAN 등)에서 섞어 고른다. 8장이면 계획표가 한 바퀴 돈다.
    write_to를 주면 그 폴더에 PNG와 scene.json으로도 쓴다(dataset.load_scene으로 다시 읽는다).
    """
    split = split_of(seed)
    layout = make_layout(seed, size)
    rng = _rng(seed, 1)
    refs = [render(layout, (), _reference_conditions(rng), rng)[0] for _ in range(references)]
    aisle_plan = _plan(rng, _AISLE_PLAN, photos)
    seat_plan = _plan(rng, _SEAT_PLAN, photos)
    light_plan = _plan(rng, _LIGHT_PLAN, photos)
    rects = [z.rect for z in layout.zones]
    shots = []
    for k in range(photos):
        placer = _Placer(layout, rng)
        _place_seat(placer, seat_plan[k])
        _place_aisle(placer, aisle_plan[k])
        if rng.random() < 0.3:
            _place_clutter(placer)
        cond = _conditions(rng, light_plan[k], rects)
        img, truth = render(layout, placer.placed, cond, rng)
        shots.append(Photo(captured_at=_START + _PHOTO_EVERY * (k + 1), image=img, truth=truth, tags=cond.tags, name=f"{k + 1:02d}"))
    cam = layout.camera
    scene = Scene(
        scene_id=f"syn-{seed}",
        zones=tuple(z.zone for z in layout.zones),
        references=refs,
        photos=shots,
        source="synthetic",
        meta={
            "seed": seed,
            "split": split,
            "camera": {"height_m": round(cam.height, 3), "tilt_deg": round(cam.tilt, 2), "yaw_deg": round(cam.yaw, 2), "hfov_deg": cam.hfov},
            "arrangement": layout.arrangement,
            "zone_rects_m": {z.zone.id: [round(v, 4) for v in z.rect] for z in layout.zones},
            "generator": "zonecheck.evalkit.synthetic/1",
        },
    )
    if write_to is not None:
        save_scene(scene, write_to)
    return scene


def iter_scenes(split: str, count: int, *, start: int = 0, **kwargs) -> Iterator[Scene]:
    """split('practice' 또는 'evaluation') 시드 범위의 start번째부터 count개 장면을 차례로 만든다."""
    seeds = SPLITS[split]
    if start < 0 or start + count > len(seeds):
        raise ValueError(f"{split} 시드는 {len(seeds)}개뿐이다")
    for seed in seeds[start : start + count]:
        yield make_scene(seed, **kwargs)


def make_scenes(split: str, count: int, *, start: int = 0, **kwargs) -> list[Scene]:
    """iter_scenes의 목록판. 960×540 기준 3장·점검 8장 장면 하나가 메모리 약 17MB, 만드는 데 약 2초다."""
    return list(iter_scenes(split, count, start=start, **kwargs))


def contact_sheet(scene: Scene, columns: int = 3, width: int = 480) -> np.ndarray:
    """눈으로 확인할 모음 그림: 기준 사진과 점검 사진에 구역 선과 기대 값을 적는다.

    putText가 한글을 못 써서 값은 영문 이름(Value.value)으로 적는다.
    """
    tiles = []
    for title, img, photo in [("reference", scene.reference, None)] + [(p.name, p.image, p) for p in scene.photos]:
        t = img.copy()
        for z in scene.zones:
            cv2.polylines(t, [np.round(np.array(z.polygon)).astype(np.int32)], True, (0, 255, 0), 1)
            if photo is not None:
                v = scene.expected(photo, z.id)
                at = np.array(z.polygon).mean(0).astype(int)
                cv2.putText(t, f"{z.id}:{v.value if v else 'skip'}", tuple(at.tolist()), 0, 0.5, (0, 0, 255), 1, cv2.LINE_AA)
        cv2.putText(t, title, (8, 22), 0, 0.7, (0, 0, 255), 2, cv2.LINE_AA)
        h = int(round(t.shape[0] * width / t.shape[1]))
        tiles.append(cv2.resize(t, (width, h)))
    while len(tiles) % columns:
        tiles.append(np.zeros_like(tiles[0]))
    rows = [np.hstack(tiles[i : i + columns]) for i in range(0, len(tiles), columns)]
    return np.vstack(rows)
