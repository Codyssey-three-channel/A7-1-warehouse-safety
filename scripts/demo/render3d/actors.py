"""작업자와 물건의 움직임. 시각 t를 주면 그 순간의 자세를 계산한다. 키프레임을 쓰지 않아 어느 순간이든 바로 그릴 수 있다."""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field
from pathlib import Path

import bpy
from mathutils import Matrix, Quaternion, Vector

FPS = 30  # 동작 자료의 속도
ANIM = "rb/Assets/Animations"
CLIPS = {
    "walk": "all_animations_max_motextr_xy/m_walk_neutral_01.max.fbx",
    "idle": "all_animations_max_motextr_static/m_idle_neutral_01.max.fbx",
    "look": "all_animations_max_motextr_static/m_idle_look_around_01.max.fbx",
    "crouch_in": "all_animations_max_motextr_xy/m_crouch_in.max.fbx",
    "crouch_out": "all_animations_max_motextr_xy/m_crouch_out.max.fbx",
}
BLEND = 0.35  # 동작이 바뀔 때 섞는 시간(초)


@dataclass
class Clip:
    quats: list  # [프레임][뼈]
    locs: list  # 골반의 위치
    root_q: list
    stride: float = 0.0  # 한 바퀴에 나아가는 거리

    def at(self, sec: float, loop: bool):
        n = len(self.quats)
        f = sec * FPS
        if loop:
            f %= n - 1
        return min(n - 1, max(0, int(round(f))))


def rest_rotation(bone) -> Quaternion:
    """뼈의 기본 자세를 부모 기준 회전으로."""
    m = bone.matrix_local if bone.parent is None else bone.parent.matrix_local.inverted() @ bone.matrix_local
    return m.to_quaternion()


def load_clips(assets: Path) -> tuple[list[str], dict[str, Clip]]:
    """동작 자료를 읽는다. 뼈의 회전은 기본 자세까지 합친 부모 기준 값이라 기본 자세가 다른 모델에도 쓸 수 있다."""
    clips, names = {}, []
    for key, rel in CLIPS.items():
        before = set(bpy.data.objects)
        bpy.ops.import_scene.fbx(filepath=str(assets / ANIM / rel))
        new = [o for o in bpy.data.objects if o not in before]
        arm = next(o for o in new if o.type == "ARMATURE")
        f0, f1 = (int(v) for v in arm.animation_data.action.frame_range)
        names = names or [b.name for b in arm.pose.bones]
        rest = [rest_rotation(arm.data.bones[n]) for n in names]
        q, loc, rq = [], [], []
        for f in range(f0, f1 + 1):
            bpy.context.scene.frame_set(f)
            q.append([a @ arm.pose.bones[n].matrix_basis.to_quaternion() for a, n in zip(rest, names)])
            loc.append(arm.matrix_world.translation.copy())
            rq.append(arm.matrix_world.to_quaternion())
        c = Clip(q, loc, rq)
        if key == "walk":
            c.stride = -(loc[-1].y - loc[0].y)
            for i, v in enumerate(loc):
                v.y += c.stride * i / (len(loc) - 1)
        clips[key] = c
        for o in new:
            bpy.data.objects.remove(o)
    return names, clips


@dataclass
class Seg:
    t0: float
    t1: float
    clip: str
    path: list  # [(x, y)]
    head: tuple[float, float]  # 시작과 끝 방향
    rate: float = 1.0
    speed: float = 0.0

    def pose(self, t):
        u = min(1.0, max(0.0, (t - self.t0) / max(1e-6, self.t1 - self.t0)))
        if len(self.path) == 1:
            a, b = self.head
            d = (b - a + math.pi) % (2 * math.pi) - math.pi
            u = u * u * (3 - 2 * u)
            return self.path[0], a + d * u
        dist = u * self.lengths[-1]
        i = min(len(self.path) - 2, max(0, bisect.bisect_right(self.lengths, dist) - 1))
        (x0, y0), (x1, y1) = self.path[i], self.path[i + 1]
        k = (dist - self.lengths[i]) / max(1e-9, self.lengths[i + 1] - self.lengths[i])
        return (x0 + (x1 - x0) * k, y0 + (y1 - y0) * k), self._heading(dist)

    def _heading(self, dist):
        """앞뒤 0.25m의 진행 방향을 본다. 모퉁이에서 몸이 부드럽게 돈다."""
        def pt(d):
            d = min(self.lengths[-1], max(0.0, d))
            i = min(len(self.path) - 2, max(0, bisect.bisect_right(self.lengths, d) - 1))
            k = (d - self.lengths[i]) / max(1e-9, self.lengths[i + 1] - self.lengths[i])
            a, b = self.path[i], self.path[i + 1]
            return a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k

        a, b = pt(dist - 0.25), pt(dist + 0.25)
        return face(b[0] - a[0], b[1] - a[1])

    def __post_init__(self):
        self.lengths = [0.0]
        for a, b in zip(self.path, self.path[1:]):
            self.lengths.append(self.lengths[-1] + math.dist(a, b))


def face(dx, dy) -> float:
    """(dx, dy) 쪽을 보는 방향. 모델은 -y를 보고 서 있다."""
    return math.atan2(dy, dx) + math.pi / 2


def smooth(path, rounds=3):
    """모서리를 둥글게 깎는다. 양 끝은 그대로 둔다."""
    for _ in range(rounds):
        if len(path) < 3:
            return path
        out = [path[0]]
        for a, b in zip(path, path[1:]):
            out += [(a[0] * 0.75 + b[0] * 0.25, a[1] * 0.75 + b[1] * 0.25), (a[0] * 0.25 + b[0] * 0.75, a[1] * 0.25 + b[1] * 0.75)]
        path = out + [path[-1]]
    return path


@dataclass
class Prop:
    """물건 하나. 놓인 자리, 들린 때, 손수레에 실린 때를 시간순으로 기억한다."""

    root: bpy.types.Object
    size: tuple[float, float, float]
    marks: list = field(default_factory=list)  # (시각, 종류, 자료)
    grip: str = "sides"  # sides: 양옆을 든다. handle: 위 손잡이를 든다

    def put(self, t, x, y, z=0.0, rot=0.0):
        self.marks.append((t, "rest", (x, y, z, rot)))
        return self

    def hide(self, t):
        self.marks.append((t, "gone", None))
        return self

    def mark(self, t):
        cur = None
        for m in self.marks:
            if m[0] <= t:
                cur = m
        return cur


class Worker:
    REACH = 0.44  # 몸 중심에서 든 물건 중심까지

    def __init__(self, stage, assets: Path, avatar: str, names, clips, start, heading=0.0, t=0.0):
        self.names, self.clips = names, clips
        before = set(bpy.data.objects)
        folder = assets / "rb/Assets/Avatars/Professions" / avatar
        bpy.ops.import_scene.fbx(filepath=str(folder / "Export" / f"{avatar}.fbx"), use_anim=False)
        new = [o for o in bpy.data.objects if o not in before]
        self.arm = next(o for o in new if o.type == "ARMATURE")
        for o in new:
            if o.type == "EMPTY":
                o.hide_render = True
            for slot in o.material_slots:
                self._material(slot.material, folder / "Textures")
        self.scale = self.arm.matrix_world.to_scale()
        self.bones = [self.arm.pose.bones[n] if n in self.arm.pose.bones else None for n in names]
        self.unrest = [rest_rotation(b.bone).inverted() if b else None for b in self.bones]
        for b in self.bones:
            if b:
                b.rotation_mode = "QUATERNION"
        self.pos, self.head, self.t = start, heading, t
        self.segs: list[Seg] = []
        self.holds: list = []  # (t0, t1, 물건, 방식)
        self.born, self.gone = t, 1e9

    def _material(self, m, folder):
        kind = m.name.split(".")[0]
        color = folder / f"{kind}_color.tga"
        if not color.is_file():
            return
        m.use_nodes = True
        nt = m.node_tree
        nt.nodes.clear()
        out, b, tex = nt.nodes.new("ShaderNodeOutputMaterial"), nt.nodes.new("ShaderNodeBsdfPrincipled"), nt.nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(str(color), check_existing=True)
        nt.links.new(tex.outputs[0], b.inputs["Base Color"])
        nt.links.new(b.outputs[0], out.inputs[0])
        b.inputs["Roughness"].default_value = 0.35 if "helmet" in kind else 0.78
        b.inputs["Specular IOR Level"].default_value = 0.3
        if "opacity" in kind:
            nt.links.new(tex.outputs[1], b.inputs["Alpha"])
        nor = folder / f"{kind}_normal.tga"
        if nor.is_file():
            n, nm = nt.nodes.new("ShaderNodeTexImage"), nt.nodes.new("ShaderNodeNormalMap")
            n.image = bpy.data.images.load(str(nor), check_existing=True)
            n.image.colorspace_settings.name = "Non-Color"
            nt.links.new(n.outputs[0], nm.inputs["Color"])
            nt.links.new(nm.outputs[0], b.inputs["Normal"])

    # ---- 할 일 적기 -----------------------------------------------------------
    def _add(self, dur, clip, path, head, rate=1.0, speed=0.0):
        s = Seg(self.t, self.t + dur, clip, path, head, rate, speed)
        self.segs.append(s)
        self.t += dur
        self.pos, self.head = s.pose(self.t)
        return self

    def turn(self, heading):
        d = abs((heading - self.head + math.pi) % (2 * math.pi) - math.pi)
        return self if d < 0.05 else self._add(max(0.35, d / 2.6), "idle", [self.pos], (self.head, heading))

    def walk(self, *points, speed=1.15):
        path = smooth([self.pos, *points])
        first = path[1]
        self.turn(face(first[0] - self.pos[0], first[1] - self.pos[1]))
        seg = Seg(0, 1, "walk", path, (0, 0))
        stride = self.clips["walk"].stride
        cycle = (len(self.clips["walk"].quats) - 1) / FPS
        return self._add(seg.lengths[-1] / speed, "walk", path, (0, 0), rate=speed * cycle / stride, speed=speed)

    def look_at(self, x, y):
        return self.turn(face(x - self.pos[0], y - self.pos[1]))

    def wait(self, sec, clip="idle"):
        return self._add(sec, clip, [self.pos], (self.head, self.head))

    def _squat(self, down: bool):
        n = len(self.clips["crouch_in"].quats) / FPS / 1.9
        return self._add(n, "crouch_in" if down else "crouch_out", [self.pos], (self.head, self.head), rate=1.9)

    def _in_front(self, reach=None):
        r = reach or self.REACH
        a = self.head - math.pi / 2
        return self.pos[0] + r * math.cos(a), self.pos[1] + r * math.sin(a)

    def pick(self, prop: Prop, z=0.0):
        """앞에 있는 물건을 든다. 바닥이면 쪼그려 앉는다."""
        t0 = self.t
        self._squat(True) if z < 0.6 else self.wait(0.7)
        self.holds.append([self.t, None, prop, "carry", z, t0])
        self._squat(False) if z < 0.6 else self.wait(0.6)
        prop.marks.append((self.holds[-1][0], "held", (self, self.holds[-1], self.t)))
        return self

    def place(self, z=0.0, rot=None):
        """든 물건을 앞에 내려놓는다."""
        h = next(h for h in self.holds if h[1] is None)
        t0 = self.t
        self._squat(True) if z < 0.6 else self.wait(0.8)
        x, y = self._in_front()
        h[1] = self.t
        h += [t0, z]
        h[2].put(self.t, x, y, z, self.head if rot is None else rot)
        return self._squat(False) if z < 0.6 else self.wait(0.6)

    def grab_cart(self, prop: Prop):
        self.wait(0.5)
        self.holds.append([self.t, None, prop, "push", 0.0, self.t - 0.5])
        prop.marks.append((self.t, "held", (self, self.holds[-1], self.t)))
        return self

    def leave_cart(self):
        h = next(h for h in self.holds if h[1] is None)
        x, y = self._in_front(CART_REACH)
        h[1] = self.t
        h[2].put(self.t, x, y, 0.0, self.head)
        return self.wait(0.5)

    def exit(self):
        self.gone = self.t
        return self

    # ---- 그 순간의 자세 --------------------------------------------------------
    def _seg_index(self, t):
        i = bisect.bisect_right([s.t0 for s in self.segs], t) - 1
        return max(0, min(len(self.segs) - 1, i))

    def _frame(self, s: Seg, t):
        c = self.clips[s.clip]
        return c, c.at((t - s.t0) * s.rate, s.clip not in ("crouch_in", "crouch_out"))

    def visible(self, t):
        return self.born <= t < self.gone

    def place_at(self, t):
        s = self.segs[self._seg_index(t)]
        return s.pose(t)

    def carry_height(self, h, t) -> float:
        """든 물건 바닥의 높이. 들 때 올라오고 놓을 때 내려간다."""
        top = 0.86 if h[2].grip == "sides" else 0.92 - h[2].size[2]
        up_end = h[0] + 1.6 if h[4] < 0.6 else h[0] + 0.5
        k = min(1.0, max(0.0, (t - h[0]) / (up_end - h[0])))
        z = h[4] + (top - h[4]) * k * k * (3 - 2 * k)
        if len(h) > 6 and t > h[6]:
            k = min(1.0, (t - h[6]) / max(1e-6, h[1] - h[6]))
            z = top + (h[7] - top) * k * k * (3 - 2 * k)
        return z

    def apply(self, t):
        vis = self.visible(t)
        for o in self.arm.children_recursive:
            if o.type == "MESH":
                o.hide_render = not vis
        if not vis:
            return
        i = self._seg_index(t)
        s = self.segs[i]
        (x, y), head = s.pose(t)
        c, f = self._frame(s, t)
        quats, loc, rq = c.quats[f], c.locs[f], c.root_q[f]
        if i and t - s.t0 < BLEND and self.segs[i - 1].clip != s.clip:
            p = self.segs[i - 1]
            pc, pf = self._frame(p, t if p.clip in ("walk", "idle", "look") else p.t1)
            k = (t - s.t0) / BLEND
            k = k * k * (3 - 2 * k)
            quats = [a.slerp(b, k) for a, b in zip(pc.quats[pf], quats)]
            loc, rq = pc.locs[pf].lerp(loc, k), pc.root_q[pf].slerp(rq, k)
        base = Matrix.Translation((x, y, 0)) @ Matrix.Rotation(head, 4, "Z")
        self.arm.matrix_world = base @ Matrix.LocRotScale(loc, rq, self.scale)
        for b, u, q in zip(self.bones, self.unrest, quats):
            if b:
                b.rotation_quaternion = u @ q
        self._reach(t, base)

    def _reach(self, t, base):
        """두 손을 물건에 갖다 댄다. 앞뒤 동작과 부드럽게 섞는다."""
        for h in self.holds:
            end = h[1] if h[1] is not None else 1e9
            lead = 0.7
            if not (h[0] - lead <= t <= end + 0.5):
                continue
            k = min(1.0, max(0.0, (t - h[0] + lead) / lead), max(0.0, (end + 0.5 - t) / 0.5))
            tt = min(max(t, h[0]), end)
            if h[3] == "push":
                spots = [(0.17, -0.38, 0.98), (-0.17, -0.38, 0.98)]
            else:
                w, d, tall = h[2].size
                z = self.carry_height(h, tt)
                if h[2].grip == "handle":
                    spots = [(0.05, -self.REACH + 0.03, tall + 0.04 + z), (-0.05, -self.REACH + 0.03, tall + 0.04 + z)]
                else:
                    spots = [(w / 2 + 0.03, -self.REACH + 0.10, 0.10 + z), (-w / 2 - 0.03, -self.REACH + 0.10, 0.10 + z)]
            k = k * k * (3 - 2 * k)
            bpy.context.view_layer.update()
            for side, sign, p in (("L", 1, spots[0]), ("R", -1, spots[1])):
                self._arm_to(side, base @ Vector(p), base.to_3x3() @ Vector((sign * 0.5, 0.35, -1.0)), k)

    def _arm_to(self, side, target, pole, k):
        """어깨-팔꿈치-손목 삼각형을 풀어 손목을 target에 놓는다. 팔꿈치는 pole 쪽으로 굽는다."""
        world, pb = self.arm.matrix_world, self.arm.pose.bones
        upper, fore, hand = (pb[f"Bip01 {side} {n}"] for n in ("UpperArm", "Forearm", "Hand"))
        s, e, h = (world @ b.head for b in (upper, fore, hand))
        a, b = (e - s).length, (h - e).length
        target = h.lerp(target, k)
        pole = (e - (s + h) / 2).normalized().lerp(pole.normalized(), k)
        line = target - s
        d = min(max(line.length, abs(a - b) + 0.01), (a + b) * 0.995)
        u = line.normalized()
        pole = (pole - u * pole.dot(u)).normalized()
        x = (a * a - b * b + d * d) / (2 * d)
        elbow = s + u * x + pole * math.sqrt(max(0.0, a * a - x * x))
        wrist = s + u * d
        for bone, tip, pivot, goal in ((upper, fore, s, elbow), (fore, hand, elbow, wrist)):
            q = (world @ tip.head - world @ bone.head).rotation_difference(goal - pivot).to_matrix().to_4x4()
            m = world @ bone.matrix
            m.translation = (0, 0, 0)
            m = q @ m
            m.translation = pivot
            bone.matrix = world.inverted() @ m
            bpy.context.view_layer.update()


CART_REACH = 0.80


def apply_prop(p: Prop, t: float) -> None:
    m = p.mark(t)
    gone = m is None or m[1] == "gone"
    for o in p.root.children:
        o.hide_render = gone
    if gone:
        return
    if m[1] == "rest":
        x, y, z, rot = m[2]
    elif m[1] == "on":  # 손수레 위
        cart, (ox, oy, oz, orot) = m[2]
        apply_prop(cart, t)
        bpy.context.view_layer.update()
        p.root.matrix_world = cart.root.matrix_world.copy() @ Matrix.Translation((ox, oy, oz)) @ Matrix.Rotation(orot, 4, "Z")
        return
    else:
        w, h, _ = m[2]
        (wx, wy), head = w.place_at(t)
        reach = CART_REACH if h[3] == "push" else w.REACH
        a = head - math.pi / 2
        x, y, rot = wx + reach * math.cos(a), wy + reach * math.sin(a), head
        z = 0.0 if h[3] == "push" else w.carry_height(h, t)
    p.root.location, p.root.rotation_euler = (x, y, z), (0, 0, rot)
