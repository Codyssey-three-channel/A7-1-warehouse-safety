"""기간 리포트. 저장된 관측과 사건을 읽어 구역별 요약과 시간순의 상태 줄을 계산한다. ref: D-07, D-10의 결정 9번

계산 규칙
- 기간은 [start, end)이다. `now`를 주면 end가 그보다 늦어도 now까지만 센다(아직 오지 않은 시간은 세지 않는다).
- 구역의 값은 관측한 때부터 다음 관측까지 이어진다고 본다. 다만 점검 주기의 n배(사건 규칙의
  `no_photo_after_checks`)가 지나도록 다음 관측이 없으면 그 뒤는 '사진 없음'이다. 사건 규칙과 같은 기준이다.
- 기간이 시작할 때의 값은 그 전의 마지막 관측에서 온다. 관측이 하나도 없던 구간은 '기록 없음'이다.
- 정상률은 정상이던 시간을 판정할 수 있었던 시간(정상 + 정상 아님)으로 나눈 값이다.
  '볼 수 없음', '사진 없음', '기록 없음'은 분모에서 빼고, 뺀 시간을 함께 돌려준다.

이 파일은 저장소도 서버도 모른다. 관측과 사건의 목록만 받는다.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from zonecheck.core.config import EventSettings
from zonecheck.core.types import (
    BLIND_VALUES,
    VALUE_LABELS,
    Event,
    EventKind,
    EventState,
    Observation,
    Value,
    Zone,
    is_abnormal,
)

NO_RECORD = "no_record"  # 관측이 하나도 없던 구간. 구역 값이 아니라 리포트에만 있는 이름이다
NO_RECORD_LABEL = "기록 없음"

# 시간을 나누어 세는 다섯 갈래
GROUP_NORMAL = "normal"
GROUP_ABNORMAL = "abnormal"
GROUPS = (GROUP_NORMAL, GROUP_ABNORMAL, Value.UNSEEN.value, Value.NO_PHOTO.value, NO_RECORD)

RATE_NOTE = "볼 수 없음, 사진 없음, 기록 없음은 분모에서 뺐다"


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t is not None else None


def _seconds(a: datetime, b: datetime) -> float:
    return max(0.0, (b - a).total_seconds())


def value_key(value: Value | None) -> str:
    return NO_RECORD if value is None else value.value


def value_label(value: Value | None) -> str:
    return NO_RECORD_LABEL if value is None else VALUE_LABELS[value]


def group_of(value: Value | None) -> str:
    """값이 시간 합계의 어느 갈래에 드는가."""
    if value is None:
        return NO_RECORD
    if value is Value.NORMAL:
        return GROUP_NORMAL
    if value in BLIND_VALUES:
        return value.value
    return GROUP_ABNORMAL


# ---------------------------------------------------------------- 상태 줄


@dataclass(frozen=True)
class Segment:
    """같은 값이 이어진 구간 [start, end). value가 None이면 '기록 없음'이다."""

    start: datetime
    end: datetime
    value: Value | None
    photos: int = 0  # 이 구간에 든 사진 수('사진 없음' 기록은 세지 않는다)

    @property
    def seconds(self) -> float:
        return _seconds(self.start, self.end)

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": _iso(self.start),
            "end": _iso(self.end),
            "seconds": self.seconds,
            "value": value_key(self.value),
            "label": value_label(self.value),
            "group": group_of(self.value),
            "photos": self.photos,
        }


def zone_timeline(
    observations: Iterable[Observation],
    start: datetime,
    end: datetime,
    hold: timedelta | None = None,
) -> list[Segment]:
    """구역 하나의 관측을 [start, end)의 구간들로 묶는다. 띠 그림의 재료다.

    hold는 관측 하나가 이어진다고 보는 가장 긴 시간이다. 그보다 오래 다음 관측이 없으면 '사진 없음'이 된다.
    """
    if end <= start:
        return []
    obs = sorted((o for o in observations if o.captured_at < end), key=lambda o: o.captured_at)
    # (시각, 값, 사진인가)의 변화점. 기간 전의 관측은 마지막 하나만 시작 값으로 쓴다.
    points: list[tuple[datetime, Value | None, bool]] = []
    before = [o for o in obs if o.captured_at <= start]
    inside = [o for o in obs if o.captured_at > start]
    chain = ([before[-1]] if before else []) + inside
    if not before:
        points.append((start, None, False))
    for i, o in enumerate(chain):
        nxt = chain[i + 1].captured_at if i + 1 < len(chain) else None
        is_photo = o.value is not Value.NO_PHOTO
        points.append((o.captured_at, o.value, is_photo))
        if hold is not None and is_photo:
            lapse = o.captured_at + hold
            if (nxt is None or lapse < nxt) and lapse < end:
                points.append((lapse, Value.NO_PHOTO, False))
    segments: list[Segment] = []
    for i, (at, value, is_photo) in enumerate(points):
        seg_start = max(at, start)
        seg_end = min(points[i + 1][0], end) if i + 1 < len(points) else end
        photo = 1 if is_photo and start <= at < end else 0
        if segments and segments[-1].value is value:
            last = segments[-1]
            segments[-1] = Segment(last.start, max(last.end, seg_end), value, last.photos + photo)
        elif seg_end > seg_start:
            segments.append(Segment(seg_start, seg_end, value, photo))
        elif photo and segments:
            # 길이가 없는 구간(같은 시각의 관측 둘)의 사진은 앞 구간에 붙여 센다
            last = segments[-1]
            segments[-1] = Segment(last.start, last.end, last.value, last.photos + photo)
    return segments


def value_at(segments: Sequence[Segment], at: datetime) -> Value | None:
    """그 시각의 값. 구간 밖이거나 기록이 없으면 None."""
    for s in segments:
        if s.start <= at < s.end:
            return s.value
    return None


# ---------------------------------------------------------------- 구역별 요약


@dataclass
class ZoneReport:
    zone: Zone
    start: datetime
    end: datetime
    timeline: list[Segment]
    seconds: dict[str, float]  # 다섯 갈래별 시간
    seconds_by_value: dict[str, float]  # 값별 시간
    photos: dict[str, int]  # total, normal, abnormal, unseen
    unseen_by_reason: dict[str, int]
    events: dict[str, int]  # total, watching, needs_check, resolved, brief, notified, unseen_kind
    event_seconds: float  # 사건이 열려 있던 시간의 합(기간 안으로 자른 것)
    longest_event: dict[str, Any] | None

    @property
    def period_seconds(self) -> float:
        return _seconds(self.start, self.end)

    @property
    def abnormal_seconds(self) -> float:
        """정상이 아니었던 시간의 합. '볼 수 없음'과 '사진 없음'은 들지 않는다."""
        return self.seconds[GROUP_ABNORMAL]

    @property
    def judged_seconds(self) -> float:
        return self.seconds[GROUP_NORMAL] + self.seconds[GROUP_ABNORMAL]

    @property
    def normal_rate(self) -> float | None:
        judged = self.judged_seconds
        return self.seconds[GROUP_NORMAL] / judged if judged > 0 else None

    @property
    def unseen_photo_ratio(self) -> float | None:
        total = self.photos["total"]
        return self.photos["unseen"] / total if total else None

    def to_dict(self) -> dict[str, Any]:
        z = self.zone
        return {
            "zone_id": z.id,
            "zone_name": z.name,
            "kind": z.kind.value,
            "importance": z.importance.value,
            "period_seconds": self.period_seconds,
            "abnormal_seconds": self.abnormal_seconds,
            "seconds": dict(self.seconds),
            "seconds_by_value": dict(self.seconds_by_value),
            "normal_rate": self.normal_rate,
            "normal_rate_basis": _rate_basis(self.seconds),
            "photos": dict(self.photos),
            "unseen_photo_ratio": self.unseen_photo_ratio,
            "unseen_by_reason": dict(self.unseen_by_reason),
            "events": dict(self.events),
            "event_seconds": self.event_seconds,
            "longest_event": self.longest_event,
            "timeline": [s.to_dict() for s in self.timeline],
        }


def _rate_basis(seconds: dict[str, float]) -> dict[str, Any]:
    """정상률의 분자와 분모, 분모에서 뺀 시간."""
    return {
        "normal_seconds": seconds[GROUP_NORMAL],
        "judged_seconds": seconds[GROUP_NORMAL] + seconds[GROUP_ABNORMAL],
        "excluded_seconds": {
            Value.UNSEEN.value: seconds[Value.UNSEEN.value],
            Value.NO_PHOTO.value: seconds[Value.NO_PHOTO.value],
            NO_RECORD: seconds[NO_RECORD],
        },
        "note": RATE_NOTE,
    }


def _current_value(event: Event) -> Value:
    for _, v in reversed(event.history):
        if v is not Value.NORMAL:
            return v
    return event.history[-1][1] if event.history else Value.UNSEEN


def _event_summary(event: Event, start: datetime, end: datetime, now: datetime) -> dict[str, Any]:
    until = event.closed_at or max(now, event.last_seen_at)
    value = _current_value(event)
    return {
        "id": event.id,
        "kind": event.kind.value,
        "state": event.state.value,
        "open": event.closed_at is None,
        "value": value.value,
        "value_label": VALUE_LABELS[value],
        "opened_at": _iso(event.opened_at),
        "closed_at": _iso(event.closed_at),
        "seconds": _seconds(event.opened_at, until),  # 사건 전체의 길이. 열려 있으면 지금까지
        "seconds_in_period": _seconds(max(event.opened_at, start), min(until, end)),
    }


def zone_report(
    zone: Zone,
    observations: Iterable[Observation],
    events: Iterable[Event],
    start: datetime,
    end: datetime,
    *,
    now: datetime | None = None,
    settings: EventSettings | None = None,
) -> ZoneReport:
    """구역 하나의 리포트. 관측과 사건은 다른 구역의 것이 섞여 있어도 된다."""
    settings = settings or EventSettings()
    stop = min(end, now) if now is not None else end
    stop = max(stop, start)
    clock = now if now is not None else end
    mine = [o for o in observations if o.zone_id == zone.id]
    timeline = zone_timeline(mine, start, stop, zone.check_interval * settings.no_photo_after_checks)

    seconds = {g: 0.0 for g in GROUPS}
    by_value: dict[str, float] = {}
    for s in timeline:
        seconds[group_of(s.value)] += s.seconds
        by_value[value_key(s.value)] = by_value.get(value_key(s.value), 0.0) + s.seconds

    photos = {"total": 0, "normal": 0, "abnormal": 0, "unseen": 0}
    reasons: dict[str, int] = {}
    for o in mine:
        if not (start <= o.captured_at < stop) or o.value is Value.NO_PHOTO:
            continue
        photos["total"] += 1
        if o.value is Value.UNSEEN:
            photos["unseen"] += 1
            key = o.reason.value if o.reason is not None else "unknown"
            reasons[key] = reasons.get(key, 0) + 1
        elif is_abnormal(o.value):
            photos["abnormal"] += 1
        else:
            photos["normal"] += 1

    counts = {"total": 0, "watching": 0, "needs_check": 0, "resolved": 0, "brief": 0, "notified": 0, "unseen_kind": 0}
    open_seconds = 0.0
    longest: dict[str, Any] | None = None
    for e in events:
        if e.zone_id != zone.id:
            continue
        until = e.closed_at or max(clock, e.last_seen_at)
        if not (e.opened_at < stop and (until > start or e.opened_at >= start)):
            continue  # 기간과 겹치지 않는다
        counts["total"] += 1
        counts[EventState(e.state).value] += 1
        if e.notified_at is not None:
            counts["notified"] += 1
        if e.kind is EventKind.UNSEEN:
            counts["unseen_kind"] += 1
        summary = _event_summary(e, start, stop, clock)
        open_seconds += summary["seconds_in_period"]
        if longest is None or summary["seconds"] > longest["seconds"]:
            longest = summary

    return ZoneReport(
        zone=zone,
        start=start,
        end=stop,
        timeline=timeline,
        seconds=seconds,
        seconds_by_value=by_value,
        photos=photos,
        unseen_by_reason=reasons,
        events=counts,
        event_seconds=open_seconds,
        longest_event=longest,
    )


# ---------------------------------------------------------------- 전체


@dataclass
class Report:
    start: datetime
    end: datetime  # 실제로 센 끝. now가 요청한 끝보다 이르면 now다
    requested_end: datetime
    zones: list[ZoneReport] = field(default_factory=list)

    def totals(self) -> dict[str, Any]:
        seconds = {g: sum(z.seconds[g] for z in self.zones) for g in GROUPS}
        photos = {k: sum(z.photos[k] for z in self.zones) for k in ("total", "normal", "abnormal", "unseen")}
        events: dict[str, int] = {}
        for z in self.zones:
            for k, v in z.events.items():
                events[k] = events.get(k, 0) + v
        judged = seconds[GROUP_NORMAL] + seconds[GROUP_ABNORMAL]
        return {
            "zones": len(self.zones),
            "abnormal_seconds": seconds[GROUP_ABNORMAL],
            "seconds": seconds,
            "normal_rate": seconds[GROUP_NORMAL] / judged if judged > 0 else None,
            "normal_rate_basis": _rate_basis(seconds),
            "photos": photos,
            "unseen_photo_ratio": photos["unseen"] / photos["total"] if photos["total"] else None,
            "events": events,
        }

    def snapshot(self, at: datetime) -> dict[str, Any]:
        """정해진 시각의 구역별 값(예: 근무 시작과 끝의 상태표). ref: D-10의 결정 9번"""
        rows = []
        for z in self.zones:
            inside = self.start <= at < self.end
            value = value_at(z.timeline, at) if inside else None
            rows.append(
                {
                    "zone_id": z.zone.id,
                    "zone_name": z.zone.name,
                    "value": value_key(value),
                    "label": value_label(value),
                    "group": group_of(value),
                }
            )
        return {"at": _iso(at), "in_period": self.start <= at < self.end, "zones": rows}

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": _iso(self.start),
            "end": _iso(self.end),
            "requested_end": _iso(self.requested_end),
            "period_seconds": _seconds(self.start, self.end),
            "totals": self.totals(),
            "zones": [z.to_dict() for z in self.zones],
        }


def build_report(
    zones: Sequence[Zone],
    observations: Iterable[Observation],
    events: Iterable[Event],
    start: datetime,
    end: datetime,
    *,
    now: datetime | None = None,
    settings: EventSettings | None = None,
) -> Report:
    """구역 여러 개의 리포트. 관측에는 기간 전의 것도 넣어 준다(시작할 때의 값을 알기 위해서다).

    구역 목록의 순서를 그대로 지킨다.
    """
    if end < start:
        raise ValueError("기간의 끝이 시작보다 이릅니다.")
    by_zone: dict[str, list[Observation]] = {z.id: [] for z in zones}
    for o in observations:
        if o.zone_id in by_zone:
            by_zone[o.zone_id].append(o)
    events = list(events)
    stop = max(start, min(end, now) if now is not None else end)
    report = Report(start=start, end=stop, requested_end=end)
    for z in zones:
        report.zones.append(zone_report(z, by_zone[z.id], events, start, end, now=now, settings=settings))
    return report
