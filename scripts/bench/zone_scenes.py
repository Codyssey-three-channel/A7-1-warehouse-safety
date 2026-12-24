"""구역 판정 평가용 합성 장면: 바닥(cm) 위 직육면체를 핀홀 카메라로 투영한다.

물체의 실제 바닥 자국(footprint)을 알고 있으므로 구역 정답을 판정 코드와 무관하게 계산한다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - cheol zonecheck/evalkit/synthetic.py (커밋 dd4f949): 정답을 아는 합성 장면 만들기.

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageDraw

W, H = 1280, 720
Poly = list[tuple[float, float]]


@dataclass
class Box:
    cls: str
    x: float  # 바닥 중심(cm). x는 오른쪽, y는 카메라에서 먼 쪽
    y: float
    w: float
    d: float
    h: float
    color: tuple[int, int, int]
    rot: float = 0.0

    def footprint(self) -> Poly:
        c, s = math.cos(self.rot), math.sin(self.rot)
        half = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
        return [(self.x + c * a * self.w / 2 - s * b * self.d / 2, self.y + s * a * self.w / 2 + c * b * self.d / 2) for a, b in half]


@dataclass
class ZoneSpec:
    rule_type: str
    rect: tuple[float, float, float, float]  # x1, y1, x2, y2 (cm)
    target: str
    safety_margin_cm: float
    boundary_tolerance_cm: float
    expected_qty: int | None = None

    def polygon(self) -> Poly:
        x1, y1, x2, y2 = self.rect
        return [(x1, y2), (x2, y2), (x2, y1), (x1, y1)]


@dataclass
class Scene:
    cam_height: float
    pitch: float
    focal: float
    zones: list[ZoneSpec]
    boxes: list[Box] = field(default_factory=list)
    floor: tuple[int, int, int] = (128, 130, 132)
    seed: int = 0

    def project(self, x: float, y: float, z: float = 0.0) -> tuple[float, float]:
        s, c = math.sin(self.pitch), math.cos(self.pitch)
        dz = z - self.cam_height
        depth = y * c - dz * s
        return W / 2 + self.focal * x / depth, H / 2 + self.focal * (-y * s - dz * c) / depth

    def zone_px(self, zone: ZoneSpec) -> Poly:
        return [self.project(*p) for p in zone.polygon()]


# ---- 정답 (cm 평면에서 계산. app.services.geometry를 쓰지 않는다) ----


def _rect_gap(poly: Poly, rect: tuple[float, float, float, float]) -> float:
    """바닥 자국에서 구역 사각형까지의 거리. 자국의 변을 촘촘히 찍어 구한다."""
    x1, y1, x2, y2 = rect
    best = math.inf
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        for t in np.linspace(0, 1, 40, endpoint=False):
            px, py = ax + (bx - ax) * t, ay + (by - ay) * t
            best = min(best, math.hypot(max(x1 - px, 0, px - x2), max(y1 - py, 0, py - y2)))
    return best


def _inside(p: tuple[float, float], rect: tuple[float, float, float, float]) -> bool:
    return rect[0] <= p[0] <= rect[2] and rect[1] <= p[1] <= rect[3]


def truth(zone: ZoneSpec, boxes: list[Box]) -> str:
    """바닥 자국 기준 정답. KEEP_OUT은 규칙의 안전 마진까지를 침범으로 본다."""
    mine = [b for b in boxes if b.cls == zone.target]
    if zone.rule_type == "KEEP_OUT":
        return "VIOLATION_CANDIDATE" if any(_rect_gap(b.footprint(), zone.rect) < zone.safety_margin_cm for b in mine) else "NORMAL"
    if zone.rule_type == "ABSENCE_WATCH":
        n = sum(_inside((b.x, b.y), zone.rect) for b in mine)
        return "NORMAL" if n >= (zone.expected_qty or 1) else "ABSENCE_CANDIDATE"
    states = []
    for b in mine:
        if all(_inside(p, zone.rect) for p in b.footprint()):
            states.append("NORMAL")
        elif _rect_gap(b.footprint(), zone.rect) > 0:
            states.append("VIOLATION_CANDIDATE")
        else:
            states.append("BOUNDARY")
    return next((v for v in ("VIOLATION_CANDIDATE", "BOUNDARY") if v in states), "NORMAL")


# ---- 그리기 ----


def _faces(scene: Scene, b: Box) -> list[tuple[list[tuple[float, float]], float]]:
    fp = b.footprint()
    bottom, top = [scene.project(*p) for p in fp], [scene.project(*p, b.h) for p in fp]
    sides = []
    for i in range(4):
        j = (i + 1) % 4
        mx, my = (fp[i][0] + fp[j][0]) / 2, (fp[i][1] + fp[j][1]) / 2
        nx, ny = mx - b.x, my - b.y
        if nx * -mx + ny * -my > 0:  # 카메라(원점) 쪽을 보는 면
            sides.append(([bottom[i], bottom[j], top[j], top[i]], 0.62 + 0.2 * abs(ny) / (math.hypot(nx, ny) + 1e-9)))
    return sides + [(top, 1.0)]


def _order(boxes: list[Box]) -> list[int]:
    return sorted(range(len(boxes)), key=lambda i: -math.hypot(boxes[i].x, boxes[i].y))


def visible_boxes(scene: Scene, min_visible: float = 0.25) -> list[dict]:
    """가려진 몫을 뺀 바운딩 박스 = 이상적인 탐지기의 출력."""
    ids = Image.new("L", (W, H), 0)
    draw = ImageDraw.Draw(ids)
    full = {}
    for i in _order(scene.boxes):
        solo = Image.new("L", (W, H), 0)
        for face, _ in _faces(scene, scene.boxes[i]):
            draw.polygon(face, fill=i + 1)
            ImageDraw.Draw(solo).polygon(face, fill=1)
        full[i] = int(np.asarray(solo).sum())
    arr = np.asarray(ids)
    out = []
    for i, b in enumerate(scene.boxes):
        ys, xs = np.nonzero(arr == i + 1)
        if full[i] == 0 or len(ys) < max(400, min_visible * full[i]):
            continue
        out.append({"class_name": b.cls, "confidence": 0.9, "mask_polygon": None,
                    "bbox_xyxy": [float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1)]})
    return out


def render(
    scene: Scene,
    *,
    noise_seed: int = 0,
    noise: float = 3.0,
    gain: float = 1.0,
    warmth: float = 0.0,
    shift: tuple[int, int] = (0, 0),
    shadow_x: float | None = None,
    flat: bool = False,
) -> bytes:
    """JPEG 프레임. 바닥 무늬는 scene.seed로 고정하고 센서 잡음은 noise_seed로 매번 바꾼다.

    flat은 면 음영을 없애 물체와 바닥의 밝기 차이를 정확히 정할 때 쓴다.
    """
    fixed = np.random.default_rng(scene.seed)
    grain = np.asarray(Image.fromarray(fixed.normal(128, 40, (H // 6, W // 6)).clip(0, 255).astype("uint8")).resize((W, H)), dtype=np.float32) - 128
    img = Image.new("RGB", (W, H), scene.floor)
    draw = ImageDraw.Draw(img)
    for z in scene.zones:
        pts = scene.zone_px(z)
        draw.line(pts + pts[:1], fill=(225, 190, 40), width=7)
    for i in _order(scene.boxes):
        b = scene.boxes[i]
        for face, shade in _faces(scene, b):
            draw.polygon(face, fill=tuple(int(v * (1.0 if flat else shade)) for v in b.color))
    a = np.asarray(img, dtype=np.float32) + grain[..., None] * 0.15
    if shadow_x is not None:  # 경계가 흐린 햇빛/그림자 띠
        xs = np.arange(W, dtype=np.float32)
        a = a * (1 - 0.35 * np.exp(-(((xs - shadow_x) / 130) ** 4)))[None, :, None]
    a = a * gain * np.array([1 + warmth, 1.0, 1 - warmth], dtype=np.float32)
    if shift != (0, 0):
        a = np.roll(a, shift, axis=(0, 1))
    a += np.random.default_rng(noise_seed).normal(0, noise, a.shape).astype(np.float32)
    buf = io.BytesIO()
    Image.fromarray(a.clip(0, 255).astype("uint8")).save(buf, "JPEG", quality=88)
    return buf.getvalue()


# ---- 무작위 장면 ----

SIZES = {"cardboard_box": (45, 45, 40), "hand_cart": (60, 90, 95), "jerrycan": (28, 28, 40)}


def make_box(rng: np.random.Generator, cls: str, x: float, y: float, *, low_contrast_floor: tuple[int, int, int] | None = None) -> Box:
    w, d, h = (v * rng.uniform(0.8, 1.25) for v in SIZES[cls])
    if low_contrast_floor:
        color = tuple(int(v + rng.choice([-1, 1]) * rng.uniform(4, 16)) for v in low_contrast_floor)
    else:
        color = {"cardboard_box": (190, 145, 92), "hand_cart": (60, 95, 170), "jerrycan": (40, 115, 205)}[cls]
        color = tuple(int(np.clip(v + rng.normal(0, 14), 0, 255)) for v in color)
    return Box(cls, x, y, w, d, h, color, rng.uniform(-0.6, 0.6))


def random_scene(seed: int) -> Scene:
    """통로(KEEP_OUT) · 대차 자리(KEEP_IN) · 말통 자리(수량 3). 여유값은 데모 시드 규칙과 같다.

    구역마다 대상 클래스가 다르다. 물체는 절반을 구역 선 근처에 놓아 어려운 경우를 많이 만든다.
    """
    rng = np.random.default_rng(seed)
    scene = Scene(
        cam_height=rng.uniform(300, 450),
        pitch=math.radians(rng.uniform(32, 44)),
        focal=rng.uniform(560, 700),
        zones=[
            ZoneSpec("KEEP_OUT", (-90, 230, 60, 620), "cardboard_box", 50.0, 10.0),
            ZoneSpec("KEEP_IN", (140, 300, 330, 560), "hand_cart", 15.0, 10.0),
            ZoneSpec("ABSENCE_WATCH", (-330, 330, -170, 520), "jerrycan", 10.0, 15.0, expected_qty=3),
        ],
        floor=tuple(int(v) for v in rng.integers(105, 150) + rng.integers(-6, 7, 3)),
        seed=seed,
    )

    def near(rect, spread):
        x1, y1, x2, y2 = rect
        if rng.random() < 0.5:  # 선에서 ±spread
            off = rng.uniform(-spread, spread)
            return [(x1 - off, rng.uniform(y1, y2)), (x2 + off, rng.uniform(y1, y2)), (rng.uniform(x1, x2), y1 - off), (rng.uniform(x1, x2), y2 + off)][rng.integers(4)]
        return rng.uniform(x1 - spread, x2 + spread), rng.uniform(y1 - spread, y2 + spread)

    boxes: list[Box] = []

    def add(cls, xy):
        b = make_box(rng, cls, *xy)
        if all(math.hypot(b.x - o.x, b.y - o.y) > (b.w + b.d + o.w + o.d) / 4 for o in boxes):
            boxes.append(b)

    for _ in range(rng.integers(0, 3)):
        add("cardboard_box", near(scene.zones[0].rect, 110))
    for _ in range(rng.integers(1, 3)):
        add("hand_cart", near(scene.zones[1].rect, 90))
    for i in range(3):
        if rng.random() < 0.85:
            add("jerrycan", (-290 + i * 45 + rng.uniform(-6, 6), rng.uniform(350, 500)))
    # 화면 밖으로 잘리는 물체는 정답을 말할 수 없어 뺀다
    scene.boxes = [b for b in boxes if all(5 < u < W - 5 and 5 < v < H - 5 for f, _ in _faces(scene, b) for u, v in f)]
    return scene
