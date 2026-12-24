"""가상 CCTV 3대의 구역과 규칙. 상자 위치는 실제 평가 데이터의 정답 라벨에서 옮긴 값이다."""

from __future__ import annotations

import datetime as dt
import io
import json
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import func, select

from app.core import database as db_mod
from app.core.security import utcnow
from app.models import Camera, Event, Zone
from app.services import adapters
from app.services.inspection_service import ingest_frame_and_evaluate
from app.services.seed import ensure_demo_seed
from app.services.virtual_cctv import LIVE_SCENES, SCENES, VIDEO_SCENES, ensure_live_cameras, ensure_virtual_cctv, ensure_virtual_videos

CART_ON_AISLE = [("person", [533, 318, 751, 778]), ("hand_cart", [659, 548, 801, 769]), ("cardboard_box", [669, 623, 787, 724])]
CART_HOME = [("person", [1007, 214, 1179, 748]), ("hand_cart", [1143, 485, 1325, 748])]
CART_AWAY = [("person", [1086, 307, 1313, 745]), ("hand_cart", [1501, 314, 1597, 479])]
FIVE_BOXES = [("cardboard_box", b) for b in ([1046, 478, 1162, 594], [1126, 475, 1246, 598], [1039, 579, 1245, 723], [1043, 699, 1252, 847], [1043, 813, 1260, 969])]


class LabelDetector:
    model_id, model_version = "labels", "test"
    class_names = ["person", "cardboard_box", "hand_cart", "jerrycan", "fire_extinguisher"]
    found: list = []

    def detect(self, image_bytes, conf_threshold, *, hint_detections=None):
        return [{"class_name": n, "confidence": 0.9, "bbox_xyxy": list(map(float, b)), "mask_polygon": None} for n, b in self.found]


@pytest.fixture()
def site(demo_client, monkeypatch):
    detector = LabelDetector()
    monkeypatch.setattr(adapters, "_DETECTOR_OVERRIDE", detector)
    with db_mod.SessionLocal() as db:
        s = ensure_demo_seed(db)
        ensure_virtual_cctv(db, s)
        ensure_virtual_videos(db, s)
        yield db, s, detector


def _play(site, channel: str, frames: list, kind: str = "cctv") -> list[str]:
    db, s, detector = site
    cam = db.get(Camera, f"virtual-{kind}-{channel}")
    buf = io.BytesIO()
    Image.effect_noise((96, 54), 60).resize((1920, 1080)).convert("RGB").save(buf, "JPEG")  # 뭉툭한 무늬라 빨리 압축된다
    start = utcnow()
    for i, found in enumerate(frames):
        detector.found = found
        ingest_frame_and_evaluate(
            db, site_id=s.id, camera=cam, image_bytes=buf.getvalue(), captured_at=start + dt.timedelta(seconds=10 * i), idempotency_key=f"{channel}-{i}"
        )
    return list(db.scalars(select(Event.alert_level).join(Zone, Zone.id == Event.zone_id).where(Zone.camera_id == cam.id)))


PERSON_ON_AISLE = CART_ON_AISLE[:1]


@pytest.mark.parametrize(
    ("channel", "frames", "alerts"),
    [
        ("ch1", [PERSON_ON_AISLE] * 3 + [CART_ON_AISLE], []),  # 사람은 지나다녀도 되고, 손수레는 한 번 봐서는 알리지 않는다
        ("ch1", [PERSON_ON_AISLE] * 3 + [CART_ON_AISLE] * 2, ["PRIORITY"]),
        ("ch2", [CART_HOME] * 5, []),
        ("ch2", [CART_HOME] * 3 + [CART_AWAY] * 3, ["NEEDS_REVIEW"]),
        ("ch3", [FIVE_BOXES] * 5, []),
    ],
)
def test_scenes_alert_as_intended(site, channel, frames, alerts):
    assert _play(site, channel, frames) == alerts


def test_starting_again_does_not_add_cameras_twice(site):
    db, s, _ = site
    ensure_virtual_cctv(db, s)
    assert db.scalar(select(func.count()).select_from(Camera).where(Camera.id.like("virtual-cctv-%"))) == len(SCENES)


def test_mock_detector_is_refused(demo_client):
    with db_mod.SessionLocal() as db, pytest.raises(RuntimeError, match="학습한 모델"):
        ensure_virtual_cctv(db, ensure_demo_seed(db))


VIDEO_TRUTH = json.loads((Path(__file__).parent / "virtual_videos_truth.json").read_text(encoding="utf-8"))
VIDEO_ALERTS = {
    "uc01-1": ["PRIORITY"], "uc01-2": ["PRIORITY"], "uc01-3": [],
    "uc03-1": ["PRIORITY"], "uc03-2": ["PRIORITY"],
    "uc04-1": ["PRIORITY"], "uc04-2": ["CAUTION"],
    "uc05-1": ["PRIORITY"], "uc05-2": ["NEEDS_REVIEW"],
    "uc06-1": ["CAUTION"], "uc06-2": ["CAUTION"],
    "5s-1": ["NEEDS_REVIEW"], "5s-2": [], "5s-3": ["NEEDS_REVIEW"],
    "uc07-1": [], "uc07-2": [],
}


@pytest.mark.parametrize("channel", [s["channel"] for s in VIDEO_SCENES])
def test_videos_alert_as_intended(site, channel):
    """영상의 정답 위치를 10초마다 넣는다. 어두워지거나 가려지는 장면(uc07)은 사진이 있어야 볼 수 있어 여기서는 정상이다."""
    assert _play(site, channel, VIDEO_TRUTH[channel], "video") == VIDEO_ALERTS[channel]


def test_live_cameras_alert_when_a_box_is_put_in_the_middle(site):
    db, s, detector = site
    ensure_live_cameras(db, s)
    ensure_live_cameras(db, s)  # 다시 켜도 늘지 않는다
    cams = db.scalars(select(Camera).where(Camera.id.like("live-%"))).all()
    assert {c.id for c in cams} == {x["camera_id"] for x in LIVE_SCENES} and {c.input_type for c in cams} == {"NVR"}
    buf = io.BytesIO()
    Image.effect_noise((64, 36), 60).resize((1280, 720)).convert("RGB").save(buf, "JPEG")
    start = utcnow()
    for i, found in enumerate([[], [("cardboard_box", [560, 360, 720, 520])], [("cardboard_box", [560, 360, 720, 520])], [("cardboard_box", [560, 360, 720, 520])]]):
        detector.found = found
        ingest_frame_and_evaluate(db, site_id=s.id, camera=cams[0], image_bytes=buf.getvalue(), captured_at=start + dt.timedelta(seconds=10 * i), idempotency_key=f"live-{i}")
    assert len(db.scalars(select(Event).join(Zone, Zone.id == Event.zone_id).where(Zone.camera_id == cams[0].id)).all()) == 1
