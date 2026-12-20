"""시험용 작은 합성 장면: 테이프 구역이 있는 바닥을 고정 카메라가 비스듬히 내려다본다.

이전 시제품의 합성 도구와 같은 방식(카메라 투영, 바닥 무늬, 상자, 조명 변화, 흔들림)을 필요한 만큼만 새로 썼다.
바닥 좌표: X 오른쪽, Y 카메라에서 멀어지는 쪽, Z 위(m). 카메라는 (0, 0, 높이)에서 Y 쪽을 내려다본다.
정답은 그림이 아니라 계산으로 안다: 상자의 바닥면 다각형이 구역의 바닥 다각형과 겹치는 넓이(overlap_area).

시드 규칙: 임계값을 조정할 때는 TUNING_SEEDS만 쓰고, 시험은 TEST_SEED만 쓴다(평가용 자료로 조정하지 않는다).
"""
from __future__ import annotations

from datetime import timedelta

import cv2
import numpy as np

from zonecheck.core.types import Importance, Zone, ZoneKind

TEST_SEED = 7  # 시험이 쓰는 장면의 시드
TUNING_SEEDS = range(1000, 1012)  # 임계값을 조정할 때만 쓴 시드. 시험에서는 쓰지 않는다

W, H = 640, 360
CAM_HEIGHT, CAM_TILT = 3.0, 35.0  # 높이 m, 아래로 기운 각도
F = (W / 2) / np.tan(np.radians(40))  # 가로 화각 80도
PX = 60  # 바닥 무늬 1m당 화소
SPAN = 20  # 바닥 무늬가 덮는 범위(m): 가로 -10–10, 세로 0–20
TAPE = (40, 200, 230)  # 노란 테이프(BGR)


def project(points, shake=(0.0, 0.0, 0.0)) -> np.ndarray:
    """바닥 좌표(x, y, z)를 화면 좌표로. shake는 카메라의 (좌우, 상하, 회전) 각도다."""
    pts = np.asarray(points, float)
    t, a = np.radians(CAM_TILT + shake[1]), np.radians(shake[0])
    x = pts[..., 0] * np.cos(a) - pts[..., 1] * np.sin(a)
    y = pts[..., 0] * np.sin(a) + pts[..., 1] * np.cos(a)
    dz = pts[..., 2] - CAM_HEIGHT
    depth = y * np.cos(t) - dz * np.sin(t)
    v = -y * np.sin(t) - dz * np.cos(t)
    px, py = F * x / depth, F * v / depth
    r = np.radians(shake[2])
    return np.stack([W / 2 + px * np.cos(r) - py * np.sin(r), H / 2 + px * np.sin(r) + py * np.cos(r)], -1)


def ground(points) -> np.ndarray:
    """바닥의 (x, y)에 z=0을 붙인다."""
    pts = np.asarray(points, float)
    return np.concatenate([pts, np.zeros((*pts.shape[:-1], 1))], -1)


def rect(x0: float, x1: float, y0: float, y1: float) -> list[tuple[float, float]]:
    """바닥 위의 직사각형(m)."""
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def make_zone(
    id: str, kind: ZoneKind, ground_polygon, importance: Importance = Importance.NORMAL, baseline_occupied: bool = False
) -> Zone:
    """바닥의 다각형을 화면에 비춰 구역을 만든다. baseline_occupied는 기준 사진에 물건이 놓여 있던 지정석이다."""
    polygon = tuple((float(x), float(y)) for x, y in project(ground(ground_polygon)))
    return Zone(
        id, id, kind, importance, polygon, timedelta(minutes=5), timedelta(minutes=30), baseline_occupied=baseline_occupied
    )


def floor(seed: int, tapes=()) -> np.ndarray:
    """바닥 무늬. 얼룩, 타일 이음매, 긁힌 자국 위에 구역마다 테이프 선을 그린다."""
    rng = np.random.default_rng(seed)
    size = SPAN * PX

    def blotch(step, amount):
        coarse = rng.normal(0, amount, (size // step + 1, size // step + 1)).astype(np.float32)
        return cv2.resize(coarse, (size, size), interpolation=cv2.INTER_CUBIC)

    base = 135 + rng.uniform(-25, 25) + blotch(60, 7) + blotch(12, 5) + blotch(2, 4)
    step = int(rng.choice([0.45, 0.6, 1.0]) * PX)
    base[::step] -= 25
    base[:, ::step] -= 25
    tex = base[..., None] * (1.0 + rng.uniform(-0.06, 0.06, 3))
    for _ in range(25):
        a = rng.uniform(0, size, 2)
        b = a + rng.normal(0, 60, 2)
        cv2.line(tex, a.astype(int).tolist(), b.astype(int).tolist(), (float(base.mean()) - 30,) * 3, 1, cv2.LINE_AA)
    for tape in tapes:
        corners = np.round((np.asarray(tape, float) + [SPAN / 2, 0]) * PX).astype(np.int32)
        cv2.polylines(tex, [corners], True, TAPE, 3)
    return tex


def box(x: float, y: float, w: float, l: float, h: float, turn: float = 0.0, color=(60, 60, 190)) -> dict:
    """바닥의 (x, y)에 중심을 둔 상자. w 가로, l 세로, h 높이(m), turn은 돌린 각도(도)."""
    return {"x": x, "y": y, "w": w, "l": l, "h": h, "turn": np.radians(turn), "color": color}


def footprint(b: dict) -> np.ndarray:
    """상자의 바닥면 네 꼭짓점(m)."""
    c, s = np.cos(b["turn"]), np.sin(b["turn"])
    corners = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
    return np.array(
        [[b["x"] + i * b["w"] / 2 * c - j * b["l"] / 2 * s, b["y"] + i * b["w"] / 2 * s + j * b["l"] / 2 * c] for i, j in corners]
    )


def overlap_area(b: dict, ground_polygon) -> float:
    """정답: 상자의 바닥면이 구역(볼록한 바닥 다각형)과 겹친 넓이(m²)."""
    area, _ = cv2.intersectConvexConvex(np.float32(footprint(b)), np.float32(ground_polygon))
    return float(area)


def _draw_box(img: np.ndarray, b: dict, shake) -> None:
    foot = footprint(b)
    corners = np.concatenate([np.c_[foot, np.zeros(4)], np.c_[foot, np.full(4, b["h"])]])
    p = project(corners, shake)
    color = np.array(b["color"], float)
    for k in range(4):
        j = (k + 1) % 4
        mid = (foot[k] + foot[j]) / 2
        if np.dot(-mid, mid - foot.mean(0)) <= 0:
            continue  # 카메라 반대쪽 면
        cv2.fillPoly(img, [np.round(p[[k, j, j + 4, k + 4]]).astype(np.int32)], (color * (0.62 + 0.2 * (k % 2))).tolist(), cv2.LINE_AA)
    top = np.round(p[4:]).astype(np.int32)
    cv2.fillPoly(img, [top], color.tolist(), cv2.LINE_AA)
    cv2.line(img, ((top[0] + top[1]) // 2).tolist(), ((top[2] + top[3]) // 2).tolist(), (color * 0.75).tolist(), 1, cv2.LINE_AA)


def render(tex: np.ndarray, boxes=(), light: dict | None = None, shake=(0.0, 0.0, 0.0), seed: int = 0) -> np.ndarray:
    """장면 한 장(BGR uint8).

    light: gain(전체 밝기), tint(BGR 색온도), slope(좌우 밝기 기울기), shadow(상자 그림자의 밝기, 1이면 없음),
    sun(그림자 방향, 도), length(그림자 길이, 높이의 배수), blur(그림자 경계의 흐림).
    """
    light = light or {}
    world = np.array([[-1.5, 2.0], [1.5, 2.0], [3.0, 8.0], [-3.0, 8.0]])  # 변환을 구하는 바닥의 네 점
    src = np.float32((world + [SPAN / 2, 0]) * PX)
    m = cv2.getPerspectiveTransform(src, np.float32(project(ground(world), shake)))
    img = cv2.warpPerspective(tex.astype(np.float32), m, (W, H), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REFLECT)
    if light.get("shadow", 1.0) < 1.0:
        shade = np.ones((H, W), np.float32)
        sun = np.radians(light.get("sun", 200))
        for b in boxes:
            foot = footprint(b)
            tip = foot + np.array([np.cos(sun), np.sin(sun)]) * b["h"] * light.get("length", 0.7)
            hull = cv2.convexHull(np.float32(np.concatenate([foot, tip])))[:, 0]
            cv2.fillPoly(shade, [np.round(project(ground(hull), shake)).astype(np.int32)], light["shadow"])
        img *= cv2.GaussianBlur(shade, (0, 0), light.get("blur", 3))[..., None]
    for b in sorted(boxes, key=lambda b: -b["y"]):
        _draw_box(img, b, shake)
    ramp = np.linspace(-1, 1, W, dtype=np.float32)[None, :, None] * light.get("slope", 0)
    img = img * light.get("gain", 1) * (1 + ramp) * np.array(light.get("tint", [1, 1, 1]), np.float32)
    img = img + np.random.default_rng(seed).normal(0, 3, img.shape)
    img = np.clip(img, 0, 255).astype(np.uint8)
    return cv2.imdecode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])[1], 1)


def small_change(rng: np.random.Generator) -> tuple[dict, tuple]:
    """사진마다 조금씩 다른 밝기와 1–2화소 흔들림. 모든 장면의 바탕이다."""
    return {"gain": float(rng.uniform(0.93, 1.07))}, tuple(float(v) for v in rng.normal(0, 0.03, 3))


def references(tex: np.ndarray, seed: int, count: int = 3, boxes=()) -> list[np.ndarray]:
    """기준 사진들. boxes를 주면 그 물건이 제자리에 놓인 채로 찍은 기준 사진이다."""
    rng = np.random.default_rng(seed)
    out = []
    for k in range(count):
        light, shake = small_change(rng)
        out.append(render(tex, boxes, light, shake, seed=seed * 100 + k))
    return out


def shot(tex: np.ndarray, seed: int, boxes=(), light: dict | None = None, shake=None) -> np.ndarray:
    """점검 때 들어오는 사진 한 장. 따로 주지 않은 밝기와 흔들림은 조금씩 달라진다."""
    rng = np.random.default_rng(seed + 50_000)
    base_light, base_shake = small_change(rng)
    return render(tex, boxes, {**base_light, **(light or {})}, base_shake if shake is None else shake, seed=seed + 60_000)
