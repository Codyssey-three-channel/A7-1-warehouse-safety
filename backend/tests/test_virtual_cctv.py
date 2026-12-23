"""가상 CCTV 3대의 구역과 규칙. 상자 위치는 실제 평가 데이터의 정답 라벨에서 옮긴 값이다."""

from __future__ import annotations

import datetime as dt
import io

import pytest
from PIL import Image
from sqlalchemy import func, select

from app.core import database as db_mod
from app.core.security import utcnow
from app.models import Camera, Event, Zone
from app.services import adapters
from app.services.inspection_service import ingest_frame_and_evaluate
from app.services.seed import ensure_demo_seed
from app.services.virtual_cctv import SCENES, ensure_virtual_cctv

CART_ON_AISLE = [("person", [533, 318, 751, 778]), ("hand_cart", [659, 548, 801, 769]), ("cardboard_box", [669, 623, 787, 724])]
CART_HOME = [("person", [1007, 214, 1179, 748]), ("hand_cart", [1143, 485, 1325, 748])]
CART_AWAY = [("person", [1086, 307, 1313, 745]), ("hand_cart", [1501, 314, 1597, 479])]
FIVE_BOXES = [("cardboard_box", b) for b in ([1046, 478, 1162, 594], [1126, 475, 1246, 598], [1039, 579, 1245, 723], [1043, 699, 1252, 847], [1043, 813, 1260, 969])]


class LabelDetector:
    model_id, model_version = "labels", "test"
    class_names = ["person", "cardboard_box", "hand_cart"]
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
        yield db, s, detector


def _play(site, channel: str, frames: list) -> list[str]:
    db, s, detector = site
    cam = db.get(Camera, f"virtual-cctv-{channel}")
    buf = io.BytesIO()
    Image.effect_noise((1920, 1080), 60).convert("RGB").save(buf, "JPEG")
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
