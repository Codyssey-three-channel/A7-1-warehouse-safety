"""외부 API 질문 조회(C1)와 일간 보고서(A8)."""

from __future__ import annotations

import datetime as dt
import io
import json
import urllib.error

import pytest
from sqlalchemy import select

from app.core import config as cfg_mod
from app.core.security import utcnow
from app.models import Event, Zone
from app.services import adapters
from app.services.adapters import LocalLLMAdapter
from app.services.llm_query import Aliases
from tests.conftest import get_demo_user_headers
from tests.test_alert_confirm import db  # noqa: F401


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
