"""밖으로 나가는 사진의 얼굴 가리기 (B2, 이슈 36). 실제 모델로 잰 결과는 docs/face_blur_check.md에 있다."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app.core.config import get_settings
from app.services import faces, inspection_service, photos
from app.services.inspection_service import PhotoUnavailable, _apply_person_face_blur, blurred_event_photo
from tests.test_alert_confirm import Rig, db  # noqa: F401
from tests.test_gap_plan import aged_alert


def stripes() -> bytes:
    img = Image.new("RGB", (400, 300))
    img.putdata([(255, 255, 255) if x // 4 % 2 else (0, 0, 0) for _ in range(300) for x in range(400)])
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def contrast(data: bytes, box) -> int:
    low, high = Image.open(io.BytesIO(data)).convert("L").crop(box).getextrema()
    return high - low


def test_face_is_blurred_even_when_no_person_was_found():
    data, applied = _apply_person_face_blur(stripes(), [], [[100, 50, 200, 150]])
    assert applied
    assert contrast(data, (130, 80, 170, 120)) < 40
    assert contrast(data, (250, 50, 350, 150)) == 255  # 얼굴 밖은 그대로


def test_photo_does_not_leave_without_the_face_model(db, monkeypatch):  # noqa: F811
    event, _ = aged_alert(Rig(db), db, 1)

    class Real:
        class_names = ["person"]

        def detect(self, data, conf):
            return []

    monkeypatch.setattr(inspection_service, "get_detector_adapter", lambda: Real())
    monkeypatch.setattr(get_settings(), "detector_backend", "yolo26")
    monkeypatch.setattr(get_settings(), "face_model_path", "/없는/파일.onnx")
    with pytest.raises(PhotoUnavailable, match="얼굴 찾기 모델"):
        blurred_event_photo(db, event)


def test_faces_found_by_the_model_reach_the_exported_copy(db, monkeypatch):  # noqa: F811
    event, raw = aged_alert(Rig(db), db, 1)
    asked = []
    monkeypatch.setattr(inspection_service, "find_faces", lambda data, score: asked.append(score) or [[10, 10, 200, 200]])
    original = inspection_service.get_storage_adapter().read_bytes(raw.storage_key, bucket=raw.bucket)
    assert blurred_event_photo(db, event) != original
    assert asked == [faces.BLUR_SCORE]


def test_photo_with_only_a_face_is_refused(monkeypatch):
    class Model:
        class_names = ["person"]

        def detect(self, data, conf):
            return []

    monkeypatch.setattr(photos, "get_detector_adapter", lambda: Model())
    monkeypatch.setattr(photos, "find_faces", lambda data, score: [[1, 1, 9, 9]] if score == faces.PERSON_SCORE else [])
    assert photos.person_problem(b"") == "사진에 사람이 있습니다."
    monkeypatch.setattr(photos, "find_faces", lambda *_: [])
    assert photos.person_problem(b"") is None
