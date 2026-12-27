"""등록한 모습으로 물건 찾기 (통합 명세 B10, 5.11절)."""

from __future__ import annotations

import datetime as dt
import io

import numpy as np
import pytest
from PIL import Image
from sqlalchemy import select

from app.core import config as cfg_mod
from app.core import database as db_mod
from app.core.security import utcnow
from app.models import Detection, EvidenceAsset, Inspection, ObjectProfile, Zone
from app.services import adapters
from app.services.inspection_service import ingest_frame_and_evaluate, run_retention_sweep, save_asset
from app.services.registered_look import FOUND_BY, MIN_FEATURES, add_registered, cut_out, feature_count
from tests.test_admin_screens import api, approve  # noqa: F401
from tests.test_alert_confirm import Rig, db  # noqa: F401
from tests.test_zone_inspector import photo

SPOT = (420, 300)
NAME = "파란 공구함"


def face(seed: int, size: int = 140) -> Image.Image:
    """글자와 상표처럼 무늬가 있는 면. seed가 다르면 다른 면이다."""
    rng = np.random.default_rng(seed)
    cells = rng.integers(30, 226, (14, 14, 3)).astype("uint8")
    return Image.fromarray(cells).resize((size, size), Image.NEAREST)


def scene(*items, seed=0) -> bytes:
    """items는 (면, 왼쪽 위, 도는 각도, 배율)."""
    img = Image.open(io.BytesIO(photo(seed=seed))).convert("RGBA")
    for im, at, turn, scale in items:
        big = im.convert("RGBA").resize((round(im.width * scale),) * 2, Image.BICUBIC).rotate(turn, Image.BICUBIC, expand=True)
        img.paste(big, at, big)
    a = np.asarray(img.convert("RGB"), dtype=np.float32) + np.random.default_rng(seed + 50).normal(0, 3, (720, 1280, 3))
    buf = io.BytesIO()
    Image.fromarray(a.clip(0, 255).astype("uint8")).save(buf, "JPEG", quality=92)
    return buf.getvalue()


def square(at=SPOT, size=140):
    x, y = at
    return [[x, y], [x + size, y], [x + size, y + size], [x, y + size]]


@pytest.fixture()
def look() -> bytes:
    return cut_out(scene((face(1), SPOT, 0, 1.0)), square())


def test_only_inside_of_outline_is_kept(look):
    star = [[420, 300], [560, 300], [420, 440]]
    a = np.asarray(Image.open(io.BytesIO(cut_out(scene((face(1), SPOT, 0, 1.0)), star))))
    assert a[0, 0, 3] == 255 and a[-1, -1].tolist() == [0, 0, 0, 0]  # 윤곽 밖은 색까지 지운다
    assert feature_count(look) >= MIN_FEATURES
    with pytest.raises(ValueError):
        cut_out(scene(), [[10, 10], [12, 10], [12, 12]])


def test_same_face_is_found_after_it_moved_and_turned(look):
    (hit,) = add_registered([], scene((face(1), (800, 200), 20, 1.3), seed=3), [(NAME, look)])
    assert (hit["class_name"], hit["found_by"]) == (NAME, FOUND_BY) and hit["matches"] >= 7
    x1, y1, x2, y2 = hit["bbox_xyxy"]
    side = 140 * 1.3 * (np.cos(np.radians(20)) + np.sin(np.radians(20)))
    assert np.abs(np.array([x1, y1, x2, y2]) - [800, 200, 800 + side, 200 + side]).max() < 12


def test_other_face_or_empty_floor_is_not_found(look):
    assert add_registered([], scene((face(2), SPOT, 0, 1.0), seed=3), [(NAME, look)]) == []
    assert add_registered([], scene(seed=3), [(NAME, look)]) == []


def test_identical_items_are_all_counted(look):
    """똑같은 물건이 여러 개면 보이는 만큼 찾는다 (이슈 89)."""
    spots = [(80, 200), (420, 330), (760, 220), (1050, 400)]
    for n in (2, 4):
        found = add_registered([], scene(*[(face(1), at, 5 * i, 1.0) for i, at in enumerate(spots[:n])], seed=3), [(NAME, look)])
        assert len(found) == n
        assert np.abs(np.sort([d["bbox_xyxy"][0] for d in found]) - [x for x, _ in spots[:n]]).max() < 15
    # 여러 면을 등록해도 한 물건을 두 번 세지 않는다
    assert len(add_registered([], scene((face(1), SPOT, 0, 1.0), seed=3), [(NAME, look), (NAME, cut_out(scene((face(1), SPOT, 3, 1.0)), square()))])) == 1


def test_registered_name_joins_what_the_model_found(look):
    shot = scene((face(1), SPOT, 0, 1.0), seed=3)
    at = lambda name, box: {"class_name": name, "confidence": 0.7, "bbox_xyxy": box, "mask_polygon": None}  # noqa: E731
    here = [420.0, 300.0, 560.0, 440.0]
    far, person = at("hand_cart", [50.0, 500.0, 150.0, 600.0]), at("person", here)
    names = lambda found: sorted(d["class_name"] for d in found)  # noqa: E731
    # 모델이 다른 이름으로 본 자리는 사람이 등록한 이름을 쓴다. 사람과 떨어진 물건은 그대로 둔다
    assert names(add_registered([at("cardboard_box", here), far, person], shot, [(NAME, look)])) == sorted([NAME, "hand_cart", "person"])
    # 모델도 찾은 물건은 두 번 세지 않는다
    kept = add_registered([at("jerrycan", here)], shot, [("jerrycan", look)])
    assert [(d["class_name"], d["confidence"]) for d in kept] == [("jerrycan", 0.7)]


# ---- 점검 ----
class Knows:
    """종이 상자만 배운 모델. 아무것도 찾지 못한다."""

    model_id, model_version, class_names, calls = "mock-knows", "1", ["cardboard_box", "person"], 0

    def detect(self, image_bytes, conf_threshold, *, hint_detections=None):
        self.calls += 1
        return []


@pytest.fixture()
def model():
    m = Knows()
    adapters.set_detector_adapter(m)
    yield m
    adapters.reset_adapters()


def add_look(db, rig, look, **values):  # noqa: F811
    asset = save_asset(db, site_id=rig.cam.site_id, kind="OBJECT_LOOK", data=look, is_pinned=True)
    obj = ObjectProfile(site_id=rig.cam.site_id, zone_id=rig.zone.id, label=NAME, model_class_name=NAME, looks_json=[asset.id], **values)
    db.add(obj)
    db.flush()
    return obj


def shoot(rig, shot):
    rig.n += 1
    return ingest_frame_and_evaluate(
        rig.db, site_id=rig.cam.site_id, camera=rig.cam, image_bytes=shot, captured_at=rig.t0 + dt.timedelta(seconds=30 * rig.n), idempotency_key=f"look-{rig.cam.id}-{rig.n}"
    )


def test_unlearned_item_in_keep_out_zone_alerts_with_its_name(db, model, look):  # noqa: F811
    rig = Rig(db, rule_type="KEEP_OUT", priority=True)
    add_look(db, rig, look)
    blocked = scene((face(1), SPOT, 0, 1.0), seed=3)
    assert [shoot(rig, blocked)["verdict"] for _ in range(2)] == ["VIOLATION_CANDIDATE"] * 2
    (event,) = rig.events()
    assert event.object_classes == f",{NAME},"
    found = db.scalars(select(Detection).where(Detection.class_name == NAME)).first()
    assert found.quality_features_json["found_by"] == FOUND_BY
    # 등록한 모습이 안 보이면 등록하기 전과 같다. 비워 둘 곳이 점검 불가로 바뀌지 않는다
    assert shoot(rig, scene(seed=4))["verdict"] == "NORMAL"


def test_unseen_unlearned_item_is_never_called_missing(db, model, look):  # noqa: F811
    rig = Rig(db, rule_type="ABSENCE_WATCH")
    rig.rule.target_classes_json = [NAME]
    add_look(db, rig, look, expected_qty=1)
    assert shoot(rig, scene((face(1), SPOT, 0, 1.0), seed=3))["verdict"] == "NORMAL"  # 제자리에서 찾았다
    for _ in range(3):  # 돌려놓아 다른 면이 보이거나 치웠다. 어느 쪽인지 알 수 없다
        shoot(rig, scene((face(2), SPOT, 0, 1.0), seed=5))
    last = db.scalar(select(Inspection).where(Inspection.camera_id == rig.cam.id).order_by(Inspection.captured_at.desc()))
    assert (last.inspection_verdict, last.error_code) == ("UNVERIFIABLE", "MODEL_CLASS_UNKNOWN")
    assert rig.events() == []


def test_too_many_unlearned_items_alert_but_enough_is_not_proven(db, model, look):  # noqa: F811
    """센 수는 적어도 이만큼이다. 최대를 넘으면 알리고, 넘지 않으면 더 있을 수 있어 점검 불가다."""
    rig = Rig(db, rule_type="ABSENCE_WATCH")
    rig.rule.target_classes_json = [NAME]
    rig.zone.polygon_json = [[0, 0], [1280, 0], [1280, 720], [0, 720]]
    add_look(db, rig, look, expected_qty=1, max_qty=2)
    items = [(face(1), at, 0, 1.0) for at in ((80, 300), (420, 300), (760, 300))]
    assert shoot(rig, scene(*items, seed=3))["verdict"] == "OVER_QUANTITY"
    assert shoot(rig, scene(*items[:2], seed=3))["verdict"] == "UNVERIFIABLE"


def test_unlearned_item_carried_out_of_its_place(db, model, look):  # noqa: F811
    rig = Rig(db)
    add_look(db, rig, look)
    assert shoot(rig, scene((face(1), SPOT, 0, 1.0), seed=3))["verdict"] == "NORMAL"
    assert shoot(rig, scene((face(1), (900, 300), 0, 1.0), seed=3))["verdict"] == "VIOLATION_CANDIDATE"


def test_new_look_is_used_even_if_the_picture_did_not_change(db, model, look, monkeypatch):  # noqa: F811
    monkeypatch.setenv("CHANGE_GATE_MODE", "on")
    cfg_mod.get_settings.cache_clear()
    rig = Rig(db, rule_type="KEEP_OUT")
    blocked = scene((face(1), SPOT, 0, 1.0), seed=3)
    assert shoot(rig, blocked)["verdict"] == "NORMAL"
    assert shoot(rig, blocked)["detection_source"] == "REUSED"
    add_look(db, rig, look)
    res = shoot(rig, blocked)
    assert (res["detection_source"], res["change_gate_reason"], res["verdict"]) == ("DETECTOR", "LOOKS_CHANGED", "VIOLATION_CANDIDATE")


# ---- 등록 ----
def shown_photo(api) -> tuple[str, str]:  # noqa: F811
    """(구역, 화면에 보이는 점검 사진). 무늬 있는 물건이 놓인 사진을 새로 넣는다."""
    zone = api("manager", "GET", "/zones").json()[0]["id"]
    with db_mod.SessionLocal() as s:
        site = s.scalar(select(EvidenceAsset.site_id))
        asset = save_asset(s, site_id=site, kind="RAW", data=scene((face(1), SPOT, 0, 1.0)), ext="jpg", mime_type="image/jpeg").id
        s.commit()
    return zone, asset


@pytest.fixture()
def no_people(monkeypatch):
    monkeypatch.setattr("app.api.registration.person_problem", lambda data: None)


def test_register_a_new_kind_by_clicking_then_add_and_remove_faces(api, no_people):  # noqa: F811
    zone, asset = shown_photo(api)
    body = {"label": NAME, "model_class_name": f" {NAME} ", "photo_asset_id": asset, "seg_mask_json": square(), "registration_mode": "SEGMENTED"}
    r = api("manager", "POST", f"/zones/{zone}/objects", json=body)
    assert r.status_code == 200 and r.json()["look_note"] is None
    mine = lambda: next((o for o in api("manager", "GET", f"/zones/{zone}").json()["objects"] if o["label"] == NAME), None)  # noqa: E731
    assert mine() is None  # 결재 전에는 바뀌지 않는다
    approve(api, r.json()["approval_request_id"])
    obj = mine()
    assert obj["model_class_name"] == NAME and len(obj["looks_json"]) == 1
    assert api("manager", "GET", f"/assets/{obj['looks_json'][0]}/content").status_code == 200

    r = api("manager", "PATCH", f"/objects/{obj['id']}", json={"photo_asset_id": asset, "look_polygon": square((430, 310), 100)})
    approve(api, r.json()["approval_request_id"])
    first, second = mine()["looks_json"]
    assert first == obj["looks_json"][0]
    r = api("manager", "PATCH", f"/objects/{obj['id']}", json={"remove_look": first})
    approve(api, r.json()["approval_request_id"])
    assert mine()["looks_json"] == [second]
    with db_mod.SessionLocal() as s:
        old, kept = s.get(EvidenceAsset, first), s.get(EvidenceAsset, second)
        assert (old.is_pinned, kept.is_pinned) == (False, True) and old.expires_at and kept.expires_at is None
    # 등록을 해제하면 남은 모습도 보관 기간 뒤에 지운다
    approve(api, api("manager", "PATCH", f"/objects/{obj['id']}", json={"is_active": False}).json()["approval_request_id"])
    with db_mod.SessionLocal() as s:
        assert s.get(EvidenceAsset, second).expires_at


def test_registration_that_could_never_be_found_is_refused(api, no_people, monkeypatch):  # noqa: F811
    zone, asset = shown_photo(api)
    url, base = f"/zones/{zone}/objects", {"label": NAME, "model_class_name": NAME}
    send = lambda **kw: api("manager", "POST", url, json={**base, **kw})  # noqa: E731
    assert send().status_code == 422  # 배우지 않은 물건인데 모습이 없다
    assert send(photo_asset_id=asset).status_code == 422  # 윤곽이 없다
    assert send(photo_asset_id="없는 사진", seg_mask_json=square()).status_code == 409
    assert send(photo_asset_id=asset, seg_mask_json=square(), model_class_name="가,나").status_code == 422
    plain = send(photo_asset_id=asset, seg_mask_json=[[20, 20], [60, 20], [60, 60], [20, 60]])
    assert "찾기 어려울" in plain.json()["look_note"]
    monkeypatch.setattr("app.api.registration.person_problem", lambda data: "사진에 사람이 있습니다.")
    assert send(photo_asset_id=asset, seg_mask_json=square()).status_code == 409


def test_known_name_typed_by_hand_becomes_the_known_kind(api):  # noqa: F811
    zone = api("manager", "GET", "/zones").json()[0]["id"]
    r = api("manager", "POST", f"/zones/{zone}/objects", json={"label": "입구 소화기", "model_class_name": "소화기"})
    approve(api, r.json()["approval_request_id"])
    assert next(o for o in api("manager", "GET", f"/zones/{zone}").json()["objects"] if o["label"] == "입구 소화기")["model_class_name"] == "fire_extinguisher"


def test_removed_look_is_deleted_after_the_retention_period(db, look):  # noqa: F811
    """지운 모습만 30일 뒤에 사라진다. 쓰는 모습은 오래돼도 둔다 (B10)."""
    site_id = db.scalar(select(Zone.site_id))
    old = utcnow() - dt.timedelta(days=800)
    used, removed, waiting = (save_asset(db, site_id=site_id, kind="OBJECT_LOOK", data=look, is_pinned=pin) for pin in (True, False, False))
    used.created_at = removed.created_at = old
    removed.expires_at = utcnow() - dt.timedelta(minutes=1)
    db.flush()
    run_retention_sweep(db, site_id=site_id)
    assert [bool(a.deleted_at) for a in (used, removed, waiting)] == [False, True, False]
