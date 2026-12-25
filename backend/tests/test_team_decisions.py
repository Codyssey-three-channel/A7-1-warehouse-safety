"""2026-12-22 결정 반영: 다른 지정석의 물건, 배우지 않은 물건, 위험물 부족, 일괄 사용 중, 보고서 사진."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import numpy as np
import pytest
import reportlab
from PIL import Image

from app.core.config import get_settings
from app.core.security import ensure_utc
from app.models import EvidenceAsset, Inspection, Report, ZoneRule, Zone
from app.services import adapters
from app.services.geometry import alert_level_for
from app.services.unseen import unseen_reason
from app.services.zone_inspector import DetectorInspector, ReferenceInspector, ZoneSpec, judge
from tests.test_alert_confirm import OUT, Rig, db  # noqa: F401
from conftest import get_demo_user_headers
from tests.test_zone_inspector import Fake, det, photo

HOME = [(0, 0), (100, 0), (100, 100), (0, 100)]
OTHER = [(200, 0), (300, 0), (300, 100), (200, 100)]


def test_item_in_its_own_other_home_is_not_a_violation_here():
    def verdict(box, classes=frozenset({"jerrycan"})):
        zone = ZoneSpec("KEEP_IN", HOME, ["jerrycan"], expected_qty=1, other_homes=((OTHER, classes),))
        return judge([det("jerrycan", box), det("jerrycan", (40, 40, 60, 60))], zone).verdict

    assert verdict((240, 20, 260, 50)) == "NORMAL"
    assert verdict((140, 20, 160, 50)) == "VIOLATION_CANDIDATE"  # 어느 지정석도 아닌 곳
    assert verdict((240, 20, 260, 50), frozenset({"hand_cart"})) == "VIOLATION_CANDIDATE"  # 다른 물건의 자리
    empty = ZoneSpec("KEEP_IN", HOME, ["jerrycan"], expected_qty=1, other_homes=((OTHER, frozenset({"jerrycan"})),))
    assert judge([det("jerrycan", (240, 20, 260, 50))], empty).verdict == "ABSENCE_CANDIDATE"


def test_other_home_is_wired_from_zones_on_the_same_camera(db):  # noqa: F811
    rig = Rig(db)
    away = [900, 300, 960, 400]
    assert rig.shoot(away)["verdict"] == "VIOLATION_CANDIDATE"
    other = Zone(site_id=rig.zone.site_id, line_id=rig.zone.line_id, camera_id=rig.cam.id, name="옆 지정석", polygon_json=[[800, 0], [1100, 0], [1100, 600], [800, 600]])
    db.add(other)
    db.flush()
    db.add(ZoneRule(site_id=other.site_id, zone_id=other.id, rule_type="KEEP_IN", target_classes_json=["cardboard_box"], safety_margin_cm=0))
    db.flush()
    assert rig.shoot(away)["verdict"] == "ABSENCE_CANDIDATE"  # 옆 지정석의 물건은 이탈이 아니고, 이 자리는 비었다
    assert rig.shoot(away, [400, 100, 500, 200])["verdict"] == "NORMAL"


def test_cannot_find_lists_untrained_targets():
    model = Fake()
    zone = ZoneSpec("KEEP_OUT", HOME, ["Jerrycan", "person"])
    assert DetectorInspector(model, 0.5).cannot_find(zone) == set()  # 모델이 이름을 알려 주지 않음
    model.class_names = ["Person"]
    assert DetectorInspector(model, 0.5).cannot_find(zone) == {"jerrycan"}
    assert ReferenceInspector(model, 0.5, lambda: None).cannot_find(zone) == set()


@pytest.mark.parametrize("rule_type", ["KEEP_OUT", "ABSENCE_WATCH"])
def test_untrained_item_is_neither_normal_nor_missing(db, rule_type):  # noqa: F811
    model = Fake()
    model.class_names = ["person"]
    adapters.set_detector_adapter(model)
    try:
        rig = Rig(db, priority=True, rule_type=rule_type, expected_qty=1)
        rig_photo = photo()
        from tests import test_alert_confirm as base

        old, base.IMAGE = base.IMAGE, rig_photo
        try:
            results = [rig.shoot(hints=False) for _ in range(30)]
        finally:
            base.IMAGE = old
    finally:
        adapters.reset_adapters()
    assert {r["verdict"] for r in results} == {"UNVERIFIABLE"}
    assert rig.events() == []
    insp = db.get(Inspection, results[-1]["inspection_id"])
    assert insp.error_code == "MODEL_CLASS_UNKNOWN"
    assert unseen_reason(db, rig.cam, ensure_utc(insp.captured_at)) is None  # 카메라가 가려진 것이 아니다


def test_hazardous_shortage_needs_review():
    assert alert_level_for("LOW_QUANTITY", False, counted=True, hazardous=True) == "NEEDS_REVIEW"
    assert alert_level_for("LOW_QUANTITY", False, counted=True) == "CAUTION"


def test_bulk_in_use_skips_priority(db, demo_client):  # noqa: F811
    general, priority = Rig(db), Rig(db, priority=True)
    for _ in range(3):
        general.shoot(OUT)
        priority.shoot(OUT)
    db.commit()
    ids = [general.events()[0].id, priority.events()[0].id]
    r = demo_client.post("/api/v1/events/bulk-in-use", headers=get_demo_user_headers(demo_client, "safety@local"), json={"event_ids": ids, "valid_hours": 2})
    assert r.status_code == 200, r.text
    assert r.json()["updated"] == ids[:1] and [s["id"] for s in r.json()["skipped"]] == ids[1:]
    db.expire_all()
    assert general.events()[0].human_reason == "IN_USE" and priority.events()[0].human_reason is None
    assert demo_client.post("/api/v1/events/bulk-in-use", headers=get_demo_user_headers(demo_client, "viewer@local"), json={"event_ids": ids}).status_code == 403


class Person(Fake):
    class_names = ["person"]


def test_report_embeds_blurred_copy_and_keeps_original(db, demo_client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "pdf_font_path", str(Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"))
    rig = Rig(db)
    for _ in range(3):
        rig.shoot(OUT)
    db.commit()
    ev = rig.events()[0]
    raw = db.get(EvidenceAsset, db.get(Inspection, ev.inspection_id).raw_asset_id)
    storage = adapters.get_storage_adapter()
    noisy = io.BytesIO()
    Image.fromarray(np.random.default_rng(0).integers(0, 255, (400, 400, 3), dtype="uint8")).save(noisy, "PNG")
    storage.save_bytes(raw.storage_key, noisy.getvalue(), bucket=raw.bucket)

    headers, body = get_demo_user_headers(demo_client, "manager@local"), {"granularity": "DAILY", "photo_event_ids": [ev.id]}
    adapters.set_detector_adapter(Person(det("person", (100, 0, 300, 400))))
    try:
        seen = demo_client.get(f"/api/v1/events/{ev.id}/blurred-photo", headers=headers)
        assert demo_client.post("/api/v1/reports/submit-official", headers=headers, json=body).status_code == 422  # 확인 표시 없음
        r = demo_client.post("/api/v1/reports/submit-official", headers=headers, json={**body, "faces_checked": True})
        assert r.status_code == 200, r.text
        adapters.set_detector_adapter(Fake())
        # 자동으로 못 찾은 얼굴은 담당자가 네모를 그려 가린다 (이슈 68)
        url = f"/api/v1/events/{ev.id}/blurred-photo"
        missed = demo_client.get(url, headers=headers)
        by_hand = demo_client.get(url, headers=headers, params={"box": ["50,250,150,350", "300,300,380,390"]})
        for bad in ("1,2,3", "a,b,c,d", "nan,0,9,9", "9,9,9,9", "-5,0,9,9"):
            assert demo_client.get(url, headers=headers, params={"box": bad}).status_code == 422, bad
        hand = {**body, "faces_checked": True, "photo_boxes": {ev.id: [[50, 250, 150, 350], [300, 300, 380, 390]]}}
        r_hand = demo_client.post("/api/v1/reports/submit-official", headers=headers, json=hand)
        assert r_hand.status_code == 200, r_hand.text
        for wrong in ({"other": [[0, 0, 9, 9]]}, {ev.id: [[0, 0, 9]]}, {ev.id: [[0, 0, 9, 9]] * 21}):
            assert demo_client.post("/api/v1/reports/submit-official", headers=headers, json={**hand, "photo_boxes": wrong}).status_code == 422
        adapters._DETECTOR_OVERRIDE.class_names = ["bus"]
        assert demo_client.get(f"/api/v1/events/{ev.id}/blurred-photo", headers=headers).status_code == 422
    finally:
        adapters.reset_adapters()

    before, after = (np.asarray(Image.open(io.BytesIO(b)).convert("RGB"), dtype=float) for b in (noisy.getvalue(), seen.content))
    assert after[20:120, 120:280].std() < before[20:120, 120:280].std() / 4  # 얼굴 부분
    assert (after[200:, :] == before[200:, :]).all()
    assert storage.read_bytes(raw.storage_key, bucket=raw.bucket) == noisy.getvalue()
    auto, hand_drawn = (np.asarray(Image.open(io.BytesIO(p.content)).convert("RGB"), dtype=float) for p in (missed, by_hand))
    assert (auto == before).all()
    assert hand_drawn[260:340, 60:140].std() < before[260:340, 60:140].std() / 4
    assert (hand_drawn[:240] == before[:240]).all()
    rep = db.get(Report, r_hand.json()["report_id"])
    assert rep.summary_json["photos"][0]["hand_blurred"] == 2
    sent = db.get(EvidenceAsset, rep.cited_asset_ids_json[0])
    assert storage.read_bytes(sent.storage_key, bucket=sent.bucket) == by_hand.content  # 화면에서 확인한 사진이 그대로 나간다

    db.expire_all()
    rep = db.get(Report, r.json()["report_id"])
    copy = db.get(EvidenceAsset, rep.cited_asset_ids_json[0])
    assert (copy.kind, copy.blur_applied, copy.is_pinned) == ("REPORT_PHOTO", True, False) and copy.expires_at
    for email in ("safety@local", "admin@local"):  # 결재선 순서
        demo_client.post(f"/api/v1/approvals/{rep.approval_request_id}/approve", headers=get_demo_user_headers(demo_client, email), json={"comment": "확인"})
    db.expire_all()
    rep = db.get(Report, rep.id)
    assert rep.status == "APPROVED" and db.get(EvidenceAsset, copy.id).is_pinned
    pdf = demo_client.get(f"/api/v1/reports/{rep.id}/pdf", headers=headers).content
    assert pdf.startswith(b"%PDF") and b"/Subtype /Image" in pdf


def test_report_photo_needs_korean_font(db, demo_client, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.api.reports_admin.find_korean_ttf", lambda *_: None)
    r = demo_client.post(
        "/api/v1/reports/submit-official", headers=get_demo_user_headers(demo_client, "safety@local"),
        json={"granularity": "DAILY", "photo_event_ids": ["x"], "faces_checked": True},
    )
    assert r.status_code == 422 and "글꼴" in r.json()["detail"]


def test_model_is_not_trusted_for_items_it_never_saw(tmp_path, monkeypatch):
    weights = tmp_path / "model.pt"
    weights.write_bytes(b"weights")
    digest = hashlib.sha256(b"weights").hexdigest()
    cards = tmp_path / "app" / "model_cards.json"
    cards.parent.mkdir()
    cards.write_text(json.dumps([{"file": "model.pt", "sha256": digest, "trained_objects": {"person": 10, "jerrycan": 0}}]))
    monkeypatch.setattr(adapters, "__file__", str(tmp_path / "app" / "services" / "adapters.py"))
    card = adapters.model_card(weights)
    raw = Fake()
    raw.class_names = ["person", "jerrycan"]
    raw.detect = lambda *a, **k: [{"class_name": n, "confidence": 0.9, "bbox_xyxy": [0, 0, 1, 1], "mask_polygon": None} for n in ("person", "jerrycan")]
    model = adapters.TrainedClassesOnly(raw, card)
    assert DetectorInspector(model, 0.5).cannot_find(ZoneSpec("KEEP_OUT", HOME, ["jerrycan", "person"])) == {"jerrycan"}
    assert [d["class_name"] for d in model.detect(b"", 0.5)] == ["person"]
    weights.write_bytes(b"other")
    assert adapters.model_card(weights) is None


def test_weights_name_fits_the_inspection_column():
    """RF-DETR 가중치처럼 이름이 길어도 PostgreSQL의 32자 열에 들어가고, 서로 다른 파일은 다르게 남는다."""
    limit = Inspection.__table__.c.model_version.type.length
    assert adapters.weights_name("models/yolo26s_best_epoch67_run87.pt") == "yolo26s_best_epoch67_run87.pt"
    a, b = (adapters.weights_name(f"models/rfdetr_small_checkpoint_best_total_{x}.pth") for x in ("run1", "run2"))
    assert len(a) <= limit and len(b) <= limit and a != b
