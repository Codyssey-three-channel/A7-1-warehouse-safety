"""점검 기록을 물건 이름으로 찾기 (#98)."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from app.models import Inspection, ZoneRule
from app.services.adapters import _object_hint, local_plan_schema
from app.services.llm_query import validate_and_execute_plan
from tests.test_alert_confirm import INSIDE, OUT, Rig, db  # noqa: F401


def find(db, rig, **filters):  # noqa: F811
    db.flush()
    r = validate_and_execute_plan(db, rig.cam.site_id, "점검", {"table": "inspections", "filters": {"camera_id": rig.cam.id, **filters}, "limit": 100})
    assert r["valid"], r["error"]
    return {row["id"] for row in r["rows"]}, r["applied_plan"]


def test_each_object_is_found_with_its_own_verdict(db):  # noqa: F811
    rig = Rig(db)
    db.add(ZoneRule(site_id=rig.cam.site_id, zone_id=rig.zone.id, rule_type="ABSENCE_WATCH", target_classes_json=["fire_extinguisher"], cooldown_sec=0, safety_margin_cm=0.0))
    db.flush()
    box_out = rig.shoot(OUT)["inspection_id"]  # 상자는 이탈, 소화기는 없음. 사진 전체의 판정은 하나뿐이다
    both = [{"class_name": c, "confidence": 0.9, "bbox_xyxy": INSIDE} for c in ("cardboard_box", "fire_extinguisher")]
    fine = rig.shoot(hint_detections=both, hints=False)["inspection_id"]
    off = rig.shoot(is_available=False, error_code="STREAM_OFFLINE")["inspection_id"]

    assert find(db, rig, object_class="cardboard_box", inspection_verdict="VIOLATION_CANDIDATE")[0] == {box_out}
    assert find(db, rig, object_class="fire_extinguisher", inspection_verdict="ABSENCE_CANDIDATE")[0] == {box_out}
    assert find(db, rig, object_class="fire_extinguisher", inspection_verdict="VIOLATION_CANDIDATE")[0] == set()  # 상자의 판정이 섞이지 않는다
    assert find(db, rig, object_class="fire_extinguisher", inspection_verdict="NORMAL")[0] == {fine}
    assert find(db, rig, object_class="fire_extinguisher", inspection_verdict=["NORMAL", "ABSENCE_CANDIDATE"])[0] == {box_out, fine}
    assert find(db, rig, object_class="cardboard_box", inspection_verdict="INSPECTION_UNAVAILABLE", is_available=False)[0] == {off}
    ids, plan = find(db, rig, object_class="cardboard_box")
    assert ids == {box_out, fine, off} and "빠져" not in plan["summary_ko"]
    assert plan["filters"]["object_class"] == "cardboard_box"
    assert find(db, rig, object_class="jerrycan")[0] == set()


def test_unseeable_photo_keeps_the_objects_it_was_for(db):  # noqa: F811
    rig = Rig(db)
    insp = rig.shoot(OUT, conf=0.9, force_ambiguous=True, recheck_fail=True)["inspection_id"]
    assert find(db, rig, object_class="cardboard_box", inspection_verdict="UNVERIFIABLE")[0] == {insp}


def test_older_records_without_names_are_mentioned(db):  # noqa: F811
    rig = Rig(db)
    db.get(Inspection, rig.shoot(OUT)["inspection_id"]).object_verdicts = None
    new = rig.shoot(OUT)["inspection_id"]
    ids, plan = find(db, rig, object_class="cardboard_box", inspection_verdict="VIOLATION_CANDIDATE")
    assert ids == {new} and "오래된 점검 기록은 빠져 있음" in plan["summary_ko"]


@pytest.mark.parametrize("filters", [{"object_class": "%"}, {"object_class": "cardboard_box", "inspection_verdict": [1]}, {"object_class": "cardboard_box", "inspection_verdict": []}])
def test_wrong_values_are_refused(db, filters):  # noqa: F811
    rig = Rig(db)
    assert not validate_and_execute_plan(db, rig.cam.site_id, "점검", {"table": "inspections", "filters": filters, "limit": 5})["valid"]


@pytest.mark.parametrize(
    ("question", "wanted"),
    [
        ("카메라2에 부재된 소화기 몇대야?", True),
        ("말통 점검 기록", True),
        ("말통이 왜 점검 불가로 떠?", False),
        ("소화기 이탈 알림", False),
        ("카메라1 점검 기록", False),
        ("처음 보는 사람도 알게 애매한 점검 기록", False),
    ],
)
def test_only_such_questions_get_the_hint(question, wanted):
    assert bool(_object_hint(question)) is wanted
    inspections = next(s for s in local_plan_schema(question)["anyOf"] if s["properties"]["table"]["enum"] == ["inspections"])
    assert ("object_class" in inspections["properties"]["filters"]["properties"]) is wanted


def test_view_has_the_column(db):  # noqa: F811
    db.execute(text("SELECT object_verdicts FROM v_llm_inspections LIMIT 1"))
