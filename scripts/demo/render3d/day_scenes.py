"""구역마다의 하루(08:00~20:00) 줄거리. 카메라 구도, 동선, 동작은 scenes.py의 것을 그대로 쓴다."""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import math

from actors import CART_REACH, face
from day_plan import Day
from scenes import (
    A1, A3, B_IN, B_OUT, B_VIA, BOX, CAN, CART, DLV, E_IN, E_OUT, E_VIA, EXT, KEEP_OUT, T_IN, T_OUT, T_VIA,
    Scene, _bay, _cans, _extinguishers, beside, bring, take,
)

LEAD, TAIL = 1.0, 3.0  # 움직임 앞뒤로 두는 1배속 여유(초)
CAN_VIA = [(6.6, 6.5), (9.0, 6.9)]
CART_HOME, CART_SIDE = (2.7, 1.1), (3.4, 2.6)
BOX_HOME, BOX_AISLE = (5.75, 0.72), (6.9, 3.15)
EXIT_SPOT = (2.75, 7.95)


def go(s) -> float:
    """다음 움직임을 시작할 영상 초."""
    return s.day.v + LEAD


def close(s) -> None:
    """방금 적은 움직임이 끝날 때까지를 1배속 구간으로 만든다."""
    s.day.live(math.ceil(max(w.gone for w in s.workers if w.born >= s.day.v)) + TAIL)


def enter(s, who, start, via):
    return s.worker(who, go(s), start, face(via[0][0] - start[0], via[0][1] - start[1]))


def passby(s, camera: str) -> None:
    """정상 통행. 구역의 물건은 건드리지 않는다."""
    if camera == "exit":
        w = enter(s, A1, E_IN, [(6.0, 6.7)])
        w.walk((6.0, 6.7), (4.2, 6.9), (3.0, 7.6)).look_at(2.65, 8.9).wait(3.5, "look").walk((3.6, 6.8), (6.5, 6.4), (8.8, 7.0)).exit()
    elif camera == "tools":
        w = enter(s, A1, T_IN, [(6.4, 6.4)])
        w.walk((6.4, 6.4), (8.4, 7.0)).look_at(8.8, 8.6).wait(3, "look").walk((6.4, 6.5), (3.8, 6.2)).exit()
    else:
        w = enter(s, A1, B_IN, B_VIA)
        w.walk(*B_VIA, (5.5, 2.9)).look_at(5.5, 0.8).wait(3, "look").walk((8.0, 2.9), (11.2, 2.6)).exit()
    s.day.event(w.born + 2, "normal", "사람이 지나감 (정상 통행)")
    close(s)


def occlusion(s, at: str, minutes: int = 15) -> None:
    s.day.skip(at)
    v0 = s.day.v + 2
    s.day.live(v0 + 3)
    s.day.skip(s.day.c + minutes * 60, video=8)
    v1 = s.day.v + 2
    s.day.live(v1 + TAIL)
    s.cover = (v0, v1)
    s.day.blinds.append((v0, v1, s.day.event(v0, "occlusion", f"카메라 앞이 {minutes}분 가려짐")))
    s.day.event(v1, "restore", "가린 물건이 치워짐")


def dark(s, at: str, minutes: int = 3) -> None:
    s.day.skip(at)
    v0 = s.day.v + 2
    s.day.live(v0 + 3)
    s.day.skip(s.day.c + minutes * 60, video=6)
    v1 = s.day.v + 1
    s.day.live(v1 + TAIL)
    s.power += [(v0, 0.35), (v0 + 0.25, 0.8), (v0 + 0.5, 0.15), (v0 + 0.75, 0.004), (v1, 0.5), (v1 + 0.25, 0.1), (v1 + 0.5, 1.0)]
    s.day.blinds.append((v0 + 0.75, v1 + 0.5, s.day.event(v0 + 0.75, "dark", f"정전으로 {minutes}분 어두움")))
    s.day.event(v1 + 0.5, "restore", "조명이 다시 켜짐")


def rest_of_day(s, camera: str) -> None:
    """모든 구역에 공통인 오후: 가려짐, 정전, 통행, 마감."""
    occlusion(s, "13:00:00")
    dark(s, "15:00:00")
    s.day.skip("17:30:00")
    passby(s, camera)
    s.day.skip("20:00:00")


# ---- 비상구 ----------------------------------------------------------------
def day_exit(s):
    s.day = Day("exit")
    passby(s, "exit")

    # 잠깐 이탈: 놓았다가 바로 다시 들고 나간다
    s.day.skip("09:00:00")
    box = s.box()
    w = enter(s, A3, E_IN, E_VIA)
    hold = [w.t - 5, None, box, "carry", 0.0, w.t - 5]
    w.holds.append(hold)
    box.marks.append((w.born, "held", (w, hold, w.born)))
    w.walk(*E_VIA, beside(*EXIT_SPOT, E_VIA[-1])).look_at(*EXIT_SPOT).place()
    put = hold[1]
    w.wait(4, "look").pick(box)
    picked = w.holds[-1][0]
    w.walk(*E_OUT).exit()
    box.hide(w.gone)
    s.day.problems.append((put, picked, "VIOLATION_CANDIDATE", s.day.event(put, "brief", "상자를 금지 구역에 잠깐 놓았다가 바로 가져감")))
    close(s)

    s.day.skip("10:00:00")
    box = s.box()
    put = bring(s, A1, go(s), box, E_IN, E_VIA, EXIT_SPOT, E_OUT)
    close(s)
    left = s.day.event(put, "violation", "상자를 금지 구역에 놓고 감 (계속 있음)")
    s.day.skip("10:40:00", video=8)
    removed = take(s, A3, go(s), box, E_IN, E_VIA, EXIT_SPOT, E_OUT)
    close(s)
    s.day.event(removed, "restore", "다른 작업자가 상자를 치움 (조치 후 복귀)")
    s.day.problems.append((put, removed, "VIOLATION_CANDIDATE", left))

    rest_of_day(s, "exit")


# ---- 소화기·말통 --------------------------------------------------------------
def borrow(s, who, prop, spot, via, away, rot=None) -> tuple[float, float]:
    """들고 몇 걸음 나갔다가 바로 제자리에 놓는다. (든 시각, 놓은 시각)을 돌려준다."""
    w = enter(s, who, T_IN, via)
    w.walk(*via, beside(*spot, via[-1])).look_at(*spot).pick(prop)
    picked, taking = w.holds[-1][0], w.holds[-1]
    w.walk(away).wait(3, "look").walk(beside(*spot, away)).look_at(*spot).place(rot=rot)
    put = taking[1]
    w.walk(*T_OUT).exit()
    return picked, put


def day_extinguisher(s):
    s.day = Day("extinguisher")
    a, b = _extinguishers(s)
    _cans(s)
    passby(s, "tools")

    s.day.skip("09:00:00")
    picked, put = borrow(s, A3, a, (7.12, 8.62), T_VIA, (7.2, 7.0))
    s.day.problems.append((picked, put, "LOW_QUANTITY", s.day.event(picked, "brief", "소화기 1개를 잠깐 들었다가 바로 돌려놓음")))
    close(s)

    s.day.skip("10:00:00")
    one = take(s, A1, go(s), b, T_IN, T_VIA, (7.78, 8.62), T_OUT)
    close(s)
    first = s.day.event(one, "shortage", "소화기 1개를 가져감 (2개 중 1개 남음)")
    s.day.skip("10:30:00", video=8)
    none = take(s, DLV, go(s), a, T_IN, T_VIA, (7.12, 8.62), T_OUT)
    close(s)
    second = s.day.event(none, "violation", "남은 소화기도 가져감 (0개, 계속 비어 있음)")
    s.day.skip("11:00:00", video=8)
    back1 = bring(s, A3, go(s), a, T_IN, T_VIA, (7.12, 8.62), T_OUT)
    close(s)
    back2 = bring(s, A3, go(s), b, T_IN, T_VIA, (7.78, 8.62), T_OUT)
    close(s)
    s.day.event(back2, "refill", "소화기 2개를 채워 놓음 (조치 후 복귀)")
    s.day.problems += [(one, none, "LOW_QUANTITY", first), (none, back1, "FULL_ABSENCE", second), (back1, back2, "LOW_QUANTITY", second)]

    rest_of_day(s, "tools")


def day_jerrycan(s):
    s.day = Day("jerrycan")
    _extinguishers(s)
    c = _cans(s)
    spots = [(9.45, 8.5), (9.95, 8.5), (10.45, 8.5)]
    passby(s, "tools")

    s.day.skip("09:00:00")
    picked, put = borrow(s, A3, c[1], spots[1], CAN_VIA, (8.6, 7.0), math.pi / 2)
    s.day.problems.append((picked, put, "LOW_QUANTITY", s.day.event(picked, "brief", "말통 1개를 잠깐 들었다가 바로 돌려놓음")))
    close(s)

    s.day.skip("10:00:00")
    one = take(s, A1, go(s), c[2], T_IN, CAN_VIA, spots[2], T_OUT)
    close(s)
    first = s.day.event(one, "shortage", "말통 1개를 가져감 (3개 중 2개 남음)")
    s.day.skip("10:45:00", video=8)
    take(s, DLV, go(s), c[1], T_IN, CAN_VIA, spots[1], T_OUT)
    close(s)
    none = take(s, A1, go(s), c[0], T_IN, CAN_VIA, spots[0], T_OUT)
    close(s)
    second = s.day.event(none, "violation", "남은 말통도 가져감 (0개, 계속 비어 있음)")
    s.day.skip("11:30:00", video=8)
    back = []
    for can, spot in zip(c, spots):
        back.append(bring(s, A3, go(s), can, T_IN, CAN_VIA, spot, T_OUT))
        close(s)
    s.day.event(back[-1], "refill", "말통 3개를 채워 놓음 (보충)")
    s.day.problems += [(one, none, "LOW_QUANTITY", first), (none, back[0], "FULL_ABSENCE", second), (back[0], back[-1], "LOW_QUANTITY", second)]

    rest_of_day(s, "tools")


# ---- 지정석 ------------------------------------------------------------------
def fetch_cart(w, cart, at, side, via) -> float:
    """at에 있는 손수레를 side 쪽에서 잡는다. 잡은 시각을 돌려준다."""
    w.walk(*via, beside(*at, side, CART_REACH)).look_at(*at).grab_cart(cart)
    return w.t


def cart_to_aisle(w) -> float:
    w.walk((3.6, 3.4), (4.6, 4.2), (5.0, 3.9), speed=0.95).leave_cart()
    return w.holds[-1][1]


def cart_to_home(w) -> float:
    corner = (3.4, 2.7)
    w.walk((4.2, 3.4), corner, beside(*CART_HOME, corner, CART_REACH), speed=0.95).look_at(*CART_HOME).leave_cart()
    return w.holds[-1][1]


def day_cart(s):
    s.day = Day("cart")
    cart, _ = _bay(s)
    passby(s, "bay")

    s.day.skip("09:00:00")
    w = enter(s, DLV, B_IN, [(8.3, 2.9)])
    out = fetch_cart(w, cart, CART_HOME, CART_SIDE, [(8.3, 2.9), (4.6, 3.0)])
    cart_to_aisle(w)
    w.wait(3, "look").grab_cart(cart)
    home = cart_to_home(w)
    w.walk((4.2, 2.9), (8.0, 2.9), (11.2, 2.6)).exit()
    s.day.problems.append((out, home, "VIOLATION_CANDIDATE", s.day.event(out, "brief", "손수레를 잠깐 통로로 뺐다가 바로 돌려놓음")))
    close(s)

    s.day.skip("10:00:00")
    w = enter(s, A1, B_IN, [(8.3, 2.9)])
    out = fetch_cart(w, cart, CART_HOME, CART_SIDE, [(8.3, 2.9), (4.6, 3.0)])
    cart_to_aisle(w)
    w.walk((6.4, 3.2), (8.4, 2.8), (11.2, 2.6)).exit()
    left = s.day.event(out, "violation", "손수레를 통로에 세워 두고 감 (계속 있음)")
    close(s)
    s.day.skip("10:40:00", video=8)
    at = cart.marks[-1][2][:2]  # 통로에 세워 둔 자리
    w = enter(s, A3, B_IN, B_VIA)
    fetch_cart(w, cart, at, B_VIA[-1], B_VIA)
    home = cart_to_home(w)
    w.walk((4.2, 2.9), (8.0, 2.9), (11.2, 2.6)).exit()
    s.day.event(home, "restore", "다른 작업자가 손수레를 제자리에 돌려놓음 (조치 후 복귀)")
    s.day.problems.append((out, home, "VIOLATION_CANDIDATE", left))
    close(s)

    rest_of_day(s, "bay")


def pick_home_box(w, box) -> float:
    corner = (6.6, 1.6)
    w.walk(*B_VIA, corner, beside(*BOX_HOME, corner)).look_at(*BOX_HOME).wait(0.8, "look").pick(box)
    return w.holds[-1][0]


def box_to_aisle(w) -> float:
    carrying = w.holds[-1]
    w.walk((6.5, 2.0), beside(*BOX_AISLE, (6.4, 2.1))).look_at(*BOX_AISLE).place()
    return carrying[1]


def box_to_home(w) -> float:
    carrying, corner = w.holds[-1], (6.6, 1.6)
    w.walk((6.5, 2.0), corner, beside(*BOX_HOME, corner)).look_at(*BOX_HOME).place(rot=math.pi / 2 + 0.04)
    return carrying[1]


def day_boxes(s):
    s.day = Day("boxes")
    _, boxes = _bay(s)
    box = boxes[1]
    passby(s, "bay")

    s.day.skip("09:00:00")
    w = enter(s, A3, B_IN, B_VIA)
    out = pick_home_box(w, box)
    box_to_aisle(w)
    w.wait(3, "look").pick(box)
    home = box_to_home(w)
    w.walk(*B_OUT).exit()
    s.day.problems.append((out, home, "VIOLATION_CANDIDATE", s.day.event(out, "brief", "상자를 잠깐 통로에 뺐다가 바로 돌려놓음")))
    close(s)

    s.day.skip("10:00:00")
    w = enter(s, A1, B_IN, B_VIA)
    out = pick_home_box(w, box)
    box_to_aisle(w)
    w.walk((7.8, 2.6), (11.2, 2.6)).exit()
    left = s.day.event(out, "violation", "상자를 지정석 밖 통로에 두고 감 (계속 있음)")
    close(s)
    s.day.skip("10:40:00", video=8)
    w = enter(s, A3, B_IN, B_VIA)
    w.walk(*B_VIA, beside(*BOX_AISLE, B_VIA[-1])).look_at(*BOX_AISLE).wait(0.8, "look").pick(box)
    home = box_to_home(w)
    w.walk(*B_OUT).exit()
    s.day.event(home, "restore", "다른 작업자가 상자를 지정석에 돌려놓음 (조치 후 복귀)")
    s.day.problems.append((out, home, "VIOLATION_CANDIDATE", left))
    close(s)

    rest_of_day(s, "bay")


def _scene(zone, camera, title, rule, build):
    # light는 모두 evening이다. day 조명의 높은 창은 조명을 꺼도 밝아서 정전 장면이 되지 않는다
    return Scene(f"day-{zone}", "하루 시나리오 (이슈 39)", title, camera, "evening", zone, rule, build, "expected_alerts 참고", seconds=0)


DAY_SCENES = [
    _scene("exit", "exit", "비상구 앞의 하루", KEEP_OUT, day_exit),
    _scene("extinguisher", "tools", "소화기 자리의 하루",
           {"rule_type": "ABSENCE_WATCH", "target_classes_json": [EXT], "safety_margin_cm": 0, "expected_qty": 2}, day_extinguisher),
    _scene("jerrycan", "tools", "말통 보관 자리의 하루",
           {"rule_type": "ABSENCE_WATCH", "target_classes_json": [CAN], "safety_margin_cm": 0, "expected_qty": 3}, day_jerrycan),
    _scene("cart", "bay", "대차 지정석의 하루", {"rule_type": "KEEP_IN", "target_classes_json": [CART], "safety_margin_cm": 0}, day_cart),
    _scene("boxes", "bay", "자재 지정석의 하루", {"rule_type": "KEEP_IN", "target_classes_json": [BOX], "safety_margin_cm": 0}, day_boxes),
]
