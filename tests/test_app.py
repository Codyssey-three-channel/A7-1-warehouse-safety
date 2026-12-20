"""HTTP API 시험. 서버를 띄우지 않고 TestClient로 부른다. 점검은 가짜 판정 부품으로 한 바퀴씩 돌린다."""
from __future__ import annotations

import json
import re
import time
import warnings
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np
import pytest

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    from fastapi.testclient import TestClient

from zonecheck.core.types import Observation, Value
from zonecheck.service.app import create_app
from zonecheck.service.clock import VirtualClock
from zonecheck.service.ingest import Frame
from zonecheck.service.runner import InspectionLoop
from zonecheck.service.settings import ServiceSettings
from zonecheck.service.store import SqlStore

T0 = datetime(2026, 12, 21, 9, 0)
W, H = 160, 120
SQUARE = [[20, 30], [140, 30], [140, 100], [20, 100]]


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def iso(minutes: float) -> str:
    return at(minutes).isoformat()


def picture(seed: int) -> np.ndarray:
    return np.random.default_rng(seed).integers(100, 140, (H, W, 3), dtype=np.uint8)


def png(seed: int) -> bytes:
    return cv2.imencode(".png", picture(seed))[1].tobytes()


def decode(data: bytes) -> np.ndarray:
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)


class FakeInspector:
    """촬영 시각마다 정해 둔 값을 낸다. 정해 두지 않으면 정상이다."""

    label = "fake/1"

    def __init__(self):
        self.script: dict = {}
        self.fitted = 0

    def fit(self, references):
        self.fitted += 1

    def inspect(self, image, captured_at, zones):
        out = []
        for z in zones:
            value = self.script.get((captured_at, z.id), self.script.get(captured_at, Value.NORMAL))
            evidence = {"filter": {"changed": value is not Value.NORMAL}, "judge": {"note": "가짜 근거"}}
            out.append(Observation(z.id, captured_at, value, None, 0.8, self.label, evidence))
        return out


class ListSource:
    def __init__(self, frames):
        self.frames = list(frames)
        self.skipped = []

    @property
    def exhausted(self) -> bool:
        return not self.frames

    def poll(self, now):
        out, self.frames = self.frames, []
        return out


class Ctx:
    def __init__(self, tmp_path: Path, **settings):
        settings.setdefault("bundles_dir", None)  # 이 PC의 묶음 폴더를 읽지 않게 한다
        self.settings = ServiceSettings(data_dir=tmp_path / "자료", **settings)
        self.settings.data_dir.mkdir(parents=True)
        self.store = SqlStore(self.settings.database_url)
        self.clock = VirtualClock(T0)
        self.inspector = FakeInspector()
        self.loop = InspectionLoop(self.settings, self.store, clock=self.clock, inspector=self.inspector)
        self.app = create_app(self.settings, loop=self.loop, autostart=False)
        self.client = TestClient(self.app)

    def feed(self, *minutes: float):
        """그 시각들의 사진을 넣고 한 바퀴 돌린다."""
        frames = [Frame(at(m), picture(int(m * 10)), f"mem-{m}.png", f"digest-{m}") for m in minutes]
        self.loop.set_source(ListSource(frames))
        self.clock.set(at(max(minutes)))
        return self.loop.step()

    def tick(self, minutes: float):
        self.clock.set(at(minutes))
        return self.loop.step()

    def add_zone(self, **body) -> dict:
        body = {"name": "비상구 앞", "kind": "keep_clear", "importance": "high", "polygon": SQUARE, **body}
        res = self.client.post("/api/zones", json=body)
        assert res.status_code == 201, res.text
        return res.json()

    def add_baseline(self, seed: int = 999) -> dict:
        res = self.client.post("/api/baseline/upload", content=png(seed), headers={"content-type": "image/png"})
        assert res.status_code == 201, res.text
        return res.json()

    def close(self):
        self.store.close()


@pytest.fixture
def ctx(tmp_path):
    c = Ctx(tmp_path)
    yield c
    c.close()


@pytest.fixture
def locked(tmp_path):
    c = Ctx(tmp_path, lock_registration=True)
    yield c
    c.close()


def running_event(ctx: Ctx) -> dict:
    """중요 구역에 '확인 필요' 사건 하나를 만든다."""
    zone = ctx.add_zone()
    ctx.add_baseline()
    ctx.inspector.script = {at(1): Value.OBJECT_PRESENT, at(2): Value.OBJECT_PRESENT}
    ctx.feed(0, 1, 2)
    return zone


# ---------------------------------------------------------------- 요약과 고정 정보


def test_state_before_anything_is_registered(ctx):
    res = ctx.client.get("/api/state")
    assert res.status_code == 200
    body = res.json()
    assert body["now"] == iso(0) and body["locked"] is False
    assert body["camera"] == {"id": "cam-1", "name": "카메라 1"}
    assert body["zones"] == [] and body["open_events"] == [] and body["unseen_notices"] == 0
    loop = body["loop"]
    assert loop["running"] is False and loop["ready"] is False
    assert loop["not_ready"] == "no_baseline" and "기준 사진" in loop["not_ready_message"]
    assert loop["has_baseline"] is False and loop["baseline"] is None and loop["latest_photo"] is None
    assert loop["source"]["kind"] == "none" and loop["source"]["label"] == "사진 입력 없음"
    assert loop["clock"]["kind"] == "frozen"
    assert loop["suggest_rebaseline"] == {"active": False, "frames": 0, "since": None, "reason": None, "message": None}
    assert loop["inspector"] == "fake/1" and loop["last_captured_at"] is None
    assert body["counts"] == {"zones": 0, "open_events": 0, "needs_check": 0, "unseen_notices": 0}


def test_state_shows_latest_values_and_open_events(ctx):
    zone = running_event(ctx)
    ctx.add_zone(name="통로", importance="normal")
    body = ctx.client.get("/api/state").json()
    assert body["now"] == iso(2) and body["loop"]["ready"] and body["loop"]["last_captured_at"] == iso(2)
    assert body["loop"]["latest_photo"] == {"captured_at": iso(2), "name": "mem-2.png", "width": W, "height": H}
    assert body["loop"]["baseline"]["ok"] and body["loop"]["baseline"]["width"] == W
    assert body["loop"]["counts"]["processed"] == 3

    first, second = body["zones"]
    assert first["id"] == zone["id"] and first["importance"] == "high"  # 중요한 구역이 먼저
    assert first["latest"] == {
        "value": "object_present",
        "label": "물건 있음",
        "group": "abnormal",
        "reason": None,
        "reason_label": None,
        "confidence": 0.8,
        "judge": "fake/1",
        "captured_at": iso(2),
        "note": "가짜 근거",
        "evidence": {"filter": {"changed": True}, "judge": {"note": "가짜 근거"}},
    }
    assert first["last_photo_at"] == iso(2) and first["no_photo_since"] is None
    (event,) = first["open_events"]
    assert event["state"] == "needs_check" and event["state_label"] == "확인 필요"
    assert event["value_label"] == "물건 있음" and event["zone_name"] == "비상구 앞" and event["open"] is True
    assert event["opened_at"] == iso(1) and event["notified_at"] == iso(2) and event["duration_s"] == 60
    assert second["latest"] is None and second["open_events"] == []  # 아직 점검 전인 구역
    assert body["open_events"] == [event]
    assert body["unseen_notices"] == 1
    assert body["counts"] == {"zones": 2, "open_events": 1, "needs_check": 1, "unseen_notices": 1}


def test_meta_gives_labels_and_defaults(ctx):
    body = ctx.client.get("/api/meta").json()
    labels = body["labels"]
    assert labels["value"]["object_present"] == "물건 있음" and labels["value"]["no_record"] == "기록 없음"
    assert labels["group"] == {"normal": "정상", "abnormal": "정상 아님", "unseen": "볼 수 없음", "no_photo": "사진 없음", "no_record": "기록 없음"}
    assert labels["value_group"]["over_line"] == "abnormal" and labels["value_group"]["no_photo"] == "no_photo"
    assert set(labels["value_group"]) == set(labels["value"])
    assert labels["event_state"] == {"watching": "지켜보는 중", "needs_check": "확인 필요", "resolved": "해소", "brief": "잠깐"}
    assert labels["review"] == {"confirmed": "실제로 맞음", "false_alarm": "잘못 잡음", "occlusion_only": "가림일 뿐"}
    assert {"kind": "keep_clear", "importance": "high", "check_interval_s": 60.0, "grace_s": 0.0} in body["zone_defaults"]
    assert body["settings"]["evidence_retention_days"] == 30 and body["settings"]["evidence_scope"] == "both"
    assert "위반" not in json.dumps(body, ensure_ascii=False)


def test_state_explains_photos_slower_than_check_interval(ctx):
    exit_zone = ctx.add_zone()  # 1분 주기
    aisle = ctx.add_zone(name="통로", importance="normal")  # 5분 주기
    shelf = ctx.add_zone(name="선반 앞", importance="normal", check_interval_s=120)
    ctx.add_baseline()
    before = {z["id"]: z["cadence"] for z in ctx.client.get("/api/state").json()["zones"]}
    assert before[exit_zone["id"]] == {
        "photo_interval_s": None, "check_interval_s": 60.0, "slower_than_check": False, "causes_no_photo": False, "message": None,
    }  # fmt: skip

    ctx.feed(0, 5, 10)  # 사진은 5분마다 들어온다
    state = ctx.client.get("/api/state").json()
    assert state["loop"]["photo_interval_s"] == 300
    cadence = {z["id"]: z["cadence"] for z in state["zones"]}
    slow = cadence[exit_zone["id"]]
    assert slow["slower_than_check"] and slow["causes_no_photo"] and slow["photo_interval_s"] == 300
    assert "1분마다 보도록" in slow["message"] and "약 5분마다 들어옵니다" in slow["message"] and "사진 없음" in slow["message"]
    assert cadence[aisle["id"]]["message"] is None and not cadence[aisle["id"]]["slower_than_check"]
    mild = cadence[shelf["id"]]  # 주기보다 느리지만 점검 3번(6분) 안이라 '사진 없음'까지는 가지 않는다
    assert mild["slower_than_check"] and not mild["causes_no_photo"]
    assert "2분마다" in mild["message"] and "사진 없음" not in mild["message"]


def test_duration_words():
    from zonecheck.service.app import duration_ko

    assert [duration_ko(s) for s in (0, 30, 60, 90, 300, 3600, 5400, 86400)] == [
        "0초", "30초", "1분", "1분 30초", "5분", "1시간", "1시간 30분", "24시간",
    ]  # fmt: skip


# ---------------------------------------------------------------- 구역


def test_zone_create_fills_defaults(ctx):
    high = ctx.add_zone()
    assert high["id"].startswith("z-") and high["kind_label"] == "비워 둘 곳" and high["importance_label"] == "중요"
    assert (high["check_interval_s"], high["grace_s"]) == (60.0, 0.0)
    assert high["polygon"] == [[float(x), float(y)] for x, y in SQUARE]
    assert high["expected"] is None and high["baseline_occupied"] is False

    res = ctx.client.post("/api/zones", json={"name": "통로", "kind": "keep_clear", "polygon": SQUARE})
    assert res.status_code == 201
    assert (res.json()["importance"], res.json()["check_interval_s"], res.json()["grace_s"]) == ("normal", 300.0, 1800.0)

    seat = ctx.add_zone(
        name="대차 자리",
        kind="home",
        importance="normal",
        check_interval_s=120,
        grace_s=None,
        expected={"item": "cart", "min_count": 1, "max_count": 2},
        baseline_occupied=True,
    )
    assert (seat["check_interval_s"], seat["grace_s"]) == (120.0, 14400.0)  # 준 것은 그대로, 비운 것은 초기값
    assert seat["expected"] == {"item": "cart", "min_count": 1, "max_count": 2} and seat["baseline_occupied"] is True

    listed = ctx.client.get("/api/zones").json()["zones"]
    assert [z["name"] for z in listed] == ["비상구 앞", "통로", "대차 자리"]
    assert ctx.client.get(f"/api/zones/{seat['id']}").json() == seat
    assert {z.id for z in ctx.loop.zones()} == {z["id"] for z in listed}  # 루프에 곧바로 반영된다


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"polygon": [[0, 0], [10, 10]]}, "꼭짓점이 3개 이상"),
        ({"polygon": [[0, 0], [10, 10], [10, 0], [0, 5]]}, "엇갈립니다"),
        ({"polygon": [[0, 0], [5, 5], [10, 10]]}, "넓이가 없습니다"),
        ({"polygon": "네모"}, "숫자 쌍"),
        ({"polygon": None}, "숫자 쌍"),
        ({"name": "  "}, "이름"),
        ({"kind": "aisle"}, "keep_clear(비워 둘 곳)"),
        ({"importance": "urgent"}, "high(중요)"),
        ({"check_interval_s": 0}, "점검 주기"),
        ({"grace_s": -1}, "허용 시간"),
        ({"grace_s": "30분"}, "허용 시간"),
        ({"expected": {"item": "cart"}}, "지정석(home)에만"),
        ({"kind": "home", "expected": {"item": "cart", "min_count": 3, "max_count": 1}}, "최소 수량(3)"),
        ({"kind": "home", "expected": {"item": ""}}, "expected.item"),
        ({"kind": "home", "expected": {"item": "cart", "min_count": -1}}, "최소 수량"),
        ({"baseline_occupied": "yes"}, "baseline_occupied"),
    ],
)
def test_zone_create_rejects_bad_input_with_reason(ctx, change, message):
    body = {"name": "통로", "kind": "keep_clear", "importance": "normal", "polygon": SQUARE, **change}
    res = ctx.client.post("/api/zones", json=body)
    assert res.status_code == 422
    assert message in res.json()["detail"]
    assert ctx.client.get("/api/zones").json()["zones"] == []


def test_zone_create_needs_required_fields(ctx):
    assert "종류" in ctx.client.post("/api/zones", json={"name": "통로", "polygon": SQUARE}).json()["detail"]
    assert "다각형" in ctx.client.post("/api/zones", json={"name": "통로", "kind": "home"}).json()["detail"]
    assert "JSON 객체" in ctx.client.post("/api/zones", json=[1, 2]).json()["detail"]
    res = ctx.client.post("/api/zones", content=b"{not json", headers={"content-type": "application/json"})
    assert res.status_code == 422 and isinstance(res.json()["detail"], str)


def test_zone_update_and_delete(ctx):
    zone = ctx.add_zone()
    url = f"/api/zones/{zone['id']}"
    res = ctx.client.patch(url, json={"name": "비상구 앞(동쪽)", "grace_s": 600})
    assert res.status_code == 200
    changed = res.json()
    assert changed == {**zone, "name": "비상구 앞(동쪽)", "grace_s": 600.0}  # 본문에 없는 칸은 그대로

    # 중요도를 바꾸며 주기와 허용 시간을 비우면 새 초기값으로 채운다
    res = ctx.client.put(url, json={"importance": "normal", "check_interval_s": None, "grace_s": None})
    assert (res.json()["check_interval_s"], res.json()["grace_s"]) == (300.0, 1800.0)
    assert ctx.client.patch(url, json={"polygon": [[0, 0], [1, 1]]}).status_code == 422
    assert ctx.client.patch("/api/zones/z-none", json={"name": "x"}).status_code == 404
    assert ctx.client.get("/api/zones/z-none").status_code == 404

    res = ctx.client.delete(url)
    assert res.status_code == 200 and res.json() == {"deleted": True, "zone_id": zone["id"], "closed_events": []}
    assert ctx.client.get(url).status_code == 404
    assert ctx.client.delete(url).status_code == 404
    assert ctx.loop.zones() == ()


def test_deleting_zone_closes_its_open_event(ctx):
    zone = running_event(ctx)
    event_id = ctx.client.get("/api/state").json()["open_events"][0]["id"]
    res = ctx.client.delete(f"/api/zones/{zone['id']}")
    assert res.json()["closed_events"] == [event_id]
    assert ctx.client.get("/api/state").json()["open_events"] == []
    detail = ctx.client.get("/api/events/" + event_id.replace("#", "%23")).json()
    assert detail["open"] is False and detail["state"] == "resolved"
    assert detail["zone_deleted"] is True and detail["zone_name"] == "비상구 앞" and detail["zone"] is None
    assert [f["kind_label"] for f in detail["feedback"]] == ["구역이 지워짐"]


# ---------------------------------------------------------------- 기준 사진


def test_baseline_upload_list_and_restore(ctx):
    assert ctx.client.get("/api/baseline").json() == {"baseline": None, "ok": False, "error": None}
    assert ctx.client.get("/api/baseline/image").status_code == 404
    assert ctx.client.get("/api/baselines").json() == {"baselines": []}

    first = ctx.add_baseline(1)
    assert first["active"] is True and first["memo"] == "" and first["registered_at"] == iso(0)
    assert (first["width"], first["height"]) == (W, H) and first["warnings"] == []
    assert first["image_url"] == f"/api/baselines/{first['id']}/image"
    assert ctx.inspector.fitted == 1

    res = ctx.client.get("/api/baseline/image")
    assert res.status_code == 200 and res.headers["content-type"] == "image/png"
    assert np.array_equal(decode(res.content), picture(1))  # 올린 사진 그대로

    ctx.clock.set(at(5))
    res = ctx.client.post("/api/baseline/upload", params={"memo": "배치 바꿈"}, content=png(2))
    second = res.json()
    assert res.status_code == 201 and second["memo"] == "배치 바꿈" and second["registered_at"] == iso(5)
    current = ctx.client.get("/api/baseline").json()
    assert current["ok"] is True and current["baseline"]["id"] == second["id"]

    listed = ctx.client.get("/api/baselines").json()["baselines"]
    assert [(b["id"], b["active"]) for b in listed] == [(second["id"], True), (first["id"], False)]  # 최근 것부터
    assert np.array_equal(decode(ctx.client.get(first["image_url"]).content), picture(1))

    res = ctx.client.post(f"/api/baselines/{first['id']}/activate")
    assert res.status_code == 200 and res.json()["active"] is True and res.json()["id"] == first["id"]
    assert ctx.client.get("/api/baseline").json()["baseline"]["id"] == first["id"]
    assert np.array_equal(decode(ctx.client.get("/api/baseline/image").content), picture(1))
    assert ctx.inspector.fitted == 3
    assert ctx.client.post("/api/baselines/999/activate").status_code == 404
    assert ctx.client.get("/api/baselines/999/image").status_code == 404


def test_baseline_upload_rejects_non_image_and_too_large(tmp_path):
    ctx = Ctx(tmp_path, max_upload_bytes=1000)
    try:
        res = ctx.client.post("/api/baseline/upload", content=b"not an image")
        assert res.status_code == 422 and "사진으로 읽을 수 없습니다" in res.json()["detail"]
        assert ctx.client.post("/api/baseline/upload", content=b"").status_code == 422
        res = ctx.client.post("/api/baseline/upload", content=png(1))
        assert res.status_code == 413 and "너무 큽니다" in res.json()["detail"]
        assert ctx.client.get("/api/baselines").json() == {"baselines": []}
    finally:
        ctx.close()


def test_baseline_from_latest_photo(ctx):
    res = ctx.client.post("/api/baseline/from-latest")
    assert res.status_code == 409 and "사진이 없습니다" in res.json()["detail"]

    ctx.add_zone()
    assert ctx.feed(0).waiting == 1  # 기준이 없어 점검하지 않지만 최근 사진으로는 남는다
    res = ctx.client.post("/api/baseline/from-latest", json={"memo": "아침의 빈 상태"})
    assert res.status_code == 201 and res.json()["memo"] == "아침의 빈 상태" and res.json()["active"] is True
    assert np.array_equal(decode(ctx.client.get("/api/baseline/image").content), picture(0))
    assert ctx.client.get("/api/state").json()["loop"]["ready"] is True


def test_baseline_size_mismatch_is_warned(ctx):
    ctx.add_zone()
    ctx.feed(0)
    big = cv2.imencode(".png", np.zeros((H * 2, W * 2, 3), np.uint8))[1].tobytes()
    res = ctx.client.post("/api/baseline/upload", content=big)
    assert res.status_code == 201 and "크기" in res.json()["warnings"][0]


# ---------------------------------------------------------------- 사진


def test_latest_photo(ctx):
    assert ctx.client.get("/api/photos/latest").status_code == 404
    assert ctx.client.get("/api/photos/latest/info").json() == {"photo": None}
    running_event(ctx)
    res = ctx.client.get("/api/photos/latest")
    assert res.status_code == 200 and res.headers["content-type"] == "image/jpeg"
    assert res.headers["x-captured-at"] == iso(2) and res.headers["cache-control"] == "no-store"
    assert res.content[:2] == b"\xff\xd8" and decode(res.content).shape == (H, W, 3)
    # 화면 표시용: w를 주면 그 너비로 줄인 JPEG를 준다. 더 작은 사진은 키우지 않는다
    small = ctx.client.get("/api/photos/latest", params={"w": 80})
    assert small.headers["content-type"] == "image/jpeg" and decode(small.content).shape == (H // 2, 80, 3)
    assert decode(ctx.client.get("/api/photos/latest", params={"w": 4000}).content).shape == (H, W, 3)
    base = ctx.client.get("/api/baseline/image", params={"w": 80})
    assert base.headers["content-type"] == "image/jpeg" and decode(base.content).shape == (H // 2, 80, 3)
    assert ctx.client.get("/api/photos/latest", params={"w": 1}).status_code == 422
    event = ctx.client.get("/api/state").json()["open_events"][0]
    shot = ctx.client.get(event["url"]).json()["evidence"][0]
    assert decode(ctx.client.get(shot["url"], params={"w": 40}).content).shape == (H // 4, 40, 3)
    info = ctx.client.get("/api/photos/latest/info").json()["photo"]
    assert info == {"captured_at": iso(2), "name": "mem-2.png", "width": W, "height": H, "url": "/api/photos/latest"}


# ---------------------------------------------------------------- 사건


def test_event_list_filters(ctx):
    zone = running_event(ctx)
    other = ctx.add_zone(name="통로", importance="normal")
    ctx.inspector.script[(at(3), other["id"])] = Value.OBJECT_PRESENT
    ctx.feed(3, 4)  # 비상구 앞은 정상으로 돌아와 닫히고, 통로에 새 사건이 열린다(통로는 5분 주기라 3분의 사진만 본다)

    body = ctx.client.get("/api/events").json()
    assert body["total"] == 2
    assert [(e["zone_name"], e["state"]) for e in body["events"]] == [("통로", "watching"), ("비상구 앞", "resolved")]  # 최근 것부터
    assert [e["zone_name"] for e in ctx.client.get("/api/events", params={"order": "asc"}).json()["events"]] == ["비상구 앞", "통로"]

    opened = ctx.client.get("/api/events", params={"open_only": "true"}).json()["events"]
    assert [e["zone_id"] for e in opened] == [other["id"]]
    mine = ctx.client.get("/api/events", params={"zone_id": zone["id"]}).json()["events"]
    assert len(mine) == 1 and mine[0]["closed_at"] == iso(3) and mine[0]["duration_s"] == 120
    assert mine[0]["history"] == [{"at": iso(1), "value": "object_present", "label": "물건 있음"}]

    # 기간: 사건의 구간이 [start, end)와 겹치는 것
    early = ctx.client.get("/api/events", params={"start": iso(0), "end": iso(2.5)}).json()["events"]
    assert [e["zone_name"] for e in early] == ["비상구 앞"]
    late = ctx.client.get("/api/events", params={"start": iso(3.5)}).json()["events"]
    assert [e["zone_name"] for e in late] == ["통로"]
    assert ctx.client.get("/api/events", params={"limit": 1}).json()["events"][0]["zone_name"] == "통로"

    res = ctx.client.get("/api/events", params={"start": "어제"})
    assert res.status_code == 422 and "start" in res.json()["detail"]
    assert ctx.client.get("/api/events", params={"order": "up"}).status_code == 422


def test_event_detail_has_evidence_photos(ctx):
    zone = running_event(ctx)
    summary = ctx.client.get("/api/state").json()["open_events"][0]
    assert "#" in summary["id"] and "%23" in summary["url"]  # id의 '#'은 주소에서 %23으로 적는다
    res = ctx.client.get(summary["url"])
    assert res.status_code == 200
    detail = res.json()
    assert detail["id"] == summary["id"] and detail["zone"]["id"] == zone["id"] and detail["feedback"] == []
    assert [(o["captured_at"], o["label"]) for o in detail["observations"]] == [(iso(1), "물건 있음"), (iso(2), "물건 있음")]
    assert [(e["kind"], e["kind_label"], e["scope"]) for e in detail["evidence"]] == [
        ("opened", "열릴 때", "full"),
        ("opened", "열릴 때", "crop"),
        ("notified", "알릴 때", "full"),
        ("notified", "알릴 때", "crop"),
    ]
    full, crop = detail["evidence"][0], detail["evidence"][1]
    assert full["captured_at"] == iso(1) and full["box"] is None and full["scope_label"] == "화면 전체"
    x0, y0, x1, y1 = crop["box"]
    assert (x0, y0) < (20, 30) and (x1, y1) > (140, 100)  # 구역에 여유를 둔 상자

    res = ctx.client.get(full["url"])
    assert res.status_code == 200 and res.headers["content-type"] == "image/jpeg"
    assert decode(res.content).shape == (H, W, 3)
    assert decode(ctx.client.get(crop["url"]).content).shape == (y1 - y0, x1 - x0, 3)

    assert ctx.client.get(summary["url"] + "/evidence/99999").status_code == 404
    assert ctx.client.get("/api/events/z-none%231").status_code == 404
    assert ctx.client.get("/api/events/z-none%231/evidence/1").status_code == 404


def test_acknowledge_stops_renotify_and_is_saved(ctx):
    running_event(ctx)
    url = ctx.client.get("/api/state").json()["open_events"][0]["url"]
    ctx.tick(63)  # 1시간이 지나 다시 알린다
    assert [n["kind"] for n in ctx.client.get("/api/notices").json()["notices"]] == ["repeat", "first"]

    res = ctx.client.post(url + "/ack")
    assert res.status_code == 200
    body = res.json()
    assert body["acknowledged_at"] == iso(63) and body["open"] is True and body["state"] == "needs_check"  # 닫지는 않는다

    ctx.tick(63 + 61)
    ctx.tick(63 + 300)
    assert len(ctx.client.get("/api/notices").json()["notices"]) == 2  # 다시 알림이 멈췄다

    detail = ctx.client.get(url).json()
    assert detail["acknowledged_at"] == iso(63)
    assert [(f["kind"], f["kind_label"], f["at"]) for f in detail["feedback"]] == [("acknowledged", "확인함", iso(63))]
    assert ctx.client.post(url + "/ack").json()["acknowledged_at"] == iso(63)  # 두 번째 누름은 그대로다
    assert len(ctx.client.get(url).json()["feedback"]) == 1
    assert ctx.store.load_rule_state("events")["events"][0]["acknowledged_at"] == iso(63)  # 사건 규칙의 상태에도 남는다

    assert ctx.client.post("/api/events/z-none%231/ack").status_code == 404


def test_acknowledge_before_notice_is_refused(ctx):
    ctx.add_zone(importance="normal")
    ctx.add_baseline()
    ctx.inspector.script = {at(0): Value.OBJECT_PRESENT}
    ctx.feed(0)
    event = ctx.client.get("/api/state").json()["open_events"][0]
    assert event["state"] == "watching"
    res = ctx.client.post(event["url"] + "/ack")
    assert res.status_code == 409 and "알린 적 없는" in res.json()["detail"]


def test_review_feedback_is_saved_without_closing_event(ctx):
    running_event(ctx)
    url = ctx.client.get("/api/state").json()["open_events"][0]["url"]
    ctx.clock.set(at(10))
    res = ctx.client.post(url + "/feedback", json={"kind": "occlusion_only", "memo": "지게차가 앞에 서 있었음"})
    assert res.status_code == 201
    saved = res.json()
    assert saved["kind"] == "occlusion_only" and saved["kind_label"] == "가림일 뿐" and saved["at"] == iso(10)
    assert ctx.client.post(url + "/feedback", json={"kind": "false_alarm"}).status_code == 201
    assert ctx.client.post(url + "/feedback", json={"kind": "confirmed", "memo": None}).status_code == 201

    detail = ctx.client.get(url).json()
    assert [(f["kind"], f["memo"]) for f in detail["feedback"]] == [
        ("occlusion_only", "지게차가 앞에 서 있었음"),
        ("false_alarm", ""),
        ("confirmed", ""),
    ]
    assert detail["open"] is True and detail["closed_at"] is None  # 사건을 닫지 않는다
    assert [f.kind for f in ctx.store.list_feedback(detail["id"])] == ["occlusion_only", "false_alarm", "confirmed"]

    for bad in ({"kind": "acknowledged"}, {"kind": "wrong"}, {"memo": "종류 없음"}, ["confirmed"]):
        res = ctx.client.post(url + "/feedback", json=bad)
        assert res.status_code == 422 and "confirmed(실제로 맞음)" in res.json()["detail"]
    assert ctx.client.post(url + "/feedback", json={"kind": "confirmed", "memo": "가" * 2001}).status_code == 422
    assert ctx.client.post("/api/events/z-none%231/feedback", json={"kind": "confirmed"}).status_code == 404


def test_observation_list(ctx):
    zone = running_event(ctx)
    body = ctx.client.get("/api/observations").json()
    assert body["total"] == 3
    assert [(o["captured_at"], o["value"], o["zone_id"]) for o in body["observations"]] == [
        (iso(2), "object_present", zone["id"]),
        (iso(1), "object_present", zone["id"]),
        (iso(0), "normal", zone["id"]),
    ]
    assert set(body["observations"][0]) == {"zone_id", "value", "label", "group", "reason", "reason_label", "confidence", "judge", "captured_at", "note", "evidence"}
    asc = ctx.client.get("/api/observations", params={"zone_id": zone["id"], "start": iso(1), "end": iso(2), "order": "asc"}).json()
    assert [o["captured_at"] for o in asc["observations"]] == [iso(1)]  # 끝은 포함하지 않는다
    assert ctx.client.get("/api/observations", params={"zone_id": "z-none"}).json() == {"total": 0, "observations": []}
    assert len(ctx.client.get("/api/observations", params={"limit": 2}).json()["observations"]) == 2
    assert ctx.client.get("/api/observations", params={"start": "x"}).status_code == 422


# ---------------------------------------------------------------- 알림


def test_notices_list_and_mark_seen(ctx):
    zone = running_event(ctx)
    ctx.tick(63)
    body = ctx.client.get("/api/notices").json()
    assert body["unseen"] == 2
    repeat, first = body["notices"]
    assert first["kind_label"] == "확인 필요" and first["at"] == iso(2) and first["seen"] is False
    assert first["zone_id"] == zone["id"] and first["zone_name"] == "비상구 앞" and first["importance"] == "high"
    assert first["text"] == "비상구 앞 · 물건 있음 · 확인 필요" and repeat["text"].endswith("다시 알림")
    assert ctx.client.get(first["event_url"]).status_code == 200
    assert len(ctx.client.get("/api/notices", params={"limit": 1}).json()["notices"]) == 1

    res = ctx.client.post("/api/notices/seen", json={"ids": [first["id"]]})
    assert res.json() == {"marked": 1, "unseen": 1}
    unseen = ctx.client.get("/api/notices", params={"unseen_only": "true"}).json()["notices"]
    assert [n["id"] for n in unseen] == [repeat["id"]]
    assert ctx.client.get("/api/state").json()["unseen_notices"] == 1

    assert ctx.client.post("/api/notices/seen").json() == {"marked": 1, "unseen": 0}  # 본문이 없으면 전부
    assert ctx.client.post("/api/notices/seen", json={"ids": []}).json() == {"marked": 0, "unseen": 0}
    assert ctx.client.post("/api/notices/seen", json={"ids": ["1"]}).status_code == 422
    assert all(n["seen"] for n in ctx.client.get("/api/notices").json()["notices"])


# ---------------------------------------------------------------- 리포트


def test_report_for_period(ctx):
    zone = running_event(ctx)
    ctx.feed(3)  # 정상으로 돌아와 사건이 닫힌다
    res = ctx.client.get("/api/report", params={"start": iso(0), "end": iso(4), "at": [iso(1.5), iso(3.5)]})
    assert res.status_code == 200
    body = res.json()
    assert (body["start"], body["end"], body["requested_end"], body["now"]) == (iso(0), iso(3), iso(4), iso(3))  # 지금까지만 센다
    (z,) = body["zones"]
    assert z["zone_id"] == zone["id"] and z["zone_name"] == "비상구 앞"
    assert [(s["start"], s["end"], s["label"], s["photos"]) for s in z["timeline"]] == [
        (iso(0), iso(1), "정상", 1),
        (iso(1), iso(3), "물건 있음", 2),
    ]
    assert z["abnormal_seconds"] == 120 and z["seconds"]["normal"] == 60
    assert z["normal_rate"] == pytest.approx(1 / 3)
    assert z["normal_rate_basis"]["judged_seconds"] == 180 and "분모에서 뺐다" in z["normal_rate_basis"]["note"]
    assert z["photos"] == {"total": 3, "normal": 1, "abnormal": 2, "unseen": 0} and z["unseen_photo_ratio"] == 0
    assert z["events"]["total"] == 1 and z["events"]["resolved"] == 1 and z["events"]["notified"] == 1
    assert z["longest_event"]["seconds"] == 120 and z["longest_event"]["state"] == "resolved"
    assert body["totals"]["abnormal_seconds"] == 120 and body["totals"]["zones"] == 1
    first, second = body["snapshots"]
    assert first["zones"][0]["label"] == "물건 있음" and first["in_period"] is True
    assert second["in_period"] is False and second["zones"][0]["label"] == "기록 없음"

    # 기간을 비우면 지금까지의 24시간. 기간 전의 관측이 시작할 때의 값이 된다
    body = ctx.client.get("/api/report").json()
    assert body["end"] == iso(3) and body["period_seconds"] == 24 * 3600
    assert body["zones"][0]["seconds"]["no_record"] == 24 * 3600 - 180
    later = ctx.client.get("/api/report", params={"start": iso(2.5), "end": iso(3)}).json()
    assert later["zones"][0]["timeline"][0]["label"] == "물건 있음" and later["zones"][0]["timeline"][0]["start"] == iso(2.5)

    assert ctx.client.get("/api/report", params={"zone_id": zone["id"]}).json()["totals"]["zones"] == 1
    assert ctx.client.get("/api/report", params={"zone_id": "z-none"}).status_code == 404
    assert ctx.client.get("/api/report", params={"start": iso(5), "end": iso(1)}).status_code == 422
    assert ctx.client.get("/api/report", params={"end": "언젠가"}).status_code == 422


def test_report_finds_last_observation_long_before_period(ctx):
    running_event(ctx)
    ctx.tick(600)  # 사진이 끊긴 채 10시간이 지났다
    body = ctx.client.get("/api/report", params={"start": iso(500), "end": iso(600)}).json()
    labels = [s["label"] for s in body["zones"][0]["timeline"]]
    assert labels == ["사진 없음"]  # '기록 없음'이 아니다


# ---------------------------------------------------------------- 등록·삭제 잠금


def test_lock_refuses_changes_but_allows_reading_and_acknowledging(locked, tmp_path):
    ctx = locked
    # 잠긴 서버의 자료는 서버 밖에서(명령줄, 저장소) 채운다
    from zonecheck.core.types import Importance, Zone, ZoneKind

    zone = Zone("z-exit", "비상구 앞", ZoneKind.KEEP_CLEAR, Importance.HIGH, tuple((float(x), float(y)) for x, y in SQUARE), timedelta(minutes=1), timedelta(0))
    ctx.loop.save_zone(zone)
    first = ctx.loop.register_baseline(picture(999))
    ctx.inspector.script = {at(1): Value.OBJECT_PRESENT, at(2): Value.OBJECT_PRESENT}
    ctx.feed(0, 1, 2)

    refused = [
        ctx.client.post("/api/zones", json={"name": "통로", "kind": "keep_clear", "polygon": SQUARE}),
        ctx.client.put("/api/zones/z-exit", json={"name": "바꿈"}),
        ctx.client.patch("/api/zones/z-exit", json={"name": "바꿈"}),
        ctx.client.delete("/api/zones/z-exit"),
        ctx.client.post("/api/baseline/upload", content=png(1)),
        ctx.client.post("/api/baseline/from-latest"),
        ctx.client.post(f"/api/baselines/{first.id}/activate"),
        ctx.client.post("/api/replay/start", json={"folder": str(tmp_path)}),
        ctx.client.post("/api/replay/pause"),
        ctx.client.post("/api/replay/resume"),
        ctx.client.post("/api/replay/speed", json={"speed": 10}),
        ctx.client.post("/api/replay/stop"),
    ]
    assert [r.status_code for r in refused] == [403] * len(refused)
    assert all("잠겨" in r.json()["detail"] for r in refused)
    assert [z.name for z in ctx.store.list_zones()] == ["비상구 앞"] and len(ctx.store.list_baselines("cam-1")) == 1

    state = ctx.client.get("/api/state").json()
    assert state["locked"] is True and ctx.client.get("/api/meta").json()["settings"]["locked"] is True
    for url in ("/api/zones", "/api/baseline", "/api/baseline/image", "/api/baselines", "/api/photos/latest",
                "/api/events", "/api/observations", "/api/notices", "/api/report", "/api/replay", "/api/replay/bundles"):  # fmt: skip
        assert ctx.client.get(url).status_code == 200, url
    event_url = state["open_events"][0]["url"]
    assert ctx.client.post(event_url + "/ack").status_code == 200
    assert ctx.client.post(event_url + "/feedback", json={"kind": "confirmed"}).status_code == 201
    assert ctx.client.post("/api/notices/seen").status_code == 200


# ---------------------------------------------------------------- 재생 조작


def write_bundle(folder: Path, minutes=(0, 1, 2)) -> Path:
    folder.mkdir(parents=True)
    for m in minutes:
        cv2.imencode(".png", picture(int(m)))[1].tofile(str(folder / f"{at(m):%Y%m%d_%H%M%S}.png"))
    return folder


def test_replay_start_pause_resume_stop(ctx, tmp_path):
    bundle = write_bundle(tmp_path / "묶음")
    ctx.add_zone()
    ctx.add_baseline()
    idle = ctx.client.get("/api/replay").json()
    assert idle["source"]["kind"] == "none" and idle["default_speed"] == 60 and idle["locked"] is False
    assert ctx.client.post("/api/replay/pause").status_code == 409
    assert "재생 중인" in ctx.client.post("/api/replay/stop").json()["detail"]

    res = ctx.client.post("/api/replay/start", json={"folder": str(bundle), "speed": 0.001})
    assert res.status_code == 200
    body = res.json()
    assert body["warnings"] == [] and body["imported"] is None
    src = body["source"]
    assert (src["kind"], src["label"], src["folder"]) == ("replay", "재생기", str(bundle))
    assert (src["total"], src["done"], src["remaining"]) == (3, 0, 3)
    assert (src["first_at"], src["last_at"], src["next_at"]) == (iso(0), iso(2), iso(0))
    assert src["speed"] == 0.001 and src["paused"] is False and src["finished"] is False
    assert body["clock"]["kind"] == "scaled" and body["now"].startswith(iso(0)[:16])

    assert ctx.loop.step().processed == 1
    state = ctx.client.get("/api/state").json()["loop"]
    assert state["source"]["done"] == 1 and state["source"]["next_at"] == iso(1)

    paused = ctx.client.post("/api/replay/pause").json()
    assert paused["source"]["paused"] is True and paused["clock"]["kind"] == "frozen"
    res = ctx.client.post("/api/replay/speed", json={"speed": 1e9})
    assert res.status_code == 200 and res.json()["source"]["speed"] == 1e9
    assert ctx.client.post("/api/replay/speed", json={"speed": 0}).status_code == 422
    assert ctx.client.post("/api/replay/speed", json={"speed": "빠르게"}).status_code == 422
    resumed = ctx.client.post("/api/replay/resume").json()
    assert resumed["source"]["paused"] is False and resumed["clock"] == {"kind": "scaled", "label": "가상 시각(배속)", "speed": 1e9}
    time.sleep(0.05)
    assert ctx.loop.step().processed == 2
    done = ctx.client.get("/api/replay").json()
    assert done["source"]["finished"] is True and done["source"]["remaining"] == 0 and done["clock"]["kind"] == "frozen"
    assert ctx.client.post("/api/replay/resume").status_code == 409

    again = ctx.client.post("/api/replay/start", json={"folder": str(bundle)}).json()
    assert len(again["warnings"]) == 1 and again["source"]["speed"] == 60  # 배속을 비우면 설정값
    stopped = ctx.client.post("/api/replay/stop").json()
    assert stopped["source"]["kind"] == "none" and stopped["clock"]["kind"] == "frozen"


def test_replay_start_rejects_bad_input(ctx, tmp_path):
    for body in ({}, {"folder": ""}, {"folder": str(tmp_path / "없는폴더")}, {"folder": str(tmp_path), "speed": "x"}, []):
        res = ctx.client.post("/api/replay/start", json=body)
        assert res.status_code == 422 and isinstance(res.json()["detail"], str)
    empty = tmp_path / "빈폴더"
    empty.mkdir()
    res = ctx.client.post("/api/replay/start", json={"folder": str(empty)})
    assert res.status_code == 422 and "촬영 시각을 아는 사진이 없습니다" in res.json()["detail"]
    assert ctx.client.post("/api/replay/start", json={"folder": str(empty), "import_scene": True}).status_code == 422
    assert ctx.client.get("/api/replay").json()["source"]["kind"] == "none"


def test_replay_bundles_and_scene_import(tmp_path):
    root = tmp_path / "묶음들"
    write_bundle(root / "하루치")
    scene = root / "장면"
    scene.mkdir()
    cv2.imencode(".png", picture(999))[1].tofile(str(scene / "before.png"))
    cv2.imencode(".png", picture(1))[1].tofile(str(scene / "after-01.png"))
    doc = {
        "zones": [{"id": "aisle", "name": "통로", "kind": "keep_clear", "importance": "high", "polygon": SQUARE}],
        "references": ["before.png"],
        "photos": [{"file": "after-01.png", "captured_at": iso(5)}],
    }
    (scene / "scene.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    (root / "빈폴더").mkdir()
    ctx = Ctx(tmp_path, bundles_dir=root)
    try:
        body = ctx.client.get("/api/replay/bundles").json()
        assert body["bundles_dir"] == str(root)
        assert [(b["name"], b["photos"], b["is_scene"]) for b in body["bundles"]] == [("장면", 2, True), ("하루치", 3, False)]

        # 묶음 폴더 아래의 이름만 줘도 된다. 장면의 구역과 기준 사진을 먼저 등록한다
        res = ctx.client.post("/api/replay/start", json={"folder": "장면", "speed": 0.001, "import_scene": True})
        assert res.status_code == 200, res.text
        body = res.json()
        assert [z["id"] for z in body["imported"]["zones"]] == ["aisle"] and body["imported"]["baseline"]["active"] is True
        assert body["source"]["total"] == 1 and body["warnings"] == []
        assert ctx.loop.step().processed == 1  # 첫 사진의 시각에서 시작한다
        state = ctx.client.get("/api/state").json()
        assert state["zones"][0]["name"] == "통로" and state["zones"][0]["latest"]["label"] == "정상"
        assert state["loop"]["last_captured_at"] == iso(5)
    finally:
        ctx.close()


def test_replay_bundles_without_setting(ctx):
    assert ctx.client.get("/api/replay/bundles").json() == {"bundles_dir": None, "bundles": []}
    assert ServiceSettings().bundles_dir.parts[-2:] == ("runs", "bundles")  # 초기값은 저장소의 runs/bundles


# ---------------------------------------------------------------- 화면 파일과 서버의 수명


def test_static_page_and_unknown_api(ctx):
    res = ctx.client.get("/")
    assert res.status_code == 200 and "text/html" in res.headers["content-type"]
    assert 'src="dashboard.js"' in res.text
    # 네 쪽과 그 쪽이 부르는 파일이 모두 있고, 외부 주소에서 불러오는 것이 없다
    pages = ["index.html", "zones.html", "events.html", "report.html"]
    files = set(pages)
    for page in pages:
        html = ctx.client.get(f"/{page}").text
        files.update(re.findall(r'(?:src|href)="([\w.-]+\.(?:js|css|html))"', html))
    for name in sorted(files):
        res = ctx.client.get(f"/{name}")
        assert res.status_code == 200, name
        text = res.text.replace("http://www.w3.org/2000/svg", "")  # SVG의 이름표는 불러오는 주소가 아니다
        assert "http://" not in text and "https://" not in text, name
        for word in ("위반", "폴리곤", "베이스라인", "임계값"):  # 화면에 개발 용어를 내지 않는다
            assert word not in res.text, (name, word)
    assert {"common.js", "dashboard.js", "zones.js", "events.js", "report.js", "replay.js", "app.css"} <= files
    assert "/api/state" in ctx.client.get("/common.js").text
    assert ctx.client.get("/common.js").headers["cache-control"] == "no-cache"  # 고친 화면 파일이 바로 보인다
    res = ctx.client.get("/api/nothing/here")
    assert res.status_code == 404 and res.json() == {"detail": "없는 API입니다: /api/nothing/here"}
    assert ctx.client.get("/docs").status_code == 404 and ctx.client.get("/redoc").status_code == 404
    paths = ctx.client.get("/api/openapi.json").json()["paths"]
    assert "/api/state" in paths and "/api/events/{event_id}/ack" in paths


def test_server_starts_and_stops_loop_thread(tmp_path):
    settings = ServiceSettings(data_dir=tmp_path / "data", loop_sleep_s=0.01)
    app = create_app(settings)
    loop = app.state.loop
    assert not loop.running
    with TestClient(app) as client:
        assert loop.running
        deadline = time.monotonic() + 10
        while client.get("/api/state").json()["loop"]["steps"] < 2 and time.monotonic() < deadline:
            time.sleep(0.05)
        state = client.get("/api/state").json()
        assert state["loop"]["running"] is True and state["loop"]["steps"] >= 2
        assert state["loop"]["clock"]["kind"] == "system" and state["loop"]["inspector"].startswith("aligned/")
        zone = client.post("/api/zones", json={"name": "통로", "kind": "keep_clear", "polygon": SQUARE}).json()
        assert client.get("/api/state").json()["zones"][0]["id"] == zone["id"]
    assert not loop.running
    assert (tmp_path / "data" / "zonecheck.db").is_file()


def test_settings_from_env(tmp_path):
    env = {
        "ZONECHECK_DATA_DIR": str(tmp_path / "d"),
        "ZONECHECK_PORT": "9001",
        "ZONECHECK_LOCK_REGISTRATION": "yes",
        "ZONECHECK_EVIDENCE_SCOPE": "crop",
        "ZONECHECK_EVIDENCE_RETENTION_DAYS": "7",
        "ZONECHECK_REPLAY_SPEED": "120",
        "ZONECHECK_BUNDLES_DIR": str(tmp_path / "b"),
        "ZONECHECK_LOOP_SLEEP_S": "",
    }
    s = ServiceSettings.from_env(env, port=None, host="0.0.0.0")
    assert s.data_dir == tmp_path / "d" and s.port == 9001 and s.host == "0.0.0.0"
    assert s.lock_registration is True and s.evidence_scope == "crop" and s.evidence_retention_days == 7.0
    assert s.replay_speed == 120.0 and s.bundles_dir == tmp_path / "b" and s.loop_sleep_s == 1.0
    assert s.evidence_dir == tmp_path / "d" / "evidence" and s.latest_path.name == "latest.jpg"
    assert s.database_url.startswith("sqlite:///") and s.database_url.endswith("/d/zonecheck.db")

    d = ServiceSettings.from_env({})
    assert d.host == "127.0.0.1" and d.data_dir.name == "runs" and d.lock_registration is False
    assert d.evidence_scope == "both" and d.evidence_retention_days == 30.0
    with pytest.raises(ValueError):
        ServiceSettings.from_env({"ZONECHECK_PORT": "팔천"})
    with pytest.raises(ValueError):
        ServiceSettings.from_env({"ZONECHECK_LOCK_REGISTRATION": "maybe"})
    with pytest.raises(ValueError):
        ServiceSettings(evidence_scope="none")
