"""평가 영상 16편의 줄거리. 물건을 놓고 치우는 시각이 곧 정답이 된다."""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from actors import CART_REACH, Prop, Worker, face

A1, A3, DLV = "Construction_Male_01", "Construction_Male_03", "Delivery_Male_01"
BOX, CAN, EXT, CART = "cardboard_box", "jerrycan", "fire_extinguisher", "hand_cart"
CLOCKS = {"day": "10:12:00", "evening": "18:41:00", "night": "22:27:00"}


@dataclass
class Scene:
    key: str
    scenario: str
    title: str
    camera: str
    light: str
    zone: str
    rule: dict
    build: Callable
    expect: str
    seconds: int = 130


class Set:
    """한 편에 나오는 물건과 사람을 모은다."""

    def __init__(self, stage, assets, names, clips):
        self.stage, self.assets, self.names, self.clips = stage, assets, names, clips
        self.props: list[tuple[str, Prop]] = []
        self.workers: list[Worker] = []
        self.events: list[tuple[float, str]] = []
        self.power: list[tuple[float, float]] = [(0, 1.0)]
        self.cover: tuple[float, float] | None = None
        self.day = None  # 하루 시나리오의 시간표 (day_plan.Day). 평가 영상 16편은 비어 있다

    def worker(self, avatar, t, start, heading=0.0):
        w = Worker(self.stage, self.assets, avatar, self.names, self.clips, start, heading, t)
        self.workers.append(w)
        return w

    def _prop(self, kind, asset, size, scale=1.0, grip="sides"):
        p = Prop(self.stage.prop(asset, scale=scale), size, grip=grip)
        self.props.append((kind, p))
        return p

    def box(self, scale=1.05):
        return self._prop(BOX, "cardboard_box_01", (0.38 * scale, 0.52 * scale, 0.35 * scale), scale)

    def can(self):
        return self._prop(CAN, "plastic_jerrycan", (0.32, 0.42, 0.38), 1.25, "handle")

    def ext(self):
        return self._prop(EXT, "korean_fire_extinguisher_01", (0.28, 0.36, 0.62), 1.0, "handle")

    def cart(self):
        p = Prop(self.stage.trolley(), (0.63, 0.93, 0.98))
        self.props.append((CART, p))
        return p

    def say(self, t, what):
        self.events.append((round(t, 1), what))


def beside(x, y, frm, reach=Worker.REACH):
    """(x, y)의 물건을 집으려면 설 자리. frm 쪽에서 다가간다."""
    d = math.dist((x, y), frm)
    return x + (frm[0] - x) * reach / d, y + (frm[1] - y) * reach / d


def bring(s, who, t, prop, start, via, spot, out):
    """물건을 들고 들어와 spot에 놓고 나간다."""
    w = s.worker(who, t, start, face(via[0][0] - start[0], via[0][1] - start[1]))
    hold = [w.t - 5, None, prop, "carry", 0.0, w.t - 5]
    w.holds.append(hold)
    prop.marks.append((t, "held", (w, hold, t)))
    w.walk(*via, beside(*spot, via[-1])).look_at(*spot).place()
    done = hold[1]
    w.wait(0.8, "look").walk(*out).exit()
    return done


def take(s, who, t, prop, start, via, spot, out):
    """들어와 spot의 물건을 들고 나간다."""
    w = s.worker(who, t, start, face(via[0][0] - start[0], via[0][1] - start[1]))
    w.walk(*via, beside(*spot, via[-1])).look_at(*spot).wait(0.8, "look").pick(prop)
    gone = w.holds[-1][0]
    w.walk(*out).exit()
    prop.hide(w.t)
    return gone


def push_in(s, who, t, cart, start, via, spot, out):
    """손수레를 밀고 들어와 spot에 세우고 나간다."""
    w = s.worker(who, t, start, face(via[0][0] - start[0], via[0][1] - start[1]))
    hold = [t - 5, None, cart, "push", 0.0, t - 5]
    w.holds.append(hold)
    cart.marks.append((t, "held", (w, hold, t)))
    w.walk(*via, beside(*spot, via[-1], CART_REACH), speed=0.95).look_at(*spot).leave_cart()
    done = hold[1]
    w.walk(*out).exit()
    return done


def cart_out(s, who, t, cart, start, via, spot, side, out):
    """spot의 손수레를 잡고 나간다. side는 손수레를 잡는 쪽이다."""
    w = s.worker(who, t, start, face(via[0][0] - start[0], via[0][1] - start[1]))
    w.walk(*via, beside(*spot, side, CART_REACH)).look_at(*spot).grab_cart(cart)
    gone = w.t
    w.walk(*out, speed=0.95)
    return w, gone


def load(s, cart, n, t=0.0):
    boxes = []
    for i in range(n):
        b = s.box(0.95)
        x, y, z = ((0.0, -0.22, 0), (0.0, 0.18, 0), (0.0, -0.20, 1))[i]
        b.marks.append((t, "on", (cart, (x, y, 0.19 + 0.325 * z, math.pi / 2 + 0.05 * i))))
        boxes.append(b)
    return boxes


# 화면 밖에서 들어오고 나가는 자리
E_IN, E_VIA, E_OUT = (8.6, 7.0), [(6.4, 6.9), (4.6, 6.6)], [(4.6, 5.9), (6.6, 6.3), (8.8, 7.0)]
T_IN, T_VIA, T_OUT = (4.0, 6.3), [(6.0, 6.4)], [(6.4, 6.5), (3.8, 6.2)]
B_IN, B_VIA, B_OUT = (11.0, 2.7), [(8.3, 2.75)], [(8.0, 2.9), (11.2, 2.6)]
B_LEFT = (0.8, 6.9)


def exit_box(s):
    b = s.box()
    s.say(bring(s, A1, 18, b, E_IN, E_VIA, (2.75, 7.95), E_OUT), "비상구 앞 금지 구역에 상자를 내려놓음")


def exit_cart(s):
    c = s.cart()
    load(s, c, 3)
    done = push_in(s, DLV, 20, c, E_IN, E_VIA, (2.45, 7.75), E_OUT)
    s.say(done, "상자를 실은 손수레를 금지 구역에 세움")


def exit_normal(s):
    b = s.box()
    t = bring(s, A3, 14, b, E_IN, [(7.0, 6.9)], (5.05, 8.2), [(6.4, 6.9), (8.8, 7.0)])
    s.say(t, "상자를 금지 구역 밖(기둥 옆)에 내려놓음")
    w = s.worker(A1, 62, E_IN, face(-1, 0))
    w.walk((6.0, 6.7), (4.2, 6.9), (3.0, 7.6)).look_at(2.65, 8.9).wait(3.5, "look").walk((3.6, 6.8), (6.5, 6.4), (8.8, 7.0)).exit()
    s.say(66, "사람이 금지 구역을 지나감 (알림 대상 아님)")


def hazmat_left(s):
    c = s.can()
    s.say(bring(s, A3, 22, c, E_IN, E_VIA, (3.3, 7.75), E_OUT), "비상구 앞 금지 구역에 말통을 내려놓음")


def hazmat_cleared(s):
    c = s.can()
    s.say(bring(s, A1, 12, c, E_IN, E_VIA, (2.3, 7.7), E_OUT), "비상구 앞 금지 구역에 말통을 내려놓음")
    s.say(take(s, A3, 86, c, E_IN, E_VIA, (2.3, 7.7), E_OUT), "다른 작업자가 말통을 치움")


def _extinguishers(s):
    return [s.ext().put(0, x, 8.62) for x in (7.12, 7.78)]


def _cans(s):
    return [s.can().put(0, x, 8.5, 0, math.pi / 2) for x in (9.45, 9.95, 10.45)]


def ext_both(s):
    a, b = _extinguishers(s)
    _cans(s)
    s.say(take(s, A1, 20, b, T_IN, T_VIA, (7.78, 8.62), T_OUT), "소화기 1개를 가져감 (2개 중 1개 남음)")
    s.say(take(s, DLV, 74, a, T_IN, T_VIA, (7.12, 8.62), T_OUT), "남은 소화기도 가져감 (0개)")


def ext_returned(s):
    a, b = _extinguishers(s)
    _cans(s)
    s.say(take(s, A3, 16, a, T_IN, T_VIA, (7.12, 8.62), T_OUT), "소화기 1개를 가져감 (2개 중 1개 남음)")
    b2 = a
    s.say(bring(s, A3, 84, b2, T_IN, T_VIA, (7.12, 8.62), T_OUT), "소화기를 제자리에 돌려놓음 (2개)")


def cans_empty(s):
    _extinguishers(s)
    c = _cans(s)
    s.say(take(s, A1, 10, c[2], T_IN, [(6.6, 6.5), (9.4, 6.9)], (10.45, 8.5), T_OUT), "말통 1개를 가져감 (3개 중 2개 남음)")
    s.say(take(s, DLV, 42, c[1], T_IN, [(6.6, 6.5), (9.0, 6.9)], (9.95, 8.5), T_OUT), "말통 1개를 더 가져감 (1개)")
    s.say(take(s, A1, 74, c[0], T_IN, [(6.6, 6.5), (8.6, 6.9)], (9.45, 8.5), T_OUT), "마지막 말통을 가져감 (0개)")


def cans_refilled(s):
    _extinguishers(s)
    c = _cans(s)
    s.say(take(s, A3, 18, c[1], T_IN, [(6.6, 6.5), (9.0, 6.9)], (9.95, 8.5), T_OUT), "말통 1개를 가져감 (3개 중 2개 남음)")
    s.say(bring(s, A3, 82, c[1], T_IN, [(6.6, 6.5), (9.0, 6.9)], (9.95, 8.45), T_OUT), "말통을 채워 놓음 (3개)")


def _bay(s, cart=True, boxes=((5.15, 0.75), (5.75, 0.72))):
    c = s.cart().put(0, 2.7, 1.1, 0, 0) if cart else None
    return c, [s.box().put(0, x, y, 0, math.pi / 2 + 0.04) for x, y in boxes]


def box_straddle(s):
    _bay(s)
    b = s.box()
    spot, fixed = (6.05, 1.57), (6.22, 1.14)
    s.say(bring(s, A1, 16, b, B_IN, B_VIA, spot, B_OUT), "상자를 구역선에 걸치게 내려놓음")
    w = s.worker(A3, 84, B_IN, face(-1, 0))
    w.walk(*B_VIA, beside(*spot, (7.4, 2.7))).look_at(*spot).wait(0.8, "look").pick(b)
    w.walk((w.pos[0] - 0.05, w.pos[1] - 0.42), speed=0.5).look_at(*fixed).place()
    s.say(w.holds[-1][1], "상자를 구역 안으로 옮김")
    w.wait(0.6).walk(*B_OUT).exit()


def cart_straddle(s):
    _, _ = _bay(s, cart=False)
    c = s.cart()
    done = push_in(s, DLV, 20, c, B_IN, [(8.3, 2.9), (5.4, 3.0)], (3.14, 1.35), [(4.6, 2.8), (8.0, 2.9), (11.2, 2.6)])
    s.say(done, "손수레를 구역선에 걸치게 세움")


def cart_left_out(s):
    c, _ = _bay(s)
    w, gone = cart_out(s, A1, 18, c, B_IN, [(8.3, 2.9), (4.6, 3.0)], (2.7, 1.1), (3.4, 2.6), [(3.6, 3.4), (4.6, 4.2), (5.0, 3.9)])
    s.say(gone, "손수레를 제자리에서 꺼냄")
    w.leave_cart()
    s.say(w.holds[-1][1], "손수레를 통로에 세워 둠")
    w.walk((6.4, 3.2), (8.4, 2.8), (11.2, 2.6)).exit()


def cart_returned(s):
    c, _ = _bay(s)
    w, gone = cart_out(s, DLV, 14, c, B_IN, [(8.3, 2.9), (4.6, 3.0)], (2.7, 1.1), (3.4, 2.6), [(4.2, 3.4), (7.0, 3.0), (11.4, 2.6)])
    w.exit()
    c.hide(w.t)
    s.say(gone, "손수레를 가지고 나감 (자리가 빔)")
    done = push_in(s, DLV, 86, c, B_IN, [(8.3, 2.9), (4.8, 3.1), (3.4, 2.7)], (2.7, 1.15), [(4.2, 2.9), (8.0, 2.9), (11.2, 2.6)])
    s.say(done, "손수레를 제자리에 돌려놓음")


def box_moved_out(s):
    _, boxes = _bay(s)
    spot, out = (5.75, 0.72), (6.9, 3.15)
    w = s.worker(A3, 20, B_IN, face(-1, 0))
    w.walk(*B_VIA, (6.6, 1.6), beside(*spot, (6.6, 1.6))).look_at(*spot).wait(0.8, "look").pick(boxes[1])
    s.say(w.holds[-1][0], "지정석의 상자를 듦")
    w.walk((6.5, 2.0), beside(*out, (6.4, 2.1))).look_at(*out).place()
    s.say(w.holds[-1][1], "상자를 지정석 밖 통로에 내려놓음")
    w.wait(0.6).walk((7.8, 2.6), (11.2, 2.6)).exit()


def blackout(s):
    _extinguishers(s)
    _cans(s)
    w = s.worker(A1, 10, T_IN, face(1, 0))
    w.walk((6.4, 6.4), (8.4, 7.0)).look_at(8.8, 8.6).wait(4, "look").walk((6.4, 6.5), (3.8, 6.2)).exit()
    s.power += [(38.0, 0.35), (38.25, 0.8), (38.5, 0.15), (38.75, 0.004), (102.0, 0.5), (102.25, 0.1), (102.5, 1.0)]
    s.say(38.7, "조명이 꺼져 화면이 어두워짐")
    s.say(102.5, "조명이 다시 켜짐")


def lens_covered(s):
    b = s.box()
    s.say(bring(s, A1, 12, b, E_IN, [(7.0, 6.9)], (5.05, 8.2), [(6.4, 6.9), (8.8, 7.0)]), "상자를 금지 구역 밖에 내려놓음")
    s.cover = (52.0, 1e9)
    s.say(52, "카메라 앞이 물건으로 가려짐")


KEEP_OUT = {"rule_type": "KEEP_OUT", "target_classes_json": [BOX, CART], "safety_margin_cm": 10}
KEEP_OUT_HAZMAT = {**KEEP_OUT, "target_classes_json": [BOX, CART, CAN]}
SCENES = [
    Scene("uc01-1_exit_box", "UC-01 통로·비상구 막힘", "비상구 앞에 상자를 놓고 감", "exit", "day", "exit", KEEP_OUT, exit_box, "우선 확인 알림"),
    Scene("uc01-2_exit_cart", "UC-01 통로·비상구 막힘", "상자를 실은 손수레를 비상구 앞에 세움", "exit", "evening", "exit", KEEP_OUT, exit_cart, "우선 확인 알림"),
    Scene("uc01-3_exit_normal", "UC-01 통로·비상구 막힘", "정상: 금지 구역 밖에 놓고, 사람만 지나감", "exit", "day", "exit", KEEP_OUT, exit_normal, "알림 없음"),
    Scene("uc03-1_hazmat_left", "UC-03 금지 구역의 위험물", "비상구 앞에 말통을 놓고 감", "exit", "evening", "exit", KEEP_OUT_HAZMAT, hazmat_left, "우선 확인 알림"),
    Scene("uc03-2_hazmat_cleared", "UC-03 금지 구역의 위험물", "말통을 놓았다가 다른 작업자가 치움", "exit", "day", "exit", KEEP_OUT_HAZMAT, hazmat_cleared, "우선 확인 알림 뒤 사후 처리 대기"),
    Scene("uc04-1_ext_both_gone", "UC-04 소화기 부재", "소화기 2개를 차례로 가져감", "tools", "day", "extinguisher", {"rule_type": "ABSENCE_WATCH", "target_classes_json": [EXT], "safety_margin_cm": 0, "expected_qty": 2}, ext_both, "우선 확인 알림"),
    Scene("uc04-2_ext_returned", "UC-04 소화기 부재", "소화기 1개를 가져갔다가 돌려놓음", "tools", "night", "extinguisher", {"rule_type": "ABSENCE_WATCH", "target_classes_json": [EXT], "safety_margin_cm": 0, "expected_qty": 2}, ext_returned, "부족 알림 뒤 정상 복귀"),
    Scene("uc05-1_cans_empty", "UC-05 말통 수량 감소", "말통이 3개에서 0개까지 줄어듦", "tools", "day", "jerrycan", {"rule_type": "ABSENCE_WATCH", "target_classes_json": [CAN], "safety_margin_cm": 0, "expected_qty": 3}, cans_empty, "확인 필요(위험물 부족) 뒤 우선 확인"),
    Scene("uc05-2_cans_refilled", "UC-05 말통 수량 감소", "말통 1개를 가져갔다가 채워 놓음", "tools", "evening", "jerrycan", {"rule_type": "ABSENCE_WATCH", "target_classes_json": [CAN], "safety_margin_cm": 0, "expected_qty": 3}, cans_refilled, "확인 필요(위험물 부족) 뒤 정상 복귀"),
    Scene("uc06-1_box_straddle", "UC-06 경계 걸침", "상자를 선에 걸쳐 놓았다가 안으로 옮김", "bay", "day", "boxes", {"rule_type": "KEEP_IN", "target_classes_json": [BOX], "safety_margin_cm": 0}, box_straddle, "걸침(주의) 뒤 정상 복귀"),
    Scene("uc06-2_cart_straddle", "UC-06 경계 걸침", "손수레를 선에 걸쳐 세움", "bay", "evening", "cart", {"rule_type": "KEEP_IN", "target_classes_json": [CART], "safety_margin_cm": 0}, cart_straddle, "걸침(주의)"),
    Scene("5s-1_cart_left_out", "3정5S 지정석 이탈", "손수레를 꺼내 통로에 세워 둠", "bay", "day", "cart", {"rule_type": "KEEP_IN", "target_classes_json": [CART], "safety_margin_cm": 0}, cart_left_out, "이탈 알림"),
    Scene("5s-2_cart_returned", "3정5S 지정석 이탈", "손수레를 가져갔다가 돌려놓음", "bay", "evening", "cart", {"rule_type": "KEEP_IN", "target_classes_json": [CART], "safety_margin_cm": 0}, cart_returned, "잠깐 비었다가 정상 (30분 안이라 알림 없음)"),
    Scene("5s-3_box_moved_out", "3정5S 지정석 이탈", "상자를 지정석 밖 통로로 옮김", "bay", "day", "boxes", {"rule_type": "KEEP_IN", "target_classes_json": [BOX], "safety_margin_cm": 0}, box_moved_out, "이탈 알림"),
    Scene("uc07-1_blackout", "UC-07 볼 수 없음", "정전으로 어두워졌다가 다시 켜짐", "tools", "night", "extinguisher", {"rule_type": "ABSENCE_WATCH", "target_classes_json": [EXT], "safety_margin_cm": 0, "expected_qty": 2}, blackout, "어두운 동안 점검 불가"),
    Scene("uc07-2_lens_covered", "UC-07 볼 수 없음", "카메라 앞이 물건으로 가려짐", "exit", "day", "exit", KEEP_OUT, lens_covered, "가려진 동안 점검 불가"),
]
