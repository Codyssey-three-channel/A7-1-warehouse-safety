"""점검 루프 시험. 사진은 코드로 그리고, 판정이 필요 없는 시험은 정해진 값을 내는 가짜 판정 부품을 쓴다."""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np
import pytest

from zonecheck.core.types import EventState, Importance, NoticeKind, Observation, UnseenReason, Value, Zone, ZoneKind
from zonecheck.service.clock import ScaledClock, SystemClock, VirtualClock
from zonecheck.service.evidence import EVIDENCE_REOPENED, NoMasker, crop_box, describe_path
from zonecheck.service.ingest import Frame, Replayer
from zonecheck.service.runner import FEEDBACK_ZONE_DELETED, InspectionLoop, ReplayError, build_inspector
from zonecheck.service.settings import ServiceSettings
from zonecheck.service.store import (
    EVIDENCE_CLOSED,
    EVIDENCE_NOTIFIED,
    EVIDENCE_OPENED,
    FEEDBACK_ACKNOWLEDGED,
    SqlStore,
)

# 배속 시계를 실제로 흘리는 시험은 0.05초를 쉰다. Windows의 time.monotonic은 약 16ms 단위로만 움직인다.
T0 = datetime(2026, 12, 21, 9, 0)
W, H = 160, 120
POLYGON = ((20.0, 30.0), (140.0, 30.0), (140.0, 100.0), (20.0, 100.0))


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def picture(seed: int) -> np.ndarray:
    """사진마다 내용이 다른 작은 그림."""
    rng = np.random.default_rng(seed)
    image = rng.integers(100, 140, (H, W, 3), dtype=np.uint8)
    cv2.rectangle(image, (20, 30), (140, 100), (40, 200, 230), 2)
    return image


def write_photo(folder: Path, minutes: float, seed: int | None = None) -> Path:
    """촬영 시각이 든 이름으로 사진을 쓴다(한글 폴더에서도 되게 바이트로 쓴다)."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{at(minutes):%Y%m%d_%H%M%S}.png"
    cv2.imencode(".png", picture(int(minutes * 10) if seed is None else seed))[1].tofile(str(path))
    return path


def make_zone(zid="z-exit", *, kind=ZoneKind.KEEP_CLEAR, importance=Importance.HIGH, interval=1.0, grace=0.0, name="비상구 앞") -> Zone:
    return Zone(zid, name, kind, importance, POLYGON, timedelta(minutes=interval), timedelta(minutes=grace))


class FakeInspector:
    """촬영 시각(과 구역)마다 정해 둔 값을 낸다. 정해 두지 않으면 정상이다."""

    label = "fake/1"

    def __init__(self, script: dict | None = None):
        self.script = dict(script or {})
        self.fail_at: set[datetime] = set()
        self.fitted = 0
        self.calls: list[tuple[datetime, list[str]]] = []

    def fit(self, references):
        self.fitted += 1
        self.reference = references[0]
        self.references = list(references)

    def inspect(self, image, captured_at, zones):
        if captured_at in self.fail_at:
            raise RuntimeError("가짜 판정 오류")
        self.calls.append((captured_at, [z.id for z in zones]))
        out = []
        for z in zones:
            value = self.script.get((captured_at, z.id), self.script.get(captured_at, Value.NORMAL))
            reason = None
            if isinstance(value, tuple):
                value, reason = value
            confidence = None if value is Value.UNSEEN else np.float32(0.9)  # numpy 값이 와도 저장돼야 한다
            seen = {"changed": value is not Value.NORMAL, "frame_changed": 0.01}
            out.append(Observation(z.id, captured_at, value, reason, confidence, self.label, {"filter": seen}))
        return out


class ListSource:
    """받은 사진을 시각과 상관없이 주는 대로 내주는 입력."""

    def __init__(self, frames):
        self.frames = list(frames)
        self.skipped = []

    @property
    def exhausted(self) -> bool:
        return not self.frames

    def poll(self, now):
        out, self.frames = self.frames, []
        return out


def frame(minutes: float, seed: int | None = None) -> Frame:
    seed = int(minutes * 10) if seed is None else seed
    return Frame(at(minutes), picture(seed), f"mem-{minutes}", f"digest-{seed}")


class Env:
    """임시 자료 폴더, 가상 시계, 가짜 판정 부품을 묶은 것."""

    def __init__(self, tmp_path: Path, **settings):
        self.settings = ServiceSettings(data_dir=tmp_path / "자료", **settings)
        self.bundle = tmp_path / "묶음"
        self.clock = VirtualClock(T0)
        self.inspector = FakeInspector()
        self.stores: list[SqlStore] = []
        self.store = self.open_store()

    def open_store(self) -> SqlStore:
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        store = SqlStore(self.settings.database_url)
        self.stores.append(store)
        return store

    def loop(self, *, zones=(), baseline=True, source=None, **kw) -> InspectionLoop:
        kw.setdefault("clock", self.clock)
        kw.setdefault("inspector", self.inspector)
        loop = InspectionLoop(self.settings, kw.pop("store", self.store), source=source, **kw)
        for z in zones:
            loop.save_zone(z)
        if baseline:
            loop.register_baseline(picture(999), "빈 상태")
        return loop

    def run_to(self, loop: InspectionLoop, minutes: float):
        self.clock.set(at(minutes))
        return loop.step()

    def close(self):
        for s in self.stores:
            s.close()


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path)
    yield e
    e.close()


def evidence_files(env: Env) -> list[Path]:
    return sorted(p for p in env.settings.evidence_dir.rglob("*.jpg"))


# ---------------------------------------------------------------- 한 줄기


def test_one_event_from_photo_to_evidence(env):
    for m in range(4):
        write_photo(env.bundle, m)
    env.inspector.script = {at(1): Value.OBJECT_PRESENT, at(2): Value.OBJECT_PRESENT}
    loop = env.loop(zones=[make_zone()], source=Replayer(env.bundle))

    r0 = env.run_to(loop, 0)
    assert (r0.frames, r0.processed, r0.observations, r0.events) == (1, 1, 1, [])
    r1 = env.run_to(loop, 1)
    assert r1.events == ["z-exit#1"] and r1.notices == 0 and r1.evidence == 2
    r2 = env.run_to(loop, 2)
    assert r2.notices == 1 and r2.evidence == 2
    r3 = env.run_to(loop, 3)
    assert r3.evidence == 2

    obs = env.store.list_observations("z-exit")
    assert [o.value for o in obs] == [Value.NORMAL, Value.OBJECT_PRESENT, Value.OBJECT_PRESENT, Value.NORMAL]
    assert obs[1].confidence == pytest.approx(0.9) and obs[1].judge == "fake/1"

    (event,) = env.store.list_events()
    assert event.state is EventState.RESOLVED
    assert (event.opened_at, event.notified_at, event.closed_at) == (at(1), at(2), at(3))

    (notice,) = env.store.list_notices()
    assert notice.notice.kind is NoticeKind.FIRST and notice.notice.value is Value.OBJECT_PRESENT and not notice.seen

    records = env.store.list_evidence(event.id)
    assert [r.kind for r in records] == [EVIDENCE_OPENED] * 2 + [EVIDENCE_NOTIFIED] * 2 + [EVIDENCE_CLOSED] * 2
    assert [r.captured_at for r in records] == [at(1), at(1), at(2), at(2), at(3), at(3)]
    scopes = [describe_path(r.path)[0] for r in records]
    assert scopes == ["full", "crop"] * 3
    for r in records:
        assert not Path(r.path).is_absolute()  # 자료 폴더 기준의 상대 경로
        path = loop.evidence.resolve(r.path)
        image = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
        scope, box = describe_path(r.path)
        if scope == "full":
            assert image.shape == (H, W, 3)
        else:
            assert box == list(crop_box(POLYGON, (H, W), env.settings.evidence_crop_margin))
            assert image.shape[:2] == (box[3] - box[1], box[2] - box[0])
    assert len(evidence_files(env)) == 6

    # 가장 최근에 처리한 사진과 요약
    latest = cv2.imdecode(np.fromfile(str(env.settings.latest_path), np.uint8), cv2.IMREAD_COLOR)
    assert latest.shape == (H, W, 3)
    st = loop.status()
    assert st["ready"] and st["last_captured_at"] == at(3) and st["latest_photo"]["width"] == W
    assert st["zones"]["z-exit"]["latest"].value is Value.NORMAL
    assert st["source"]["kind"] == "replay" and st["source"]["remaining"] == 0 and st["source"]["total"] == 4
    assert st["counts"]["processed"] == 4 and not st["running"]
    assert st["photo_interval_s"] == 60  # 사진이 들어오는 간격의 어림


def test_photo_interval_is_median_of_recent_gaps(env):
    loop = env.loop(zones=[make_zone()], source=ListSource([frame(0)]))
    assert loop.status()["photo_interval_s"] is None
    env.run_to(loop, 0)
    assert loop.status()["photo_interval_s"] is None  # 한 장으로는 알 수 없다
    loop._source = ListSource([frame(5), frame(10), frame(40), frame(45)])  # 한 번 길게 끊겨도 어림은 흔들리지 않는다
    env.run_to(loop, 45)
    assert loop.status()["photo_interval_s"] == 300
    loop.set_source(ListSource([frame(50), frame(51)]))  # 입력을 바꾸면 다시 어림한다
    assert loop.status()["photo_interval_s"] is None
    env.run_to(loop, 51)
    assert loop.status()["photo_interval_s"] == 60


def test_same_bundle_twice_does_not_duplicate(env):
    for m in range(4):
        write_photo(env.bundle, m)
    env.inspector.script = {at(1): Value.OBJECT_PRESENT, at(2): Value.OBJECT_PRESENT}
    loop = env.loop(zones=[make_zone()], source=Replayer(env.bundle))
    env.run_to(loop, 3)
    before = (len(env.store.list_observations()), len(env.store.list_events()), len(env.store.list_notices()), len(evidence_files(env)))
    assert before == (4, 1, 1, 6)

    loop.set_source(Replayer(env.bundle))  # 같은 묶음을 한 번 더
    result = env.run_to(loop, 4)
    assert (result.frames, result.duplicates, result.processed, result.observations) == (4, 4, 0, 0)
    after = (len(env.store.list_observations()), len(env.store.list_events()), len(env.store.list_notices()), len(evidence_files(env)))
    assert after == before


def test_restart_continues_from_saved_state(env):
    for m in range(4):
        write_photo(env.bundle, m)
    script = {at(1): Value.OBJECT_PRESENT, at(2): Value.OBJECT_PRESENT}
    env.inspector.script = script
    loop = env.loop(zones=[make_zone()], source=Replayer(env.bundle))
    env.run_to(loop, 1)
    (event,) = env.store.list_events()
    assert event.state is EventState.WATCHING and event.abnormal_count == 1
    loop.stop()
    env.store.close()

    # 새 프로세스처럼: 저장소, 판정 부품, 루프를 모두 새로 만든다
    store = env.open_store()
    inspector = FakeInspector(script)
    again = InspectionLoop(env.settings, store, clock=VirtualClock(at(1)), inspector=inspector, source=Replayer(env.bundle))
    assert inspector.fitted == 1  # 저장된 기준 사진으로 다시 준비한다
    st = again.status()
    assert st["ready"] and st["last_captured_at"] == at(1)
    assert st["zones"]["z-exit"]["latest"].value is Value.OBJECT_PRESENT  # 마지막 관측을 되찾는다

    again.clock.set(at(2))
    result = again.step()
    assert (result.frames, result.duplicates, result.processed, result.notices) == (3, 2, 1, 1)
    (event,) = store.list_events()
    assert event.id == "z-exit#1" and event.state is EventState.NEEDS_CHECK and event.abnormal_count == 2
    assert len(store.list_observations()) == 3


def test_restart_keeps_virtual_time(env):
    """재생으로 채운 자료 폴더는 시계를 넘기지 않아도 가상 시각에서 이어 간다."""
    loop = env.loop(zones=[make_zone()], source=ListSource([frame(0)]))
    env.run_to(loop, 0)
    env.clock.set(at(7))
    loop.stop()
    again = InspectionLoop(env.settings, env.store, inspector=FakeInspector())
    assert isinstance(again.clock, VirtualClock) and again.now() == at(7)
    assert again.status()["clock"]["kind"] == "frozen"


def test_fresh_data_folder_uses_system_clock(env):
    loop = InspectionLoop(env.settings, env.store, inspector=FakeInspector())
    assert isinstance(loop.clock, SystemClock)
    assert loop.status()["clock"]["kind"] == "system"


# ---------------------------------------------------------------- 준비되지 않았을 때


def test_without_baseline_nothing_is_inspected(env):
    loop = env.loop(zones=[make_zone()], baseline=False, source=ListSource([frame(0), frame(1)]))
    st = loop.status()
    assert not st["ready"] and st["not_ready"] == "no_baseline" and not st["has_baseline"]

    result = env.run_to(loop, 1)
    assert (result.frames, result.waiting, result.processed) == (2, 2, 0)
    assert env.store.list_observations() == [] and env.inspector.calls == []
    assert env.settings.latest_path.is_file()  # 화면이 구역을 그리고 기준을 잡을 수 있게 최근 사진은 남긴다
    assert loop.status()["latest_photo"]["captured_at"] == at(1).isoformat()
    assert loop.status()["zones"]["z-exit"]["no_photo_since"] is None  # 점검 전에는 '사진 없음'도 세지 않는다

    record = loop.baseline_from_latest("첫 기준")
    assert record.active and env.inspector.fitted == 1
    assert env.inspector.reference.shape == (H, W, 3)
    assert loop.status()["ready"]

    # 기다리던 사진은 처리한 것으로 적지 않았으므로 다시 넣으면 점검한다
    loop.set_source(ListSource([frame(0), frame(1)]))
    result = env.run_to(loop, 2)
    assert (result.processed, result.duplicates, result.observations) == (2, 0, 2)


def test_without_zones_is_not_ready(env):
    loop = env.loop(source=ListSource([frame(0)]))
    assert loop.status()["not_ready"] == "no_zones"
    assert env.run_to(loop, 0).waiting == 1


def test_baseline_from_latest_needs_a_photo(env):
    loop = env.loop(baseline=False)
    with pytest.raises(LookupError):
        loop.baseline_from_latest()


def test_broken_baseline_file_is_reported(env):
    loop = env.loop(zones=[make_zone()], source=ListSource([frame(0)]))
    record = env.store.add_baseline(env.settings.camera_id, "baselines/없는파일.png", at(0))
    assert record.active
    result = env.run_to(loop, 0)
    st = loop.status()
    assert result.waiting == 1 and st["not_ready"] == "baseline_error" and st["baseline"]["error"]
    assert any(p["kind"] == "baseline_error" for p in st["problems"])


# ---------------------------------------------------------------- 구역과 기준 사진이 바뀔 때


def test_zone_added_and_deleted_between_steps(env):
    a, b = make_zone("z-a", name="통로 A"), make_zone("z-b", name="통로 B")
    env.inspector.script = {(at(0), "z-a"): Value.OBJECT_PRESENT, (at(1), "z-a"): Value.OBJECT_PRESENT, at(2): Value.OBJECT_PRESENT}
    loop = env.loop(zones=[a], source=ListSource([frame(0)]))
    env.run_to(loop, 0)
    assert env.inspector.calls[-1][1] == ["z-a"]

    env.store.save_zone(env.settings.camera_id, b)  # 저장소만 고쳐도 다음 바퀴에 반영된다
    loop.set_source(ListSource([frame(1)]))
    env.run_to(loop, 1)
    assert env.inspector.calls[-1][1] == ["z-a", "z-b"]
    (event_a,) = env.store.list_events("z-a")
    assert event_a.state is EventState.NEEDS_CHECK and event_a.abnormal_count == 2  # 구역이 늘어도 사건은 이어진다

    loop.set_source(ListSource([frame(2)]))
    env.run_to(loop, 2)
    (event_b,) = env.store.list_events("z-b")
    assert event_b.state is EventState.WATCHING

    # 구역을 지우면 그 구역의 열린 사건을 닫고 기록을 남긴다
    env.clock.set(at(2.5))
    assert loop.delete_zone("z-a") == [event_a.id]
    closed = env.store.get_event(event_a.id)
    assert closed.state is EventState.RESOLVED and closed.closed_at == at(2.5)
    assert [f.kind for f in env.store.list_feedback(event_a.id)] == [FEEDBACK_ZONE_DELETED]
    assert [e.id for e in env.store.list_events(open_only=True)] == [event_b.id]
    assert loop.status()["deleted_zones"] == {"z-a": "통로 A"}
    assert set(loop.status()["zones"]) == {"z-b"}

    loop.set_source(ListSource([frame(3)]))
    env.run_to(loop, 3)
    assert env.inspector.calls[-1][1] == ["z-b"]
    assert env.store.get_event(event_b.id).state is EventState.BRIEF  # 알리기 전에 돌아왔다
    with pytest.raises(KeyError):
        loop.delete_zone("z-a")
    # 닫힌 사건도 '확인함'은 적을 수 있다(사건 규칙이 들고 있지 않아도 기록에 남긴다)
    assert loop.acknowledge(event_a.id).acknowledged_at == at(3)


def test_zone_edit_keeps_open_event(env):
    zone = make_zone()
    env.inspector.script = {at(0): Value.OBJECT_PRESENT, at(1): Value.OBJECT_PRESENT}
    loop = env.loop(zones=[zone], source=ListSource([frame(0)]))
    env.run_to(loop, 0)
    loop.save_zone(make_zone(name="비상구 앞(고침)", grace=30))
    loop.set_source(ListSource([frame(1)]))
    env.run_to(loop, 1)
    (event,) = env.store.list_events()
    assert event.abnormal_count == 2 and event.state is EventState.WATCHING  # 늘린 허용 시간이 적용된다


def test_new_baseline_refits_inspector(env):
    loop = env.loop(zones=[make_zone()])
    first = env.store.current_baseline(env.settings.camera_id)
    assert env.inspector.fitted == 1
    second = loop.register_baseline(picture(5), "다시 잡음")
    assert env.inspector.fitted == 2 and second.active
    assert np.array_equal(env.inspector.reference, picture(5))  # 손실 없이 저장한 것을 읽는다
    loop.activate_baseline(first.id)
    assert env.inspector.fitted == 3 and np.array_equal(env.inspector.reference, picture(999))
    assert loop.status()["baseline"]["id"] == first.id
    with pytest.raises(KeyError):
        loop.activate_baseline(12345)


# ---------------------------------------------------------------- 깨진 입력에도 죽지 않는다


def test_inspector_exception_does_not_stop_loop(env):
    env.inspector.fail_at = {at(1)}
    env.inspector.script = {at(2): Value.OBJECT_PRESENT}
    loop = env.loop(zones=[make_zone()], source=ListSource([frame(0), frame(1), frame(2)]))
    result = env.run_to(loop, 2)
    assert (result.processed, result.errors, result.observations) == (3, 1, 3)
    obs = env.store.list_observations()
    assert [o.value for o in obs] == [Value.NORMAL, Value.UNSEEN, Value.OBJECT_PRESENT]
    assert obs[1].reason is UnseenReason.UNDECIDED and "가짜 판정 오류" in obs[1].evidence["error"]
    problems = loop.status()["problems"]
    assert [p["kind"] for p in problems] == ["inspect_error"] and problems[0]["photo"] == "mem-1"


def test_inspector_returning_wrong_zones_is_an_error(env):
    class Wrong(FakeInspector):
        def inspect(self, image, captured_at, zones):
            return []

    loop = env.loop(zones=[make_zone()], inspector=Wrong(), source=ListSource([frame(0)]))
    result = env.run_to(loop, 0)
    assert result.errors == 1 and env.store.list_observations()[0].value is Value.UNSEEN


def test_out_of_order_photo_is_skipped(env):
    loop = env.loop(zones=[make_zone()], source=ListSource([frame(5), frame(2), frame(5, seed=77), frame(6)]))
    result = env.run_to(loop, 6)
    assert (result.processed, result.out_of_order) == (2, 2)
    assert [o.captured_at for o in env.store.list_observations()] == [at(5), at(6)]
    kinds = [p["kind"] for p in loop.status()["problems"]]
    assert kinds == ["out_of_order", "out_of_order"]


def test_broken_photo_is_recorded_and_skipped(env):
    write_photo(env.bundle, 0)
    broken = write_photo(env.bundle, 1)
    broken.write_bytes(broken.read_bytes()[:200])  # 잘린 파일
    write_photo(env.bundle, 2)
    loop = env.loop(zones=[make_zone()], source=Replayer(env.bundle))
    result = env.run_to(loop, 2)
    assert (result.frames, result.processed) == (2, 2)
    st = loop.status()
    assert st["counts"]["skipped_files"] == 1 and st["source"]["skipped"] == 1
    assert [p["kind"] for p in st["problems"]] == ["skipped_file"] and st["problems"][0]["photo"] == broken.name


def test_source_exception_does_not_stop_loop(env):
    class Broken(ListSource):
        def poll(self, now):
            raise OSError("폴더가 사라짐")

    loop = env.loop(zones=[make_zone()], source=Broken([]))
    assert env.run_to(loop, 0).frames == 0
    assert loop.status()["problems"][0]["kind"] == "source_error"


def test_notifier_failure_does_not_stop_loop(env):
    sent = []

    class Boom:
        name = "boom"

        def send(self, notice, zone, event):
            raise RuntimeError("전달 실패")

    class Keep:
        name = "keep"

        def send(self, notice, zone, event):
            sent.append((notice.kind, zone.name, event.id))

    env.inspector.script = {at(0): Value.OBJECT_PRESENT, at(1): Value.OBJECT_PRESENT}
    loop = env.loop(zones=[make_zone()], notifiers=[Boom(), Keep()], source=ListSource([frame(0), frame(1)]))
    env.run_to(loop, 1)
    assert sent == [(NoticeKind.FIRST, "비상구 앞", "z-exit#1")]
    assert env.store.list_notices() == []  # 저장하는 통로를 뺐으므로 저장되지 않는다
    assert [p["kind"] for p in loop.status()["problems"]] == ["notify_error"]


# ---------------------------------------------------------------- 시간이 흘러 생기는 일


def test_tick_notifies_after_grace_and_records_no_photo(env):
    zone = make_zone("z-aisle", importance=Importance.NORMAL, interval=5, grace=30, name="통로")
    env.inspector.script = {at(5): Value.OBJECT_PRESENT, at(10): Value.OBJECT_PRESENT}
    loop = env.loop(zones=[zone], source=ListSource([frame(0), frame(5), frame(10)]))
    env.run_to(loop, 10)
    assert env.store.list_notices() == []

    result = env.run_to(loop, 36)  # 사진 없이 허용 시간이 찼다
    assert result.notices == 1 and result.evidence == 2
    (event,) = env.store.list_events()
    assert event.state is EventState.NEEDS_CHECK and event.notified_at == at(36)
    notified = [r for r in env.store.list_evidence(event.id) if r.kind == EVIDENCE_NOTIFIED]
    assert [r.captured_at for r in notified] == [at(10), at(10)]  # 가장 최근 사진으로 남긴다

    # 점검 3번이 지나도록 사진이 없으면 '사진 없음'을 기록으로 남긴다
    last = env.store.list_observations("z-aisle")[-1]
    assert (last.value, last.captured_at, last.judge) == (Value.NO_PHOTO, at(25), "loop")
    st = loop.status()["zones"]["z-aisle"]
    assert st["latest"].value is Value.NO_PHOTO and st["no_photo_since"] == at(25)
    env.run_to(loop, 60)
    assert len([o for o in env.store.list_observations() if o.value is Value.NO_PHOTO]) == 1  # 한 번만 적는다


def test_renotify_stops_after_acknowledge(env):
    env.inspector.script = {at(0): Value.OBJECT_PRESENT, at(1): Value.OBJECT_PRESENT}
    loop = env.loop(zones=[make_zone()], source=ListSource([frame(0), frame(1)]))
    env.run_to(loop, 1)
    env.run_to(loop, 62)
    kinds = [n.notice.kind for n in env.store.list_notices()]
    assert kinds == [NoticeKind.REPEAT, NoticeKind.FIRST]  # 최근 것부터

    with pytest.raises(KeyError):
        loop.acknowledge("없는-사건")
    event = loop.acknowledge("z-exit#1")
    assert event.acknowledged_at == at(62) and event.closed_at is None
    assert env.store.get_event("z-exit#1").acknowledged_at == at(62)
    assert [f.kind for f in env.store.list_feedback("z-exit#1")] == [FEEDBACK_ACKNOWLEDGED]
    loop.acknowledge("z-exit#1")  # 두 번째 누름은 아무것도 더하지 않는다
    assert len(env.store.list_feedback("z-exit#1")) == 1

    env.run_to(loop, 200)
    assert len(env.store.list_notices()) == 2  # 다시 알리지 않는다

    # '확인함'은 사건 규칙의 상태와 함께 저장돼 다시 시작해도 남는다
    again = InspectionLoop(env.settings, env.store, clock=VirtualClock(at(400)), inspector=FakeInspector())
    again.step()
    assert len(env.store.list_notices()) == 2


def test_acknowledge_needs_a_notified_event(env):
    env.inspector.script = {at(0): Value.OBJECT_PRESENT}
    loop = env.loop(zones=[make_zone()], source=ListSource([frame(0)]))
    env.run_to(loop, 0)
    with pytest.raises(ValueError):
        loop.acknowledge("z-exit#1")


def test_reopened_event_gets_its_own_evidence_kind(env):
    # 이어 붙인 뒤에는 사진 수를 다시 세므로 두 장(2분, 3분)째에 알린다. ref: D-10의 결정 3번
    script = {at(0): Value.OBJECT_PRESENT, at(2): Value.OBJECT_PRESENT, at(3): Value.OBJECT_PRESENT}
    env.inspector.script = script
    loop = env.loop(zones=[make_zone()], source=ListSource([frame(0), frame(1), frame(2), frame(3)]))
    env.run_to(loop, 3)
    (event,) = env.store.list_events()
    kinds = [r.kind for r in env.store.list_evidence(event.id)][::2]
    assert kinds == [EVIDENCE_OPENED, EVIDENCE_CLOSED, EVIDENCE_REOPENED, EVIDENCE_NOTIFIED]


def test_zones_are_checked_at_their_own_interval(env):
    fast = make_zone("z-fast", interval=5)
    slow = make_zone("z-slow", interval=10, name="대차 자리", kind=ZoneKind.HOME, importance=Importance.NORMAL)
    loop = env.loop(zones=[fast, slow], source=ListSource([frame(0), frame(5), frame(9.2), frame(15)]))
    env.run_to(loop, 15)
    # 9.2분의 사진: 빠른 구역은 앞 사진에서 4.2분밖에 지나지 않아 건너뛰고, 느린 구역은 주기의 10% 안쪽이라 받는다
    assert [zones for _, zones in env.inspector.calls] == [["z-fast", "z-slow"], ["z-fast"], ["z-slow"], ["z-fast"]]
    assert loop.status()["zones"]["z-slow"]["next_check_at"] == at(9.2) + timedelta(minutes=9)


def test_interval_can_be_ignored(tmp_path):
    env = Env(tmp_path, respect_zone_interval=False)
    try:
        loop = env.loop(zones=[make_zone(interval=10)], source=ListSource([frame(0), frame(1), frame(2)]))
        assert env.run_to(loop, 2).observations == 3
    finally:
        env.close()


# ---------------------------------------------------------------- 재등록 제안


def test_rebaseline_is_suggested_when_every_zone_is_misaligned(env):
    moved = (Value.UNSEEN, UnseenReason.MISALIGNED)
    env.inspector.script = {at(m): moved for m in (1, 2, 3)}
    zones = [make_zone("z-a"), make_zone("z-b")]
    loop = env.loop(zones=zones, source=ListSource([frame(m) for m in range(3)]))
    env.run_to(loop, 2)
    assert not loop.status()["suggest_rebaseline"]["active"]
    loop.set_source(ListSource([frame(3)]))
    env.run_to(loop, 3)
    hint = loop.status()["suggest_rebaseline"]
    assert hint["active"] and hint["reason"] == "misaligned" and hint["since"] == at(1) and hint["frames"] == 3
    assert "기준 사진" in hint["message"]

    # 다시 시작해도 표시는 남고, 기준을 다시 잡으면 내려간다
    again = InspectionLoop(env.settings, env.store, clock=env.clock, inspector=FakeInspector())
    assert again.status()["suggest_rebaseline"]["active"]
    again.baseline_from_latest("카메라가 움직임")
    assert not again.status()["suggest_rebaseline"]["active"]


def test_rebaseline_needs_whole_frame_change_not_just_busy_zones(env):
    class Changed(FakeInspector):
        frame_changed = 0.02

        def inspect(self, image, captured_at, zones):
            seen = {"changed": True, "frame_changed": self.frame_changed}
            return [Observation(z.id, captured_at, Value.OBJECT_PRESENT, None, 0.8, "fake/1", {"filter": seen}) for z in zones]

    inspector = Changed()
    loop = env.loop(zones=[make_zone("z-a"), make_zone("z-b")], inspector=inspector, source=ListSource([frame(m) for m in range(4)]))
    env.run_to(loop, 3)
    assert loop.status()["suggest_rebaseline"]["frames"] == 0  # 구역마다 물건이 있을 뿐이다

    inspector.frame_changed = 0.6  # 화면의 절반 이상이 달라졌다
    loop.set_source(ListSource([frame(m) for m in range(4, 7)]))
    env.run_to(loop, 6)
    hint = loop.status()["suggest_rebaseline"]
    assert hint["active"] and hint["reason"] == "all_changed"


# ---------------------------------------------------------------- 증거 사진의 보관


def test_old_evidence_is_purged_and_other_files_stay(env):
    env.inspector.script = {at(0): Value.OBJECT_PRESENT, at(1): Value.OBJECT_PRESENT}
    loop = env.loop(zones=[make_zone()], source=ListSource([frame(0), frame(1), frame(2)]))
    env.run_to(loop, 2)
    (event,) = env.store.list_events()
    assert len(evidence_files(env)) == 6

    stray = env.settings.evidence_dir / "남의파일.txt"
    stray.write_text("지우면 안 된다", encoding="utf-8")
    outside = env.settings.data_dir.parent / "outside.jpg"
    outside.write_bytes(b"x")
    env.store.add_evidence(event.id, EVIDENCE_OPENED, str(outside), at(0))  # 증거 사진 폴더 밖을 가리키는 기록
    env.store.add_evidence(event.id, EVIDENCE_OPENED, "../outside.jpg", at(0))
    baseline = loop.data_path(env.store.current_baseline(env.settings.camera_id).path)

    assert env.run_to(loop, 60 * 24 * 29).purged == 0  # 30일이 되기 전
    assert len(evidence_files(env)) == 6

    result = env.run_to(loop, 60 * 24 * 31)
    assert result.purged == 6
    assert evidence_files(env) == [] and env.store.list_evidence(event.id) == []
    assert stray.is_file() and outside.is_file() and baseline.is_file() and env.settings.latest_path.is_file()
    assert sum(1 for p in loop.status()["problems"] if p["kind"] == "evidence_error") == 2  # 밖의 경로는 건드리지 않고 알린다


def test_zero_retention_keeps_evidence(tmp_path):
    env = Env(tmp_path, evidence_retention_days=0)
    try:
        env.inspector.script = {at(0): Value.OBJECT_PRESENT, at(1): Value.OBJECT_PRESENT}
        loop = env.loop(zones=[make_zone()], source=ListSource([frame(0), frame(1)]))
        env.run_to(loop, 1)
        kept = evidence_files(env)
        assert len(kept) == 4
        env.run_to(loop, 60 * 24 * 400)
        assert all(p.is_file() for p in kept)
        assert len(evidence_files(env)) == 6  # 다시 알릴 때의 사진이 같은 이름에 번호를 달고 더해졌다
    finally:
        env.close()


def test_evidence_scope_setting(tmp_path):
    env = Env(tmp_path, evidence_scope="crop")
    try:
        env.inspector.script = {at(0): Value.OBJECT_PRESENT}
        loop = env.loop(zones=[make_zone()], source=ListSource([frame(0)]))
        env.run_to(loop, 0)
        assert [describe_path(p.name)[0] for p in evidence_files(env)] == ["crop"]
    finally:
        env.close()


def test_masker_is_applied_before_saving(env):
    class Black(NoMasker):
        name = "black"

        def mask(self, image):
            return np.zeros_like(image)

    env.inspector.script = {at(0): Value.OBJECT_PRESENT}
    loop = env.loop(zones=[make_zone()], masker=Black(), source=ListSource([frame(0)]))
    env.run_to(loop, 0)
    for path in [*evidence_files(env), env.settings.latest_path]:
        assert cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR).max() == 0
    assert env.inspector.reference.max() > 0  # 판정은 가리기 전의 사진을 쓴다


# ---------------------------------------------------------------- 재생 조작


def test_replay_control_and_freeze_at_end(env):
    for m in range(3):
        write_photo(env.bundle, m)
    loop = env.loop(zones=[make_zone()])
    with pytest.raises(ReplayError):
        loop.pause_replay()
    with pytest.raises(ValueError):
        loop.start_replay(env.bundle / "없는폴더")
    with pytest.raises(ValueError):
        loop.start_replay(env.bundle, speed=0)

    assert loop.start_replay(env.bundle, speed=1e-6) == []  # 거의 멈춘 배속
    st = loop.status()
    assert st["source"]["kind"] == "replay" and st["source"]["speed"] == 1e-6 and st["clock"]["kind"] == "scaled"
    assert isinstance(loop.clock, ScaledClock)
    assert loop.step().processed == 1  # 첫 사진의 시각에서 시작한다

    loop.pause_replay()
    assert loop.status()["source"]["paused"] and loop.status()["clock"]["kind"] == "frozen"
    loop.set_replay_speed(1e9)
    time.sleep(0.05)
    assert loop.step().frames == 0  # 멈춘 동안에는 흐르지 않는다
    loop.resume_replay()
    time.sleep(0.05)
    assert loop.step().processed == 2
    st = loop.status()
    assert st["source"]["finished"] and st["source"]["exhausted"] and st["clock"]["kind"] == "frozen"  # 끝나면 시계를 세운다
    assert loop.now() == at(2)  # 마지막 사진의 시각에 선다. 지나쳐서 '사진 없음'이 되지 않는다
    assert loop.status()["zones"]["z-exit"]["latest"].value is Value.NORMAL
    with pytest.raises(ReplayError):
        loop.resume_replay()

    # 같은 묶음을 다시 시작하면 알려 준다. 서비스의 시각은 뒤로 가지 않는다
    warnings = loop.start_replay(env.bundle, speed=1e9)
    assert len(warnings) == 1 and "건너뜁니다" in warnings[0]
    assert loop.now() >= at(2)
    result = loop.step()
    assert (result.frames, result.duplicates) == (3, 3)

    loop.stop_replay()
    st = loop.status()
    assert st["source"]["kind"] == "none" and st["clock"]["kind"] == "frozen"
    with pytest.raises(ReplayError):
        loop.stop_replay()


def test_replay_waits_until_baseline_and_zones_exist(env):
    for m in range(3):
        write_photo(env.bundle, m)
    loop = env.loop(baseline=False)
    warnings = loop.start_replay(env.bundle, speed=1.0)
    assert len(warnings) == 1 and "기다립니다" in warnings[0]

    first = loop.step()
    assert (first.frames, first.waiting) == (1, 1)  # 첫 사진은 내준다(그 사진으로 기준을 잡고 구역을 그린다)
    st = loop.status()
    assert st["source"]["waiting_setup"] and st["clock"]["kind"] == "frozen" and st["source"]["remaining"] == 2
    loop.set_replay_speed(1e9)
    time.sleep(0.05)
    assert loop.step().frames == 0  # 등록을 마칠 때까지 묶음이 흘러가지 않는다

    loop.baseline_from_latest()
    loop.save_zone(make_zone())
    done = loop.step().processed  # 준비가 되면 스스로 이어 간다
    time.sleep(0.05)
    done += loop.step().processed
    st = loop.status()
    assert done == 2 and not st["source"]["waiting_setup"] and st["source"]["finished"]
    photos = [o for o in env.store.list_observations() if o.value is not Value.NO_PHOTO]
    assert [o.captured_at for o in photos] == [at(1), at(2)]


def test_replay_can_run_through_without_setup(tmp_path):
    env = Env(tmp_path, replay_wait_for_setup=False)
    try:
        for m in range(3):
            write_photo(env.bundle, m)
        loop = env.loop(baseline=False)
        assert "최근 사진으로만" in loop.start_replay(env.bundle, speed=1e9)[0]
        time.sleep(0.05)
        loop.step()
        time.sleep(0.05)
        loop.step()
        st = loop.status()
        assert st["counts"]["waiting"] == 3 and st["source"]["finished"] and not st["source"]["waiting_setup"]
    finally:
        env.close()


def write_scene(folder: Path) -> None:
    """평가 자료와 같은 모양의 장면 폴더(scene.json, before.png, after-NN.png)."""
    folder.mkdir(parents=True)
    for name, seed in (("before-01.png", 999), ("before-02.png", 998)):
        cv2.imencode(".png", picture(seed))[1].tofile(str(folder / name))
    photos = []
    for i in range(2):
        name = f"after-{i + 1:02d}.png"
        cv2.imencode(".png", picture(i))[1].tofile(str(folder / name))
        photos.append({"file": name, "captured_at": at(5 * (i + 1)).isoformat()})
    doc = {
        "format": "zonecheck-scene/1",
        "scene_id": "가짜-장면",
        "zones": [
            {"id": "aisle", "name": "통로", "kind": "keep_clear", "importance": "normal", "polygon": [list(p) for p in POLYGON]},
            {"id": "seat", "name": "대차 자리", "kind": "home", "polygon": [[10, 10], [60, 10], [60, 50], [10, 50]],
             "expected": {"item": "cart", "min_count": 1, "max_count": 1}},
        ],
        "references": ["before-01.png", "before-02.png"],
        "photos": photos,
    }  # fmt: skip
    (folder / "scene.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def test_scene_folder_can_be_imported_and_replayed(env, tmp_path):
    scene = tmp_path / "장면"
    write_scene(scene)
    before = sorted(p.name for p in scene.iterdir())
    loop = env.loop(baseline=False)

    done = loop.import_scene(scene)
    assert [z.id for z in done["zones"]] == ["aisle", "seat"] and done["baseline"].active
    zones = {z.id: z for z in env.store.list_zones()}
    assert zones["aisle"].grace == timedelta(minutes=30) and zones["seat"].expected.item == "cart"  # 초기값으로 채운다
    assert loop.status()["ready"] and np.array_equal(env.inspector.reference, picture(999))
    assert len(env.inspector.references) == 2 and np.array_equal(env.inspector.references[1], picture(998))
    assert loop.status()["baseline"]["references"] == 2  # 장면의 빈 상태 사진을 모두 넘긴다

    loop.start_replay(scene, speed=1e9)
    time.sleep(0.05)
    result = loop.step()
    assert (result.frames, result.processed, result.observations) == (2, 2, 3)  # 대차 자리는 10분 주기라 한 번만 본다
    assert sorted(p.name for p in scene.iterdir()) == before  # 묶음 폴더에는 아무것도 쓰지 않는다

    # 지운 구역의 id는 다시 쓰지 않는다(옛 사건 기록과 겹치지 않게)
    loop.delete_zone("aisle")
    again = loop.import_scene(scene)
    assert [z.id for z in again["zones"]] == ["aisle-2", "seat"]
    with pytest.raises(ValueError):
        loop.import_scene(tmp_path / "없는장면")


# ---------------------------------------------------------------- 스레드


def test_thread_starts_and_stops(tmp_path):
    env = Env(tmp_path, loop_sleep_s=0.01)
    try:
        loop = env.loop(zones=[make_zone()], source=ListSource([frame(0)]))
        loop.start()
        loop.start()  # 두 번 열어도 스레드는 하나다
        deadline = time.monotonic() + 10
        while loop.status()["counts"]["processed"] < 1 and time.monotonic() < deadline:
            time.sleep(0.05)
        assert loop.running and loop.status()["running"]
        assert loop.status()["counts"]["processed"] == 1
        # 웹 요청이 쓰는 메서드는 도는 중에도 부를 수 있다
        loop.save_zone(make_zone("z-new", name="새 구역"))
        loop.stop()
        assert not loop.running
        assert set(loop.status()["zones"]) == {"z-exit", "z-new"}
    finally:
        env.close()


def test_thread_survives_store_failure(tmp_path):
    env = Env(tmp_path, loop_sleep_s=0.01)
    try:
        loop = env.loop(zones=[make_zone()])
        calls = {"n": 0}
        real = env.store.list_zones

        def flaky(camera_id=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("저장소가 잠깐 막힘")
            return real(camera_id)

        env.store.list_zones = flaky
        loop.start()
        deadline = time.monotonic() + 10
        while loop.status()["steps"] < 1 and time.monotonic() < deadline:
            time.sleep(0.05)
        loop.stop()
        st = loop.status()
        assert st["steps"] >= 1 and any(p["kind"] == "step_error" for p in st["problems"])
    finally:
        env.close()


# ---------------------------------------------------------------- 진짜 판정 부품과 합성 장면


def test_real_inspector_on_synthetic_scene(tmp_path):
    from zonecheck.evalkit.synthetic import make_scene

    scene = make_scene(10_003, photos=3, references=1)
    env = Env(tmp_path, respect_zone_interval=False)
    try:
        for photo in scene.photos:
            path = env.bundle / f"{photo.captured_at:%Y%m%d_%H%M%S}.png"
            env.bundle.mkdir(exist_ok=True)
            cv2.imencode(".png", photo.image)[1].tofile(str(path))
        loop = InspectionLoop(env.settings, env.store, clock=VirtualClock(scene.photos[0].captured_at))
        assert loop.status()["inspector"] == build_inspector(env.settings).label
        for zone in scene.zones:
            loop.save_zone(zone)
        loop.register_baseline(scene.reference)
        loop.set_source(Replayer(env.bundle))
        loop.clock.set(scene.photos[-1].captured_at)
        result = loop.step()
        assert (result.processed, result.errors, result.observations) == (3, 0, 3 * len(scene.zones))
        for obs in env.store.list_observations():
            assert obs.judge.startswith("aligned/") and "filter" in obs.evidence
        assert loop.status()["baseline"]["width"] == scene.reference.shape[1]
    finally:
        env.close()
