"""합성 사진에 놓을 물건을 도형으로 그린다. 남의 자료가 아니라 이용 조건 걱정이 없다. 바닥 가운데가 기준점이고 크기는 m다."""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import math

import bpy
from mathutils import Vector


class Shapes:
    def __init__(self, stage) -> None:
        self.s = stage
        p = stage.paint
        self.steel, self.black, self.rubber = p("sh_steel", (0.62, 0.63, 0.65), 0.3, 0.9), p("sh_black", (0.02, 0.02, 0.02), 0.5), p("sh_rubber", (0.03, 0.03, 0.03), 0.85)
        self.red, self.wood, self.wood2 = p("sh_red", (0.55, 0.015, 0.015), 0.3), p("sh_wood", (0.52, 0.34, 0.17), 0.75), p("sh_wood2", (0.38, 0.25, 0.13), 0.8)
        self.white = p("sh_white", (0.85, 0.85, 0.82), 0.5)

    def make(self, name: str):
        before = set(bpy.data.objects)
        parts = getattr(self, "_" + name)()
        left = set(bpy.data.objects) - before - set(parts)
        if left:  # 묶이지 않은 조각은 방 가운데에 떠 있게 된다
            raise RuntimeError(f"{name}: 묶이지 않은 조각이 있습니다: {[o.name for o in left]}")
        root = bpy.data.objects.new(name, None)
        self.s.scene.collection.objects.link(root)
        for o in parts:
            o.parent = root
        return root

    # ---- 도형 ---------------------------------------------------------------
    def box(self, at, size, mat, bevel=0.004):
        return self.s.block("p", at, size, mat, bevel)

    def rod(self, at, radius, length, mat, axis="z", bevel=0.0, r2=None):
        rot = {"z": (0, 0, 0), "x": (0, math.pi / 2, 0), "y": (math.pi / 2, 0, 0)}[axis]
        bpy.ops.mesh.primitive_cone_add(vertices=32, radius1=radius, radius2=radius if r2 is None else r2, depth=length, location=at, rotation=rot)
        o = bpy.context.object
        o.data.materials.append(mat)
        if bevel:
            m = o.modifiers.new("b", "BEVEL")
            m.width, m.segments, m.limit_method = bevel, 4, "ANGLE"
        for f in o.data.polygons:
            f.use_smooth = len(f.vertices) == 4
        return o

    def ball(self, at, scale, mat):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=1, location=at)
        o = bpy.context.object
        o.scale = scale
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        o.data.materials.append(mat)
        for f in o.data.polygons:
            f.use_smooth = True
        return o

    def tube(self, points, radius, mat):
        cu = bpy.data.curves.new("tube", "CURVE")
        cu.dimensions, cu.bevel_depth, cu.bevel_resolution = "3D", radius, 3
        sp = cu.splines.new("NURBS")
        sp.points.add(len(points) - 1)
        for a, b in zip(sp.points, points):
            a.co = (*b, 1)
        sp.use_endpoint_u, sp.order_u = True, 3
        cu.materials.append(mat)
        tmp = bpy.data.objects.new("tube", cu)
        self.s.scene.collection.objects.link(tmp)
        bpy.context.view_layer.update()
        o = bpy.data.objects.new("tube", bpy.data.meshes.new_from_object(tmp.evaluated_get(bpy.context.evaluated_depsgraph_get())))
        self.s.scene.collection.objects.link(o)
        bpy.data.objects.remove(tmp)
        return o

    # ---- 말통 ---------------------------------------------------------------
    def _can(self, w, d, h, color, cap, bevel=0.035, metal=0.0):
        m = self.s.paint(f"can{color}", color, 0.45 if not metal else 0.28, metal)
        c = self.s.paint(f"cap{cap}", cap, 0.5)
        body = self.box((0, 0, h * 0.43), (w, d, h * 0.86), m, bevel)
        x = w * 0.30
        out = [body, self.rod((-x, 0, h * 0.90), 0.028, h * 0.12, m), self.rod((-x, 0, h * 0.965), 0.034, 0.035, c, bevel=0.004)]
        out += [self.tube([(-x * 0.35, 0, h * 0.84), (-x * 0.3, 0, h * 0.98), (0, 0, h), (x, 0, h), (x * 1.3, 0, h * 0.97), (x * 1.35, 0, h * 0.84)], 0.014, m)]
        out += [self.box((0, s * d / 2, h * 0.42), (w * 0.62, 0.006, h * 0.4), self.white, 0.002) for s in (-1, 1)]
        return out

    def _can_tall(self):
        return self._can(0.28, 0.22, 0.42, (0.75, 0.78, 0.80), (0.6, 0.02, 0.02))

    def _can_flat(self):
        return self._can(0.36, 0.17, 0.36, (0.03, 0.16, 0.50), (0.02, 0.02, 0.02))

    def _can_wide(self):
        return self._can(0.30, 0.27, 0.36, (0.62, 0.42, 0.03), (0.85, 0.85, 0.85), 0.05)

    def _can_square_metal(self):  # 네모난 금속 캔 (18리터)
        m, c = self.s.paint("tin", (0.70, 0.71, 0.70), 0.25, 0.85), self.s.paint("tincap", (0.5, 0.03, 0.03), 0.5)
        out = [self.box((0, 0, 0.175), (0.238, 0.238, 0.35), m, 0.008), self.rod((0.07, 0.07, 0.36), 0.026, 0.025, c)]
        out += [self.box((0, 0, z), (0.244, 0.244, 0.008), m, 0.002) for z in (0.006, 0.346)]
        out += [self.tube([(-0.06, -0.02, 0.35), (-0.05, -0.02, 0.385), (0.05, -0.02, 0.385), (0.06, -0.02, 0.35)], 0.004, self.steel)]
        return out + [self.box((0, s * 0.120, 0.17), (0.18, 0.003, 0.18), self.s.paint("tinlabel", (0.05, 0.25, 0.45), 0.5), 0.001) for s in (-1, 1)]

    # ---- 소화기 -------------------------------------------------------------
    def _ext(self, r, h, horn=False, base=False):
        z = 0.05 if base else 0.0
        out = [self.rod((0, 0, z + h * 0.38), r, h * 0.76, self.red, bevel=0.012), self.ball((0, 0, z + h * 0.76), (r, r, r * 0.62), self.red)]
        out += [self.rod((0, 0, z + h * 0.88), 0.022, h * 0.14, self.steel), self.box((0.035, 0, z + h * 0.95), (0.13, 0.024, 0.016), self.black, 0.003), self.box((0.045, 0, z + h), (0.13, 0.024, 0.012), self.black, 0.003)]
        out += [self.tube([(-0.02, 0, z + h * 0.90), (-r * 1.1, 0, z + h * 0.88), (-r * 1.45, 0, z + h * 0.65), (-r * 1.2, 0, z + h * 0.28)], 0.011, self.black)]
        out += [self.rod((-r * 1.2, 0, z + h * 0.22), 0.045 if horn else 0.017, h * (0.3 if horn else 0.12), self.black, r2=0.018 if horn else 0.014)]
        if not horn:
            out += [self.rod((0, 0, z + h * 0.42), r * 1.004, h * 0.26, self.white)]
        if base:
            out += [self.rod((0, 0, 0.025), r * 1.35, 0.05, self.black, bevel=0.008)]
        return out

    def _ext_small(self):
        return self._ext(0.062, 0.42)

    def _ext_large(self):
        return self._ext(0.095, 0.62)

    def _ext_co2(self):
        return self._ext(0.075, 0.66, horn=True)

    def _ext_slim(self):
        return self._ext(0.070, 0.56)

    def _ext_wheel_base(self):
        return self._ext(0.085, 0.52, base=True)

    # ---- 나무상자와 팔레트 --------------------------------------------------
    def _crate(self, w, d, h, slats, gap, mat, lid=False, cross=False):
        t, out = 0.018, []
        step = h / slats
        for i in range(slats):
            z, hh = step * (i + 0.5), step - gap
            out += [self.box((0, s * (d - t) / 2, z), (w, t, hh), mat, 0.002) for s in (-1, 1)]
            out += [self.box((s * (w - t) / 2, 0, z), (t, d - 2 * t, hh), mat, 0.002) for s in (-1, 1)]
        out += [self.box((a * (w / 2 - 0.035), b * (d / 2 + t / 2), h / 2), (0.07, t, h), self.wood2, 0.002) for a in (-1, 1) for b in (-1, 1)]
        out += [self.box((a * (w / 2 + t / 2), b * (d / 2 - 0.035), h / 2), (t, 0.07, h), self.wood2, 0.002) for a in (-1, 1) for b in (-1, 1)]
        out += [self.box((0, 0, 0.012), (w - 0.04, d - 0.04, 0.02), mat, 0.002)]
        if lid:
            out += [self.box((0, (i - 2) * d / 5, h + 0.01), (w + 0.03, d / 5 - 0.006, 0.02), mat, 0.002) for i in range(5)]
            out += [self.box((a * w * 0.32, 0, h + 0.028), (0.07, d, 0.018), self.wood2, 0.002) for a in (-1, 1)]
        if cross:
            for s in (-1, 1):
                o = self.box((0, 0, 0), (math.hypot(w, h) * 0.86, t, 0.06), self.wood2, 0.002)
                o.location, o.rotation_euler = Vector((0, s * (d / 2 + t / 2), h / 2)), (0, math.atan2(h, w), 0)
                out.append(o)
        return out

    def _crate_slat(self):
        return self._crate(0.62, 0.44, 0.38, 4, 0.022, self.wood)

    def _crate_closed(self):
        return self._crate(0.58, 0.50, 0.46, 5, 0.003, self.s.paint("ply", (0.62, 0.46, 0.27), 0.7), lid=True)

    def _crate_open(self):
        return self._crate(0.52, 0.36, 0.30, 3, 0.03, self.s.paint("pine", (0.66, 0.48, 0.28), 0.75))

    def _crate_cross(self):
        return self._crate(0.66, 0.50, 0.52, 5, 0.004, self.s.paint("oldwood", (0.30, 0.22, 0.14), 0.85), lid=True, cross=True)

    def _pallet(self, z=0.0):
        w, d = 1.1, 0.9
        out = [self.box((0, (i - 3) * d / 7, z + 0.125), (w, d / 7 - 0.03, 0.02), self.wood, 0.002) for i in range(7)]
        out += [self.box((x, 0, z + 0.065), (0.09, d, 0.09), self.wood2, 0.002) for x in (-w / 2 + 0.045, 0, w / 2 - 0.045)]
        return out + [self.box((0, y, z + 0.01), (w, 0.1, 0.02), self.wood, 0.002) for y in (-d / 2 + 0.05, 0, d / 2 - 0.05)]

    def _pallet_stack(self):
        return self._pallet() + self._pallet(0.14) + self._pallet(0.28)

    def _planks(self):
        return [self.box((0.03 * (i % 2), (i % 3 - 1) * 0.16, 0.02 + 0.035 * (i // 3)), (1.3, 0.14, 0.032), (self.wood, self.wood2)[i % 2], 0.002) for i in range(8)]

    # ---- 대차 ---------------------------------------------------------------
    def _wheel(self, x, y, r, w=0.04):
        return self.rod((x, y, r), r, w, self.rubber, "x", 0.004)

    def _trolley(self):
        root = self.s.trolley()
        parts = list(root.children)
        for o in parts:
            o.parent = None
        bpy.data.objects.remove(root)
        return parts

    def _jack(self, color):  # 자키(핸드 파렛트 트럭). 포크가 -y 쪽
        m = self.s.paint(f"jack{color}", color, 0.4)
        out = [self.box((s * 0.19, -0.25, 0.075), (0.15, 1.05, 0.05), m, 0.008) for s in (-1, 1)] + [self.box((0, 0.32, 0.17), (0.52, 0.12, 0.24), m, 0.015)]
        out += [self.box((0, 0.42, 0.24), (0.20, 0.12, 0.30), m, 0.012), self.rod((0, 0.42, 0.42), 0.035, 0.16, self.steel)]
        out += [self._wheel(s * 0.06, 0.46, 0.085, 0.05) for s in (-1, 1)] + [self._wheel(s * 0.19, -0.68, 0.036, 0.07) for s in (-1, 1)]
        return out + [self.tube([(0, 0.45, 0.42), (0, 0.55, 0.75), (0, 0.66, 1.10)], 0.02, m), self.tube([(0, 0.66, 1.08), (-0.13, 0.68, 1.14), (-0.13, 0.71, 1.25), (0, 0.72, 1.28), (0.13, 0.71, 1.25), (0.13, 0.68, 1.14), (0, 0.66, 1.08)], 0.014, self.black)]

    def _jack_yellow(self):
        return self._jack((0.78, 0.45, 0.02))

    def _jack_blue(self):
        return self._jack((0.02, 0.12, 0.42))

    def _roll_cage(self):  # 롤테이너
        out = [self.box((0, 0, 0.17), (0.72, 0.62, 0.04), self.steel, 0.006)] + [self._wheel(a * 0.30, b * 0.25, 0.06) for a in (-1, 1) for b in (-1, 1)]
        for s in (-1, 1):
            out += [self.rod((s * 0.35, b * 0.29, 0.86), 0.015, 1.36, self.steel) for b in (-1, 1)]
            out += [self.rod((s * 0.35, 0, z), 0.008 if z < 1.5 else 0.015, 0.58, self.steel, "y") for z in (0.4, 0.62, 0.84, 1.06, 1.28, 1.54)]
            out += [self.rod((s * 0.35, y, 0.86), 0.005, 1.34, self.steel) for y in (-0.17, -0.06, 0.06, 0.17)]
        return out + [self.rod((0, 0.29, z), 0.008, 0.70, self.steel, "x") for z in (0.4, 0.84, 1.28, 1.54)] + [self.rod((x, 0.29, 0.86), 0.005, 1.34, self.steel) for x in (-0.18, 0, 0.18)]

    # ---- 헷갈리는 물건 ------------------------------------------------------
    def _bucket(self):
        m = self.s.paint("bucket", (0.02, 0.20, 0.42), 0.45)
        return [self.rod((0, 0, 0.14), 0.115, 0.28, m, r2=0.15), self.rod((0, 0, 0.282), 0.142, 0.004, self.black), self.tube([(-0.15, 0, 0.27), (-0.12, 0.05, 0.38), (0.12, 0.05, 0.38), (0.15, 0, 0.27)], 0.004, self.steel)]

    def _red_bin(self):
        return [self.rod((0, 0, 0.26), 0.15, 0.52, self.red, bevel=0.01, r2=0.17), self.rod((0, 0, 0.53), 0.178, 0.03, self.black, bevel=0.006)]

    def _red_pipe(self):  # 바닥에서 올라온 빨간 배관과 밸브
        return [self.rod((0, 0, 0.55), 0.045, 1.1, self.red), self.rod((0, 0, 0.03), 0.09, 0.06, self.steel), self.rod((0, 0, 0.78), 0.075, 0.03, self.red), self.rod((0, 0, 0.92), 0.075, 0.03, self.red), self.rod((0, 0.1, 0.85), 0.06, 0.02, self.black, "y")]

    def _hydrant_box(self):
        return [self.box((0, 0, 0.50), (0.65, 0.22, 1.0), self.red, 0.01), self.box((0, -0.112, 0.58), (0.52, 0.01, 0.62), self.s.paint("hyddoor", (0.45, 0.01, 0.01), 0.35), 0.003), self.box((0.2, -0.125, 0.55), (0.03, 0.02, 0.1), self.steel, 0.003)]

    def _stool(self):
        return [self.rod((0, 0, 0.47), 0.17, 0.06, self.black, bevel=0.015), self.rod((0, 0, 0.27), 0.022, 0.36, self.steel)] + [self.box((0.11 * math.cos(a), 0.11 * math.sin(a), 0.08), (0.05, 0.05, 0.03), self.steel) for a in (0, 1.57, 3.14, 4.71)] + [self.rod((0.17 * math.cos(a), 0.17 * math.sin(a), 0.03), 0.03, 0.025, self.rubber, "x") for a in (0, 1.57, 3.14, 4.71)]
