"""구역·카메라·상태를 여러 개 한 번에 묻기 (#73)."""
import json

import pytest
from sqlalchemy import select

from app.models import Event, Zone
from app.services.adapters import QUERY_PLAN_JSON_SCHEMA, _asked_several, local_plan_schema, local_query_prompt, use_status_words
from app.services.glossary import split_other_objects
from app.services.llm_query import validate_and_execute_plan
from tests.test_alert_confirm import db  # noqa: F401
from tests.test_api_llm_and_daily_report import api  # noqa: F401



def _system(api):  # noqa: F811
    return json.loads(api.sent[-1][1])["messages"][0]["content"]


def test_two_verdicts_at_once(db):  # noqa: F811
    events = list(db.scalars(select(Event)))
    verdicts = list({e.inspection_verdict for e in events})[:2]
    result = validate_and_execute_plan(
        db, events[0].site_id, "이탈이나 부재인 알림",
        {"table": "events", "filters": {"inspection_verdict": verdicts}, "limit": 50},
    )
    assert result["valid"]
    assert {r["verdict"] for r in result["rows"]} <= set(verdicts)
    assert result["rows"]


def test_two_zones_at_once(db):  # noqa: F811
    events = list(db.scalars(select(Event)))
    zone_ids = list({e.zone_id for e in events})[:2]
    result = validate_and_execute_plan(
        db, events[0].site_id, "두 구역 알림",
        {"table": "events", "filters": {"zone_id": zone_ids}, "limit": 50},
    )
    assert result["valid"] and result["rows"]


def test_empty_list_rejected(db):  # noqa: F811
    events = list(db.scalars(select(Event)))
    result = validate_and_execute_plan(
        db, events[0].site_id, "알림",
        {"table": "events", "filters": {"zone_id": []}, "limit": 50},
    )
    assert not result["valid"]


def test_llm_answer_with_two_zones_reaches_the_query(api, db):  # noqa: F811
    zone_ids = sorted({e.zone_id for e in db.scalars(select(Event))})[:2]
    names = [db.get(Zone, z).name for z in zone_ids]
    order = list(db.scalars(select(Zone.id).order_by(Zone.id)))
    api.plan = {**api.plan, "limit": 100, "filters": {"zone_id": [f"구역{order.index(z) + 1}" for z in zone_ids]}}
    r = api.ask(f"{names[0]}과 {names[1]} 알림 보여줘").json()
    assert r["valid"] and r["applied_plan"]["filters"] == {"zone_id": zone_ids}
    found = {db.get(Event, row["id"]).zone_id for row in r["rows"]}
    assert found == set(zone_ids)  # 두 구역이 모두 나온다
    # 여러 개를 묻는 질문에만 답 형식이 목록을 허용한다. 다른 질문의 지시문은 그대로다
    single = json.dumps(QUERY_PLAN_JSON_SCHEMA, ensure_ascii=False)
    assert '"type": "array", "minItems": 2' in _system(api) and single not in _system(api)
    api.plan = {**api.plan, "filters": {}}
    api.ask(f"{names[0]} 알림 보여줘")
    assert _system(api).endswith(single)


@pytest.mark.parametrize("question, columns", [
    ("구역1과 구역2 알림", {"zone_id"}), ("카메라1하고 카메라2 점검", {"camera_id"}), ("이탈이나 걸침 알림", {"inspection_verdict"}),
    ("처리가 덜 됐거나 조치 중인 알림", {"action_status"}), ("구역1의 이탈 알림", set()), ("이탈이나 수량 부족인 알림", set()), ("소화기 이탈 알림 3개", set()),
    ("오탐 알림이 몇 건이나 되지", set()), ("확인 필요 판정이 나온 점검", set()), ("구역1에서 꺼진 구역 3곳", set()),
])
def test_only_questions_about_several_values_get_the_list_format(question, columns):
    assert _asked_several(question) == columns


def _local_filters(question, table):
    return next(s["properties"]["filters"]["properties"] for s in local_plan_schema(question)["anyOf"] if s["properties"]["table"]["enum"] == [table])


def test_local_llm_can_name_one_zone_or_several_values():
    assert {"type": "string"} in _local_filters("구역1 사용 중이야?", "zones")["zone_id"]["anyOf"]
    assert _local_filters("구역1 사용 중이야?", "zones")["is_active"] == {"anyOf": [{"type": "null"}]}  # 켜졌는지로 거르지 않는다
    assert "one zone" in local_query_prompt("구역1 사용 중이야?")
    zones = _local_filters("구역1과 구역2 알림", "events")
    assert [f.get("type") for f in zones["zone_id"]["anyOf"]] == ["string", "array", "null"] and len(zones["alert_level"]["anyOf"]) == 2
    assert "several values of zone_id" in local_query_prompt("구역1과 구역2 알림")


@pytest.mark.parametrize("question", ["구역1의 이탈 알림", "꺼진 구역 7개만 보여줘", "오탐 알림이 몇 건이나 되지"])
def test_local_llm_keeps_the_trained_format_for_other_questions(question):
    """이미 학습한 모델은 이 글과 형식으로 배웠다. 바뀌면 다시 학습해야 한다."""
    assert ("zone_id" in _local_filters(question, "zones")) == ("구역1" in question)
    assert all(len(f["anyOf"]) == 2 for t in ("events", "inspections") for f in _local_filters(question, t).values())
    assert not any(w in local_query_prompt(question).rsplit("Hint:", 1)[-1] for w in ("one zone", "use table zones", "several values"))


@pytest.mark.parametrize("bad", [{"a": 1}, [{"a": 1}], ["z-ext", ["x"]], [None]])
def test_strange_value_is_rejected_before_the_db(db, bad):  # noqa: F811
    result = validate_and_execute_plan(db, "site", "알림", {"table": "events", "filters": {"zone_id": bad}, "limit": 50})
    assert not result["valid"] and "쓸 수 없는 조건 값" in result["error"]


def test_other_objects_are_checked_inside_a_list():
    plan = {"filters": {"object_class": ["jerrycan", "fire_extinguisher"]}, "unknown_terms": []}
    split_other_objects(plan, "드럼통과 소화기 알림")
    assert plan == {"filters": {"object_class": ["fire_extinguisher"]}, "unknown_terms": ["드럼통"]}
    plan = {"filters": {"object_class": ["jerrycan"]}}
    split_other_objects(plan, "드럼통 알림")
    assert plan == {"filters": {}, "unknown_terms": ["드럼통"]}
    plan = {"filters": {"object_class": ["jerrycan"]}}
    split_other_objects(plan, "말통 알림")
    assert plan["filters"] == {"object_class": ["jerrycan"]}


def test_known_word_already_in_the_list_is_not_asked_again():
    plan = {"table": "events", "filters": {"inspection_verdict": ["BOUNDARY", "WRONG_ITEM"]}, "unknown_terms": ["다른물건"]}
    use_status_words(plan)
    assert plan["unknown_terms"] == []
