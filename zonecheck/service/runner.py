"""점검 루프. 사진 가져오기, 판정, 사건 규칙, 저장, 알림, 증거 사진을 한 줄로 잇는다. ref: D-07, D-12의 결정 7번

한 바퀴(`step`)에서 하는 일
1. 시계에서 지금을 읽고 사진 가져오기에서 그때까지의 사진을 받는다.
2. 사진마다: 중복이면 건너뛴다 → 점검 주기가 된 구역을 판정한다 → 관측을 저장한다 → 사건 규칙에 넣는다
   → 바뀐 사건과 알림을 저장·전달한다 → 사건이 열릴 때·알릴 때·닫힐 때의 증거 사진을 남긴다.
3. 사건 규칙에 지금을 알려 준다(시간이 차서 내는 알림, 다시 알림, '사진 없음').
4. 사건 규칙의 상태를 저장하고, 가끔 보관 기간이 지난 증거 사진을 지운다.

스레드
- 점검은 작업 스레드 하나가 돈다. 사건 규칙과 판정 부품은 `lock` 하나로 감싼다. 웹 요청이 이들을 바꿀 때도
  이 파일의 메서드를 거쳐 같은 잠금을 잡는다.
- 잠금은 사진 한 장을 처리하는 동안만 잡는다. 화면이 읽는 요약(`status`)은 잠금 없이 마지막으로 펴낸 것을 준다.
  판정에 수 초가 걸려도 화면은 멈추지 않는다.

정한 것
- 기준 사진이나 구역이 없으면 사진을 점검하지 않고 '처리한 사진'으로 적지도 않는다. 최근 사진으로만 남긴다.
- 판정 중 예외가 나면 그 사진의 구역들을 '볼 수 없음(판단 못 함)'으로 적고 넘어간다.
- 구역이 지워지면 그 구역의 열린 사건을 지운 시각에 닫고, 담당자 입력 자리에 'zone_deleted'를 남긴다.
- 구역의 점검 주기가 되지 않은 사진에서는 그 구역을 보지 않는다(설정으로 끌 수 있다).
- 재생은 기준 사진과 구역이 생길 때까지 첫 사진만 내주고 기다리고, 묶음이 끝나면 가상 시계를 마지막 사진의 시각에 세운다.
- 재생으로 채운 자료 폴더는 다시 시작해도 가상 시각에서 이어 간다(시스템 시각으로 건너뛰지 않는다).
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from zonecheck.core.config import EventSettings
from zonecheck.core.events import Changes, EventTracker
from zonecheck.core.geometry import validate_polygon
from zonecheck.core.types import (
    Event,
    EventState,
    Notice,
    Observation,
    UnseenReason,
    Value,
    Zone,
)
from zonecheck.judge.aligned import AlignedFilter
from zonecheck.judge.base import Inspector
from zonecheck.judge.detect import DetectionJudge, StoredDetector
from zonecheck.judge.floor import BottomEdgeJudge, ScreenJudge
from zonecheck.judge.inspector import BasicInspector
from zonecheck.service.clock import Clock, ScaledClock, SystemClock, VirtualClock
from zonecheck.service.evidence import EVIDENCE_REOPENED, EvidenceWriter, PersonMasker, read_image, write_image
from zonecheck.service.ingest import FolderWatcher, Frame, FrameSource, Replayer, VideoSampler
from zonecheck.service.notify import Notifier, StoreNotifier
from zonecheck.service.settings import ServiceSettings
from zonecheck.service.store import (
    EVIDENCE_CLOSED,
    EVIDENCE_NOTIFIED,
    EVIDENCE_OPENED,
    FEEDBACK_ACKNOWLEDGED,
    BaselineRecord,
    Store,
)

log = logging.getLogger(__name__)

RULE_STATE = "events"  # 사건 규칙의 상태를 저장하는 이름
LOOP_STATE = "loop"  # 루프 자신의 상태를 저장하는 이름
LOOP_STATE_VERSION = 1

FEEDBACK_ZONE_DELETED = "zone_deleted"  # 구역이 지워져 사건을 닫았다는 기록
JUDGE_LOOP = "loop"  # 판정 부품이 아니라 루프가 적은 관측('사진 없음', 판정 실패)

# 준비되지 않은 이유
NOT_READY_BASELINE = "no_baseline"
NOT_READY_BASELINE_ERROR = "baseline_error"
NOT_READY_ZONES = "no_zones"

# 재등록을 제안하는 이유. ref: D-08의 결정 5번
REBASELINE_MISALIGNED = "misaligned"
REBASELINE_ALL_CHANGED = "all_changed"
REBASELINE_MESSAGES = {
    REBASELINE_MISALIGNED: "화면이 기준 사진과 어긋나 있습니다. 카메라가 움직였다면 기준 사진을 다시 잡아 주세요.",
    REBASELINE_ALL_CHANGED: "모든 구역이 기준 사진과 달라졌습니다. 배치가 바뀌었다면 기준 사진을 다시 잡아 주세요.",
}

SOURCE_LABELS = {
    "none": "사진 입력 없음",
    "replay": "재생기",
    "folder": "폴더 지켜보기",
    "video": "영상에서 뽑기",
    "custom": "다른 입력",
}

_UNSET: Any = object()
_MORE = ".more-"  # 기준 사진과 함께 쓰는 같은 빈 상태의 사진: <기준 사진 이름>.more-<번호>.png


class ReplayError(RuntimeError):
    """재생 조작을 할 수 없는 상태다."""


def build_inspector(settings: ServiceSettings | None = None) -> Inspector:
    """판정 부품을 조립한다. 부품을 바꿀 때는 이 함수만 고친다. ref: D-08의 결정 1·2·6번"""
    judge = ScreenJudge() if settings is not None and settings.judge == "screen" else BottomEdgeJudge()
    items = None
    if settings is not None and settings.detections_file is not None:
        items = DetectionJudge(StoredDetector.load(settings.detections_file))
    return BasicInspector(AlignedFilter(), judge, items)


@dataclass
class StepResult:
    """한 바퀴에서 한 일."""

    now: datetime
    frames: int = 0  # 사진 가져오기가 내준 사진
    processed: int = 0  # 점검까지 간 사진
    duplicates: int = 0  # 이미 처리한 사진
    out_of_order: int = 0  # 시간 순서를 거슬러 온 사진
    waiting: int = 0  # 기준 사진이나 구역이 없어 점검하지 않은 사진
    errors: int = 0  # 판정 중 예외가 난 사진
    observations: int = 0
    events: list[str] = field(default_factory=list)  # 바뀐 사건의 id
    notices: int = 0
    evidence: int = 0  # 남긴 증거 사진 기록의 수
    purged: int = 0  # 지운 증거 사진 파일의 수


def _plain(value: Any) -> Any:
    """JSON으로 저장하고 내보낼 수 있는 값으로 바꾼다. NaN과 무한대는 None이 된다."""

    def default(o: Any) -> Any:
        if isinstance(o, Enum):
            return o.value
        if isinstance(o, datetime):
            return o.isoformat()
        if hasattr(o, "tolist"):
            return o.tolist()  # numpy 값과 배열
        return str(o)

    def clean(o: Any) -> Any:
        if isinstance(o, float) and not math.isfinite(o):
            return None
        if isinstance(o, dict):
            return {str(k): clean(v) for k, v in o.items()}
        if isinstance(o, list):
            return [clean(v) for v in o]
        return o

    return clean(json.loads(json.dumps(value, default=default)))


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t is not None else None


def _time(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text) if text else None


class InspectionLoop:
    """사진을 받아 구역을 점검하고 사건과 알림을 기록한다."""

    def __init__(
        self,
        settings: ServiceSettings,
        store: Store,
        *,
        clock: Clock | None = None,
        source: FrameSource | None = None,
        inspector: Inspector | None = None,
        notifiers: list[Notifier] | None = None,
        masker: PersonMasker | None = None,
        event_settings: EventSettings | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.inspector: Inspector = inspector or build_inspector(settings)
        self.event_settings = event_settings or EventSettings()
        self.notifiers: list[Notifier] = list(notifiers) if notifiers is not None else [StoreNotifier(store)]
        self.evidence = EvidenceWriter(settings, store, masker)

        self.lock = threading.RLock()  # 사건 규칙, 판정 부품, 사진 입력, 시계를 바꾸는 일을 한 줄로 세운다
        self._pub_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

        settings.data_dir.mkdir(parents=True, exist_ok=True)
        if store.get_camera(settings.camera_id) is None:
            store.save_camera(settings.camera_id, settings.camera_name)

        saved = store.load_rule_state(LOOP_STATE) or {}
        self._last_captured_at: datetime | None = _time(saved.get("last_captured_at"))
        self._latest_info: dict[str, Any] | None = saved.get("latest_photo")
        self._deleted_zones: dict[str, str] = dict(saved.get("deleted_zones") or {})
        rb = saved.get("rebaseline") or {}
        self._rebaseline = {"frames": int(rb.get("frames", 0)), "since": _time(rb.get("since")), "reason": rb.get("reason")}

        if clock is None:
            # 재생으로 채운 자료 폴더는 가상 시각에서 이어 간다. 시스템 시각으로 넘어가면 지난 날짜의
            # 사건이 한꺼번에 시간이 차고 증거 사진이 보관 기간을 넘긴 것으로 보인다.
            was = saved.get("clock") or {}
            clock = VirtualClock(_time(was.get("now"))) if was.get("virtual") and was.get("now") else SystemClock()
        self.clock: Clock = clock

        self._source: FrameSource | None = None
        self._frame_times: deque[datetime] = deque(maxlen=max(2, settings.cadence_window))
        self._skipped_seen = 0
        self._replay: dict[str, Any] | None = None

        self._tracker: EventTracker | None = None
        self._zones: tuple[Zone, ...] = ()
        self._zone_by_id: dict[str, Zone] = {}
        self._baseline: BaselineRecord | None = None
        self._baseline_id: Any = _UNSET
        self._baseline_error: str | None = None
        self._reference: np.ndarray | None = None
        self._reference_count = 0
        self._latest: dict[str, Observation] = {}
        self._last_frame: Frame | None = None

        self._steps = 0
        self._last_step_at: datetime | None = None
        self._last_purge_at: datetime | None = None
        self._counts = {"processed": 0, "duplicates": 0, "out_of_order": 0, "waiting": 0, "errors": 0, "skipped_files": 0}
        self._problems: deque[dict[str, Any]] = deque(maxlen=max(1, settings.problems_kept))
        self._snapshot: dict[str, Any] = {}

        with self.lock:
            if source is not None:
                self._set_source(source)
            self._sync()
            self._publish()

    # ================================================================ 한 바퀴

    def step(self) -> StepResult:
        """한 바퀴를 돈다. 스레드 없이 직접 불러도 된다."""
        with self.lock:
            self._sync()
            self._wait_for_setup(False)
            now = self.clock.now()
            result = StepResult(now=now)
            frames = self._poll(now)
            result.frames = len(frames)
        for frame in frames:
            with self.lock:
                self._sync()  # 사진 사이에 웹 요청이 구역이나 기준 사진을 바꿨을 수 있다
                self._handle_frame(frame, result)
                self._publish()
        with self.lock:
            self._sync()
            now = self._end_replay(now)
            if self._reference is not None and self._tracker is not None:
                changes = self._tracker.tick(now)
                if not changes.is_empty():
                    self._apply(changes, None, result)
                    self._save_rule_state()
            self._maybe_purge(now, result)
            self._wait_for_setup(True)
            self._steps += 1
            self._last_step_at = now
            self._publish()
        return result

    def _poll(self, now: datetime) -> list[Frame]:
        src = self._source
        if src is None:
            return []
        try:
            frames = list(src.poll(now))
        except Exception as error:  # 입력이 깨져도 루프는 돈다
            log.exception("사진 가져오기 실패")
            self._problem("source_error", f"사진 가져오기 실패: {error}")
            frames = []
        skipped = getattr(src, "skipped", [])
        for s in skipped[self._skipped_seen :]:
            self._counts["skipped_files"] += 1
            self._problem("skipped_file", f"건너뜀: {s.reason}", photo=s.name)
        self._skipped_seen = len(skipped)
        return frames

    def _handle_frame(self, frame: Frame, result: StepResult) -> None:
        cam = self.settings.camera_id
        if self._reference is None or not self._zones or self._tracker is None:
            # 점검할 준비가 안 됐다. 최근 사진으로만 남기고, 처리한 사진으로 적지 않는다(준비된 뒤 다시 넣을 수 있다)
            self._keep_latest(frame)
            self._counts["waiting"] += 1
            result.waiting += 1
            self._save_loop_state()
            return
        if not self.store.mark_photo_seen(cam, frame.captured_at, frame.digest):
            self._counts["duplicates"] += 1
            result.duplicates += 1
            return
        last = self._last_captured_at
        if last is not None and frame.captured_at <= last:
            why = "같은 촬영 시각" if frame.captured_at == last else "시간 역순"
            self._counts["out_of_order"] += 1
            result.out_of_order += 1
            self._problem("out_of_order", f"{why}: 마지막으로 처리한 사진은 {last.isoformat()}", photo=frame.name)
            return

        self._keep_latest(frame)
        due = [z for z in self._zones if self._is_due(z, frame.captured_at)]
        observations: list[Observation] = []
        if due:
            try:
                observations = self._inspect(frame, due)
            except Exception as error:  # 판정이 죽어도 루프는 돈다
                log.exception("판정 실패: %s", frame.name)
                self._counts["errors"] += 1
                result.errors += 1
                self._problem("inspect_error", f"판정 실패: {error}", photo=frame.name)
                note = {"error": str(error)[:300]}
                observations = [
                    Observation(z.id, frame.captured_at, Value.UNSEEN, UnseenReason.UNDECIDED, None, f"{JUDGE_LOOP}/error", note)
                    for z in due
                ]
            self.store.add_observations(observations)
            result.observations += len(observations)
            for obs in observations:
                self._latest[obs.zone_id] = obs
                self._apply(self._tracker.observe(obs), frame, result)
            self._note_rebaseline(observations, frame.captured_at)
        self._last_captured_at = frame.captured_at
        self._counts["processed"] += 1
        result.processed += 1
        self._save_rule_state()
        self._save_loop_state()

    def _inspect(self, frame: Frame, zones: list[Zone]) -> list[Observation]:
        got = list(self.inspector.inspect(frame.image, frame.captured_at, zones))
        wanted = {z.id for z in zones}
        if len(got) != len(zones) or {o.zone_id for o in got} != wanted:
            raise ValueError("판정 부품이 구역마다 관측 하나를 내지 않았습니다.")
        out = []
        for o in got:
            confidence = None if o.confidence is None else float(o.confidence)  # numpy 값도 받는다
            if confidence is not None and not math.isfinite(confidence):
                confidence = None
            out.append(
                Observation(
                    o.zone_id, frame.captured_at, Value(o.value), o.reason, confidence, o.judge or self._inspector_label(), _plain(o.evidence)
                )
            )
        return out

    def _is_due(self, zone: Zone, at: datetime) -> bool:
        """이 구역을 볼 차례인가. 점검 주기는 구역마다 다르다. ref: D-07"""
        if not self.settings.respect_zone_interval:
            return True
        last = self._tracker.zone_status(zone.id).last_photo_at  # type: ignore[union-attr]
        if last is None:
            return True
        return at - last >= zone.check_interval * (1.0 - self.settings.interval_slack)

    # ================================================================ 사건 규칙이 낸 변화를 저장·전달

    def _apply(self, changes: Changes, frame: Frame | None, result: StepResult | None) -> None:
        touched = changes.touched()
        by_id = {e.id: e for e in touched}
        for ev in touched:
            self.store.upsert_event(ev)
        if result is not None:
            result.events.extend(e.id for e in touched if e.id not in result.events)
            result.notices += len(changes.notices)

        moments: list[tuple[Event, str]] = [(e, EVIDENCE_OPENED) for e in changes.opened]
        moments += [(e, EVIDENCE_REOPENED) for e in changes.reopened]
        for notice in changes.notices:
            ev = by_id.get(notice.event_id) or self._event_or_none(notice.event_id)
            self._deliver(notice, ev)
            if ev is not None:
                moments.append((ev, EVIDENCE_NOTIFIED))
        moments += [(e, EVIDENCE_CLOSED) for e in changes.closed]
        saved = 0
        for ev, kind in moments:
            saved += self._save_evidence(ev, kind, frame)
        if result is not None:
            result.evidence += saved

        for obs, why in changes.ignored:
            self._problem("ignored_observation", f"사건 규칙이 받지 않은 관측({obs.zone_id}): {why}")
        for zone_id in changes.no_photo_started:
            since = self._tracker.zone_status(zone_id).no_photo_since  # type: ignore[union-attr]
            if since is None:
                continue
            obs = Observation(zone_id, since, Value.NO_PHOTO, None, None, JUDGE_LOOP, {})
            self.store.add_observations([obs])  # 리포트의 상태 줄에 '사진 없음'이 보이게 기록으로 남긴다
            self._latest[zone_id] = obs

    def _event_or_none(self, event_id: str) -> Event | None:
        try:
            return self._tracker.event(event_id)  # type: ignore[union-attr]
        except KeyError:
            return None

    def _deliver(self, notice: Notice, event: Event | None) -> None:
        zone = self._zone_by_id.get(notice.zone_id)
        for notifier in self.notifiers:
            try:
                notifier.send(notice, zone, event)
            except Exception as error:  # 한 통로가 막혀도 다른 통로와 루프는 계속 간다
                log.exception("알림 전달 실패: %s", getattr(notifier, "name", notifier))
                self._problem("notify_error", f"알림 전달 실패({getattr(notifier, 'name', '?')}): {error}")

    def _save_evidence(self, event: Event, kind: str, frame: Frame | None) -> int:
        """증거 사진을 남긴다. 사진 없이 시간이 차서 생긴 변화에는 가장 최근 사진을 쓴다."""
        image, at = None, None
        frame = frame or self._last_frame
        if frame is not None:
            image, at = frame.image, frame.captured_at
        elif self._latest_info and self._latest_info.get("captured_at"):
            image, at = read_image(self.settings.latest_path), _time(self._latest_info["captured_at"])
        if image is None or at is None:
            return 0
        try:
            return len(self.evidence.save(event, self._zone_by_id.get(event.zone_id), kind, image, at))
        except Exception as error:
            log.exception("증거 사진 쓰기 실패: %s", event.id)
            self._problem("evidence_error", f"증거 사진을 쓰지 못함({event.id}): {error}")
            return 0

    def _keep_latest(self, frame: Frame) -> None:
        if not self._frame_times or frame.captured_at > self._frame_times[-1]:
            self._frame_times.append(frame.captured_at)
        self._last_frame = frame
        h, w = frame.image.shape[:2]
        self._latest_info = {"captured_at": _iso(frame.captured_at), "name": frame.name, "width": w, "height": h}
        try:
            self.evidence.write_latest(frame.image)
        except Exception as error:
            self._problem("evidence_error", f"최근 사진을 쓰지 못함: {error}", photo=frame.name)

    def _maybe_purge(self, now: datetime, result: StepResult) -> None:
        if self.settings.evidence_retention_days <= 0:
            return
        last = self._last_purge_at
        if last is not None and abs((now - last).total_seconds()) < self.settings.purge_every_s:
            return
        self._last_purge_at = now
        try:
            purged = self.evidence.purge(now)
        except Exception as error:
            log.exception("증거 사진 정리 실패")
            self._problem("evidence_error", f"증거 사진 정리 실패: {error}")
            return
        result.purged += len(purged.removed)
        for raw in purged.refused:
            self._problem("evidence_error", f"지우지 않은 증거 사진 경로: {raw}")

    # ================================================================ 재등록 제안

    def _note_rebaseline(self, observations: list[Observation], at: datetime) -> None:
        """본 구역이 모두 기준과 달라진 사진이 이어지는지 센다. ref: D-08의 결정 5번"""
        flagged, misaligned, frame_changed = 0, 0, None
        for o in observations:
            seen = o.evidence.get("filter") if isinstance(o.evidence, dict) else None
            seen = seen if isinstance(seen, dict) else {}
            if o.value is Value.UNSEEN and o.reason is UnseenReason.MISALIGNED:
                flagged += 1
                misaligned += 1
            elif seen.get("changed"):
                flagged += 1
                if isinstance(seen.get("frame_changed"), (int, float)):
                    frame_changed = max(frame_changed or 0.0, float(seen["frame_changed"]))
        reason = None
        if flagged == len(observations):
            if misaligned == len(observations):
                reason = REBASELINE_MISALIGNED
            elif frame_changed is not None:
                if frame_changed >= self.settings.rebaseline_frame_changed:
                    reason = REBASELINE_ALL_CHANGED
            elif len(observations) >= 2:  # 화면 전체의 달라진 비율을 모르는 거름망: 구역이 둘 이상일 때만 본다
                reason = REBASELINE_ALL_CHANGED
        rb = self._rebaseline
        if reason is None:
            self._rebaseline = {"frames": 0, "since": None, "reason": None}
        else:
            self._rebaseline = {"frames": rb["frames"] + 1, "since": rb["since"] or at, "reason": reason}

    def _rebaseline_view(self) -> dict[str, Any]:
        rb = self._rebaseline
        active = rb["frames"] >= self.settings.rebaseline_after_frames
        return {
            "active": active,
            "frames": rb["frames"],
            "since": rb["since"],
            "reason": rb["reason"] if active else None,
            "message": REBASELINE_MESSAGES.get(rb["reason"]) if active else None,
        }

    # ================================================================ 구역·기준 사진과 맞추기

    def _sync(self) -> None:
        """저장된 구역과 기준 사진이 바뀌었으면 사건 규칙과 판정 부품에 반영한다. 잠금을 잡고 부른다."""
        cam = self.settings.camera_id
        zones = tuple(self.store.list_zones(cam))
        if self._tracker is None or zones != self._zones:
            self._rebuild_tracker(zones)
        base = self.store.current_baseline(cam)
        base_id = base.id if base is not None else None
        if base_id != self._baseline_id:
            first = self._baseline_id is _UNSET
            self._load_baseline(base)
            if not first:
                self._rebaseline = {"frames": 0, "since": None, "reason": None}  # 새 기준에서 다시 센다
                self._save_loop_state()

    def _load_baseline(self, base: BaselineRecord | None) -> None:
        self._baseline, self._baseline_id = base, (base.id if base is not None else None)
        self._reference, self._baseline_error, self._reference_count = None, None, 0
        if base is None:
            return
        path = self.data_path(base.path)
        image = read_image(path)
        if image is None:
            self._baseline_error = "기준 사진 파일을 읽을 수 없습니다."
        else:
            # 같은 빈 상태를 찍은 사진이 더 있으면 함께 넘긴다(거름망이 정상 범위를 더 넓게 잡는다)
            more = [read_image(p) for p in sorted(path.parent.glob(f"{path.stem}{_MORE}*{path.suffix}"))]
            images = [image] + [m for m in more if m is not None and m.shape == image.shape]
            try:
                self.inspector.fit(images)
                self._reference, self._reference_count = image, len(images)
            except Exception as error:
                log.exception("기준 사진으로 판정 부품을 준비하지 못함")
                self._baseline_error = f"기준 사진으로 판정 부품을 준비하지 못했습니다: {error}"
        if self._baseline_error:
            self._problem("baseline_error", self._baseline_error)

    def _rebuild_tracker(self, zones: tuple[Zone, ...]) -> None:
        """구역 목록으로 사건 규칙을 다시 만든다. 남은 구역의 상태와 사건은 그대로 잇는다."""
        first = self._tracker is None
        now = self.clock.now()
        data = self.store.load_rule_state(RULE_STATE) if first else self._tracker.to_dict()  # type: ignore[union-attr]
        ids = {z.id for z in zones}
        orphans: list[Event] = []
        tracker: EventTracker | None = None
        if data is not None:
            try:
                orphans = self._take_orphans(data, ids)
                if first:
                    self._prune_closed(data, ids)
                tracker = EventTracker.from_dict(zones, self.event_settings, data)
            except (ValueError, KeyError, TypeError) as error:
                log.exception("저장된 사건 규칙의 상태를 읽지 못함")
                self._problem("state_error", f"저장된 사건 규칙의 상태를 읽지 못해 새로 시작합니다: {error}")
                orphans, tracker = [], None
        if tracker is None:
            tracker = EventTracker(zones, self.event_settings)
        for z in self._zones:
            if z.id not in ids:
                self._deleted_zones[z.id] = z.name
        self._tracker, self._zones, self._zone_by_id = tracker, zones, {z.id: z for z in zones}
        for ev in orphans:
            # 지워진 구역의 열린 사건은 더 볼 수 없으므로 지금 닫는다
            ev.closed_at = max(now, ev.last_seen_at)
            ev.state = EventState.RESOLVED if ev.state is EventState.NEEDS_CHECK else EventState.BRIEF
            self.store.upsert_event(ev)
            self.store.add_feedback(ev.id, FEEDBACK_ZONE_DELETED, ev.closed_at, "구역이 지워져 사건을 닫았습니다.")
        self._latest = {zid: o for zid, o in self._latest.items() if zid in ids}
        for z in zones:
            if z.id not in self._latest:
                self._restore_latest(z.id)
        if not first or orphans:
            self._save_rule_state()
            self._save_loop_state()

    def _take_orphans(self, data: dict, zone_ids: set[str]) -> list[Event]:
        """저장된 상태에서 등록되지 않은 구역의 열린 사건을 떼어 낸다."""
        raw = [e for e in data["events"] if e["closed_at"] is None and e["zone_id"] not in zone_ids]
        if not raw:
            return []
        lone = EventTracker.from_dict((), self.event_settings, {"version": data["version"], "events": raw, "zones": {}})
        events = lone.open_events()
        gone = {e.id for e in events}
        data["events"] = [e for e in data["events"] if e["id"] not in gone]
        return events

    @staticmethod
    def _prune_closed(data: dict, zone_ids: set[str]) -> None:
        """다시 시작할 때, 이어 붙일 일이 없는 닫힌 사건을 사건 규칙의 상태에서 덜어 낸다. 기록은 저장소에 있다."""
        keep: set[str] = set()
        for zone_id, st in data["zones"].items():
            if zone_id in zone_ids:
                keep.update(st["last_closed_ids"].values())
        data["events"] = [e for e in data["events"] if e["closed_at"] is None or e["id"] in keep]

    def _restore_latest(self, zone_id: str) -> None:
        """다시 시작했을 때 구역의 마지막 관측을 저장소에서 찾아 온다."""
        st = self._tracker.zone_status(zone_id)  # type: ignore[union-attr]
        start = st.last_photo_at or st.no_photo_since
        if start is None:
            return
        found = self.store.list_observations(zone_id, start=start)
        if found:
            self._latest[zone_id] = found[-1]

    # ================================================================ 저장

    def _save_rule_state(self) -> None:
        if self._tracker is not None:
            self.store.save_rule_state(self._tracker.to_dict(), RULE_STATE)

    def _save_loop_state(self) -> None:
        rb = self._rebaseline
        self.store.save_rule_state(
            {
                "version": LOOP_STATE_VERSION,
                "last_captured_at": _iso(self._last_captured_at),
                "latest_photo": self._latest_info,
                "deleted_zones": dict(self._deleted_zones),
                "rebaseline": {"frames": rb["frames"], "since": _iso(rb["since"]), "reason": rb["reason"]},
                "clock": {"virtual": not isinstance(self.clock, SystemClock), "now": _iso(self.clock.now())},
            },
            LOOP_STATE,
        )

    def data_path(self, path: str) -> Path:
        """기록에 적힌 경로를 실제 경로로. 상대 경로는 자료 폴더가 기준이다."""
        p = Path(path)
        return p if p.is_absolute() else self.settings.data_dir / p

    def _problem(self, kind: str, message: str, photo: str | None = None) -> None:
        self._problems.append({"at": self.clock.now(), "kind": kind, "message": message, "photo": photo})

    # ================================================================ 화면이 읽는 요약

    def _photo_interval(self) -> float | None:
        """사진이 들어오는 간격(초)의 어림: 최근 사진들의 촬영 시각 차이의 중앙값. 두 장이 안 되면 None."""
        times = list(self._frame_times)
        gaps = sorted((b - a).total_seconds() for a, b in zip(times, times[1:]))
        if not gaps:
            return None
        mid = len(gaps) // 2
        return gaps[mid] if len(gaps) % 2 else (gaps[mid - 1] + gaps[mid]) / 2

    def _not_ready(self) -> str | None:
        if self._baseline is None:
            return NOT_READY_BASELINE
        if self._reference is None:
            return NOT_READY_BASELINE_ERROR
        if not self._zones:
            return NOT_READY_ZONES
        return None

    def _inspector_label(self) -> str:
        return str(getattr(self.inspector, "label", type(self.inspector).__name__))

    def _clock_view(self) -> dict[str, Any]:
        c = self.clock
        if isinstance(c, SystemClock):
            return {"kind": "system", "label": "시스템 시각", "speed": 1.0}
        if isinstance(c, ScaledClock):
            return {"kind": "scaled", "label": "가상 시각(배속)", "speed": c.speed}
        if isinstance(c, VirtualClock):
            return {"kind": "frozen", "label": "가상 시각(멈춤)", "speed": 0.0}
        return {"kind": "custom", "label": type(c).__name__, "speed": None}

    def _source_view(self) -> dict[str, Any]:
        src = self._source
        view: dict[str, Any] = {
            "kind": "none", "folder": None, "total": None, "done": None, "remaining": None,
            "first_at": None, "last_at": None, "next_at": None, "exhausted": None,
            "speed": None, "paused": False, "finished": False, "waiting_setup": False,
            "skipped": 0, "skipped_recent": [],
        }  # fmt: skip
        if src is not None:
            skipped = list(getattr(src, "skipped", []))
            view["skipped"] = len(skipped)
            view["skipped_recent"] = [{"name": s.name, "reason": s.reason} for s in skipped[-5:]]
            view["exhausted"] = bool(src.exhausted)
            if isinstance(src, Replayer):
                view.update(
                    kind="replay", folder=str(src.folder), total=len(src), remaining=src.remaining,
                    done=len(src) - src.remaining, first_at=src.first_at, last_at=src.last_at, next_at=src.next_at,
                )  # fmt: skip
            elif isinstance(src, FolderWatcher):
                view.update(kind="folder", folder=str(src.folder))
            elif isinstance(src, VideoSampler):
                view.update(kind="video", folder=str(src.path), next_at=src.next_at)
            else:
                view["kind"] = "custom"
        if self._replay is not None:
            view.update({k: self._replay[k] for k in ("speed", "paused", "finished", "waiting_setup")})
        view["label"] = SOURCE_LABELS[view["kind"]]
        return view

    def _publish(self) -> None:
        """화면이 잠금 없이 읽을 요약을 새로 펴낸다. 잠금을 잡고 부른다."""
        zones: dict[str, dict[str, Any]] = {}
        slack = 1.0 - self.settings.interval_slack
        for z in self._zones:
            st = self._tracker.zone_status(z.id)  # type: ignore[union-attr]
            next_at = None
            if st.last_photo_at is not None and self.settings.respect_zone_interval:
                next_at = st.last_photo_at + z.check_interval * slack
            zones[z.id] = {
                "latest": self._latest.get(z.id),
                "last_photo_at": st.last_photo_at,
                "no_photo_since": st.no_photo_since,
                "unseen_since": st.unseen_since,
                "unseen_count": st.unseen_count,
                "next_check_at": next_at,
            }
        base = self._baseline
        ref = self._reference
        snapshot = {
            "ready": self._not_ready() is None,
            "not_ready": self._not_ready(),
            "steps": self._steps,
            "last_step_at": self._last_step_at,
            "last_captured_at": self._last_captured_at,
            "photo_interval_s": self._photo_interval(),
            "latest_photo": dict(self._latest_info) if self._latest_info else None,
            "has_baseline": base is not None,
            "baseline": None
            if base is None
            else {
                "id": base.id,
                "registered_at": base.registered_at,
                "ok": ref is not None,
                "error": self._baseline_error,
                "references": self._reference_count,  # 판정 부품에 넘긴 빈 상태 사진의 수
                "width": None if ref is None else int(ref.shape[1]),
                "height": None if ref is None else int(ref.shape[0]),
            },
            "inspector": self._inspector_label(),
            "precomputed_detections": bool(getattr(getattr(getattr(self.inspector, "items", None), "detector", None), "precomputed", False)),
            "source": self._source_view(),
            "clock": self._clock_view(),
            "suggest_rebaseline": self._rebaseline_view(),
            "counts": dict(self._counts),
            "problems": list(self._problems)[-20:][::-1],  # 최근 것부터
            "zones": zones,
            "deleted_zones": dict(self._deleted_zones),
        }
        with self._pub_lock:
            self._snapshot = snapshot

    def status(self) -> dict[str, Any]:
        """마지막으로 펴낸 요약. 점검 중에도 기다리지 않는다. 시각은 datetime 그대로다."""
        with self._pub_lock:
            snapshot = dict(self._snapshot)
        snapshot["running"] = self.running
        return snapshot

    def now(self) -> datetime:
        return self.clock.now()

    # ================================================================ 스레드

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """작업 스레드를 연다. 이미 돌고 있으면 그대로 둔다."""
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="zonecheck-loop", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 30.0) -> None:
        """작업 스레드를 닫는다. 돌던 바퀴가 끝나기를 기다린다."""
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
        self._thread = None
        with self.lock:
            self._save_loop_state()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.step()
            except Exception as error:  # 저장소 오류 같은 뜻밖의 일에도 스레드는 살아 있다
                log.exception("점검 한 바퀴 실패")
                with self.lock:
                    self._problem("step_error", f"점검 한 바퀴 실패: {error}")
                    self._publish()
            self._stop.wait(self.settings.loop_sleep_s)

    # ================================================================ 웹 요청이 부르는 것 (모두 잠금을 잡는다)

    def refresh(self) -> None:
        """저장소를 직접 고친 뒤 부르면 곧바로 반영한다. 부르지 않아도 다음 바퀴에 반영된다."""
        with self.lock:
            self._sync()
            self._publish()

    def zones(self) -> tuple[Zone, ...]:
        return self._zones

    def save_zone(self, zone: Zone) -> Zone:
        """구역을 넣거나 고친다."""
        with self.lock:
            self.store.save_zone(self.settings.camera_id, zone)
            self._sync()
            self._publish()
        return zone

    def delete_zone(self, zone_id: str) -> list[str]:
        """구역을 지운다. 그 구역의 열린 사건을 닫고 닫은 사건의 id를 돌려준다. 없는 구역이면 KeyError."""
        with self.lock:
            self._sync()
            open_ids = [e.id for e in self._tracker.open_events() if e.zone_id == zone_id]  # type: ignore[union-attr]
            if not self.store.delete_zone(zone_id):
                raise KeyError(zone_id)
            self._sync()
            self._publish()
        return open_ids

    def acknowledge(self, event_id: str) -> Event:
        """관리자의 '확인함'. 다시 알림이 멈추고 저장된다. 없는 사건은 KeyError, 알린 적 없는 사건은 ValueError."""
        with self.lock:
            self._sync()
            now = self.clock.now()
            tracker = self._tracker
            try:
                already = tracker.event(event_id).acknowledged_at is not None  # type: ignore[union-attr]
                event = tracker.acknowledge(event_id, now)  # type: ignore[union-attr]
                self._save_rule_state()
            except KeyError:
                # 사건 규칙이 더는 들고 있지 않은 오래된 사건: 기록에만 적는다
                found = self.store.get_event(event_id)
                if found is None:
                    raise KeyError(event_id) from None
                if found.notified_at is None:
                    raise ValueError(f"알린 적 없는 사건이다: {event_id}") from None
                event, already = found, found.acknowledged_at is not None
                if not already:
                    event.acknowledged_at = now
            self.store.upsert_event(event)
            if not already:
                self.store.add_feedback(event_id, FEEDBACK_ACKNOWLEDGED, now)
            return event

    # ---- 기준 사진 ----

    def register_baseline(self, image: np.ndarray, memo: str = "", more: Sequence[np.ndarray] = ()) -> BaselineRecord:
        """사진을 자료 폴더에 쓰고 지금 쓰는 기준으로 삼는다. 이전 기준은 남는다. ref: D-10의 결정 8번

        more는 같은 빈 상태를 찍은 다른 사진들이다. 기록에는 첫 장만 남고 나머지는 그 옆에 파일로 둔다.
        """
        if image is None or image.ndim != 3 or image.shape[2] != 3:
            raise ValueError("기준 사진은 색이 있는 사진(BGR 3채널)이어야 합니다.")
        if any(m is None or m.shape != image.shape for m in more):
            raise ValueError("기준 사진들의 크기가 서로 다릅니다.")
        with self.lock:
            now = self.clock.now()
            folder = self.settings.baselines_dir
            stem, n = now.strftime("%Y%m%d-%H%M%S"), 1
            path = folder / f"{stem}.png"
            while path.exists():
                n += 1
                path = folder / f"{stem}-{n}.png"
            write_image(path, image)  # 판정에 쓰는 사진이라 손실 없이 쓴다
            for i, extra in enumerate(more, 1):
                write_image(path.with_name(f"{path.stem}{_MORE}{i}{path.suffix}"), extra)
            relative = path.resolve().relative_to(self.settings.data_dir.resolve()).as_posix()
            record = self.store.add_baseline(self.settings.camera_id, relative, now, memo)
            self._sync()
            self._publish()
            return record

    def baseline_from_latest(self, memo: str = "") -> BaselineRecord:
        """가장 최근 사진을 기준으로 잡는다. 사진이 없으면 LookupError."""
        with self.lock:
            image = self._last_frame.image if self._last_frame is not None else read_image(self.settings.latest_path)
            if image is None:
                raise LookupError("아직 들어온 사진이 없습니다.")
            return self.register_baseline(image, memo)

    def activate_baseline(self, baseline_id: int) -> BaselineRecord:
        """보관한 기준으로 되돌린다. 없으면 KeyError."""
        with self.lock:
            record = self.store.activate_baseline(baseline_id)
            self._sync()
            self._publish()
            return record

    # ---- 사진 입력과 재생 ----

    def _set_source(self, source: FrameSource | None) -> None:
        old = self._source
        if old is not None and old is not source and hasattr(old, "close"):
            try:
                old.close()
            except Exception:
                log.exception("사진 입력을 닫지 못함")
        self._source = source
        self._skipped_seen = 0
        self._replay = None
        self._frame_times.clear()  # 입력이 바뀌면 사진 간격을 다시 어림한다

    def set_source(self, source: FrameSource | None, clock: Clock | None = None) -> None:
        """사진 가져오기(와 시계)를 바꾼다."""
        with self.lock:
            self._set_source(source)
            if clock is not None:
                self.clock = clock
            self._save_loop_state()
            self._publish()

    def start_replay(self, folder: str | Path, speed: float | None = None, timetable: str | Path | None = None) -> list[str]:
        """사진 묶음 폴더를 배속 시계로 흘려 넣기 시작한다. 알려 둘 말(경고)의 목록을 돌려준다.

        폴더나 묶음이 잘못됐으면 ValueError. 장면 폴더(scene.json)는 그 안의 촬영 시각을 시간표로 쓴다.
        """
        folder = Path(folder)
        speed = float(self.settings.replay_speed if speed is None else speed)
        if not (speed > 0 and math.isfinite(speed)):
            raise ValueError("배속은 0보다 커야 합니다.")
        table = Path(timetable) if timetable else self._scene_timetable(folder)
        source = Replayer(folder, table)
        warnings: list[str] = []
        with self.lock:
            start = source.first_at
            last = self._last_captured_at
            if last is not None and last >= source.first_at:
                start = last  # 서비스의 시각을 뒤로 돌리지 않는다
                if last >= source.last_at:
                    warnings.append(
                        f"이 묶음의 사진은 모두 이미 처리한 시각({last.isoformat()})보다 이르거나 같아 건너뜁니다. "
                        "새로 돌려 보려면 다른 자료 폴더로 서버를 시작하세요."
                    )
                else:
                    warnings.append(f"이미 처리한 시각({last.isoformat()}) 뒤의 사진부터 점검합니다.")
            if self._not_ready() is not None:
                if self.settings.replay_wait_for_setup:
                    warnings.append("기준 사진이나 구역이 없어 첫 사진만 보여 주고 기다립니다. 등록을 마치면 재생이 이어집니다.")
                else:
                    warnings.append("기준 사진이나 구역이 없어 사진을 점검하지 않습니다. 최근 사진으로만 보입니다.")
            self._set_source(source)
            self.clock = ScaledClock(start, speed)
            self._replay = {"speed": speed, "paused": False, "finished": False, "waiting_setup": False}
            self._save_loop_state()
            self._publish()
        return warnings

    def _scene_timetable(self, folder: Path) -> Path | None:
        """장면 폴더의 scene.json에서 시간표를 만들어 자료 폴더에 둔다. 묶음 폴더에는 아무것도 쓰지 않는다."""
        doc_path = folder / "scene.json"
        if not doc_path.is_file() or (folder / "timetable.csv").is_file():
            return None
        try:
            photos = json.loads(doc_path.read_text(encoding="utf-8")).get("photos", [])
        except (OSError, ValueError) as error:
            raise ValueError(f"scene.json을 읽지 못했습니다: {error}") from error
        start = datetime(2026, 1, 5, 9, 0)  # 촬영 시각이 없는 장면의 약속(evalkit/dataset.py와 같다)
        lines = ["file,captured_at"]
        for i, p in enumerate(photos):
            at = p.get("captured_at") or (start + timedelta(minutes=5 * i)).isoformat()
            lines.append(f"{Path(str(p['file'])).name},{at}")
        key = hashlib.sha256(str(folder.resolve()).encode("utf-8")).hexdigest()[:12]
        out = self.settings.data_dir / "timetables" / f"{key}.csv"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return out

    def _require_replay(self) -> dict[str, Any]:
        if self._replay is None or not isinstance(self._source, Replayer):
            raise ReplayError("재생 중인 사진 묶음이 없습니다.")
        return self._replay

    def pause_replay(self) -> None:
        """가상 시계를 세운다. 흘려 넣던 자리는 그대로다."""
        with self.lock:
            replay = self._require_replay()
            if not replay["finished"]:
                replay["paused"] = True
            self._run_or_hold_clock()
            self._save_loop_state()
            self._publish()

    def resume_replay(self) -> None:
        with self.lock:
            replay = self._require_replay()
            if replay["finished"]:
                raise ReplayError("묶음을 끝까지 흘렸습니다. 다시 시작하세요.")
            replay["paused"] = False
            self._run_or_hold_clock()
            self._publish()

    def set_replay_speed(self, speed: float) -> None:
        speed = float(speed)
        if not (speed > 0 and math.isfinite(speed)):
            raise ValueError("배속은 0보다 커야 합니다.")
        with self.lock:
            replay = self._require_replay()
            replay["speed"] = speed
            if isinstance(self.clock, ScaledClock):
                self.clock.set_speed(speed)
            self._publish()

    def stop_replay(self) -> None:
        """재생을 그만둔다. 가상 시계는 그 시각에 세워 둔다(시스템 시각으로 건너뛰지 않는다)."""
        with self.lock:
            self._require_replay()
            self.clock = VirtualClock(self.clock.now())
            self._set_source(None)
            self._save_loop_state()
            self._publish()

    def _end_replay(self, now: datetime) -> datetime:
        """묶음을 다 흘렸으면 가상 시계를 마지막 사진의 시각에 세우고 그 시각을 돌려준다.

        배속이 높으면 한 바퀴 사이에 가상 시각이 마지막 사진을 한참 지나친다. 그대로 두면 재생이 끝나자마자
        모든 구역이 '사진 없음'이 된다.
        """
        replay, src = self._replay, self._source
        if replay is None or replay["finished"] or not self.settings.replay_freeze_at_end:
            return now
        if src is None or not src.exhausted:
            return now
        end = src.last_at if isinstance(src, Replayer) else now
        if self._last_captured_at is not None:
            end = max(end, self._last_captured_at)
        now = min(now, end)
        self.clock = VirtualClock(now)
        replay["finished"] = True
        self._save_loop_state()
        return now

    def _wait_for_setup(self, after_step: bool) -> None:
        """기준 사진이나 구역이 없는 동안에는 재생을 세워 둔다. 묶음이 점검 없이 다 흘러가 버리지 않게 한다.

        한 바퀴를 돈 뒤에 세우므로 첫 사진은 나온다(화면이 그 사진으로 기준을 잡고 구역을 그린다).
        한 바퀴를 시작할 때 준비가 됐으면 푼다.
        """
        replay = self._replay
        if replay is None or not self.settings.replay_wait_for_setup:
            return
        ready = self._not_ready() is None
        if ready and replay["waiting_setup"]:
            replay["waiting_setup"] = False
        elif not ready and after_step and not replay["finished"]:
            replay["waiting_setup"] = True
        self._run_or_hold_clock()

    def _run_or_hold_clock(self) -> None:
        """재생의 상태에 맞춰 가상 시계를 흐르게 하거나 세운다."""
        replay = self._replay
        if replay is None:
            return
        run = not (replay["paused"] or replay["finished"] or replay["waiting_setup"])
        if run and not isinstance(self.clock, ScaledClock):
            self.clock = ScaledClock(self.clock.now(), replay["speed"])
        elif not run and isinstance(self.clock, ScaledClock):
            self.clock = VirtualClock(self.clock.now())

    # ---- 장면 폴더에서 등록 ----

    def import_scene(self, folder: str | Path) -> dict[str, Any]:
        """장면 폴더(scene.json)의 구역과 기준 사진들을 등록한다. 시연 준비를 한 번에 한다.

        같은 id의 구역이 있으면 고쳐 쓴다. 지운 적 있는 id는 옛 사건 기록과 겹치지 않게 새 id를 준다.
        """
        from zonecheck.evalkit.dataset import zone_from_dict  # 장면 형식의 정본

        folder = Path(folder)
        try:
            doc = json.loads((folder / "scene.json").read_text(encoding="utf-8"))
            zones = [zone_from_dict(z) for z in doc["zones"]]
            references = list(doc.get("references") or [])
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise ValueError(f"장면 폴더를 읽지 못했습니다: {error}") from error
        if not references:
            raise ValueError("장면에 기준 사진이 없습니다.")
        images = [read_image(folder / Path(str(name)).name) for name in references]
        if any(i is None for i in images):
            raise ValueError(f"장면의 기준 사진을 읽지 못했습니다: {references}")
        saved: list[Zone] = []
        with self.lock:
            taken = {z.id for z in self.store.list_zones()}
            for z in zones:
                polygon = validate_polygon(z.polygon)
                zone_id, n = z.id, 1
                while zone_id in self._deleted_zones or (zone_id != z.id and zone_id in taken):
                    n += 1
                    zone_id = f"{z.id}-{n}"
                zone = Zone(zone_id, z.name, z.kind, z.importance, polygon, z.check_interval, z.grace, z.expected, z.baseline_occupied)
                self.store.save_zone(self.settings.camera_id, zone)
                saved.append(zone)
            record = self.register_baseline(images[0], f"장면 {doc.get('scene_id', folder.name)}", images[1:])
        return {"zones": saved, "baseline": record}
