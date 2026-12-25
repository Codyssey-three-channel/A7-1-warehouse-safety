"""올린 영상 점검(F-17), 카메라가 움직인 것 알리기(A15), 중요 구역의 변화 감지."""

from __future__ import annotations

import datetime as dt
import io

import cv2
import numpy as np
import pytest
from PIL import Image
from sqlalchemy import select

from app.core import config as cfg_mod
from app.core import database as db_mod
from app.core.security import utcnow
from app.models import AuditLog, Camera, DeviceHealth, Event, Inspection
from app.services import adapters
from app.services.camera_moved import has_moved, shift_ratio
from app.services.demo_scenes import demo_frame
from app.services.inspection_service import reference_photo, ingest_frame_and_evaluate
from app.services.video_check import frames_every, video_seconds
from tests.conftest import get_demo_user_headers
from tests.test_gap_plan import approve_all

EXIT_BOX = {"class_name": "cardboard_box", "confidence": 0.92, "bbox_xyxy": [500.0, 360.0, 670.0, 515.0], "mask_polygon": None}


def picture(data: bytes) -> np.ndarray:
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)


def jpeg(img: np.ndarray) -> bytes:
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()


def turned(data: bytes, *, dx: float = 0, angle: float = 0) -> bytes:
    img = picture(data)
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
    m[0, 2] += dx
    return jpeg(cv2.warpAffine(img, m, (w, h), borderMode=cv2.BORDER_REFLECT))


class Boxes:
    """영상의 앞쪽(clear장)은 비어 있고 그 뒤로는 상자가 보인다."""

    model_id, model_version = "mock-video", "1"

    def __init__(self, clear: int = 0):
        self.clear, self.calls = clear, 0

    def detect(self, image_bytes, conf_threshold, *, hint_detections=None):
        self.calls += 1
        return [] if self.calls <= self.clear else [dict(EXIT_BOX)]


@pytest.fixture()
def boxes():
    d = Boxes(clear=2)
    adapters.set_detector_adapter(d)
    yield d
    adapters.reset_adapters()


@pytest.fixture()
def video(tmp_path) -> bytes:
    """5초짜리 영상. 초마다 밝기가 달라 어느 초의 사진인지 알 수 있다."""
    path, img = tmp_path / "v.mp4", cv2.resize(picture(demo_frame("exit_normal")), (640, 360))
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (640, 360))
    for i in range(50):
        out.write((img * (0.6 + 0.08 * (i // 10))).clip(0, 255).astype("uint8"))
    out.release()
    return path.read_bytes()


def send(client, video, who="manager@local", **data):
    h = get_demo_user_headers(client, who)
    cam = client.get("/api/v1/cameras", headers=h).json()[0]["id"]
    return cam, client.post("/api/v1/inspections/video", headers=h, data={"camera_id": cam, **data}, files={"file": ("a.mp4", video, "video/mp4")})


def test_frames_come_at_the_asked_seconds(video, tmp_path):
    path = tmp_path / "x.mp4"
    path.write_bytes(video)
    assert video_seconds(str(path)) == pytest.approx(5)
    got = list(frames_every(str(path), 2, 100))
    assert [s for s, _ in got] == [0, 2, 4]
    light = [picture(p).mean() for _, p in got]
    assert light[0] < light[1] < light[2]
    assert len(list(frames_every(str(path), 1, 3))) == 3


def test_video_is_inspected_in_order_and_alerts_when_the_count_is_reached(demo_client, boxes, video):
    cam, r = send(demo_client, video, interval_sec=1)
    assert r.status_code == 200, r.text
    body = r.json()
    assert [f["sec"] for f in body["frames"]] == [0, 1, 2, 3, 4]
    assert [f["verdict"] == "NORMAL" for f in body["frames"]] == [True, True, False, False, False]
    # 중요 구역이라 두 번째로 막힌 사진(3초)에서 알린다
    assert [bool(f["event_ids"]) for f in body["frames"]] == [False, False, False, True, True]
    assert len(body["event_ids"]) == 1 and body["frames"][3]["overlay_asset_id"]
    with db_mod.SessionLocal() as db:
        rows = db.scalars(select(Inspection).where(Inspection.idempotency_key.like("video:%")).order_by(Inspection.captured_at)).all()
        gaps = {round((b.captured_at - a.captured_at).total_seconds()) for a, b in zip(rows, rows[1:])}
        assert gaps == {1} and {x.source_resolution for x in rows} == {"video"}
        assert db.get(Event, body["event_ids"][0]).alert_level == "PRIORITY"
        assert db.scalar(select(DeviceHealth.id).where(DeviceHealth.camera_id == cam, DeviceHealth.last_success_at >= rows[0].captured_at)) is None  # 올린 영상은 카메라가 살아 있다는 뜻이 아니다
        assert db.scalar(select(AuditLog).where(AuditLog.action == "VIDEO_INSPECTED")).after_json["frames"] == 5


def test_ordinary_zone_waits_for_the_time_not_for_the_photo_count(demo_client, boxes, video):
    """1초마다 뽑아도 '1분 동안 이어지면'의 뜻은 그대로다."""
    from app.models import ObjectProfile, Zone

    with db_mod.SessionLocal() as db:
        for z in db.scalars(select(Zone)):
            z.is_priority_safety = False
        for o in db.scalars(select(ObjectProfile)):
            o.importance = "NORMAL"
        db.commit()
    _, r = send(demo_client, video, interval_sec=1)
    assert r.json()["event_ids"] == [] and r.json()["frames"][-1]["verdict"] == "VIOLATION_CANDIDATE"


def test_same_video_with_its_time_is_counted_once_and_old_video_is_record_only(demo_client, boxes, video):
    at = (utcnow() - dt.timedelta(days=2)).replace(microsecond=0).isoformat()
    _, first = send(demo_client, video, interval_sec=1, recorded_at=at)
    calls = boxes.calls
    _, again = send(demo_client, video, interval_sec=1, recorded_at=at)
    assert all(f["duplicate"] for f in again.json()["frames"]) and boxes.calls == calls
    send(demo_client, video, interval_sec=1)  # 방금 찍은 영상
    earlier = (utcnow() - dt.timedelta(days=1)).isoformat()
    _, late = send(demo_client, video, interval_sec=1, recorded_at=earlier)
    assert all(f["record_only"] for f in late.json()["frames"]) and late.json()["event_ids"] == []


def test_bad_videos_are_refused(demo_client, boxes, video, monkeypatch):
    assert send(demo_client, b"not a video")[1].status_code == 422
    assert send(demo_client, video, recorded_at=(utcnow() + dt.timedelta(hours=1)).isoformat())[1].status_code == 422
    assert send(demo_client, video, who="viewer@local")[1].status_code == 403
    monkeypatch.setenv("MAX_VIDEO_FRAMES", "2")
    cfg_mod.get_settings.cache_clear()
    r = send(demo_client, video, interval_sec=1)[1]
    assert r.status_code == 422 and "3초 이상" in r.json()["detail"]
    monkeypatch.setenv("MAX_VIDEO_UPLOAD_MB", "0")
    cfg_mod.get_settings.cache_clear()
    assert send(demo_client, video)[1].status_code == 413
    assert boxes.calls == 0


def test_video_of_another_place_is_pointed_out(demo_client, boxes, video):
    assert send(demo_client, video)[1].json()["other_view"] is False
    with db_mod.SessionLocal() as db:
        from app.services.inspection_service import save_asset

        cam = db.get(Camera, send(demo_client, video)[0])
        cam.ref_asset_id = save_asset(db, site_id=cam.site_id, kind="REF", data=turned(cv2_resized(demo_frame("exit_normal")), dx=120)).id
        db.commit()
    assert send(demo_client, video)[1].json()["other_view"] is True


def cv2_resized(data: bytes) -> bytes:
    return jpeg(cv2.resize(picture(data), (640, 360)))


# ---- 카메라가 움직임 ----


def test_people_and_light_are_not_a_move_but_a_turn_is():
    ref = demo_frame("exit_normal")
    for scene in ("exit_blocked", "exit_person", "exit_carrying"):
        assert has_moved(ref, demo_frame(scene)) is False
    assert has_moved(ref, jpeg((picture(ref) * 0.6).astype("uint8"))) is False
    assert shift_ratio(ref, turned(ref, dx=6)) < 0.01
    for kw in ({"dx": 30}, {"dx": -30}, {"angle": 3}, {"dx": 700}):
        assert has_moved(ref, turned(ref, **kw)) is True
    buf = io.BytesIO()
    Image.new("RGB", (1280, 720), (5, 5, 5)).save(buf, "JPEG")
    assert has_moved(ref, buf.getvalue()) is None  # 어두우면 모른다


@pytest.fixture()
def watched(demo_client, monkeypatch):
    sent = []

    class Notifier:
        def send(self, channel, title, message, *, to=None):
            sent.append((channel, title, tuple(to or ())))
            return "SENT", None

    adapters.set_notifier_driver(Notifier())
    adapters.set_detector_adapter(Boxes(clear=10**6))
    start = utcnow() + dt.timedelta(hours=1)

    def shoot(image, minute, **kw):
        with db_mod.SessionLocal() as db:
            cam = db.scalar(select(Camera).where(Camera.ref_asset_id.is_not(None)).order_by(Camera.name).limit(1))
            ref = reference_photo(db, cam, b"")  # 기준 사진이 한 장이면 점검 사진을 보지 않는다
            ingest_frame_and_evaluate(db, site_id=cam.site_id, camera=cam, image_bytes=image(ref), captured_at=start + dt.timedelta(minutes=minute), idempotency_key=f"moved-{minute}-{len(kw)}", **kw)
            db.commit()
            return cam.moved_since, cam.moved_notified_at

    yield shoot, sent, demo_client
    adapters.reset_adapters()


def moved(ref):
    return turned(ref, dx=40)


def test_managers_hear_once_after_ten_minutes_and_it_clears_when_put_back(watched):
    shoot, sent, client = watched
    assert shoot(moved, 0)[1] is None and shoot(moved, 9)[1] is None and sent == []
    assert shoot(moved, 10)[1] is not None
    shoot(moved, 11)
    assert [c for c, *_ in sent] == ["SMTP", "SLACK"]
    assert "움직인" in sent[0][1] and sent[0][2]
    cams = client.get("/api/v1/cameras", headers=get_demo_user_headers(client, "manager@local")).json()
    assert sum(bool(c["moved_since"]) for c in cams) == 1
    assert shoot(lambda ref: ref, 5) != (None, None)  # 늦게 도착한 사진은 보지 않는다
    assert shoot(lambda ref: ref, 12) == (None, None)


def test_short_or_uploaded_or_switched_off_is_not_told(watched, monkeypatch):
    shoot, sent, _ = watched
    shoot(moved, 0)
    shoot(lambda ref: ref, 5)
    assert shoot(moved, 12)[1] is None
    assert shoot(lambda ref: ref, 30, uploaded=True)[0] is not None  # 올린 사진은 카메라의 상태를 바꾸지 않는다
    monkeypatch.setenv("CAMERA_MOVED_ALERT_SEC", "0")
    cfg_mod.get_settings.cache_clear()
    assert shoot(moved, 60)[1] is None and sent == []


def test_new_reference_photo_starts_over(watched):
    shoot, sent, client = watched
    shoot(moved, 0)
    assert shoot(moved, 11)[1] is not None
    h = get_demo_user_headers(client, "manager@local")
    cam = next(c for c in client.get("/api/v1/cameras", headers=h).json() if c["moved_since"])
    r = client.post(f"/api/v1/cameras/{cam['id']}/reference-photo", headers=h)  # 방금 점검한, 움직인 뒤의 사진
    assert r.status_code == 201, r.text
    approve_all(client, r.json()["approval_request_id"])
    with db_mod.SessionLocal() as db:
        c = db.get(Camera, cam["id"])
        assert c.ref_asset_id == r.json()["asset_id"] and c.moved_since is None and c.moved_notified_at is None
    assert shoot(lambda ref: ref, 13) == (None, None)
