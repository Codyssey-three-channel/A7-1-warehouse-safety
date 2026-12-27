"""변화 감지 게이트: 비교 로직과 점검 경로 연결(재사용·shadow·안전 조건)."""

from __future__ import annotations

import datetime as dt
import io

import numpy as np
import pytest
from PIL import Image
from sqlalchemy import select

from app.core import config as cfg_mod
from app.core import database as db_mod
from app.core.config import Settings
from app.core.security import utcnow
from app.models import Camera, Event, Inspection, ObjectProfile, Zone
from app.services import adapters
from app.services.change_gate import _blur, compare_frames, is_usable_photo, parse_ignore_rects
from app.services.inspection_service import ingest_frame_and_evaluate
from app.services.demo_scenes import demo_frame
from tests.conftest import get_demo_user_headers

EXIT_BOX = {"class_name": "cardboard_box", "confidence": 0.92, "bbox_xyxy": [500.0, 360.0, 670.0, 515.0], "mask_polygon": None}


def frame(scene: str = "exit_normal", *, seed: int = 0, gain: float = 1.0, roll: int = 0, edit=None) -> bytes:
    """3D 시연 장면에 센서 잡음을 얹은 JPEG."""
    a = np.asarray(Image.open(io.BytesIO(demo_frame(scene))).convert("RGB"), dtype=np.float32).copy()
    if edit:
        edit(a)
    a = np.roll(a, roll, axis=1) * gain + np.random.default_rng(seed).normal(0, 3, a.shape)
    buf = io.BytesIO()
    Image.fromarray(a.clip(0, 255).astype("uint8")).save(buf, "JPEG", quality=88)
    return buf.getvalue()


# ---- 비교 로직 ----


@pytest.mark.parametrize("gain", [1.0, 0.85, 1.12])
def test_noise_and_global_brightness_are_not_change(gain):
    assert compare_frames(frame(seed=1), frame(seed=2, gain=gain)).unchanged


@pytest.mark.parametrize("scene", ["exit_blocked", "exit_person", "exit_carrying"])
def test_new_object_is_change_in_both_directions(scene):
    assert compare_frames(frame(seed=1), frame(scene, seed=2)).reason == "CHANGED"
    assert compare_frames(frame(scene, seed=1), frame(seed=2)).reason == "CHANGED"


def test_covered_lens_is_not_usable_even_with_soft_shading_and_timestamp():
    w, h = 1280, 720
    x = np.linspace(-1, 1, w)[None, :] ** 2 + np.linspace(-1, 1, h)[:, None] ** 2
    a = 150 - 18 * x[..., None] + np.random.default_rng(0).normal(0, 3, (h, w, 3))
    a[10:40, 10:260:6] = 255  # 화면에 찍히는 시각
    assert a.mean(axis=2).std() >= 5
    buf = io.BytesIO()
    Image.fromarray(a.clip(0, 255).astype("uint8")).save(buf, "JPEG", quality=88)
    assert not is_usable_photo(buf.getvalue())
    assert is_usable_photo(frame(seed=1)) and is_usable_photo(frame(seed=1, gain=0.4))


def test_partly_covered_blurry_lens_is_not_usable():
    """온통 흐린데 한쪽에서 빛이 새면 평균 무늬는 기준을 넘는다. 보이는 칸이 거의 없으면 볼 수 없는 사진이다 (이슈 105)."""
    def haze(a):
        h, w = a.shape[:2]
        shade = 110 + 30 * np.linspace(0, 1, w)[None, :, None]
        leak = np.clip((np.linspace(0, 1, w) - 0.8) * 20, 0, 1)[None, :, None] * 90 * (np.arange(h) // 12 % 2)[:, None, None]
        a[:] = shade + leak

    photo = frame(seed=1, edit=haze)
    gray = np.asarray(Image.open(io.BytesIO(photo)).convert("RGB").resize((320, 180), Image.Resampling.BOX), dtype=np.float32).mean(axis=2)
    assert np.abs(gray - _blur(gray, 6))[14:165].mean() >= 1.0  # 예전 기준으로는 멀쩡한 사진이었다
    assert not is_usable_photo(photo)


@pytest.mark.parametrize(("share", "usable"), [(0.3, True), (0.5, True), (0.9, False)])
def test_share_of_the_view_blocked_by_a_close_object(share, usable):
    def hand(a):
        a[:, : int(a.shape[1] * share)] = (150, 105, 85)

    assert is_usable_photo(frame(seed=1, edit=hand)) is usable


def test_uncertain_frames_require_detection():
    ref = frame(seed=1)
    assert compare_frames(ref, frame(seed=2, roll=40)).reason == "CAMERA_MOVED"
    assert compare_frames(ref, frame(seed=2, gain=0.05)).reason == "LOW_QUALITY"
    assert compare_frames(ref, b"not an image").reason == "DECODE_FAILED"
    small = io.BytesIO()
    Image.open(io.BytesIO(ref)).resize((640, 360)).save(small, "JPEG")
    assert compare_frames(ref, small.getvalue()).reason == "SIZE_CHANGED"


def test_ignore_rect_hides_only_that_region():
    def clock(a):
        a[2:30, 900:1200] = 255

    ref, cur = frame(seed=1), frame(seed=2, edit=clock)
    assert not compare_frames(ref, cur).unchanged
    assert compare_frames(ref, cur, parse_ignore_rects("0,0,1,0.05")).unchanged
    assert not compare_frames(ref, frame("exit_blocked", seed=2, edit=clock), parse_ignore_rects("0,0,1,0.05")).unchanged


def test_bad_ignore_rect_fails_at_startup():
    with pytest.raises(ValueError):
        Settings(change_gate_ignore_rects="0,0,2,1")


# ---- 점검 경로 ----


class CountingDetector:
    model_id = "mock-counting"
    model_version = "1"

    def __init__(self, dets):
        self.dets, self.calls = dets, 0

    def detect(self, image_bytes, conf_threshold, *, hint_detections=None):
        self.calls += 1
        return [dict(d) for d in self.dets]


@pytest.fixture()
def gate(demo_client, monkeypatch):
    """mode를 받아 CAM-01에 프레임을 넣는 함수를 돌려준다. 시드 이벤트와 섞이지 않게 미래 시각을 쓴다."""
    start = utcnow() + dt.timedelta(hours=1)

    class Gate:
        client = demo_client
        detector = CountingDetector([EXIT_BOX])
        n = 0

        def mode(self, value, **env):
            monkeypatch.setenv("CHANGE_GATE_MODE", value)
            # 시드의 CAM-01은 중요 구역을 본다. 다시 쓰기 자체를 시험하려고 일반 카메라처럼 둔다
            env = {"CHANGE_GATE_IMPORTANT_MAX_REUSE_SEC": 1800, **env}
            for k, v in env.items():
                monkeypatch.setenv(k, str(v))
            cfg_mod.get_settings.cache_clear()

        def send(self, image, minute, **kw):
            Gate.n += 1
            with db_mod.SessionLocal() as db:
                cam = db.scalar(select(Camera).where(Camera.name.contains("CAM-01")))
                res = ingest_frame_and_evaluate(
                    db, site_id=cam.site_id, camera=cam, image_bytes=image,
                    captured_at=start + dt.timedelta(minutes=minute), idempotency_key=f"gate-{Gate.n}", **kw,
                )
                db.commit()
                return res

    g = Gate()
    adapters.set_detector_adapter(g.detector)
    yield g
    adapters.reset_adapters()


def test_off_always_detects(gate):
    gate.mode("off")
    gate.send(frame(seed=1), 0)
    assert gate.send(frame(seed=2), 5)["detection_source"] == "DETECTOR"
    assert gate.detector.calls == 2


def test_reuse_skips_detector_but_keeps_violation(gate):
    """변화 없음은 '정상'이 아니다: 막힌 비상구는 추론을 생략해도 계속 위반이고 이벤트가 갱신된다."""
    gate.mode("on")
    first = gate.send(frame("exit_blocked", seed=1), 0)
    second = gate.send(frame("exit_blocked", seed=2), 5)
    assert gate.detector.calls == 1
    assert second["detection_source"] == "REUSED"
    assert first["verdict"] == second["verdict"] == "VIOLATION_CANDIDATE"
    with db_mod.SessionLocal() as db:
        insp = db.get(Inspection, second["inspection_id"])
        assert insp.detection_ref_inspection_id == first["inspection_id"] and insp.change_score < 1
        assert insp.model_id == "mock-counting"
        ev = db.get(Event, second["events_created"][0])
        assert ev.occurrence_count >= 2


def test_rules_are_reevaluated_on_reuse(gate):
    gate.mode("on")
    gate.send(frame("exit_blocked", seed=1), 0)
    with db_mod.SessionLocal() as db:
        for z in db.scalars(select(Zone)).all():
            z.is_active = False
        db.commit()
    res = gate.send(frame("exit_blocked", seed=2), 5)
    assert (res["detection_source"], res["verdict"]) == ("REUSED", "NORMAL")


def test_change_triggers_detection_and_moves_reference(gate):
    gate.mode("on")
    gate.detector.dets = []
    gate.send(frame(seed=1), 0)
    gate.detector.dets = [EXIT_BOX]
    assert gate.send(frame("exit_blocked", seed=2), 5)["verdict"] == "VIOLATION_CANDIDATE"
    # 알림이 걸린 두 번째 관측은 같은 화면이어도 실제로 탐지한다
    assert gate.send(frame("exit_blocked", seed=3), 10)["change_gate_reason"] == "PENDING_ALERT"
    assert gate.send(frame("exit_blocked", seed=4), 15)["detection_source"] == "REUSED"
    assert gate.detector.calls == 3


def test_reuse_does_not_extend_reference_age(gate):
    gate.mode("on", CHANGE_GATE_MAX_REUSE_SEC=600)
    sources = [gate.send(frame(seed=i), 5 * i)["detection_source"] for i in range(4)]
    assert sources == ["DETECTOR", "REUSED", "DETECTOR", "REUSED"]


def test_conditions_that_force_detection(gate):
    gate.mode("on")
    gate.detector.dets = [{**EXIT_BOX, "confidence": 0.45}]  # AMBIGUOUS
    gate.send(frame(seed=1), 0)
    assert gate.send(frame(seed=2), 1)["change_gate_reason"] == "REFERENCE_AMBIGUOUS"
    gate.detector.dets = [EXIT_BOX]
    gate.send(frame(seed=3), 2)
    assert gate.send(frame(seed=4), 3, uploaded=True)["detection_source"] == "DETECTOR"
    gate.mode("on", DETECTOR_CONF_THRESHOLD=0.5)
    assert gate.send(frame(seed=5), 4)["change_gate_reason"] == "MODEL_CHANGED"
    # 늦게 도착한 과거 프레임을 미래의 탐지 결과로 판정하지 않는다
    assert gate.send(frame(seed=6), -1)["detection_source"] == "DETECTOR"


def test_camera_with_important_zone_always_detects_by_default(gate):
    """기본값은 켜짐이고, 중요 구역을 보는 카메라만 사진마다 탐지한다 (A15)."""
    settings = Settings(_env_file=None)
    assert (settings.change_gate_mode, settings.change_gate_important_max_reuse_sec) == ("on", 0)
    gate.mode("on", CHANGE_GATE_IMPORTANT_MAX_REUSE_SEC=0)
    gate.send(frame(seed=1), 0)
    assert gate.send(frame(seed=2), 1)["change_gate_reason"] == "IMPORTANT_ZONE"
    gate.mode("on", CHANGE_GATE_IMPORTANT_MAX_REUSE_SEC=120)
    assert gate.send(frame(seed=3), 2)["detection_source"] == "REUSED"
    assert gate.send(frame(seed=4), 4)["change_gate_reason"] == "REFERENCE_EXPIRED"
    with db_mod.SessionLocal() as db:
        for z in db.scalars(select(Zone)):
            z.is_priority_safety = False
        for o in db.scalars(select(ObjectProfile)):
            o.importance = "NORMAL"
        db.commit()
    gate.mode("on", CHANGE_GATE_IMPORTANT_MAX_REUSE_SEC=0)
    assert gate.send(frame(seed=5), 5)["detection_source"] == "REUSED"


def test_simulated_detections_never_become_reference(gate):
    gate.mode("on")
    gate.send(frame(seed=1), 0, hint_detections=[EXIT_BOX])
    assert gate.send(frame(seed=2), 1)["change_gate_reason"] == "NO_REFERENCE"


def test_ignore_rect_overlapping_zone_is_dropped(gate):
    gate.mode("on", CHANGE_GATE_IGNORE_RECTS="0,0,1,1")
    gate.send(frame(seed=1), 0)
    assert gate.send(frame("exit_blocked", seed=2), 5)["change_gate_reason"] == "CHANGED"


def test_shadow_always_detects_and_reports_mismatch(gate):
    gate.mode("shadow")
    gate.send(frame(seed=1), 0)
    assert gate.send(frame(seed=2), 1)["detection_source"] == "SHADOW_MATCH"
    gate.detector.dets = []
    res = gate.send(frame(seed=3), 2)
    assert res["detection_source"] == "SHADOW_MISMATCH"
    assert res["verdict"] != "VIOLATION_CANDIDATE"  # 판정은 재사용 결과가 아니라 실제 탐지 결과로 한다
    assert gate.detector.calls == 3
    stats = gate.client.get(
        "/api/v1/inspections/detection-reuse", headers=get_demo_user_headers(gate.client, "manager@local")
    ).json()
    assert stats["mode"] == "shadow"
    assert (stats["counts"]["SHADOW_MATCH"], stats["counts"]["SHADOW_MISMATCH"]) == (1, 1)
    assert stats["shadow_mismatch_rate"] == 0.5


def test_real_detector_is_loaded_once_per_weights_file(tmp_path, monkeypatch):
    weights = tmp_path / "m.onnx"
    weights.write_bytes(b"v1")
    monkeypatch.setenv("DETECTOR_BACKEND", "onnx")
    monkeypatch.setenv("DETECTOR_WEIGHTS_PATH", str(weights))
    cfg_mod.get_settings.cache_clear()
    built = []
    monkeypatch.setattr(adapters, "_build_detector_adapter", lambda: built.append(1) or CountingDetector([]))
    try:
        assert adapters.get_detector_adapter() is adapters.get_detector_adapter()
        weights.write_bytes(b"version2")
        adapters.get_detector_adapter()
        assert len(built) == 2
    finally:
        adapters.reset_adapters()
        cfg_mod.get_settings.cache_clear()
