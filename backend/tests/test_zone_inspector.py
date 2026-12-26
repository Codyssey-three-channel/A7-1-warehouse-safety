"""구역 판정기 교체 틀과 기준 사진 비교 (통합 명세 A10)."""

from __future__ import annotations

import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.core.config import Settings
from app.models import Inspection
from app.services import adapters
from app.services.change_gate import changed_boxes, closest_light
from app.services.geometry import UNKNOWN_OBJECT
from app.services.inspection_service import reference_photo, save_asset
from app.services.zone_inspector import CannotInspect, DetectorInspector, ReferenceInspector, ZoneSpec, judge
from tests.test_alert_confirm import Rig, db  # noqa: F401

BOX = (420, 300, 540, 420)


def photo(*boxes, seed=0, size=(1280, 720), dark=False) -> bytes:
    """얼룩이 있는 바닥 위의 상자들. 센서 잡음을 얹는다."""
    img = Image.new("RGB", size, (130, 128, 124))
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, size[0], 90), fill=(60, 62, 70))  # 벽
    marks = np.random.default_rng(99)  # 바닥 얼룩. 규칙적인 무늬는 카메라 이동 계산을 헷갈리게 한다
    for x, y, w, h, g in marks.integers((0, 90, 4, 4, 70), (size[0], size[1], 60, 30, 115), (60, 5)):
        draw.rectangle((int(x), int(y), int(x + w), int(y + h)), fill=(int(g),) * 3)
    for b in boxes:
        draw.rectangle(b, fill=(175, 120, 60))
    a = np.asarray(img, dtype=np.float32) * (0.02 if dark else 1.0)
    a = a + np.random.default_rng(seed).normal(0, 2, a.shape)
    buf = io.BytesIO()
    Image.fromarray(a.clip(0, 255).astype("uint8")).save(buf, "JPEG", quality=90)
    return buf.getvalue()


class Fake:
    model_id, model_version = "fake", "1"

    def __init__(self, *dets):
        self.dets, self.seen_conf = list(dets), None

    def detect(self, image_bytes, conf_threshold, *, hint_detections=None):
        self.seen_conf = conf_threshold
        return [dict(d) for d in self.dets]


def det(name, box):
    return {"class_name": name, "confidence": 0.9, "bbox_xyxy": [float(v) for v in box], "mask_polygon": None}


def test_changed_boxes_locate_each_new_object():
    other = (900, 150, 980, 260)
    boxes, reason = changed_boxes(photo(seed=1), photo(BOX, other, seed=2))
    assert reason == "OK" and len(boxes) == 2
    for got, want in zip(boxes, (BOX, other)):
        assert np.abs(np.array(got) - want).max() <= 12  # 비교 해상도 3화소
    assert changed_boxes(photo(seed=1), photo(seed=2)) == ([], "OK")


def test_reference_finds_untrained_object_and_same_rules_judge_it():
    inspector = ReferenceInspector(Fake(), 0.5, lambda: photo(seed=1))
    found = inspector.look(photo(BOX, seed=2))
    assert [d["class_name"] for d in found] == [UNKNOWN_OBJECT]
    zone = dict(polygon=[(400, 250), (600, 250), (600, 500), (400, 500)], target_classes=["cardboard_box"])
    assert judge(found, ZoneSpec("KEEP_OUT", **zone)).verdict == "VIOLATION_CANDIDATE"
    # 지정석에서는 종류를 모르는 것을 다른 물건이나 이탈로 세지 않는다
    assert judge(found, ZoneSpec("KEEP_IN", check_other_items=True, **zone)).verdict == "NORMAL"


def test_detected_object_is_not_reported_twice():
    inspector = ReferenceInspector(Fake(det("cardboard_box", BOX)), 0.5, lambda: photo(seed=1))
    assert [d["class_name"] for d in inspector.look(photo(BOX, seed=2))] == ["cardboard_box"]


@pytest.mark.parametrize(
    ("reference", "current", "code"),
    [
        (None, photo(seed=2), "NO_REFERENCE_PHOTO"),
        (photo(seed=1, size=(640, 360)), photo(seed=2), "REFERENCE_SIZE_CHANGED"),
        (photo(seed=1), photo(seed=2, dark=True), "LOW_QUALITY"),
    ],
)
def test_photo_that_cannot_be_compared_is_not_normal(reference, current, code):
    with pytest.raises(CannotInspect) as err:
        ReferenceInspector(Fake(), 0.5, lambda: reference).look(current)
    assert err.value.code == code


def test_confidence_default_depends_on_model(monkeypatch):
    monkeypatch.delenv("DETECTOR_CONF_THRESHOLD", raising=False)
    assert [Settings(detector_backend=b).detector_confidence for b in ("yolo26", "yolov8", "rfdetr")] == [0.25, 0.40, 0.50]
    assert Settings(detector_backend="yolo26", detector_conf_threshold="").detector_confidence == 0.25
    assert Settings(detector_backend="yolo26", detector_conf_threshold=0.3).detector_confidence == 0.3
    fake = Fake()
    DetectorInspector(fake, 0.25).look(photo())
    assert fake.seen_conf == 0.25


def test_dark_and_missing_reference_are_recorded_as_unseen(db, monkeypatch):  # noqa: F811
    from app.core import config as cfg_mod
    from app.services.inspection_service import ingest_frame_and_evaluate

    monkeypatch.setenv("ZONE_INSPECTOR", "reference")
    cfg_mod.get_settings.cache_clear()
    adapters.set_detector_adapter(Fake())
    rig = Rig(db, rule_type="KEEP_OUT", priority=True)

    def shoot(image, n):
        res = ingest_frame_and_evaluate(db, site_id=rig.cam.site_id, camera=rig.cam, image_bytes=image, captured_at=rig.t0.replace(microsecond=n), idempotency_key=f"insp-{n}")
        return res["verdict"], db.get(Inspection, res["inspection_id"]).error_code

    assert shoot(photo(seed=2), 1) == ("UNVERIFIABLE", "NO_REFERENCE_PHOTO")
    rig.cam.ref_asset_id = save_asset(db, site_id=rig.cam.site_id, kind="REF", data=photo(seed=1), is_pinned=True).id
    assert shoot(photo(seed=2), 2) == ("NORMAL", None)
    assert shoot(photo(BOX, seed=3), 3) == ("VIOLATION_CANDIDATE", None)
    assert shoot(photo(BOX, seed=3, dark=True), 4) == ("UNVERIFIABLE", "LOW_QUALITY")
    adapters.reset_adapters()


def lit(data: bytes, scale: float) -> bytes:
    a = np.asarray(Image.open(io.BytesIO(data)), dtype=np.float32) * scale
    buf = io.BytesIO()
    Image.fromarray(a.clip(0, 255).astype("uint8")).save(buf, "JPEG", quality=90)
    return buf.getvalue()


def test_closest_light_picks_the_reference_taken_in_similar_light():
    day, night, small, black = photo(seed=1), lit(photo(seed=1), 0.4), photo(seed=1, size=(640, 360)), photo(seed=1, dark=True)
    refs = [day, night, small, black]
    assert closest_light(refs, photo(BOX, seed=2)) is day
    assert closest_light(refs, lit(photo(BOX, seed=2), 0.45)) is night
    assert closest_light([small, day], photo(seed=2)) is day  # 크기가 다른 사진은 견줄 수 없다
    assert closest_light([], day) is None and closest_light([night], day) is night
    assert closest_light([day, b"x"], photo(seed=2)) is day and closest_light([day, night], b"x") is day


def test_camera_uses_the_reference_photo_of_similar_light(db):  # noqa: F811
    rig = Rig(db, rule_type="KEEP_OUT", priority=True)
    day, night = photo(seed=1), lit(photo(seed=1), 0.4)
    ids = [save_asset(db, site_id=rig.cam.site_id, kind="REF", data=d, is_pinned=True).id for d in (day, night)]
    assert reference_photo(db, rig.cam, night) is None
    rig.cam.ref_asset_id = ids[0]
    assert reference_photo(db, rig.cam, night) == day
    rig.cam.ref_extra_ids_json = ids[1:]
    assert reference_photo(db, rig.cam, lit(photo(BOX, seed=3), 0.4)) == night
    assert reference_photo(db, rig.cam, photo(BOX, seed=3)) == day
