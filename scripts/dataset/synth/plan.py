#!/usr/bin/env python3
"""합성 사진의 장소, 카메라, 물건 배치를 정하고, 만든 묶음이 기준을 지켰는지 센다.

  python scripts/dataset/synth/plan.py check <사진 폴더>

기준: docs/synthetic_data_guide.md. 3D 프로그램 없이 돈다. 사진은 render.py가 그린다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import csv
import json
import math
import random
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

NAMES = ["person", "cardboard_box", "wood_crate", "fire_extinguisher", "jerrycan", "hand_cart"]
# 물건마다 학습용 4개, 평가용 2개의 3D 모양. 서로 겹치지 않는다. ph:는 Poly Haven, 나머지는 shapes.py가 그린다
SHAPES = {
    "jerrycan": {"train": ["ph:plastic_jerrycan", "ph:metal_jerrycan", "can_tall", "can_square_metal"], "synthetic_eval": ["can_flat", "can_wide"]},
    "fire_extinguisher": {"train": ["ph:korean_fire_extinguisher_01", "ext_small", "ext_large", "ext_co2"], "synthetic_eval": ["ext_slim", "ext_wheel_base"]},
    "wood_crate": {"train": ["ph:wooden_crate_01", "ph:wooden_crate_02", "crate_slat", "crate_closed"], "synthetic_eval": ["crate_open", "crate_cross"]},
    "hand_cart": {"train": ["ph:hand_truck", "ph:industrial_storage_cart", "trolley", "jack_yellow"], "synthetic_eval": ["jack_blue", "roll_cage"]},
}
DECOYS = {  # 헷갈리는 물건. 라벨을 달지 않는다
    "jerrycan": ["ph:barrel_03", "ph:plastic_crate_01", "bucket"],
    "fire_extinguisher": ["red_bin", "red_pipe", "hydrant_box"],
    "wood_crate": ["pallet", "planks", "pallet_stack"],
    "hand_cart": ["pallet", "ph:ladder_sectioned_01", "stool"],
}
RADIUS = {"wood_crate": 0.48, "hand_cart": 0.60, "jerrycan": 0.24, "fire_extinguisher": 0.19}  # 겹치지 않게 띄울 반지름(m). 3D 모양을 재서 정했다
BIG = {"ph:korean_fire_extinguisher_01": 0.25, "ph:wooden_crate_02": 0.66, "ph:industrial_storage_cart": 1.0, "jack_yellow": 0.84, "jack_blue": 0.84}  # 같은 물건 가운데 더 큰 것
DECOY_RADIUS = {"ph:barrel_03": 0.37, "ph:plastic_crate_01": 0.3, "bucket": 0.22, "red_bin": 0.25, "red_pipe": 0.14, "hydrant_box": 0.4, "pallet": 0.8, "pallet_stack": 0.8, "planks": 0.75, "ph:ladder_sectioned_01": 0.4, "stool": 0.28}
LIGHTS = ("day", "night", "backlight")
ZONE = (0.95, 0.7)  # 바닥에 그린 구역의 반너비와 반깊이(m). 장소 가운데에 둔다
FIELDS = "image place layout direction fov height_m light asset_ids occluded straddle maker split is_synthetic".split()
NEED = {"train": {"places": 6, "layouts": 15, "empty": 2, "occluded": 4, "straddle": 3, "cluster": 3}, "synthetic_eval": {"places": 3, "layouts": 10, "empty": 2, "occluded": 3, "straddle": 2, "cluster": 2}}


@dataclass(frozen=True)
class Place:
    key: str
    kind: str  # aisle 통로, exit 비상구 앞, shelf 선반 앞, open 넓은 바닥
    size: tuple[float, float, float]
    floor: str
    wall: str
    tint: tuple[float, float, float]
    cameras: tuple[tuple[float, float, float, float], ...]  # 방위각(도), 가운데에서 떨어진 거리(m), 높이(m), 가로 화각(도)


PLACES = {
    "train": [
        Place("t1", "open", (14, 13, 4.6), "concrete_floor_worn_001", "painted_plaster_wall", (0.90, 0.93, 0.90), ((40, 1.6, 2.2, 90), (130, 4.0, 3.0, 75), (215, 6.0, 3.4, 60), (310, 1.7, 2.3, 90))),
        Place("t2", "aisle", (15, 5.4, 3.8), "concrete_floor_02", "concrete_block_wall", (0.80, 0.84, 0.90), ((20, 6.2, 3.2, 60), (95, 1.6, 2.2, 90), (165, 4.4, 2.8, 75), (260, 1.7, 2.3, 90))),
        Place("t3", "exit", (9, 9, 4.0), "concrete_floor_painted", "worn_plaster_wall", (0.95, 0.90, 0.80), ((60, 3.2, 2.9, 75), (150, 1.6, 2.2, 90), (225, 4.8, 3.4, 60), (320, 4.4, 3.0, 75))),
        Place("t4", "shelf", (12, 14, 5.0), "painted_concrete", "corrugated_iron_02", (0.75, 0.82, 0.86), ((35, 6.1, 3.5, 60), (120, 1.7, 2.3, 90), (200, 3.6, 2.7, 75), (285, 5.4, 3.3, 60))),
        Place("t5", "open", (13, 15, 4.2), "epoxy_green", "white_plaster_02", (0.96, 0.96, 0.94), ((75, 6.4, 3.3, 60), (165, 1.6, 2.2, 90), (250, 6.0, 3.1, 60), (345, 3.4, 2.8, 75))),
        Place("t6", "shelf", (8, 11, 3.6), "tile_grey", "painted_concrete", (0.70, 0.76, 0.70), ((50, 4.2, 3.0, 75), (140, 1.6, 2.2, 90), (230, 4.3, 3.0, 75), (320, 1.7, 2.3, 90))),
    ],
    "synthetic_eval": [
        Place("e1", "open", (14, 14, 4.8), "hangar_concrete_floor", "corrugated_iron_02", (0.92, 0.86, 0.76), ((25, 6.2, 3.4, 60), (110, 3.6, 2.9, 75), (195, 1.6, 2.2, 90), (290, 6.1, 3.2, 60))),
        Place("e2", "aisle", (14, 5.0, 3.6), "garage_floor", "white_plaster_02", (0.82, 0.88, 0.94), ((15, 6.1, 3.1, 60), (90, 1.6, 2.2, 90), (170, 4.0, 2.7, 75), (270, 1.7, 2.3, 90))),
        Place("e3", "exit", (9.5, 8.5, 4.0), "smooth_concrete_floor", "concrete_block_wall", (0.92, 0.82, 0.78), ((45, 4.0, 3.2, 75), (135, 1.7, 2.3, 90), (220, 1.7, 2.3, 90), (315, 4.6, 3.3, 60))),
    ],
}


@dataclass
class Item:
    shape: str
    x: float
    y: float
    rot: float  # 도
    label: str | None = None  # 없으면 헷갈리는 물건
    z: float = 0.0
    scale: float = 1.0


@dataclass
class Layout:
    place: Place
    index: int
    light: str
    tags: list[str] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)


def tags_of(split: str, index: int) -> list[str]:
    """배치 번호마다 지킬 조건. 한 장소를 다 만들면 NEED를 넘는다. 앞의 5번(시험분)에 네 가지가 모두 나온다."""
    if index in (0, 7):
        return ["empty"]
    return [["occluded"], ["straddle"], ["cluster"], ["occluded", "cluster"], ["straddle", "occluded"], []][(index - 1) % 7 % 6]


def layout(place: Place, split: str, labels: list[str], index: int, attempt: int = 0) -> Layout:
    """물건을 놓는다. 같은 값을 넣으면 늘 같은 배치가 나온다."""
    r = random.Random(f"{place.key}/{'+'.join(labels)}/{index}/{attempt}")
    out = Layout(place, index, LIGHTS[(index + len(place.key + place.kind)) % 3], tags_of(split, index))
    used: list[tuple[float, float, float]] = []

    def spot(rad: float, x_range=(-1.5, 1.5), y_range=(-1.3, 1.3)) -> tuple[float, float]:
        for _ in range(400):
            x, y = r.uniform(*x_range), r.uniform(*y_range)
            if all(math.hypot(x - a, y - b) > rad + c + 0.03 for a, b, c in used):
                used.append((x, y, rad))
                return x, y
        raise ValueError("놓을 자리가 없습니다")

    def shape_of(label: str, n: int) -> str:
        pool = SHAPES[label][split]
        return pool[(index + n) % len(pool)]

    def add(label: str, x: float, y: float, n: int) -> None:
        turn = (index * 3 + n * 5 + attempt) % 8 * 45 + r.uniform(-20, 20)  # 8방향이 고르게 나온다
        out.items.append(Item(shape_of(label, n), x, y, turn % 360, label, scale=r.uniform(0.94, 1.06)))

    if "empty" not in out.tags:
        n = 0
        for k, label in enumerate(labels):
            count = r.choice([1, 2]) if label in ("wood_crate", "hand_cart") else r.choice([1, 2, 3])
            if "cluster" in out.tags and k == index % len(labels):  # 붙여 놓기
                pair = [radius(label, shape_of(label, n + i)) * 1.06 for i in (0, 1)]  # 크기를 5%쯤 바꾸므로 조금 띄운다
                x, y = spot(sum(pair), (-0.8, 0.8), (-0.7, 0.7))
                turn = r.uniform(0, math.pi)
                for side in (-pair[1], pair[0]):  # 두 물건이 맞닿는다
                    add(label, x + side * math.cos(turn), y + side * math.sin(turn), n)
                    n += 1
                continue
            for c in range(count):
                rad = radius(label, shape_of(label, n)) * 1.06
                if "straddle" in out.tags and c == 0:  # 구역 선 위
                    side = r.choice((-1, 1))
                    x, y = spot(rad, (side * ZONE[0] - 0.05, side * ZONE[0] + 0.05), (-0.6, 0.6))
                else:
                    x, y = spot(rad)
                add(label, x, y, n)
                n += 1
    for label in labels:  # 물건마다 헷갈리는 것 하나씩
        shape = DECOYS[label][(index + attempt) % len(DECOYS[label])]
        x, y = spot(DECOY_RADIUS[shape], (-2.1, 2.1), (-1.9, 1.9))
        out.items.append(Item(shape, x, y, r.uniform(0, 360)))
    if "occluded" in out.tags:  # 카메라 하나와 물건 사이에 종이상자를 세운다
        target = r.choice([i for i in out.items if i.label])
        az = math.radians(place.cameras[r.randrange(4)][0])
        near = radius(target.label, target.shape)
        gap = near + 0.24
        side = r.choice((-1, 1)) * near * r.uniform(0.35, 0.75)
        x, y = target.x + gap * math.cos(az) - side * math.sin(az), target.y + gap * math.sin(az) + side * math.cos(az)
        if any(math.hypot(x - a, y - b) < c + 0.16 for a, b, c in used):
            raise ValueError("가리는 상자를 놓을 자리가 없습니다")
        used.append((x, y, 0.2))
        for level in range(2 if target.label in ("fire_extinguisher", "hand_cart", "wood_crate") else 1):
            out.items.append(Item("ph:cardboard_box_01", x, y, r.uniform(0, 360), "cardboard_box", z=level * 0.27))
    elif r.random() < 0.5:
        x, y = spot(0.3, (-2.1, 2.1), (-1.9, 1.9))
        out.items.append(Item("ph:cardboard_box_01", x, y, r.uniform(0, 360), "cardboard_box"))
    return out


JUDGE_ITEMS = ("cardboard_box", "wood_crate", "fire_extinguisher", "jerrycan", "hand_cart")
JUDGE_CASES = {"inside": 1, "two": 2, "line": 1, "near": 1, "far": 1}  # 제자리, 둘 다 제자리(초과), 선에 걸침, 선 바로 밖, 멀리 밖. 값은 물건 수
JUDGE_LAYOUTS = len(JUDGE_ITEMS) * len(JUDGE_CASES)


def reference_name(place: str, light: str, camera: int) -> str:
    """빈 바닥 기준 사진의 이름."""
    return f"empty_{place}_{light}_{camera}.jpg"


def judge_shapes(label: str) -> list[str]:
    return ["ph:cardboard_box_01"] if label == "cardboard_box" else SHAPES[label]["synthetic_eval"]


def judge_layout(place: Place, index: int, attempt: int = 0) -> Layout:
    """구역 판정을 재는 배치. 물건 다섯 가지를 다섯 경우로 하나씩 놓는다. 자리가 맞는지는 render.py가 바닥 자국으로 확인한다."""
    label, case = JUDGE_ITEMS[index % 5], list(JUDGE_CASES)[index // 5]
    r = random.Random(f"judge/{place.key}/{index}/{attempt}")
    out, (zx, zy) = Layout(place, index, LIGHTS[(index + len(place.key + place.kind)) % 3], [case]), ZONE
    pool = judge_shapes(label)
    shape = "roll_cage" if (label, case) == ("hand_cart", "two") else pool[(index // 5 + int(place.key[1:])) % len(pool)]  # 자키 둘은 구역에 안 들어간다
    rad = 0.3 if label == "cardboard_box" else radius(label, shape)
    for n in range(JUDGE_CASES[case]):
        turn = r.uniform(0, 360)
        if case in ("inside", "two"):
            if label in ("hand_cart", "wood_crate"):  # 큰 물건은 구역에 나란히 놓아야 들어간다
                turn = r.choice((0, 90, 180, 270)) + r.uniform(-6, 6)
            x = r.uniform(-0.6, 0.6) if case == "inside" else (-1, 1)[n] * r.uniform(0.35, 0.6)
            y = r.uniform(-0.4, 0.4)
        else:
            away = {"line": r.uniform(-0.4, 0.4) * rad, "near": rad + r.uniform(0.05, 0.4), "far": rad + r.uniform(0.6, 1.0)}[case]
            side = r.choice((-1, 1))
            x, y = (side * (zx + away), r.uniform(-0.8, 0.8) * zy) if r.random() < 0.5 else (r.uniform(-0.8, 0.8) * zx, side * (zy + away))
        out.items.append(Item(shape, x, y, turn % 360, label))
    decoy = DECOYS.get(label, ["ph:plastic_crate_01", "pallet"])[(index + attempt) % 2]
    for _ in range(200):
        x, y = r.uniform(-2.0, 2.0), r.uniform(-1.8, 1.8)
        if all(math.hypot(x - i.x, y - i.y) > rad + DECOY_RADIUS[decoy] + 0.05 for i in out.items):
            out.items.append(Item(decoy, x, y, r.uniform(0, 360)))
            return out
    raise ValueError("헷갈리는 물건을 놓을 자리가 없습니다")


def gap_cm(points: list[list[float]]) -> float:
    """바닥 자국에서 구역까지의 거리(cm). 닿거나 겹치면 0."""
    (x1, y1), best = (ZONE[0] * 100, ZONE[1] * 100), math.inf
    for (ax, ay), (bx, by) in zip(points, points[1:] + points[:1]):
        for i in range(60):
            px, py = ax + (bx - ax) * i / 60, ay + (by - ay) * i / 60
            best = min(best, math.hypot(max(abs(px) - x1, 0), max(abs(py) - y1, 0)))
    return best


def verdict_of(points: list[list[float]]) -> str:
    """정해진 자리로 볼 때의 정답."""
    if all(abs(x) <= ZONE[0] * 100 and abs(y) <= ZONE[1] * 100 for x, y in points):
        return "NORMAL"
    return "VIOLATION_CANDIDATE" if gap_cm(points) > 0 else "BOUNDARY"


def judge_problem(case: str, footprints: list[list[list[float]]]) -> str:
    """놓인 자리가 뜻한 경우와 다르면 이유를 돌려준다."""
    want = {"inside": "NORMAL", "two": "NORMAL", "line": "BOUNDARY", "near": "VIOLATION_CANDIDATE", "far": "VIOLATION_CANDIDATE"}[case]
    if any(not p or verdict_of(p) != want for p in footprints):
        return "뜻한 자리에 놓이지 않음"
    if case == "near" and not 3 <= gap_cm(footprints[0]) < 45 or case == "far" and gap_cm(footprints[0]) < 55:  # 안전 거리 50cm의 안과 밖
        return "구역과의 거리가 맞지 않음"
    if len(footprints) == 2:
        (a0, a1), (b0, b1) = ((min(x for x, _ in p), max(x for x, _ in p)) for p in footprints)
        if min(a1, b1) > max(a0, b0):
            return "두 물건이 겹침"
    return ""


def zone_corners() -> list[tuple[float, float]]:
    """구역의 네 꼭짓점(cm). 장소 가운데가 0이다."""
    x, y = ZONE[0] * 100, ZONE[1] * 100
    return [(-x, y), (x, y), (x, -y), (-x, -y)]


def radius(label: str, shape: str) -> float:
    return BIG.get(shape, RADIUS[label])


def straddles(item: Item) -> bool:
    """물건 가운데가 구역 선에서 물건 반지름의 절반 안에 있다."""
    dx, dy = abs(item.x) - ZONE[0], abs(item.y) - ZONE[1]
    near = RADIUS.get(item.label, 0.2) * 0.5
    return (abs(dx) < near and dy < near) or (abs(dy) < near and dx < near)


def changed(a: Layout, b: Layout) -> int:
    """앞 배치와 달라진 것의 수: 위치 50cm, 방향 30도, 개수, 모양, 가림."""
    ta, tb = ([i for i in x.items if i.label and i.label != "cardboard_box"] for x in (a, b))
    pairs = list(zip(ta, tb))
    return sum((
        any(math.hypot(p.x - q.x, p.y - q.y) >= 0.5 for p, q in pairs),
        any(abs((p.rot - q.rot + 180) % 360 - 180) >= 30 for p, q in pairs),
        len(ta) != len(tb),
        {i.shape for i in ta} != {i.shape for i in tb},
        ("occluded" in a.tags) != ("occluded" in b.tags),
    ))


def check(folder: Path) -> tuple[list[str], list[str]]:
    """묶음을 세어 (요약, 어긋난 것)을 돌려준다."""
    rows = list(csv.DictReader((folder / "photos.csv").read_text(encoding="utf-8").splitlines()))
    boxes = [json.loads(x) for x in (folder / "boxes.jsonl").read_text(encoding="utf-8").splitlines()]
    say, bad = [], []
    if not rows:
        return say, ["사진이 없습니다"]
    split = rows[0]["split"]
    if {r["split"] for r in rows} != {split} or split not in NEED:
        return say, ["split이 train이나 synthetic_eval 하나로 같아야 합니다"]
    if any(r["is_synthetic"] != "true" for r in rows):
        bad.append("is_synthetic이 true가 아닌 사진이 있습니다")
    need, places = NEED[split], defaultdict(lambda: defaultdict(list))
    for r in rows:
        places[r["place"]][r["layout"]].append(r)
    say.append(f"{split}: 사진 {len(rows)}장, 장소 {len(places)}곳, 배치 {sum(len(p) for p in places.values())}번")
    if len(places) < need["places"]:
        bad.append(f"장소가 {len(places)}곳입니다. {need['places']}곳이 필요합니다")
    targets = [b for b in boxes if b["label"] not in ("cardboard_box", "person")]
    by_layout = defaultdict(list)
    for b in targets:
        by_layout[(b["place"], b["layout"])].append(b)
    for place, layouts in sorted(places.items()):
        if len(layouts) < need["layouts"]:
            bad.append(f"{place}: 배치가 {len(layouts)}번입니다. {need['layouts']}번이 필요합니다")
        dirs = sorted({float(r["direction"]) for rs in layouts.values() for r in rs})
        gaps = [(b - a) % 360 for a, b in zip(dirs, dirs[1:] + dirs[:1])]
        if len(dirs) < 4 or min(gaps) < 45:
            bad.append(f"{place}: 카메라가 45도 넘게 떨어진 4방향이 아닙니다: {dirs}")
        if any(len(rs) < 4 for rs in layouts.values()):
            bad.append(f"{place}: 4방향을 다 찍지 않은 배치가 있습니다")
        for column, word in (("height_m", "높이"), ("fov", "화각")):
            if len({r[column] for rs in layouts.values() for r in rs}) < 2:
                bad.append(f"{place}: 카메라 {word}가 한 가지뿐입니다")
        count = Counter()
        for key, rs in layouts.items():
            seen = by_layout[(place, key)]
            count["empty"] += not seen
            count["occluded"] += any(0.2 <= b["hidden"] <= 0.6 for b in seen)
            count["straddle"] += any(r["straddle"] == "true" for r in rs)
            count["cluster"] += any(b["cluster"] for b in seen)
        for kind, word in (("empty", "찾을 물건이 없는"), ("occluded", "일부 가려진"), ("straddle", "선에 걸친"), ("cluster", "붙어 있는")):
            if count[kind] < need[kind]:
                bad.append(f"{place}: {word} 배치가 {count[kind]}번입니다. {need[kind]}번이 필요합니다")
    if any(not 2.2 <= float(r["height_m"]) <= 3.5 for r in rows):
        bad.append("카메라 높이가 2.2~3.5m를 벗어납니다")

    def share(word: str, values: list, wanted: list, least: float) -> None:
        c = Counter(values)
        say.append(f"{word}: " + ", ".join(f"{w} {c[w] / max(1, len(values)):.0%}" for w in wanted))
        bad.extend(f"{word} {w}이(가) {c[w] / max(1, len(values)):.0%}입니다. {least:.0%} 이상이어야 합니다" for w in wanted if c[w] < least * len(values))

    share("조명", [r["light"] for r in rows], list(LIGHTS), 0.2)
    share("화각", [str(round(float(r["fov"]))) for r in rows], ["60", "75", "90"], 0.2)
    share("거리", ["3m 안" if b["distance_m"] < 3 else "3~6m" if b["distance_m"] <= 6 else "6m 넘게" for b in targets], ["3m 안", "3~6m", "6m 넘게"], 0.2)
    for label in sorted({b["label"] for b in targets}):
        mine = [b for b in targets if b["label"] == label]
        share(f"{label} 네모 {len(mine)}개, 보이는 쪽", [str(int(((b["view_deg"] + 22.5) % 360) // 45 * 45)) for b in mine], [str(a) for a in range(0, 360, 45)], 0.05)
        shapes = {b["shape"] for b in mine}
        if len(shapes) < len(SHAPES[label][split]):
            bad.append(f"{label}: 3D 모양이 {len(shapes)}개입니다. {len(SHAPES[label][split])}개가 필요합니다")
        if shapes - set(SHAPES[label][split]):
            bad.append(f"{label}: 다른 쪽(학습용/평가용)의 모양을 썼습니다: {sorted(shapes - set(SHAPES[label][split]))}")
    if any(min(b["w_px"], b["h_px"]) < 12 or b["hidden"] > 0.8 for b in boxes):
        bad.append("12픽셀보다 작거나 80% 넘게 가려진 네모가 있습니다")
    return say, bad


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "check":
        print(__doc__)
        return 2
    say, bad = check(Path(argv[1]))
    print("\n".join(say))
    print("\n".join(f"- 어긋남: {b}" for b in bad) or "기준을 모두 지켰습니다.")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
