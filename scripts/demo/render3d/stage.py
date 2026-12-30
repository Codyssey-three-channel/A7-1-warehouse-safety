"""가상 창고 세트: 벽·바닥·조명·표지·소품과 고정 CCTV 3대. 단위는 m."""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import math
import random
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Euler, Matrix, Vector

W, D, H = 12.0, 9.0, 4.2
CAMERAS = {  # 위치, 바라보는 점, 가로 화각(도)
    "exit": ((6.3, 2.9, 3.25), (2.75, 7.55, 0.75), 72),
    "tools": ((8.9, 3.3, 3.15), (8.95, 8.35, 0.55), 68),
    "bay": ((7.6, 6.3, 3.3), (4.0, 1.1, 0.45), 74),
}
ZONES = {  # 바닥에 그린 구역. 왼쪽 위부터 시계 방향이 아니라 바닥 좌표의 네 모서리다
    "exit": [(1.35, 8.85), (3.95, 8.85), (3.95, 7.0), (1.35, 7.0)],
    "extinguisher": [(6.75, 8.9), (8.15, 8.9), (8.15, 8.2), (6.75, 8.2)],
    "jerrycan": [(9.0, 8.9), (10.9, 8.9), (10.9, 8.0), (9.0, 8.0)],
    "cart": [(1.9, 0.25), (3.5, 0.25), (3.5, 2.15), (1.9, 2.15)],
    "boxes": [(4.5, 0.25), (6.7, 0.25), (6.7, 1.85), (4.5, 1.85)],
}


class Stage:
    def __init__(self, assets: Path, font: Path, seed: int = 0, light: str = "day") -> None:
        self.assets, self.rng, self.light = assets, random.Random(seed), light
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.scene = bpy.context.scene
        self.font = bpy.data.fonts.load(str(font))
        self._protos: dict[str, list] = {}
        self._room()
        self._lights()
        self._markings()
        self._dressing()
        self._camera_objects()

    # ---- 재료 ---------------------------------------------------------------
    def paint(self, name: str, color, rough=0.6, metal=0.0, emit=0.0):
        m = bpy.data.materials.get(name)
        if m:
            return m
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Base Color"].default_value = (*color, 1)
        b.inputs["Roughness"].default_value = rough
        b.inputs["Metallic"].default_value = metal
        if emit:
            b.inputs["Emission Color"].default_value = (*color, 1)
            b.inputs["Emission Strength"].default_value = emit
        return m

    def surface(self, name: str, tex: str, scale: float, tint=(1, 1, 1), rough_add=0.0, spec=0.5):
        """사진 질감을 실제 크기(scale m마다 한 번)로 반복해 입힌다."""
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        nt = m.node_tree
        b = nt.nodes["Principled BSDF"]
        uv = nt.nodes.new("ShaderNodeUVMap")
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = (1 / scale,) * 3
        nt.links.new(uv.outputs[0], mp.inputs[0])

        def img(kind, data):
            n = nt.nodes.new("ShaderNodeTexImage")
            n.image = bpy.data.images.load(str(self.assets / "ph" / tex / f"{kind}.jpg"), check_existing=True)
            if data:
                n.image.colorspace_settings.name = "Non-Color"
            nt.links.new(mp.outputs[0], n.inputs[0])
            return n

        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type, mix.blend_type = "RGBA", "MULTIPLY"
        mix.inputs["Factor"].default_value = 1
        nt.links.new(img("diff", False).outputs[0], mix.inputs[6])
        mix.inputs[7].default_value = (*tint, 1)
        nt.links.new(mix.outputs[2], b.inputs["Base Color"])
        add = nt.nodes.new("ShaderNodeMath")
        add.use_clamp = True
        nt.links.new(img("rough", True).outputs[0], add.inputs[0])
        add.inputs[1].default_value = rough_add
        nt.links.new(add.outputs[0], b.inputs["Roughness"])
        nor = nt.nodes.new("ShaderNodeNormalMap")
        nor.inputs["Strength"].default_value = 0.6
        nt.links.new(img("nor", True).outputs[0], nor.inputs["Color"])
        nt.links.new(nor.outputs[0], b.inputs["Normal"])
        b.inputs["Specular IOR Level"].default_value = spec
        return m

    # ---- 도형 ---------------------------------------------------------------
    def quad(self, name, pts, mat):
        me = bpy.data.meshes.new(name)
        me.from_pydata([Vector(p) for p in pts], [], [(0, 1, 2, 3)])
        uv = me.uv_layers.new(name="UVMap")
        a, b, d = Vector(pts[0]), Vector(pts[1]), Vector(pts[3])
        for i, (u, v) in enumerate(((0, 0), ((b - a).length, 0), ((b - a).length, (d - a).length), (0, (d - a).length))):
            uv.data[i].uv = (u, v)
        ob = bpy.data.objects.new(name, me)
        ob.data.materials.append(mat)
        self.scene.collection.objects.link(ob)
        return ob

    def block(self, name, center, size, mat, bevel=0.0):
        bpy.ops.mesh.primitive_cube_add(size=1, location=center)
        ob = bpy.context.object
        ob.name, ob.scale = name, size
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        if bevel:
            mod = ob.modifiers.new("b", "BEVEL")
            mod.width, mod.segments = bevel, 2
        ob.data.materials.append(mat)
        return ob

    def text(self, body, loc, size, mat, rot=(math.pi / 2, 0, 0)):
        cu = bpy.data.curves.new("text", "FONT")
        cu.body, cu.font, cu.size, cu.extrude = body, self.font, size, 0.001
        cu.align_x, cu.align_y = "CENTER", "CENTER"
        ob = bpy.data.objects.new("text", cu)
        ob.location, ob.rotation_euler = loc, rot
        cu.materials.append(mat)
        self.scene.collection.objects.link(ob)
        return ob

    def prop(self, asset: str, loc=(0, 0, 0), rot=0.0, scale=1.0, only: str | None = None, drop: str | None = None, tilt=(0, 0)):
        """Poly Haven 모델 하나를 놓는다. 돌려주는 빈 물체를 움직이면 전체가 따라온다. 바닥 중심이 기준점이다."""
        key = f"{asset}/{only}/{drop}"
        if key not in self._protos:
            before = set(bpy.data.objects)
            bpy.ops.import_scene.gltf(filepath=str(self.assets / "ph" / asset / f"{asset}.gltf"))
            new = [o for o in bpy.data.objects if o not in before]
            bpy.context.view_layer.update()
            keep = [o for o in new if o.type == "MESH" and (not only or only in o.name) and not (drop and drop in o.name)]
            pts = [o.matrix_world @ Vector(c) for o in keep for c in o.bound_box]
            lo, hi = (Vector([f(p[i] for p in pts) for i in range(3)]) for f in (min, max))
            base = Matrix.Translation(-Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z)))
            self._protos[key] = [(o.data, base @ o.matrix_world.copy()) for o in keep]
            for o in new:
                bpy.data.objects.remove(o)
        root = bpy.data.objects.new(asset, None)
        self.scene.collection.objects.link(root)
        root.location, root.rotation_euler, root.scale = loc, Euler((*tilt, rot)), (scale,) * 3 if isinstance(scale, (int, float)) else scale
        for mesh, mw in self._protos[key]:
            o = bpy.data.objects.new(asset + "_m", mesh)
            o.parent, o.matrix_local = root, mw
            self.scene.collection.objects.link(o)
        return root

    def trolley(self):
        """평판 대차. 손잡이가 +y 쪽에 있다."""
        deck, edge, steel, rubber = (
            self.paint("deck", (0.035, 0.09, 0.22), 0.55), self.paint("deckedge", (0.02, 0.02, 0.02), 0.7),
            self.paint("tubesteel", (0.62, 0.63, 0.65), 0.3, 0.9), self.paint("rubber", (0.03, 0.03, 0.03), 0.8),
        )
        parts = [self.block("deck", (0, 0, 0.17), (0.60, 0.90, 0.035), deck, 0.012), self.block("rim", (0, 0, 0.165), (0.63, 0.93, 0.022), edge, 0.008)]
        curve = bpy.data.curves.new("handle", "CURVE")
        curve.dimensions, curve.bevel_depth, curve.bevel_resolution = "3D", 0.016, 4
        pts = [(-0.25, 0.41, 0.17), (-0.25, 0.42, 0.86), (-0.23, 0.42, 0.93), (-0.17, 0.42, 0.96), (0.17, 0.42, 0.96), (0.23, 0.42, 0.93), (0.25, 0.42, 0.86), (0.25, 0.41, 0.17)]
        sp = curve.splines.new("POLY")
        sp.points.add(len(pts) - 1)
        for p, q in zip(sp.points, pts):
            p.co = (*q, 1)
        curve.materials.append(steel)
        tmp = bpy.data.objects.new("handle", curve)
        self.scene.collection.objects.link(tmp)
        bpy.context.view_layer.update()
        handle = bpy.data.objects.new("handle", bpy.data.meshes.new_from_object(tmp.evaluated_get(bpy.context.evaluated_depsgraph_get())))
        self.scene.collection.objects.link(handle)
        bpy.data.objects.remove(tmp)
        parts += [handle, self.block("cross", (0, 0.42, 0.50), (0.48, 0.02, 0.02), steel, 0.006)]
        for x in (-0.22, 0.22):
            for y in (-0.34, 0.34):
                bpy.ops.mesh.primitive_cylinder_add(radius=0.062, depth=0.032, location=(x, y, 0.062), rotation=(0, math.pi / 2, 0))
                bpy.context.object.data.materials.append(rubber)
                parts.append(bpy.context.object)
                parts.append(self.block("fork", (x, y, 0.115), (0.05, 0.07, 0.075), steel, 0.004))
        root = bpy.data.objects.new("trolley", None)
        self.scene.collection.objects.link(root)
        for p in parts:
            p.parent = root
        return root

    # ---- 세트 ---------------------------------------------------------------
    def _room(self):
        floor = self.surface("floor", "concrete_floor_worn_001", 3.0, (0.80, 0.86, 0.82), -0.12)
        wall = self.surface("wall", "painted_plaster_wall", 2.5, (0.93, 0.94, 0.92))
        band = self.surface("band", "painted_plaster_wall", 2.5, (0.34, 0.46, 0.43))
        ceil = self.surface("ceil", "corrugated_iron_02", 2.0, (0.75, 0.77, 0.80))
        self.quad("floor", [(0, 0, 0), (W, 0, 0), (W, D, 0), (0, D, 0)], floor)
        self.quad("ceiling", [(0, D, H), (W, D, H), (W, 0, H), (0, 0, H)], ceil)
        corners = [((0, D), (W, D)), ((W, D), (W, 0)), ((W, 0), (0, 0)), ((0, 0), (0, D))]
        for i, (a, b) in enumerate(corners):
            self.quad(f"band{i}", [(*a, 0), (*b, 0), (*b, 1.15), (*a, 1.15)], band)
            self.quad(f"wall{i}", [(*a, 1.15), (*b, 1.15), (*b, H), (*a, H)], wall)
        steel = self.paint("steelcol", (0.16, 0.2, 0.26), 0.5, 0.2)
        base = self.paint("baseboard", (0.07, 0.07, 0.07), 0.7)
        for x in (0.15, 5.6, W - 0.15):
            for y in (0.12, D - 0.12):
                self.block("col", (x, y, H / 2), (0.24, 0.2, H), steel, 0.01)
        for y in (0.012, D - 0.012):
            self.block("bb", (W / 2, y, 0.05), (W, 0.02, 0.1), base)
        for x in (0.012, W - 0.012):
            self.block("bb", (x, D / 2, 0.05), (0.02, D, 0.1), base)
        for y in (2.2, 4.5, 6.8):
            self.block("beam", (W / 2, y, H - 0.14), (W, 0.16, 0.26), steel, 0.01)

    def _lights(self):
        level = {"day": 1.0, "evening": 0.8, "night": 0.30}[self.light]
        tube = self.paint("tube", (1.0, 0.97, 0.92), emit=9 * level)
        case = self.paint("lampcase", (0.8, 0.8, 0.8), 0.4)
        self.lamps = []
        for x in (2.2, 6.0, 9.8):
            for y in (1.6, 4.4, 7.2):
                self.block("lamp", (x, y, H - 0.34), (1.25, 0.2, 0.06), case)
                self.block("tube", (x, y, H - 0.385), (1.2, 0.05, 0.03), tube)
                la = bpy.data.lights.new("area", "AREA")
                la.shape, la.size, la.size_y, la.energy = "RECTANGLE", 1.2, 0.16, 62 * level
                la.color = (1.0, 0.96, 0.89) if self.light != "night" else (0.93, 0.97, 1.0)
                o = bpy.data.objects.new("area", la)
                o.location = (x, y, H - 0.42)
                self.scene.collection.objects.link(o)
                self.lamps.append(la)
        self.tube = tube
        w = bpy.data.worlds.new("w")
        self.scene.world = w
        w.use_nodes = True
        w.node_tree.nodes["Background"].inputs[1].default_value = 0.0
        if self.light == "day":  # 높은 창으로 들어오는 낮 햇빛
            glass = self.paint("window", (0.85, 0.93, 1.0), emit=5)
            frame = self.paint("winframe", (0.55, 0.57, 0.6), 0.4, 0.6)
            for x in (1.6, 4.0, 7.4, 9.8):
                self.block("win", (x, 0.02, 3.2), (1.5, 0.02, 0.7), glass)
                for dx in (-0.77, 0, 0.77):
                    self.block("wf", (x + dx, 0.04, 3.2), (0.05, 0.05, 0.76), frame)
                for dz in (-0.37, 0.37):
                    self.block("wf", (x, 0.04, 3.2 + dz), (1.58, 0.05, 0.05), frame)
                la = bpy.data.lights.new("sky", "AREA")
                la.shape, la.size, la.size_y, la.energy, la.color = "RECTANGLE", 1.5, 0.7, 55, (0.82, 0.91, 1.0)
                o = bpy.data.objects.new("sky", la)
                o.location, o.rotation_euler = (x, 0.1, 3.2), (math.radians(65), 0, 0)
                self.scene.collection.objects.link(o)

    def set_power(self, factor: float) -> None:
        """조명을 줄이거나 끈다 (정전 장면)."""
        for la in self.lamps:
            la.energy = la.energy_base * factor if hasattr(la, "energy_base") else la.energy * factor

    def _line_material(self, name, color):
        """벗겨지고 때 탄 바닥 페인트."""
        m = self.paint(name, color, 0.55)
        nt = m.node_tree
        b, out = nt.nodes["Principled BSDF"], nt.nodes["Material Output"]
        co, noise, ramp = nt.nodes.new("ShaderNodeTexCoord"), nt.nodes.new("ShaderNodeTexNoise"), nt.nodes.new("ShaderNodeValToRGB")
        noise.inputs["Scale"].default_value, noise.inputs["Detail"].default_value, noise.inputs["Roughness"].default_value = 9, 9, 0.72
        ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[1].position = 0.36, 0.46
        tr, mix = nt.nodes.new("ShaderNodeBsdfTransparent"), nt.nodes.new("ShaderNodeMixShader")
        nt.links.new(co.outputs["Object"], noise.inputs["Vector"])
        nt.links.new(noise.outputs[0], ramp.inputs[0])
        nt.links.new(ramp.outputs[0], mix.inputs[0])
        nt.links.new(tr.outputs[0], mix.inputs[1])
        nt.links.new(b.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out.inputs["Surface"])
        return m

    def _outline(self, name, mat, width=0.08):
        p = ZONES[name]
        x0, x1 = min(a for a, _ in p), max(a for a, _ in p)
        y0, y1 = min(b for _, b in p), max(b for _, b in p)
        z = 0.002
        for a in ((x0, y0, x1, y0 + width), (x0, y1 - width, x1, y1), (x0, y0, x0 + width, y1), (x1 - width, y0, x1, y1)):
            self.quad("line", [(a[0], a[1], z), (a[2], a[1], z), (a[2], a[3], z), (a[0], a[3], z)], mat)
            z += 0.0004
        return x0, y0, x1, y1

    def _markings(self):
        yellow = self._line_material("yellow", (0.80, 0.52, 0.03))
        red = self._line_material("red", (0.55, 0.03, 0.03))
        x0, y0, x1, y1 = self._outline("exit", red, 0.09)
        z, step = 0.0015, 0.42  # 금지 구역의 빗금
        s = x0 + y0 - y1 + y0
        c = x0 - (y1 - y0) + step
        while c < x1:
            band = []
            for off in (0, 0.10):
                a, b = max(x0, c + off), min(x1, c + off + (y1 - y0))
                band.append(((a, y0 + a - c - off), (b, y0 + b - c - off)))
            (a0, b0), (a1, b1) = band
            if b0[0] > a0[0] and b1[0] > a1[0]:
                self.quad("hatch", [(*a0, z), (*a1, z), (*b1, z), (*b0, z)], red)
            c += step
        for n in ("jerrycan", "cart", "boxes"):
            self._outline(n, yellow)
        self._outline("extinguisher", red, 0.07)
        # 통로 선
        for y in (3.2, 6.35):
            self.quad("aisle", [(0.3, y, 0.001), (W - 0.3, y, 0.001), (W - 0.3, y + 0.09, 0.001), (0.3, y + 0.09, 0.001)], yellow)

    def sign(self, body, loc, size, bg, fg, toward: str, emit=0.0, h=0.18):
        """벽 표지. toward는 표지가 바라보는 쪽(-y 또는 +y)."""
        s = -1 if toward == "-y" else 1
        w = size * len(body) * 1.02 + 0.10
        self.block("sign", loc, (w, 0.02, h), self.paint(f"s{bg}{emit}", bg, 0.45, emit=emit), 0.004)
        self.text(body, (loc[0], loc[1] + s * 0.013, loc[2]), size, self.paint(f"t{fg}{emit}", fg, 0.5, emit=emit), (math.pi / 2, 0, 0 if s < 0 else math.pi))

    def _dressing(self):
        white, green, redc, yel, blk = (0.9, 0.9, 0.9), (0.0, 0.32, 0.12), (0.6, 0.02, 0.02), (0.85, 0.6, 0.02), (0.02, 0.02, 0.02)
        # 비상구: 양개 철문
        door, frame, bar = self.paint("door", (0.42, 0.47, 0.50), 0.42, 0.1), self.paint("doorframe", (0.15, 0.17, 0.19), 0.45, 0.2), self.paint("bar", (0.55, 0.05, 0.04), 0.35)
        self.block("frame", (2.65, D - 0.03, 1.09), (2.0, 0.08, 2.18), frame, 0.006)
        for x in (2.19, 3.11):
            self.block("leaf", (x, D - 0.07, 1.05), (0.90, 0.05, 2.08), door, 0.006)
            self.block("bar", (x, D - 0.13, 1.02), (0.72, 0.05, 0.06), bar, 0.01)
            self.block("vision", (x, D - 0.098, 1.55), (0.16, 0.01, 0.42), self.paint("glassdark", (0.03, 0.05, 0.06), 0.08))
        self.sign("비상구", (2.65, D - 0.06, 2.42), 0.17, green, (0.95, 1, 0.95), "-y", emit=0.7, h=0.27)
        self.sign("적치금지", (0.75, D - 0.02, 1.62), 0.15, yel, blk, "-y", h=0.26)
        # 소화기·말통 자리
        self.sign("소화기", (7.45, D - 0.02, 1.55), 0.15, redc, white, "-y", h=0.25)
        self.sign("말통 보관 3개", (9.95, D - 0.02, 1.55), 0.12, yel, blk, "-y", h=0.24)
        tray = self.paint("tray", (0.55, 0.40, 0.03), 0.6)
        # 지정석 표지 (남쪽 벽)
        self.sign("대차 보관", (2.7, 0.02, 1.62), 0.14, (0.03, 0.12, 0.38), white, "+y", h=0.25)
        self.sign("자재 정위치", (5.0, 0.02, 1.62), 0.13, (0.03, 0.12, 0.38), white, "+y", h=0.25)
        # 붙박이 배경
        self.prop("power_box_01", (4.75, D - 0.2, 1.35), 0, 1.5)
        for x in (4.62, 4.88):
            self.block("conduit", (x, D - 0.05, 3.0), (0.035, 0.035, 2.4), self.paint("conduit", (0.6, 0.6, 0.6), 0.35, 0.8))
        self.block("duct", (W / 2, D - 0.45, H - 0.62), (W - 0.4, 0.45, 0.36), self.paint("ductm", (0.58, 0.6, 0.62), 0.35, 0.75), 0.01)
        self.prop("rollershutter_door", (0.16, 4.7, 0), math.pi / 2, (1.0, 1.0, 1.15), drop="graffiti")
        self._shelf((0.45, 1.05), math.pi / 2, 3)
        self._shelf((8.1, 0.42), 0, 5)
        self._shelf((9.25, 0.42), 0, 7)
        self._shelf((10.4, 0.42), 0, 11)
        self.prop("barrel_03", (11.45, 8.3, 0), 0.4)
        self.prop("barrel_03", (11.4, 7.55, 0), 1.9)
        self.prop("ladder_sectioned_01", (4.25, D - 0.14, 0), 0, 1.0, tilt=(-0.05, 0))
        self.prop("tool_cart", (11.3, 4.2, 0), math.pi / 2)
        self.prop("wooden_crate_02", (0.62, 6.75, 0), 0.05)
        self.prop("wooden_crate_01", (0.62, 6.8, 0.46), 1.5)

    def _shelf(self, at, rot, seed):
        """철제 선반 하나에 상자와 통을 채운다."""
        r = random.Random(seed)
        root = self.prop("steel_frame_shelves_03", (*at, 0), rot, only="shelves_03", drop="drawer")
        self.shelf_size = root
        c, s = math.cos(rot), math.sin(rot)
        for z in (0.12, 0.72, 1.32, 1.92):
            x = -0.32
            while x < 0.36:
                kind, w, sc = r.choice([("cardboard_box_01", 0.36, r.uniform(0.75, 0.95)), ("plastic_crate_01", 0.32, 1.0), ("cardboard_box_01", 0.33, 0.8), ("industrial_pastic_container", 0.5, 0.75)])
                if r.random() < 0.85:
                    self.prop(kind, (at[0] + c * x, at[1] + s * x, z), rot + r.uniform(-0.08, 0.08), sc)
                x += w

    # ---- 카메라 -------------------------------------------------------------
    def _camera_objects(self):
        self.cams = {}
        for name, (loc, look, fov) in CAMERAS.items():
            cd = bpy.data.cameras.new(name)
            cd.angle = math.radians(fov)
            o = bpy.data.objects.new(name, cd)
            o.location = loc
            o.rotation_euler = (Vector(look) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
            self.scene.collection.objects.link(o)
            self.cams[name] = o

    def setup_render(self, camera: str, width: int, height: int, threads: int = 0):
        s = self.scene
        s.camera = self.cams[camera]
        s.render.engine = "CYCLES"
        c = s.cycles
        import os
        c.device = "GPU" if os.environ.get("RENDER_GPU") else "CPU"
        if c.device == "GPU":
            prefs = bpy.context.preferences.addons["cycles"].preferences
            prefs.compute_device_type = "CUDA"
            prefs.get_devices()
            for d in prefs.devices:
                d.use = d.type == "CUDA"
        c.use_denoising, c.denoiser = True, "OPENIMAGEDENOISE"
        c.max_bounces, c.diffuse_bounces, c.glossy_bounces, c.transparent_max_bounces = 4, 2, 2, 4
        c.caustics_reflective = c.caustics_refractive = False
        c.sample_clamp_indirect, c.use_adaptive_sampling, c.adaptive_threshold = 4, True, 0.03
        s.render.resolution_x, s.render.resolution_y, s.render.resolution_percentage = width, height, 100
        s.render.use_persistent_data = True
        s.render.image_settings.file_format = "PNG"
        s.view_settings.view_transform = "AgX"
        s.view_settings.look = "AgX - Medium High Contrast"
        s.view_settings.exposure = {"day": 0.35, "evening": 0.45, "night": 1.0}[self.light]
        if threads:
            s.render.threads_mode, s.render.threads = "FIXED", threads

    def pixel(self, p, z=0.0) -> tuple[float, float]:
        r = self.scene.render
        v = world_to_camera_view(self.scene, self.scene.camera, Vector((p[0], p[1], z)) if len(p) == 2 else Vector(p))
        return v.x * r.resolution_x, (1 - v.y) * r.resolution_y
