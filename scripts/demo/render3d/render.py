#!/usr/bin/env python3
"""평가 영상 한 편을 그린다. 멈춰 있는 화면은 한 번만 고품질로 그리고, 사람이 움직이는 동안은 그 부분만 다시 그려 합친다.

  render.py --assets <자료 폴더> --out <결과 폴더> --scene uc01-1_exit_box [--check]
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import json
import math
import subprocess
import sys
import time
from pathlib import Path

import bpy
import cv2
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from actors import apply_prop, load_clips  # noqa: E402
from day_scenes import DAY_SCENES  # noqa: E402
from scenes import CLOCKS, SCENES, Set  # noqa: E402
from stage import ZONES, Stage  # noqa: E402

WIDTH, HEIGHT, FPS = 1920, 1080, 8
PLATE_SPP, MOVE_SPP = 12, 2
MARGIN = 44  # 움직이는 부분 둘레의 여유(그림자)
CAMERA_LABEL = {"exit": "CAM-01 EXIT", "tools": "CAM-02 SAFETY", "bay": "CAM-03 STORAGE"}


class Film:
    def __init__(self, scene, assets: Path, font: Path, work: Path, threads: int):
        self.sc, self.work = scene, work
        work.mkdir(parents=True, exist_ok=True)
        self.stage = Stage(assets, font, light=scene.light)
        names, clips = load_clips(assets)
        self.set = Set(self.stage, assets, names, clips)
        scene.build(self.set)
        if self.set.day:  # 하루 시나리오의 길이는 줄거리를 적어 봐야 정해진다
            self.sc = dataclasses.replace(scene, seconds=math.ceil(self.set.day.v))
        self.set.events.sort()
        self.stage.setup_render(scene.camera, WIDTH, HEIGHT, threads)
        self.energy = [la.energy for la in self.stage.lamps]
        self.tube_node = self.stage.tube.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"]
        self.tube_level = self.tube_node.default_value
        self.cover = self._cover_object() if self.set.cover else None
        self.plates: dict = {}

    def _cover_object(self):
        """렌즈 바로 앞을 가리는 골판지. 가장자리에 틈이 조금 남는다."""
        cam = self.stage.scene.camera
        mat = self.stage.paint("cover", (0.20, 0.14, 0.08), 0.9)
        ob = self.stage.block("cover", (0, 0, 0), (0.60, 0.42, 0.004), mat)
        ob.matrix_world = cam.matrix_world @ Matrix.Translation((0.035, -0.02, -0.17)) @ Matrix.Rotation(0.09, 4, "Z")
        return ob

    def power(self, t):
        return [p for s, p in self.set.power if s <= t][-1]

    def pose(self, t, workers=True):
        for w in self.set.workers:
            w.apply(t if workers else -1.0)
        for _, p in self.set.props:
            m = p.mark(t)
            if not workers and m and m[1] == "held":
                for o in p.root.children:
                    o.hide_render = True
            elif not workers and m and m[1] == "on" and self._cart_held(m[2][0], t):
                for o in p.root.children:
                    o.hide_render = True
            else:
                apply_prop(p, t)
        k = self.power(t)
        for la, e in zip(self.stage.lamps, self.energy):
            la.energy = e * k
        self.tube_node.default_value = self.tube_level * k
        if self.cover:
            self.cover.hide_render = not (self.set.cover[0] <= t < self.set.cover[1])

    @staticmethod
    def _cart_held(cart, t):
        m = cart.mark(t)
        return m is None or m[1] != "rest"

    def key(self, t):
        """멈춰 있는 것들의 상태. 같으면 같은 배경을 쓴다."""
        rest = []
        for i, (_, p) in enumerate(self.set.props):
            m = p.mark(t)
            if m and (m[1] == "rest" or (m[1] == "on" and not self._cart_held(m[2][0], t))):
                rest.append((i, m[0]))
        covered = bool(self.set.cover and self.set.cover[0] <= t < self.set.cover[1])
        return tuple(rest), self.power(t), covered

    def moving(self, t):
        return [w for w in self.set.workers if w.visible(t)]

    def _bake(self, path: Path, spp: int, border=None):
        r = self.stage.scene.render
        self.stage.scene.cycles.samples = spp
        r.use_border = r.use_crop_to_border = border is not None
        if border:
            x0, y0, x1, y1 = border
            r.border_min_x, r.border_max_x = x0 / WIDTH, x1 / WIDTH
            r.border_min_y, r.border_max_y = 1 - y1 / HEIGHT, 1 - y0 / HEIGHT
        r.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        return cv2.imread(str(path))

    def plate(self, t):
        k = self.key(t)
        if k not in self.plates:
            f = self.work / f"plate_{len(self.plates)}.png"
            if f.exists() and (img := cv2.imread(str(f))) is not None:
                self.plates[k] = img
            else:
                self.pose(t, workers=False)
                self.plates[k] = self._bake(f, PLATE_SPP)
        return self.plates[k]

    def _region(self, t):
        """움직이는 사람과 물건이 화면에서 차지하는 네모. 그림자가 들어갈 여유를 둔다. pose(t) 뒤에 부른다."""
        px = [q for w in self.moving(t) for q in self._person_pixels(w)]
        inv = self.stage.scene.camera.matrix_world.inverted()
        for _, p in self.set.props:
            m = p.mark(t)
            if m and (m[1] == "held" or (m[1] == "on" and self._cart_held(m[2][0], t))):
                a, b, c = p.size
                corners = [p.root.matrix_world @ Vector((x, y, z)) for x in (-a / 2, a / 2) for y in (-b / 2, b / 2) for z in (0, c)]
                px += [self.stage.pixel(q) for q in corners if (inv @ q).z < -0.2]
        if not px:
            return None
        x0, x1, y0, y1 = min(p[0] for p in px), max(p[0] for p in px), min(p[1] for p in px), max(p[1] for p in px)
        side = MARGIN + 0.10 * (y1 - y0)
        x0, x1 = (int(min(WIDTH, max(0, v))) // 8 * 8 for v in (x0 - side, x1 + side + 7))
        y0, y1 = (int(min(HEIGHT, max(0, v))) // 8 * 8 for v in (y0 - MARGIN, y1 + side + 7))
        return (x0, y0, x1, y1) if x1 - x0 >= 16 and y1 - y0 >= 16 else None

    def _person_pixels(self, w):
        deps = bpy.context.evaluated_depsgraph_get()
        inv = self.stage.scene.camera.matrix_world.inverted()
        out = []
        for o in w.arm.children_recursive:
            if o.type == "MESH" and not o.hide_render:
                ev = o.evaluated_get(deps)
                me = ev.to_mesh()
                points = [o.matrix_world @ me.vertices[j].co for j in range(0, len(me.vertices), 12)]
                ev.to_mesh_clear()
                out += [self.stage.pixel(v) for v in points if (inv @ v).z < -0.1]
        return out

    def frame(self, i: int):
        t = i / FPS
        base = self.plate(t)
        if not self.moving(t) or self.key(t)[2]:
            return base
        out = self.work / f"move_{i:05d}.png"
        self.pose(t)
        bpy.context.view_layer.update()
        reg = self._region(t)
        if reg is None:
            return base
        x0, y0, x1, y1 = reg
        crop = cv2.imread(str(out)) if out.exists() else None
        if crop is None or crop.shape[:2] != (y1 - y0, x1 - x0):
            crop = self._bake(out, MOVE_SPP, reg)
        crop = cv2.resize(crop, (x1 - x0, y1 - y0)) if crop.shape[:2] != (y1 - y0, x1 - x0) else crop
        # 배경과 달라진 곳만 바꾼다. 그대로인 바닥과 벽이 프레임마다 어른거리지 않는다
        back = base[y0:y1, x0:x1]
        diff = cv2.GaussianBlur(np.abs(crop.astype(np.float32) - back).max(axis=2), (0, 0), 2.5)
        mask = cv2.dilate((diff > 7).astype(np.uint8), np.ones((9, 9), np.uint8))
        mask = cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 3)[..., None]
        edge = np.ones((y1 - y0, x1 - x0), np.float32)
        for cond, sl in ((x0 > 0, np.s_[:, :28]), (x1 < WIDTH, np.s_[:, -28:]), (y0 > 0, np.s_[:28]), (y1 < HEIGHT, np.s_[-28:])):
            if cond:
                edge[sl] = 0
        mask *= cv2.GaussianBlur(edge, (0, 0), 9)[..., None]
        img = base.copy()
        img[y0:y1, x0:x1] = (back * (1 - mask) + crop * mask).round().astype(np.uint8)
        return img

    # ---- 정답 ---------------------------------------------------------------
    def boxes(self, t) -> list[dict]:
        """그 순간 화면에 있는 물건과 사람의 네모 (가려진 것도 포함한다)."""
        self.pose(t)
        bpy.context.view_layer.update()
        found = []
        items = [(k, p) for k, p in self.set.props] + [("person", w) for w in self.moving(t)]
        inv = self.stage.scene.camera.matrix_world.inverted()
        for name, it in items:
            if name == "person":
                px = self._person_pixels(it)
            else:
                verts = [o.matrix_world @ v.co for o in it.root.children if o.type == "MESH" and not o.hide_render for v in list(o.data.vertices)[::25]]
                px = [self.stage.pixel(v) for v in verts if (inv @ v).z < -0.1]
            if not px:
                continue
            full = [min(p[0] for p in px), min(p[1] for p in px), max(p[0] for p in px), max(p[1] for p in px)]
            seen = [max(0, full[0]), max(0, full[1]), min(WIDTH, full[2]), min(HEIGHT, full[3])]
            area = max(0, full[2] - full[0]) * max(0, full[3] - full[1])
            vis = max(0, seen[2] - seen[0]) * max(0, seen[3] - seen[1])
            if area and vis / area > 0.3:
                found.append({"class_name": name, "bbox_xyxy": [round(v, 1) for v in seen]})
        return found

    def truth(self) -> dict:
        corners = ZONES[self.sc.zone]
        xs, ys = [p[0] for p in corners], [p[1] for p in corners]
        out = {
            "video": self.sc.key, "zone": self.sc.zone, "scenario": self.sc.scenario, "title": self.sc.title, "expect": self.sc.expect,
            "is_synthetic": True, "camera": self.sc.camera, "light": self.sc.light, "seconds": self.sc.seconds, "fps": FPS, "size": [WIDTH, HEIGHT],
            "zone_polygon": [[round(v, 1) for v in self.stage.pixel(p)] for p in corners],
            "zone_size_cm": {"width_cm": round((max(xs) - min(xs)) * 100), "height_cm": round((max(ys) - min(ys)) * 100)},
            "rule": self.sc.rule, "events": [{"at_sec": t, "what": w} for t, w in self.set.events],
            "objects_every_sec": [{"at_sec": s, "objects": self.boxes(float(s))} for s in range(0, self.sc.seconds)],
        }
        if self.set.day:
            out.update(self.set.day.report())
        return out

    def stamp(self, t: float, start: dt.datetime, label: str) -> tuple[dt.datetime, str]:
        """화면에 적을 시각과 이름. 하루 시나리오는 시간표의 시각을 적고, 줄인 구간은 배속을 함께 적는다."""
        day = self.set.day
        if not day:
            return start + dt.timedelta(seconds=t), label
        rate = day.rate(t)
        when = dt.datetime.combine(start.date(), dt.time()) + dt.timedelta(seconds=day.clock(t))
        return when, f"{label}  >> x{rate:.0f}" if rate > 1.5 else label


def finish(img, when: dt.datetime, label: str, rng, power: float):
    """CCTV 느낌: 센서 잡음, 가장자리 어두움, 화면 글자."""
    out = img.astype(np.float32)
    noise = rng.normal(0, 1, (HEIGHT // 2, WIDTH // 2, 1)).astype(np.float32)
    noise = cv2.resize(noise, (WIDTH, HEIGHT))[..., None] * (2.0 if power > 0.2 else 5.0)
    out = np.clip((out * VIGNETTE + noise), 0, 255).astype(np.uint8)
    for text, org in ((f"{when:%Y-%m-%d %H:%M:%S}", (48, 70)), (label, (48, HEIGHT - 44))):
        (w, h), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 1.25, 2)
        strip = out[org[1] - h - 14 : org[1] + 16, org[0] - 14 : org[0] + w + 14]
        strip[:] = (strip * 0.45).astype(np.uint8)
        cv2.putText(out, text, org, cv2.FONT_HERSHEY_SIMPLEX, 1.25, (245, 245, 245), 2, cv2.LINE_AA)
    return out


_y, _x = np.mgrid[0:HEIGHT, 0:WIDTH].astype(np.float32)
VIGNETTE = (1 - 0.22 * (((_x / WIDTH - 0.5) ** 2 + (_y / HEIGHT - 0.5) ** 2) / 0.5) ** 1.3)[..., None]


def main() -> int:
    argv = sys.argv[1:]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--assets", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--scene", required=True, help="장면 이름. 여러 개는 쉼표로 잇는다. all은 평가 영상 16편, day는 하루 시나리오 5편")
    ap.add_argument("--font", type=Path, default=Path("/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf"))
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--check", action="store_true", help="그리지 않고 줄거리의 시각과 화면 밖 출입만 확인한다")
    ap.add_argument("--truth", action="store_true", help="그리지 않고 정답 파일만 만든다")
    ap.add_argument("--stills", default="", help="이 시각(초)들의 화면만 한 장씩 그린다")
    ap.add_argument("--draft", action="store_true", help="확인용 낮은 화질")
    a = ap.parse_args(argv)
    if a.draft:
        global PLATE_SPP, MOVE_SPP
        import os
        PLATE_SPP = MOVE_SPP = int(os.environ.get('RENDER_SPP', '3'))
    groups = {"all": SCENES, "day": DAY_SCENES}
    for sc in groups.get(a.scene) or [next(s for s in SCENES + DAY_SCENES if s.key == k) for k in a.scene.split(",")]:
        film = Film(sc, a.assets, a.font, a.out / ("draft" if a.draft else "work") / sc.key, a.threads)
        sc = film.sc
        truth = None if a.stills or a.check else film.truth()
        moving = sum(bool(film.moving(i / FPS)) for i in range(sc.seconds * FPS))
        bad = []
        for w in film.set.workers:
            for t in (w.born + 0.01, w.gone - 0.01):
                film.pose(t)
                bpy.context.view_layer.update()
                x, y = film.stage.pixel((*w.place_at(t)[0], 1.0))
                if -120 < x < WIDTH + 120 and -100 < y < HEIGHT + 300:
                    bad.append((round(t, 1), round(x), round(y)))
        late = [round(w.gone, 1) for w in film.set.workers if w.gone > sc.seconds]
        print("SCENE", sc.key, "움직이는 프레임", moving, "사건", film.set.events, "화면 안에서 나타남", bad, "끝난 뒤 퇴장", late, flush=True)
        if film.set.day:
            report = film.set.day.report()
            print("길이", sc.seconds, "초", "기대 알림", [(x["clock"], x["at_sec"], x["level"], x["state"]) for x in report["expected_alerts"]], flush=True)
        if a.check:
            continue
        clock = dt.datetime.fromisoformat(f"2026-12-24T{CLOCKS[sc.light]}")
        rng = np.random.default_rng(1)
        if a.truth:
            (a.out / f"{sc.key}.json").write_text(json.dumps(truth, ensure_ascii=False, indent=1), encoding="utf-8")
            continue
        if a.stills:
            (a.out / "stills").mkdir(parents=True, exist_ok=True)
            for s in a.stills.split(","):
                img = film.frame(int(float(s) * FPS))
                cv2.imwrite(str(a.out / "stills" / f"{sc.key}_{s}.jpg"), finish(img, *film.stamp(float(s), clock, CAMERA_LABEL[sc.camera]), rng, film.power(float(s))))
            continue
        (a.out / f"{sc.key}.json").write_text(json.dumps(truth, ensure_ascii=False, indent=1), encoding="utf-8")
        if (a.out / f"{sc.key}.mp4").exists():
            print("SKIP 이미 완성", sc.key, flush=True)
            continue
        tmp = a.out / f"{sc.key}.part.mp4"
        ff = subprocess.Popen(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-",
             "-c:v", "libx264", "-preset", "medium", "-crf", "33", "-pix_fmt", "yuv420p", "-g", str(FPS * 2), "-movflags", "+faststart", str(tmp)], stdin=subprocess.PIPE)
        began = time.time()
        for i in range(sc.seconds * FPS):
            if i % (FPS * 10) == 0:
                (film.work / "progress.txt").write_text(f"{i}/{sc.seconds * FPS}", encoding="utf-8")
                print("진행", sc.key, i, "/", sc.seconds * FPS, flush=True)
            t = i / FPS
            ff.stdin.write(finish(film.frame(i), *film.stamp(t, clock, CAMERA_LABEL[sc.camera]), rng, film.power(t)).tobytes())
        ff.stdin.close()
        if ff.wait():
            return 1
        tmp.rename(a.out / f"{sc.key}.mp4")
        print("DONE", sc.key, round(time.time() - began), "초", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
