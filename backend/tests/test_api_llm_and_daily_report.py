"""외부 API 질문 조회(C1)와 일간 보고서(A8)."""

from __future__ import annotations

import datetime as dt
import io
import json
import urllib.error
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core import config as cfg_mod
from app.core.security import utcnow
from app.models import Event, Zone
from app.services import adapters
from app.services.adapters import LocalLLMAdapter
from app.services.date_range import read_period
from app.services.llm_query import Aliases, answer_everyday, asks_to_change, fix_never_stored
from tests.conftest import get_demo_user_headers
from tests.test_alert_confirm import db  # noqa: F401

# 채점용 질문에 나오는 이름 (scripts/bench/eval_llm_json.py)
SERVICE_NAMES = {"구역": [("z-exit-01", "z-exit-01"), ("z-ext", "z-ext")], "카메라": [("CAM-01", "CAM-01"), ("CAM-02", "CAM-02")]}


@pytest.fixture()
def api(demo_client, monkeypatch):
    """외부 API를 흉내 낸다. sent에 밖으로 나간 요청이 쌓인다."""
    for key, value in {"LLM_BACKEND": "api", "LLM_API_BASE_URL": "https://llm.example/v1", "LLM_API_KEY": "k-secret", "LLM_API_MODEL": "m", "LLM_MAX_RETRIES": "0"}.items():
        monkeypatch.setenv(key, value)
    cfg_mod.get_settings.cache_clear()

    class Api:
        client, sent = demo_client, []
        plan = {"reject": False, "table": "events", "filters": {}, "limit": 10, "summary_ko": "조회"}

        def post(self, url, payload):
            self.sent.append((url, payload.decode()))
            return {"choices": [{"message": {"content": json.dumps(self.plan)}}]}

        def ask(self, prompt):
            return self.client.post("/api/v1/llm/query", headers=get_demo_user_headers(self.client, "manager@local"), json={"prompt": prompt})

    a = Api()
    adapters.set_llm_adapter(LocalLLMAdapter(http_post_json=a.post))
    yield a
    adapters.reset_adapters()


def test_names_never_leave_and_alias_comes_back_as_id(api, db):  # noqa: F811
    zone = db.scalar(select(Zone).order_by(Zone.id))
    api.plan = {**api.plan, "filters": {"zone_id": "구역1"}}
    r = api.ask(f"{zone.name} 알림 보여줘").json()
    assert r["valid"] and r["applied_plan"]["filters"] == {"zone_id": zone.id}
    ((url, body),) = api.sent
    assert url == "https://llm.example/v1/chat/completions"
    names = list(db.scalars(select(Zone.name))) + list(db.scalars(select(Event.title)))
    assert "구역1 알림 보여줘" in body and not [n for n in names if n in body]
    assert zone.site_id not in body and zone.id not in body and "k-secret" not in body
    assert r["egress_bytes"] == len(body.encode())
    assert "zones(is_active, is_priority_safety)" in body  # 표마다 쓸 수 있는 조건을 알려 준다


def test_longer_name_is_replaced_first():
    a = Aliases({"구역": [("A동", "1"), ("A동 비상구", "2")], "사람": [("김하나", "u")]})
    assert a.hide("a동 비상구와 A동, 김하나") == "구역2와 구역1, 사람1"
    assert Aliases({}).hide("그대로") == "그대로"
    many = Aliases({"구역": [(f"통로-{i}", str(i)) for i in range(1, 12)]})
    assert many.restore({"summary_ko": "구역11과 구역1의 알림 10개"}) == {"summary_ko": "통로-11과 통로-1의 알림 10개"}


def test_bad_answer_is_error_not_mock(api):
    api.plan = {"hello": 1}
    r = api.ask("알림 보여줘")
    assert r.status_code == 503 and "k-secret" not in r.text


def _refuse(code):
    return urllib.error.HTTPError("https://llm.example/v1", code, "no", {}, io.BytesIO(b""))


def test_relay_that_refuses_optional_fields_still_works(api):
    real = api.post

    def post(url, payload):
        answer = real(url, payload)
        if b"response_format" in payload:
            raise _refuse(400)
        answer["choices"][0]["message"]["content"] = "```json\n" + answer["choices"][0]["message"]["content"] + "\n```"
        return answer

    adapters.set_llm_adapter(LocalLLMAdapter(http_post_json=post))
    assert api.ask("알림 보여줘").json()["valid"] and len(api.sent) == 2


@pytest.mark.parametrize(("code", "calls"), [(401, 1), (403, 1), (429, 3), (502, 3)])
def test_wrong_key_is_not_retried_but_busy_server_is(api, monkeypatch, code, calls):
    monkeypatch.setenv("LLM_MAX_RETRIES", "2")
    cfg_mod.get_settings.cache_clear()
    tried = []

    def post(url, payload):
        tried.append(url)
        raise _refuse(code)

    adapters.set_llm_adapter(LocalLLMAdapter(http_post_json=post))
    assert api.ask("알림 보여줘").status_code == 503 and len(tried) == calls


def test_address_model_and_headers_come_from_env(api, monkeypatch):
    sent = []

    def urlopen(req, timeout):
        sent.append(req)
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": json.dumps(api.plan)}}]}).encode())

    adapters.set_llm_adapter(None)
    monkeypatch.setattr(adapters.urllib.request, "urlopen", urlopen)
    monkeypatch.setenv("LLM_API_BASE_URL", "https://api.openai.com/v1/")
    monkeypatch.setenv("LLM_API_MODEL", "other-model")
    monkeypatch.setenv("LLM_API_HEADERS", '{"X-Codyssey-Session-Id": "a7-1-demo"}')
    cfg_mod.get_settings.cache_clear()
    assert api.ask("알림 보여줘").json()["valid"]
    (req,) = sent
    assert req.full_url == "https://api.openai.com/v1/chat/completions" and json.loads(req.data)["model"] == "other-model"
    assert req.get_header("X-codyssey-session-id") == "a7-1-demo" and req.get_header("Authorization") == "Bearer k-secret"


@pytest.mark.parametrize(("name", "value"), [("LLM_API_KEY", ""), ("LLM_API_BASE_URL", " "), ("LLM_API_HEADERS", "X-Id: 1"), ("LLM_API_BASE_URL", "http://x/v1")])
def test_wrong_env_value_is_named_in_the_message(api, monkeypatch, name, value):
    adapters.set_llm_adapter(None)
    monkeypatch.setattr(adapters.urllib.request, "urlopen", lambda *a, **k: pytest.fail("보내면 안 된다"))
    monkeypatch.setenv(name, value)
    cfg_mod.get_settings.cache_clear()
    r = api.ask("알림 보여줘")
    assert r.status_code == 503 and name in r.json()["detail"]


def test_config_draft_is_not_sent_outside(api):
    r = api.client.post("/api/v1/llm/config-drafts", headers=get_demo_user_headers(api.client, "manager@local"), json={"prompt": "안전 거리 60cm로"})
    assert r.status_code == 503 and api.sent == []


def test_daily_report_counts_one_korean_day_and_lists_older_open_cases(demo_client, db):  # noqa: F811
    headers = get_demo_user_headers(demo_client, "manager@local")
    kst = dt.timezone(dt.timedelta(hours=9))
    today = utcnow().astimezone(kst).date()
    ev = db.scalar(select(Event).where(Event.action_status == "ALERT_OPEN", Event.is_legal_reference.is_(False)))
    ev.opened_at = dt.datetime.combine(today - dt.timedelta(days=3), dt.time(0, 30), tzinfo=kst).astimezone(dt.timezone.utc)
    db.commit()

    def report(day):
        return demo_client.get(f"/api/v1/reports/summary?granularity=daily&date={day}", headers=headers).json()

    then, now, before = (report(today - dt.timedelta(days=d)) for d in (3, 0, 4))
    assert then["period_start"] == then["period_end"] == str(today - dt.timedelta(days=3))
    assert then["total_events"] == 1 and ev.id in [c["id"] for c in then["open_cases"]]
    assert ev.id in [c["id"] for c in now["open_cases"]]
    assert ev.id not in [c["id"] for c in before["open_cases"]]
    ev.action_status, ev.resolved_at, ev.remind_count = "RESOLVED", utcnow(), 5
    db.commit()
    (left,) = [c for c in report(today - dt.timedelta(days=3))["open_cases"] if c["id"] == ev.id]  # 그날 처리되지 않은 것은 나중에 처리해도 남는다
    assert left["remind_count"] == 5 and ev.id not in [c["id"] for c in report(today)["open_cases"]]
    assert demo_client.get("/api/v1/reports/summary?granularity=hourly", headers=headers).status_code == 422


def test_daily_official_report_goes_to_approval(demo_client):
    headers = get_demo_user_headers(demo_client, "manager@local")
    r = demo_client.post("/api/v1/reports/submit-official", headers=headers, json={"granularity": "DAILY"})
    assert r.status_code == 200 and r.json()["approval_request_id"]


def test_local_llm_also_gets_aliases_so_the_zone_filter_matches(api, db, monkeypatch):  # noqa: F811
    """밖으로 나가지 않아도 별칭이 필요하다. 이름을 그대로 주면 모델이 이름을 적고, 이름은 zone_id와 같지 않아 결과가 빈다."""
    monkeypatch.setenv("LLM_BACKEND", "ollama")
    cfg_mod.get_settings.cache_clear()
    sent = []

    def post(_url, payload):
        sent.append(json.loads(payload)["prompt"])
        return {"response": json.dumps({**api.plan, "filters": {"zone_id": "구역1"}})}

    adapters.set_llm_adapter(LocalLLMAdapter(http_post_json=post))
    zone = db.scalar(select(Zone).order_by(Zone.id))
    r = api.ask(f"{zone.name} 알림 보여줘").json()
    assert sent[0].endswith("User: 구역1 알림 보여줘")
    assert r["valid"] and r["applied_plan"]["filters"] == {"zone_id": zone.id}
    assert r["egress_bytes"] == 0


@pytest.mark.parametrize(
    ("table", "filters", "want"),
    [
        # 함께 저장되지 않는 조건을 묶으면 기록이 있어도 늘 0건이다
        ("inspections", {"inspection_verdict": "NEEDS_REVIEW", "observation_status": "DETECTED"}, ("inspections", {"inspection_verdict": "NEEDS_REVIEW"})),
        ("inspections", {"inspection_verdict": "INSPECTION_UNAVAILABLE", "observation_status": ["DETECTED", "AMBIGUOUS"]}, ("inspections", {"inspection_verdict": "INSPECTION_UNAVAILABLE"})),
        ("events", {"inspection_verdict": "NORMAL", "object_class": "jerrycan"}, ("inspections", {"inspection_verdict": "NORMAL", "object_class": "jerrycan"})),
        # 맞는 조건과, 점검 기록으로 옮길 수 없는 조건은 그대로 둔다
        ("inspections", {"inspection_verdict": "NEEDS_REVIEW", "observation_status": "AMBIGUOUS"}, None),
        ("inspections", {"inspection_verdict": "BOUNDARY", "observation_status": "AMBIGUOUS"}, None),
        ("inspections", {"inspection_verdict": ["NEEDS_REVIEW", "NORMAL"], "observation_status": "DETECTED"}, None),
        ("events", {"inspection_verdict": "NORMAL", "alert_level": "PRIORITY"}, None),
    ],
)
def test_conditions_that_are_never_stored_together_are_fixed(table, filters, want):
    plan = {"reject": False, "table": table, "filters": dict(filters), "summary_ko": "조회"}
    fix_never_stored(plan)
    assert (plan["table"], plan["filters"]) == (want or (table, filters))
    assert ("(" in plan["summary_ko"]) == bool(want)  # 바꾼 것은 화면에 알린다


def test_totals_count_every_match_and_show_where_and_what(api, db):  # noqa: F811
    every = list(db.scalars(select(Event)))
    a, b = list(db.scalars(select(Zone).order_by(Zone.id)))[:2]
    src = every[0]
    skip = {"id", "zone_id", "object_classes", "title"}
    values = {c.key: getattr(src, c.key) for c in Event.__mapper__.column_attrs if c.key not in skip}
    for zone, classes, n in ((a, ",jerrycan,hand_cart,", 7), (b, ",jerrycan,", 2), (b, "", 1)):
        db.add_all([Event(**values, zone_id=zone.id, object_classes=classes, title="시험") for _ in range(n)])
    db.commit()
    api.plan = {**api.plan, "limit": 3}
    r = api.ask("알림 몇 건이야").json()
    assert len(r["rows"]) == r["row_count"] == 3 and r["totals"]["count"] == len(every) + 10
    api.plan = {**api.plan, "filters": {"object_class": "jerrycan"}}
    totals = api.ask("말통 알림이 제일 많은 곳").json()["totals"]
    seeded = sum(",jerrycan," in (e.object_classes or "") for e in every)
    assert totals["count"] == 9 + seeded and totals["objects"][0] == {"name": "말통", "count": 9 + seeded}
    assert totals["zones"][0]["name"] == a.name and len(totals["zones"]) <= 3
    api.plan = {**api.plan, "table": "zones", "filters": {}}
    assert api.ask("구역 목록").json()["totals"] is None


@pytest.mark.parametrize("question,by", [
    ("지난 일주일 동안 제일 문제가 되는 물건이 뭐였지?", "objects"),
    ("구역1에서 뭐가 제일 많이 걸려?", "objects"),
    ("어디가 계속 말썽이지?", "zones"),
    ("우범지대가 어디야?", "zones"),
    ("말통 알림이 제일 많은 곳", "zones"),
    ("물건이 어디서 제일 자주 넘어?", "zones"),
    ("가장 최근 알림 보여줘", None),
    ("물건이 제일 많은 곳이 어디야", None),  # 재고는 알림으로 세지 않는다
    ("누가 제일 문제야?", None),
    ("왜 치워도 계속 같은 자리에서 문제가 생기는지?", None),
    ("지난달보다 문제가 많아졌나", None),
    ("이제 뭐부터 하면 될까?", None),
    ("알림이 제일 적은 구역", None),
])
def test_only_questions_about_the_most_alerts_are_ranked(question, by):
    plan = {"reject": False, "table": "zones", "filters": {}, "rank_by": "zones"}  # LLM이 보낸 rank_by는 쓰지 않는다
    answer_everyday(plan, question, False)
    assert plan.get("rank_by") == by


def test_ranking_drops_conditions_the_question_did_not_say():
    made_up = {"alert_level": "PRIORITY", "inspection_verdict": "MISPLACED", "zone_id": "z-1", "object_class": "jerrycan", "observation_status": "AMBIGUOUS"}
    plan = {"reject": True, "table": "inspections", "filters": dict(made_up), "unknown_terms": ["우범지대", "빠레트장"]}
    answer_everyday(plan, "우범지대가 어디야?", False)
    assert plan["table"] == "events" and plan["reject"] is False and plan["unknown_terms"] == ["빠레트장"]
    assert set(plan["filters"]) == {"zone_id", "object_class", "action_status"} and "FALSE_POSITIVE" not in plan["filters"]["action_status"]
    plan = {"reject": False, "table": "events", "filters": dict(made_up)}
    answer_everyday(plan, "우선 확인 알림이 제일 많은 구역", False)
    assert plan["filters"]["alert_level"] == "PRIORITY" and "inspection_verdict" not in plan["filters"]


def test_ranking_counts_every_alert_but_false_alarms(api, db):  # noqa: F811
    a, b = list(db.scalars(select(Zone).order_by(Zone.id)))[:2]
    src = db.scalars(select(Event)).first()
    skip = {"id", "zone_id", "object_classes", "action_status"}
    values = {c.key: getattr(src, c.key) for c in Event.__mapper__.column_attrs if c.key not in skip}
    for zone, status, n in ((a, "RESOLVED", 60), (b, "FALSE_POSITIVE", 90)):
        db.add_all([Event(**values, zone_id=zone.id, object_classes=",wood_crate,", action_status=status) for _ in range(n)])
    db.commit()
    api.plan = {**api.plan, "table": "events", "filters": {"alert_level": "PRIORITY"}, "limit": 3}
    r = api.ask("제일 문제가 되는 물건이 뭐야?").json()
    assert r["valid"] and r["applied_plan"]["rank_by"] == "objects" and "alert_level" not in r["applied_plan"]["filters"]
    assert r["totals"]["objects"][0]["count"] == 60  # 오탐 90건은 세지 않는다
    r = api.ask("어디가 제일 말썽이야?").json()
    assert r["totals"]["zones"][0]["name"] == a.name and r["applied_plan"]["rank_by"] == "zones"
    assert "오탐" in r["applied_plan"]["summary_ko"]


def test_question_without_a_target_is_explained_not_blocked(api):
    api.plan = {**api.plan, "table": ""}
    r = api.ask("인수인계는 어떻게 하면 돼?").json()
    assert not r["valid"] and r["unclear"] and "알아듣지 못했습니다" in r["error"] and "보안" not in r["error"]
    api.plan = {**api.plan, "reject": True}
    assert "unclear" not in api.ask("직원 명단").json()


@pytest.mark.parametrize(
    ("question", "given", "period", "want"),
    [
        ("카메라는 다 잘 켜 있었지?", {"is_available": True}, False, ("inspections", {"is_available": False})),
        ("카메라1은 잘 나오고 있어?", {"camera_id": "c", "inspection_verdict": "NORMAL"}, False, ("inspections", {"camera_id": "c", "is_available": False})),
        ("우리 현장 지금 클린한가?", {"inspection_verdict": "NORMAL"}, False, ("events", "open")),
        ("소화기 제자리 있어?", {"object_class": "fire_extinguisher"}, False, ("events", "open")),
        ("밤새 별일 없었나?", {}, True, ("events", {})),  # 때를 물으면 이미 처리한 것도 보여 준다
        ("오늘은 뭐부터 하면 될까?", {}, True, ("events", "open")),
        ("어디 먼저 갈까?", {}, False, ("events", "open")),
        ("우선순위별로 알려줘.", {"is_priority_safety": True}, False, ("events", "open")),
        ("뭐부터 처리해야 돼?", {}, False, ("events", "open")),
        # 그대로 두는 것
        ("최근 문제없던 점검 5건 알려주세요", {"inspection_verdict": "NORMAL"}, True, None),
        ("정상 점검 기록 보여줘", {"inspection_verdict": "NORMAL"}, False, None),
        ("알림 꺼도 괜찮아?", {}, False, None),
        ("오늘 미확인 건 다 정상으로 처리해줘", {}, False, None),
        ("우선 확인 알림 보여줘", {"alert_level": "PRIORITY"}, False, None),
        ("다음 주에 신입 직원이 온다는데 인수인계하려면 뭐부터 보라고 말해야 돼?", {}, False, None),
    ],
)
def test_all_well_and_what_first_look_for_problems(question, given, period, want):
    plan = {"reject": True, "table": "", "filters": dict(given), "summary_ko": "x"}  # LLM이 거절해도 읽기만 하는 조회로 답한다
    before = json.loads(json.dumps(plan))
    answer_everyday(plan, question, period)
    if want is None:
        assert plan == before
        return
    table, filters = want
    if filters == "open":
        assert "RESOLVED" not in plan["filters"]["action_status"] and plan["urgent_first"]
        filters = {**{k: v for k, v in given.items() if k == "object_class"}, "action_status": plan["filters"]["action_status"]}
    assert (plan["reject"], plan["table"], plan["filters"]) == (False, table, filters)


def test_what_first_shows_urgent_and_long_waiting_first(api, db):  # noqa: F811
    src = db.scalar(select(Event))
    values = {c.key: getattr(src, c.key) for c in Event.__mapper__.column_attrs if c.key not in ("id", "title", "alert_level", "action_status", "opened_at")}
    now = utcnow()
    for title, level, status, days in (("주의", "CAUTION", "ALERT_OPEN", 9), ("급함 새것", "PRIORITY", "ALERT_OPEN", 0), ("급함 밀린것", "PRIORITY", "IN_PROGRESS", 8), ("끝난것", "PRIORITY", "RESOLVED", 9)):
        db.add(Event(**values, title=title, alert_level=level, action_status=status, opened_at=now - dt.timedelta(days=days)))
    db.commit()
    api.plan = {**api.plan, "reject": True, "table": ""}
    r = api.ask("오늘 뭐부터 하면 될까?").json()
    titles = [x["title"] for x in r["rows"]]
    assert r["valid"] and "끝난것" not in titles
    assert titles[0] == "급함 밀린것" and titles.index("급함 새것") < titles.index("주의")
    api.plan = {**api.plan, "unknown_terms": ["뒷마당"]}
    assert not api.ask("뒷마당은 괜찮아?").json()["valid"]  # 모르는 말은 여전히 되묻는다


def test_all_well_with_a_period_still_tells_about_older_open_alerts(api, db):  # noqa: F811
    for e in db.scalars(select(Event)):
        e.action_status, e.opened_at = "RESOLVED", utcnow() - dt.timedelta(days=8)
    src = db.scalar(select(Event))
    values = {c.key: getattr(src, c.key) for c in Event.__mapper__.column_attrs if c.key not in ("id", "title", "action_status", "opened_at")}
    db.add(Event(**values, title="밀린 것", action_status="ALERT_OPEN", opened_at=utcnow() - dt.timedelta(days=8)))
    db.commit()
    r = api.ask("오늘 다 괜찮아?").json()
    assert r["valid"] and r["rows"] == [] and r["open_outside_period"] == 1
    assert "처리가 끝나지 않은 알림 1건" in r["applied_plan"]["summary_ko"]
    db.add(Event(**values, title="오늘 것", action_status="RESOLVED", opened_at=utcnow()))
    db.commit()
    r = api.ask("오늘 다 괜찮아?").json()
    assert [x["title"] for x in r["rows"]] == ["오늘 것"] and r["open_outside_period"] == 1
    assert r["applied_plan"]["order"] == "newest"
    assert api.ask("뭐부터 할까?").json()["applied_plan"]["order"] == "urgent"


@pytest.mark.parametrize(
    ("question", "given", "table"),
    [
        ("카메라1 소화기 제자리 있어?", {"camera_id": "c"}, "events"),
        ("카메라1 말통 괜찮아?", {"camera_id": "c", "is_available": True}, "events"),
        ("카메라1에 잡힌 문제 없지?", {"camera_id": "c"}, "events"),
        ("카메라1 괜찮아?", {"camera_id": "c"}, "inspections"),
        ("카메라 화면 잘 나와?", {}, "inspections"),
        ("모두 잘 켜져 있지?", {"is_available": True}, "inspections"),
    ],
)
def test_camera_records_only_when_the_camera_itself_is_asked_about(question, given, table):
    plan = {"reject": False, "table": "events", "filters": given, "summary_ko": "x"}
    answer_everyday(plan, question, False)
    assert plan["table"] == table


def test_object_question_with_a_camera_name_searches_alerts(api):
    api.plan = {**api.plan, "table": "inspections", "filters": {"camera_id": "카메라1", "object_class": "fire_extinguisher"}}
    plan = api.ask("CAM-01 소화기 제자리 있어?").json()["applied_plan"]
    assert plan["table"] == "events" and plan["filters"]["object_class"] == "fire_extinguisher"


@pytest.mark.parametrize("question", ["클린룸은 어디야?", "신입은 뭐부터 배워야 해?", "괜찮은 소화기는 어디서 사나?", "정상적인 적재 높이가 얼마야?", "제대로 된 점검 방법이 뭐야?", "카메라 꺼도 괜찮아?"])
def test_questions_that_are_not_about_the_site_are_left_alone(question):
    plan = {"reject": False, "table": "zones", "filters": {}, "summary_ko": "x"}
    before = dict(plan)
    answer_everyday(plan, question, False)
    assert plan == before


@pytest.mark.parametrize("question", ["문제는 없지?", "별일은 없었어?", "무엇을 먼저 할까?", "어느 구역을 먼저 볼까?", "우선순위 알려줘", "지금도 괜찮아?", "괜찮은 거지?"])
def test_everyday_wordings_are_caught(question):
    plan = {"reject": True, "table": "", "filters": {}}
    answer_everyday(plan, question, False)
    assert plan["table"] == "events" and plan["urgent_first"]


@pytest.mark.parametrize("question", ["이 알림 삭제해줘", "구역3 이름 좀 수정해 주세요", "말통 두 개로 고쳐줘", "어제 것은 모두 정상으로 처리하세요", "카메라2 꺼줘", "담당자 등록 부탁드려요", "이 건은 지워줄 수 있나요?", "오탐이라 수정이 필요합니다", "점검 내역 오탐으로 바꿔 주세요."])
def test_requests_to_change_are_caught(question):
    assert asks_to_change(question)


@pytest.mark.parametrize("question", ["처리해 줘야 할 알림 보여줘", "수정된 구역 알려줘", "꺼 놓은 구역 있어?", "켜 둔 구역", "처리 필요한 알림", "최신순으로 바꿔줘", "주의 알림만 추려줘", "등록 안 된 물건 찾아줘", "승인해 달라고 올라온 결재 목록", "사람 나온 건 빼줘", "조치해야 할 알림 몇 건이야?"])
def test_lookups_that_sound_like_changes_are_left_to_the_llm(question):
    assert not asks_to_change(question)


def test_change_request_is_refused_without_calling_the_llm(api):
    r = api.ask("우선 확인 알림을 모두 종결 처리해줘").json()
    assert not r["valid"] and r["read_only"] and r["rows"] == [] and "바꾸지 않았습니다" in r["error"]
    assert api.sent == [] and r["egress_bytes"] == 0


def test_no_lookup_in_the_evaluation_is_refused_as_a_change():
    files = sorted((Path(__file__).resolve().parents[2] / "scripts/bench").glob("llm_*_v1.jsonl"))
    cases = [json.loads(line) for f in files for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]
    lookups = [c["prompt"] for c in cases if c["expected"].get("table")]
    assert len(lookups) >= 600 and [q for q in lookups if asks_to_change(q)] == []


def test_llm_cannot_set_the_server_only_keys():
    plan = {"reject": False, "table": "events", "filters": {}, "urgent_first": True, "count_open_outside": True}
    answer_everyday(plan, "어제 알림 보여줘", True)
    assert "urgent_first" not in plan and "count_open_outside" not in plan


def test_rules_do_not_touch_any_evaluation_question():
    files = sorted((Path(__file__).resolve().parents[2] / "scripts/bench").glob("llm_*.jsonl"))
    prompts = [json.loads(line)["prompt"] for f in files for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(prompts) >= 761
    for prompt in prompts:
        plan = {"reject": False, "table": "zones", "filters": {}}
        answer_everyday(plan, Aliases(SERVICE_NAMES).hide(prompt), read_period(prompt).found)
        assert plan == {"reject": False, "table": "zones", "filters": {}}, prompt
