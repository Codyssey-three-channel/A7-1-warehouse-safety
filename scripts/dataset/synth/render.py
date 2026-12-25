#!/usr/bin/env python3
"""합성 사진과 라벨을 만든다. 기준: docs/synthetic_data_guide.md

  .venv-render/bin/python scripts/dataset/synth/render.py --assets <3D 자료 폴더> --out <새 폴더> \\
      --labels jerrycan fire_extinguisher --split train --maker giyeop [--places t1 --layouts 0-4]
  구역 판정을 재는 사진: ... render.py --assets <3D 자료 폴더> --out <새 폴더> --judge --maker giyeop
  그 장소의 빈 바닥(기준 사진): ... render.py --assets <3D 자료 폴더> --out <위의 폴더> --empty --maker giyeop

3D 자료는 scripts/demo/render3d/fetch_assets.py가 받는다. 끊기면 같은 명령으로 이어서 한다. 다 만들면 plan.py check로 센다.
라벨은 3D 위치에서 카메라까지 선을 쏘아 보이는 부분만 잰다. 사람이 훑어보는 일은 따로 한다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
import time
from pathlib import Path

import bpy
import cv2
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "demo" / "render3d")]
import plan  # noqa: E402
import stage as base  # noqa: E402
from shapes import Shapes  # noqa: E402

WIDTH, HEIGHT = 1280, 720
PLAIN = {"epoxy_green": (0.09, 0.22, 0.15), "tile_grey": (0.36, 0.37, 0.38)}  # 사진 질감 없이 칠하는 바닥


class Room(base.Stage):
    """장소 하나와 배치 하나. 재료와 물건을 놓는 방법은 3D 영상의 것을 그대로 쓴다."""

    def __init__(self, layout: plan.Layout, assets: Path) -> None:
        self.layout, self.place = layout, layout.place
        font = next(Path(bpy.utils.system_resource("DATAFILES")).rglob("*.woff2"))
        super().__init__(assets, font, light="day" if layout.light == "day" else "night")
        self.shapes, self.roots = Shapes(self), []
        for item in layout.items:
            if item.shape.startswith("ph:"):
                root = self.prop(item.shape[3:], (item.x, item.y, item.z), math.radians(item.rot), item.scale)
            else:
                root = self.shapes.make(item.shape)
                root.location, root.rotation_euler, root.scale = (item.x, item.y, item.z), (0, 0, math.radians(item.rot)), (item.scale,) * 3
            self.roots.append(root)
        bpy.context.view_layer.update()

    def _room(self):
        w, d, h = self.place.size
        x, y = w / 2, d / 2
        if self.place.floor in PLAIN:
            floor = self.paint(self.place.floor, PLAIN[self.place.floor], 0.32)
        else:
            floor = self.surface("floor", self.place.floor, 3.0, self.place.tint)
        wall, ceil = self.surface("wall", self.place.wall, 2.5, self.place.tint), self.paint("ceil", (0.55, 0.57, 0.6), 0.8)
        self.quad("floor", [(-x, -y, 0), (x, -y, 0), (x, y, 0), (-x, y, 0)], floor)
        self.quad("ceiling", [(-x, y, h), (x, y, h), (x, -y, h), (-x, -y, h)], ceil)
        for a, b in (((-x, y), (x, y)), ((x, y), (x, -y)), ((x, -y), (-x, -y)), ((-x, -y), (-x, y))):
            self.quad("wall", [(*a, 0), (*b, 0), (*b, h), (*a, h)], wall)
        if self.place.floor == "tile_grey":
            joint = self.paint("joint", (0.16, 0.16, 0.17), 0.9)
            for i in range(int(w / 0.6) + 1):
                self.block("j", (-x + i * 0.6, 0, 0.0006), (0.008, d, 0.001), joint)
            for i in range(int(d / 0.6) + 1):
                self.block("j", (0, -y + i * 0.6, 0.0006), (w, 0.008, 0.001), joint)

    def _lights(self):
        w, d, h = self.place.size
        kind = self.layout.light
        power, color = {"day": (70, (1, 0.96, 0.9)), "night": (26, (0.92, 0.97, 1)), "backlight": (7, (1, 0.96, 0.9))}[kind]
        tube = self.paint("tube", color, emit=power / 8)
        nx, ny = max(1, round(w / 4)), max(1, round(d / 3.5))
        for i in range(nx):
            for j in range(ny):
                at = ((i + 0.5) * w / nx - w / 2, (j + 0.5) * d / ny - d / 2, h - 0.12)
                self.block("tube", at, (1.2, 0.08, 0.04), tube)
                self._area(at, (1.2, 0.2), power, color, (0, 0, 0), 0.05)
        if kind == "backlight":  # 열린 문으로 들어오는 센 빛. 짙은 그림자가 생긴다
            x = -w / 2 + 0.06
            self.block("door", (x - 0.03, 0.4, 1.3), (0.03, 2.4, 2.6), self.paint("outside", (1, 0.97, 0.9), emit=7))
            self._area((x + 0.05, 0.4, 1.7), (2.2, 2.2), 330, (1, 0.95, 0.86), (0, -math.pi / 2 + 0.25, 0), 0)
        world = bpy.data.worlds.new("w")
        self.scene.world = world
        world.use_nodes = True
        world.node_tree.nodes["Background"].inputs[1].default_value = 0.05

    def _area(self, at, size, energy, color, rot, drop):
        la = bpy.data.lights.new("area", "AREA")
        la.shape, la.size, la.size_y, la.energy, la.color = "RECTANGLE", *size, energy, color
        o = bpy.data.objects.new("area", la)
        o.location, o.rotation_euler = (at[0], at[1], at[2] - drop), rot
        self.scene.collection.objects.link(o)

    def _markings(self):
        paint = self._line_material("zone", (0.80, 0.52, 0.03) if self.place.kind != "exit" else (0.55, 0.03, 0.03))
        x, y = plan.ZONE
        for i, (cx, cy, sx, sy) in enumerate(((0, y, 2 * x + 0.08, 0.08), (0, -y, 2 * x + 0.08, 0.08), (x, 0, 0.08, 2 * y), (-x, 0, 0.08, 2 * y))):
            z = 0.0025 + i * 0.0003
            self.quad("line", [(cx - sx / 2, cy - sy / 2, z), (cx + sx / 2, cy - sy / 2, z), (cx + sx / 2, cy + sy / 2, z), (cx - sx / 2, cy + sy / 2, z)], paint)

    def _dressing(self):
        """장소의 종류에 맞는 붙박이. 종이상자는 여기에 두지 않는다. 두면 라벨이 빠진다."""
        w, d, h = self.place.size
        x, y = w / 2, d / 2
        r = self.rng = __import__("random").Random(self.place.key)
        shelf = lambda at, rot: self.prop("steel_frame_shelves_03", (*at, 0), rot, only="shelves_03", drop="drawer")
        if self.place.kind == "shelf":
            for i in range(int(w / 1.4)):
                shelf((-x + 0.8 + i * 1.4, y - 0.4), 0)
        elif self.place.kind == "aisle":
            for i in range(int(w / 1.6)):
                if abs(-x + 0.8 + i * 1.6) > 2.6:
                    shelf((-x + 0.8 + i * 1.6, y - 0.35), 0)
        elif self.place.kind == "exit":
            door, bar = self.paint("door", (0.42, 0.47, 0.50), 0.42, 0.1), self.paint("bar", (0.05, 0.05, 0.06), 0.35)
            for s in (-1, 1):
                self.block("leaf", (s * 0.47, y - 0.04, 1.05), (0.9, 0.05, 2.1), door, 0.006)
                self.block("bar", (s * 0.47, y - 0.1, 1.0), (0.7, 0.05, 0.06), bar, 0.01)
            self.block("exit", (0, y - 0.05, 2.35), (0.6, 0.06, 0.24), self.paint("exitsign", (0, 0.35, 0.14), emit=1.2), 0.004)
        else:
            for s in (-1, 1):
                self.block("column", (s * x * 0.72, -y * 0.75, h / 2), (0.35, 0.35, h), self.paint("column", (0.75, 0.6, 0.1), 0.6), 0.01)
        self.prop("power_box_01", (x - 0.15, r.uniform(-y * 0.6, y * 0.6), 1.35), -math.pi / 2, 1.5)
        self.prop("rollershutter_door", (x * 0.5, -y + 0.16, 0), math.pi, drop="graffiti")

    def _camera_objects(self):
        self.cams = {}
        for az, dist, height, fov in self.place.cameras:
            a = math.radians(az)
            cd = bpy.data.cameras.new(str(az))
            cd.angle = math.radians(fov)
            o = bpy.data.objects.new(str(az), cd)
            o.location = (dist * math.cos(a), dist * math.sin(a), height)
            o.rotation_euler = (Vector((0, 0, 0.15)) - o.location).to_track_quat("-Z", "Y").to_euler()
            self.scene.collection.objects.link(o)
            self.cams[str(az)] = o

    # ---- 라벨 ---------------------------------------------------------------
    def measure(self) -> list[dict]:
        """지금 카메라에서 라벨 물건마다 보이는 부분의 네모와 가려진 비율을 잰다."""
        graph, cam = bpy.context.evaluated_depsgraph_get(), self.scene.camera
        origin, inv = cam.matrix_world.translation.copy(), cam.matrix_world.to_3x3()
        focal = WIDTH / 2 / math.tan(cam.data.angle / 2)
        out = []
        for number, (item, root) in enumerate(zip(self.layout.items, self.roots)):
            if not item.label:
                continue
            names, verts, faces = set(), [], []
            for o in root.children_recursive:
                if o.type != "MESH":
                    continue
                names.add(o.name)
                ev = o.evaluated_get(graph)
                me, n = ev.to_mesh(), len(verts)
                verts += [ev.matrix_world @ v.co for v in me.vertices]
                faces += [[n + i for i in p.vertices] for p in me.polygons]
                ev.to_mesh_clear()
            tree = BVHTree.FromPolygons(verts, faces)
            px = [self.pixel(v) for v in verts]
            x0, x1 = max(0, math.floor(min(p[0] for p in px))), min(WIDTH, math.ceil(max(p[0] for p in px)))
            y0, y1 = max(0, math.floor(min(p[1] for p in px))), min(HEIGHT, math.ceil(max(p[1] for p in px)))
            if x1 - x0 < 2 or y1 - y0 < 2:
                continue
            step = max(1, int(math.sqrt((x1 - x0) * (y1 - y0) / 12000)))
            whole, seen = 0, []
            for v in range(y0, y1, step):
                for u in range(x0, x1, step):
                    ray = (inv @ Vector(((u + 0.5 - WIDTH / 2) / focal, -(v + 0.5 - HEIGHT / 2) / focal, -1))).normalized()
                    if tree.ray_cast(origin, ray)[0] is None:
                        continue
                    whole += 1
                    hit, _, _, _, ob, _ = self.scene.ray_cast(graph, origin, ray)
                    if hit and ob.name in names:
                        seen.append((u, v))
            if not seen:
                continue
            u0, u1, v0, v1 = min(p[0] for p in seen), max(p[0] for p in seen) + step, min(p[1] for p in seen), max(p[1] for p in seen) + step
            u1, v1 = min(u1, x1), min(v1, y1)
            middle = Vector((item.x, item.y, item.z + 0.2))
            toward = math.degrees(math.atan2(origin.y - item.y, origin.x - item.x))
            out.append({"label": item.label, "shape": item.shape, "x_px": u0, "y_px": v0, "w_px": u1 - u0, "h_px": v1 - v0, "hidden": round(1 - len(seen) / whole, 3),
                        "distance_m": round((middle - origin).length, 2), "view_deg": round((toward - item.rot) % 360, 1), "cluster": "cluster" in self.layout.tags, "straddle": item.label != "cardboard_box" and plan.straddles(item), "item": number})
        return out

    def footprints(self) -> list[dict]:
        """바닥에 닿은 자리(cm). 구역 판정의 정답을 여기서 계산한다(eval_manifest.py). 다른 물건 위에 얹힌 것은 뺀다."""
        graph, out = bpy.context.evaluated_depsgraph_get(), []
        for number, (item, root) in enumerate(zip(self.layout.items, self.roots)):
            if item.z > 0:
                continue
            points = []
            for o in root.children_recursive:
                if o.type == "MESH":
                    ev = o.evaluated_get(graph)
                    me = ev.to_mesh()
                    points += [(p.x * 100, p.y * 100) for v in me.vertices if (p := ev.matrix_world @ v.co).z < 0.05]
                    ev.to_mesh_clear()
            hull = cv2.convexHull(np.float32(points)).reshape(-1, 2) if points else np.zeros((0, 2))
            out.append({"item": number, "label": item.label, "shape": item.shape, "points_cm": [[round(float(x), 1), round(float(y), 1)] for x, y in hull]})
        return out

    def zone_px(self) -> list[list[float]]:
        """지금 카메라에서 본 구역의 네 꼭짓점. 순서는 plan.zone_corners()와 같다."""
        return [[round(float(v), 2) for v in self.pixel(Vector((x / 100, y / 100, 0)))[:2]] for x, y in plan.zone_corners()]


def build_judge(place, index, assets):
    """구역 판정용 배치. 뜻한 자리에 놓이고 네 카메라 가운데 셋 이상에서 다 보일 때까지 다시 놓는다."""
    why = ""
    for attempt in range(60):
        try:
            layout = plan.judge_layout(place, index, attempt)
        except ValueError as e:
            why = str(e)
            continue
        room = Room(layout, assets)
        why = plan.judge_problem(layout.tags[0], [f["points_cm"] for f in room.footprints() if f["label"]])
        if why:
            continue
        found = {}
        for az, *_ in place.cameras:
            room.setup_render(str(az), WIDTH, HEIGHT)
            bpy.context.view_layer.update()
            found[az] = room.measure()
        count = sum(1 for i in layout.items if i.label)
        clear = sum(len(bs) == count and all(min(b["w_px"], b["h_px"]) >= 12 and b["hidden"] <= 0.8 for b in bs) for bs in found.values())
        if clear >= 3:
            return room, found
        why = f"다 보이는 카메라가 {clear}대뿐임"
    raise SystemExit(f"{place.key} 판정 배치 {index}: 조건에 맞게 놓지 못했습니다 ({why})")


def build(place, split, labels, index, assets):
    """네모가 너무 작거나 거의 가려지면 배치를 바꿔 다시 놓는다."""
    why, tried = "", 0
    for attempt in range(3000):  # 자리를 못 찾은 것은 금방 끝나므로 여러 번 해 본다
        if tried == 40:
            break
        try:
            layout = plan.layout(place, split, labels, index, attempt)
        except ValueError as e:
            why = str(e)
            continue
        tried += 1
        room = Room(layout, assets)
        found = {}
        for az, *_ in place.cameras:
            room.setup_render(str(az), WIDTH, HEIGHT)
            bpy.context.view_layer.update()
            found[az] = room.measure()
        every = [b for bs in found.values() for b in bs]
        mine = [b for b in every if b["label"] != "cardboard_box"]
        why = ("너무 작거나 거의 가려진 물건" if any(min(b["w_px"], b["h_px"]) < 12 or b["hidden"] > 0.8 for b in every)
               else "20~60% 가려진 물건이 없음" if "occluded" in layout.tags and not any(0.2 <= b["hidden"] <= 0.6 for b in mine)
               else "찾을 물건이 화면에 없음" if "empty" not in layout.tags and any(not any(b["label"] == lb for b in mine) for lb in labels) else "")
        if not why:
            return room, found
    raise SystemExit(f"{place.key} 배치 {index}: 조건에 맞게 놓지 못했습니다 ({why})")


def shoot(room, place, n: int, frame_png: Path, out: Path, seed: int, samples: int, threads: int) -> None:
    """n번째 카메라로 한 장 그려 센서 잡음을 더해 저장한다."""
    room.setup_render(str(place.cameras[n][0]), WIDTH, HEIGHT, threads)
    sc = room.scene
    sc.cycles.samples = samples
    sc.view_settings.exposure = {"day": 0.3, "night": 0.7, "backlight": 0.4}[room.layout.light]
    sc.render.filepath = str(frame_png)
    bpy.ops.render.render(write_still=True)
    frame = cv2.imread(sc.render.filepath).astype(np.float32)
    noise = np.random.default_rng(seed).normal(0, 2.2 if room.layout.light == "day" else 3.6, frame.shape)
    cv2.imwrite(str(out), np.clip(frame + noise, 0, 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 88])


def empty_floors(a) -> None:
    """물건을 하나도 놓지 않은 사진. 카메라마다 조명 세 가지. 기준 사진 비교(ZONE_INSPECTOR=reference)를 잴 때 쓴다."""
    folder, work = a.out / "reference", a.out / "work"
    folder.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    for place in plan.PLACES["synthetic_eval"]:
        if a.places and place.key not in a.places:
            continue
        for light in plan.LIGHTS:
            todo = [n for n in range(len(place.cameras)) if not (folder / plan.reference_name(place.key, light, n)).exists()]
            room = Room(plan.Layout(place, 0, light, ["empty"]), a.assets) if todo else None
            for n in todo:
                shoot(room, place, n, work / "empty.png", folder / plan.reference_name(place.key, light, n), 900_000 + plan.LIGHTS.index(light) * 10 + n, a.samples, a.threads)
            print(f"{place.key} 빈 바닥 ({light})", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--assets", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--labels", nargs="+", choices=list(plan.SHAPES))
    ap.add_argument("--split", choices=list(plan.PLACES))
    ap.add_argument("--judge", action="store_true", help="구역 판정을 재는 평가용 사진. --labels와 --split 없이 쓴다")
    ap.add_argument("--empty", action="store_true", help="평가용 장소의 빈 바닥 사진만 만든다. --labels와 --split 없이 쓴다")
    ap.add_argument("--maker", required=True, help="만든 사람. 역할 이름으로 적는다 (giyeop, cho, cheol)")
    ap.add_argument("--places", nargs="*", help="비우면 모두")
    ap.add_argument("--layouts", help="예: 0-4. 비우면 기준의 수만큼")
    ap.add_argument("--samples", type=int, default=20)
    ap.add_argument("--threads", type=int, default=0)
    a = ap.parse_args()
    if a.empty:
        empty_floors(a)
        return 0
    if a.judge:
        a.labels, a.split = ["judge"], "synthetic_eval"
    elif not a.labels or not a.split:
        ap.error("--labels와 --split을 적거나 --judge나 --empty를 쓰세요.")
    first, last = (int(x) for x in a.layouts.split("-")) if a.layouts else (0, (plan.JUDGE_LAYOUTS if a.judge else plan.NEED[a.split]["layouts"]) - 1)
    images, labels, done = a.out / a.split / "images", a.out / a.split / "labels", a.out / "work"
    for p in (images, labels, done):
        p.mkdir(parents=True, exist_ok=True)
    (a.out / "data.yaml").write_text(f"path: .\n{'train' if a.split == 'train' else 'val'}: {a.split}/images\nnames: [{', '.join(plan.NAMES)}]\n", encoding="utf-8")
    for place in plan.PLACES[a.split]:
        if a.places and place.key not in a.places:
            continue
        for index in range(first, last + 1):
            mark = done / f"{'-'.join(a.labels)}_{place.key}_{index:02d}.json"
            if mark.exists():
                continue
            began = time.time()
            room, found = build_judge(place, index, a.assets) if a.judge else build(place, a.split, a.labels, index, a.assets)
            record, floor = [], room.footprints()
            for n, (az, _, height, fov) in enumerate(place.cameras):
                name = f"syn_{'-'.join(x[:4] for x in a.labels)}_{place.key}_{index:02d}_{n}"
                shoot(room, place, n, done / "frame.png", images / f"{name}.jpg", index * 4 + n, a.samples, a.threads)
                boxes = found[az]
                (labels / f"{name}.txt").write_text("".join(f"{plan.NAMES.index(b['label'])} {(b['x_px'] + b['w_px'] / 2) / WIDTH:.6f} {(b['y_px'] + b['h_px'] / 2) / HEIGHT:.6f} {b['w_px'] / WIDTH:.6f} {b['h_px'] / HEIGHT:.6f}\n" for b in boxes), encoding="utf-8")
                key = str(index)
                record.append({"row": [f"{name}.jpg", place.key, key, az, fov, height, room.layout.light, " ".join(sorted({i.shape for i in room.layout.items})),
                                       str(any(0.2 <= b["hidden"] <= 0.6 for b in boxes)).lower(), str(any(b["straddle"] for b in boxes)).lower(), a.maker, a.split, "true"],
                               "boxes": [{"image": f"{name}.jpg", "place": place.key, "layout": key, **b} for b in boxes],
                               "floor": {"image": f"{name}.jpg", "place": place.key, "layout": key, "labels": a.labels, "zone_px": room.zone_px(), "items": floor}})
            mark.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
            print(f"{place.key} 배치 {index} ({'+'.join(room.layout.tags) or '보통'}, {room.layout.light}): {time.time() - began:.0f}초", flush=True)
    collect(a.out, images, a.split)
    return 0


def collect(out: Path, images: Path, split: str) -> None:
    """배치마다 남긴 기록을 모아 photos.csv, boxes.jsonl, floor.jsonl, photos.jsonl을 쓴다. photos.jsonl은 add_open_photos.py가 읽는다."""
    every = [r for p in sorted((out / "work").glob("*.json")) for r in json.loads(p.read_text(encoding="utf-8"))]
    with (out / "photos.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(plan.FIELDS)
        w.writerows(r["row"] for r in every)
    (out / "boxes.jsonl").write_text("".join(json.dumps(b, ensure_ascii=False) + "\n" for r in every for b in r["boxes"]), encoding="utf-8")
    (out / "floor.jsonl").write_text("".join(json.dumps(r["floor"], ensure_ascii=False) + "\n" for r in every if "floor" in r), encoding="utf-8")
    (out / "photos.jsonl").write_text("".join(json.dumps({"split": split, "file": r["row"][0], "sha256": hashlib.sha256((images / r["row"][0]).read_bytes()).hexdigest(), "is_synthetic": True, "licence": "직접 만듦 (물건과 질감: Poly Haven CC0, 직접 그린 도형)"}, ensure_ascii=False) + "\n" for r in every), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
