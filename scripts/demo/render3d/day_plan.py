"""하루 시나리오의 시간표: 영상 초와 시나리오 시각의 대응, 규칙대로면 나와야 할 알림. bpy 없이 돈다.

하루를 실시간으로 그리지 않는다. 사람이 움직이는 구간(live)은 1배속, 화면이 그대로인 구간(skip)은 몇 초로 줄인다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

from dataclasses import dataclass, field

START, END = "08:00:00", "20:00:00"

# 현장 값 (backend/app/core/config.py, scripts/demo/demo_day.py와 같다). 서버 값을 바꾸면 여기도 바꾼다
INTERVAL_SEC = 30
VIOLATION_SEC = 60
SUSTAINED_SEC = 1800
PRIORITY_COUNT = 2
OBSCURED_SEC = 600

PRIORITY_ZONES = ("exit", "extinguisher")  # judge_truth.catalog_entry와 같다
LEVEL_ORDER = {"CAUTION": 1, "NEEDS_REVIEW": 2, "PRIORITY": 3}


def seconds_of(clock: str) -> int:
    h, m, s = (int(v) for v in clock.split(":"))
    return h * 3600 + m * 60 + s


def clock_of(sec: float) -> str:
    n = int(sec)
    return f"{n // 3600:02}:{n % 3600 // 60:02}:{n % 60:02}"


def required_count(zone: str, state: str) -> int:
    if zone in PRIORITY_ZONES:
        return PRIORITY_COUNT
    limit = SUSTAINED_SEC if state in ("LOW_QUANTITY", "FULL_ABSENCE") else VIOLATION_SEC
    return max(2, -(-limit // INTERVAL_SEC) + 1)


def alert_level(zone: str, state: str) -> str:
    """app.services.geometry.alert_level_for를 이 다섯 구역에 맞춰 줄인 것."""
    if state == "LOW_QUANTITY":
        return "NEEDS_REVIEW" if zone == "jerrycan" else "CAUTION"
    if state == "FULL_ABSENCE" and zone in ("extinguisher", "jerrycan"):
        return "PRIORITY"
    return "PRIORITY" if zone in PRIORITY_ZONES else "NEEDS_REVIEW"


@dataclass
class Day:
    """한 구역의 하루. 시각은 영상 초(v)로 적고, 대응표로 시나리오 시각(자정부터의 초)을 얻는다."""

    zone: str
    v: float = 0.0
    c: float = field(default_factory=lambda: float(seconds_of(START)))
    segments: list = field(default_factory=list)  # (v0, v1, c0, c1, "live" | "skip")
    events: list = field(default_factory=list)  # (v, kind, what)
    problems: list = field(default_factory=list)  # (v0, v1, state, 사건 번호)
    blinds: list = field(default_factory=list)  # (v0, v1, 사건 번호)

    def _add(self, v1: float, c1: float, kind: str) -> None:
        if v1 <= self.v or c1 <= self.c:
            raise ValueError(f"{self.zone}: 시간이 거꾸로 간다 (영상 {self.v}→{v1}, 시각 {clock_of(self.c)}→{clock_of(c1)})")
        self.segments.append((self.v, v1, self.c, c1, kind))
        self.v, self.c = v1, c1

    def live(self, until_v: float) -> None:
        """영상 until_v초까지 1배속."""
        self._add(until_v, self.c + (until_v - self.v), "live")

    def skip(self, to_clock: str | float, video: float = 6.0) -> None:
        """화면이 그대로인 채 to_clock까지를 video초로 줄인다."""
        self._add(self.v + video, seconds_of(to_clock) if isinstance(to_clock, str) else to_clock, "skip")

    def event(self, v: float, kind: str, what: str) -> int:
        self.events.append((v, kind, what))
        return len(self.events) - 1

    def clock(self, v: float) -> float:
        for v0, v1, c0, c1, _ in self.segments:
            if v0 <= v < v1:
                return c0 + (v - v0) * (c1 - c0) / (v1 - v0)
        return self.c

    def video(self, c: float) -> float:
        for v0, v1, c0, c1, _ in self.segments:
            if c0 <= c < c1:
                return v0 + (c - c0) * (v1 - v0) / (c1 - c0)
        return self.v

    def rate(self, v: float) -> float:
        return next(((c1 - c0) / (v1 - v0) for v0, v1, c0, c1, _ in self.segments if v0 <= v < v1), 1.0)

    def expected_alerts(self) -> list[dict]:
        """30초마다 한 번 점검한다고 보고 서버의 확정 규칙(alert_confirm.observe, unseen)을 따라간다."""
        problems = [(self.clock(a), self.clock(b), state, i) for a, b, state, i in self.problems]
        blinds = [(self.clock(a), self.clock(b), i) for a, b, i in self.blinds]
        out: list[dict] = []
        counts: dict[str, int] = {}
        opened, blind_since, blind_told = 0, None, False

        def tell(c, level, state, event):
            out.append({"clock": clock_of(c), "at_sec": round(self.video(c), 1), "level": level, "state": state, "event": event})

        for c in range(seconds_of(START), seconds_of(END), INTERVAL_SEC):
            blind = next((b for b in blinds if b[0] <= c < b[1]), None)
            if blind:  # 볼 수 없는 사진은 횟수에 더하지도 되돌리지도 않는다
                blind_since = c if blind_since is None else blind_since
                if self.zone in PRIORITY_ZONES and not blind_told and c - blind_since >= OBSCURED_SEC:
                    tell(c, "NEEDS_REVIEW", "UNVERIFIABLE", blind[2])
                    blind_told = True
                continue
            blind_since, blind_told = None, False
            now = next((p for p in problems if p[0] <= c < p[1]), None)
            if not now:
                counts, opened = {}, 0
                continue
            state = now[2]
            included = ("LOW_QUANTITY", "FULL_ABSENCE")[: 2 if state == "FULL_ABSENCE" else 1] if state.endswith(("QUANTITY", "ABSENCE")) else (state,)
            counts = {s: counts.get(s, 0) + 1 for s in included}
            confirmed = [s for s in included if counts[s] >= required_count(self.zone, s)]
            if confirmed:
                level = alert_level(self.zone, confirmed[-1])
                if LEVEL_ORDER[level] > opened:
                    tell(c, level, confirmed[-1], now[3])
                    opened = LEVEL_ORDER[level]
        return out

    def report(self) -> dict:
        """정답 JSON에 더하는 항목. events는 기존 형식(at_sec, what)에 항목을 더한 것이다."""
        alerts = self.expected_alerts()
        events = []
        for i, (v, kind, what) in enumerate(self.events):
            mine = [a["clock"] for a in alerts if a["event"] == i]
            events.append({"at_sec": round(v, 1), "what": what, "kind": kind, "clock": clock_of(self.clock(v)), "expect_alert": bool(mine), "alert_at": mine})
        return {
            "day": {"start": START, "end": END, "check_interval_sec": INTERVAL_SEC, "alert_tolerance_sec": INTERVAL_SEC},
            "timeline": [
                {"video_from": round(v0, 3), "video_to": round(v1, 3), "clock_from": clock_of(c0), "clock_to": clock_of(c1), "kind": k}
                for v0, v1, c0, c1, k in self.segments
            ],
            "events": sorted(events, key=lambda e: e["at_sec"]),
            "expected_alerts": [{k: v for k, v in a.items() if k != "event"} for a in alerts],
        }
