"""합성한 하루의 사건표. 알림 규칙을 견주는 데만 쓴다 (A1, A4, B4, B9, 이슈 39).

구역 4곳(중요 2, 일반 2)에 사건을 시각 순서로 놓는다. 사건의 종류와 개수는 늘 같고, 순서, 시작 시각, 길이는 seed로 정한다.
길이의 범위는 사람이 정한 값이고 현장에서 잰 것이 아니다. 사건 사이는 20분 넘게 띄운다(일반 구역의 재알림 간격과 종결 대기가 겹치지 않게).

expect: problem(알릴 위반), unseen(중요 구역을 오래 못 봄), None(알리지 않아야 한다)
view_at: ok | bad(위반) | blind(가려짐) | offline(끊김)
"""
from __future__ import annotations

import random
from dataclasses import dataclass

DAY = 24 * 3600
GAP = 20 * 60


@dataclass(frozen=True)
class ZoneSpec:
    key: str
    name: str
    rule_type: str  # KEEP_OUT | ABSENCE_WATCH
    important: bool


ZONES = (
    ZoneSpec("exit", "비상구 앞", "KEEP_OUT", True),
    ZoneSpec("extinguisher", "소화기 자리", "ABSENCE_WATCH", True),
    ZoneSpec("aisle", "통로", "KEEP_OUT", False),
    ZoneSpec("material", "자재 자리", "ABSENCE_WATCH", False),
)


@dataclass(frozen=True)
class Episode:
    kind: str
    start: int
    end: int
    view: str
    expect: str | None
    gaps: tuple[tuple[int, int], ...] = ()  # 위반인데 정상으로 잘못 본 때
    planned: tuple[int, int] | None = None  # 미리 등록한 사용 시간
    ack_at: int | None = None  # 담당자가 확인을 누른 때


def _length(zone: ZoneSpec, kind: str, r: random.Random) -> int:
    """초. 일반 지정석은 30분 넘게 비어야 위반이라 위반을 더 길게 둔다."""
    slow = zone.rule_type == "ABSENCE_WATCH" and not zone.important
    low, high = {
        "brief_leave": (300, 1200) if slow else (15, 50),
        "flicker": (5, 40),
        "occlusion_short": (30, 240),
        "occlusion_long": (1200, 2400),
        "camera_drop_short": (30, 240),
        "camera_lost": (1200, 2400),
        "violation": (3000, 5400) if slow else (900, 2700),
        "violation_fixed": (3000, 5400) if slow else (600, 1800),
        "in_use": (1800, 3600),
    }[kind]
    return r.randint(low, high)


def _counts(zone: ZoneSpec) -> dict[str, int]:
    counts = {"brief_leave": 3, "flicker": 4, "occlusion_short": 2, "occlusion_long": 1, "camera_drop_short": 2, "camera_lost": 1, "violation": 2, "violation_fixed": 2}
    # 중요 구역의 진입 금지는 비상구라서 미리 등록하고 막아 둘 일이 없다
    return counts if zone.rule_type == "KEEP_OUT" and zone.important else {**counts, "in_use": 1}


def _episode(zone: ZoneSpec, kind: str, start: int, length: int, r: random.Random) -> Episode:
    end = start + length
    if kind in ("occlusion_short", "occlusion_long"):
        return Episode(kind, start, end, "blind", "unseen" if zone.important and kind == "occlusion_long" else None)
    if kind in ("camera_drop_short", "camera_lost"):
        return Episode(kind, start, end, "offline", "unseen" if zone.important and kind == "camera_lost" else None)
    if kind == "in_use":
        return Episode(kind, start, end, "bad", None, planned=(start - 60, end + 60))
    if kind in ("violation", "violation_fixed"):
        # 위반의 절반에는 한 번 잘못 본 때를 넣는다
        at = r.randint(start + 30, start + length // 2)
        gaps = ((at, at + r.randint(10, 40)),) if r.random() < 0.5 else ()
        ack = start + int(length * r.uniform(0.5, 0.8)) if kind == "violation_fixed" else None
        return Episode(kind, start, end, "bad", "problem", gaps=gaps, ack_at=ack)
    return Episode(kind, start, end, "bad", None)


def generate(zone: ZoneSpec, seed: int) -> list[Episode]:
    """한 구역의 하루. 같은 zone과 seed면 늘 같다."""
    r = random.Random(f"{zone.key}-{seed}")
    kinds = [kind for kind, n in _counts(zone).items() for _ in range(n)]
    r.shuffle(kinds)
    lengths = [_length(zone, kind, r) for kind in kinds]
    spare = DAY - sum(lengths) - GAP * (len(kinds) + 1)
    if spare < 0:
        raise ValueError("하루에 다 들어가지 않는다")
    cuts = sorted(r.randint(0, spare) for _ in kinds)  # 남는 시간을 사건 사이에 나눈다
    out, used = [], 0
    for i, (kind, length, cut) in enumerate(zip(kinds, lengths, cuts, strict=True)):
        out.append(_episode(zone, kind, GAP * (i + 1) + cut + used, length, r))
        used += length
    return out


def view_at(episodes: list[Episode], at: int) -> str:
    for e in episodes:
        if e.start <= at < e.end:
            return "ok" if any(a <= at < b for a, b in e.gaps) else e.view
    return "ok"
