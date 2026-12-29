"""용어 사전 (통합 명세 5.9)."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import func, select

from app.core import config as cfg_mod
from app.core.security import utcnow
from app.models import AuditLog, Event, GlossaryTerm, Inspection, ObjectProfile, Zone
from app.services import adapters, glossary
from app.services.adapters import LocalLLMAdapter
from tests.conftest import get_demo_user_headers
from tests.test_alert_confirm import db  # noqa: F401
from tests.test_api_llm_and_daily_report import api  # noqa: F401

URL = "/api/v1/llm/glossary"


@pytest.fixture(autouse=True)
def _reset():
    yield
    glossary.set_embedder_factory(None)
    cfg_mod.get_settings.cache_clear()


def _headers(api, user="manager@local"):  # noqa: F811
    return get_demo_user_headers(api.client, user)


def _system(api) -> str:  # noqa: F811
    return json.loads(api.sent[-1][1])["messages"][0]["content"]


def _add(api, term, meaning, user="manager@local"):  # noqa: F811
    r = api.client.post(URL, headers=_headers(api, user), json={"term": term, "meaning": meaning})
    assert r.status_code == 200, r.text
    return r.json()


def test_unknown_word_stops_the_query_until_the_user_explains_it(api, db):  # noqa: F811
    zone = db.scalar(select(Zone).order_by(Zone.id))
    api.plan = {**api.plan, "unknown_terms": ["뒷문"]}
    r = api.ask("뒷문 알림 보여줘").json()
    assert not r["valid"] and r["rows"] == [] and r["unknown_terms"] == ["뒷문"]
    (gap,) = api.client.get(URL, headers=_headers(api)).json()["gaps"]
    assert (gap["term"], gap["question"], gap["asked_count"]) == ("뒷문", "뒷문 알림 보여줘", 1)

    _add(api, "뒷문", f"{zone.name}을 부르는 말")
    assert api.client.get(URL, headers=_headers(api)).json()["gaps"] == []
    api.plan = {**api.plan, "unknown_terms": [], "filters": {"zone_id": "구역1"}}
    r = api.ask("뒷문 알림 보여줘").json()
    assert r["valid"] and r["used_terms"] == ["뒷문"] and r["applied_plan"]["filters"] == {"zone_id": zone.id}
    # 사전의 뜻도 이름을 별칭으로 바꿔 내보낸다
    assert '"뒷문": "구역1을 부르는 말"' in _system(api) and zone.name not in api.sent[-1][1]


def test_user_can_skip_or_dismiss_the_word(api):  # noqa: F811
    api.plan = {**api.plan, "unknown_terms": ["뒷문"]}
    api.ask("뒷문 알림")
    r = api.client.post("/api/v1/llm/query", headers=_headers(api), json={"prompt": "뒷문 알림", "skip_unknown": True}).json()
    assert r["valid"] and r["unknown_terms"] == ["뒷문"]
    (gap,) = api.client.get(URL, headers=_headers(api)).json()["gaps"]
    assert gap["asked_count"] == 2
    assert api.client.post(f"{URL}/gaps/{gap['id']}/dismiss", headers=_headers(api)).status_code == 200
    r = api.ask("뒷문 알림").json()
    assert r["valid"] and r["unknown_terms"] == []


def test_words_the_llm_made_up_are_ignored(api):  # noqa: F811
    api.plan = {**api.plan, "unknown_terms": ["창고 뒤", 3, "", None]}
    assert api.ask("알림 보여줘").json()["valid"]
    api.plan = {**api.plan, "unknown_terms": "알림"}
    assert api.ask("알림 보여줘").json()["valid"]


def test_dates_are_not_dictionary_words(api):  # noqa: F811
    api.plan = {**api.plan, "unknown_terms": ["오늘", "지난 주", "최근 3일"]}
    r = api.ask("오늘, 지난 주, 최근 3일 알림").json()
    assert r["valid"] and r["unknown_terms"] == [] and "오늘, 지난 주, 최근 3일" in r["applied_plan"]["summary_ko"]
    api.plan = {**api.plan, "unknown_terms": ["오늘식당"]}
    assert api.ask("오늘식당 알림").json()["unknown_terms"] == ["오늘식당"]


def test_same_word_is_updated_and_everything_is_audited(api, db):  # noqa: F811
    first = _add(api, "A 라인", "예전 뜻", "viewer@local")
    assert _add(api, "a라인", "새 뜻")["id"] == first["id"]
    assert db.scalar(select(func.count()).select_from(GlossaryTerm)) == 1
    url = f"{URL}/{first['id']}"
    assert api.client.delete(url, headers=_headers(api, "viewer@local")).status_code == 403
    assert api.client.delete(url, headers=_headers(api)).status_code == 200
    assert api.client.delete(url, headers=_headers(api)).status_code == 404
    actions = list(db.scalars(select(AuditLog.action).where(AuditLog.resource_type == "GLOSSARY_TERM").order_by(AuditLog.created_at)))
    assert sorted(actions) == ["GLOSSARY_TERM_DELETED", "GLOSSARY_TERM_SAVED", "GLOSSARY_TERM_SAVED"]


@pytest.mark.parametrize("body", [{"term": " ", "meaning": "뜻"}, {"term": "말", "meaning": ""}, {"term": "가" * 61, "meaning": "뜻"}])
def test_empty_or_long_input_is_refused(api, body):  # noqa: F811
    assert api.client.post(URL, headers=_headers(api), json=body).status_code == 422


def test_closest_terms_are_chosen_when_the_dictionary_is_large(api, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GLOSSARY_TOP_K", "2")
    monkeypatch.setenv("EMBEDDING_BACKEND", "ollama")
    cfg_mod.get_settings.cache_clear()
    calls = []

    def fake_model(url, payload):
        body = json.loads(payload)
        calls.append((url, body))
        # 소화기와 불 끄는 통은 글자가 다르지만 뜻이 같다
        return {"embeddings": [[1.0, 0.1] if ("소화기" in t or "불 끄는" in t) else [0.1, 1.0] for t in body["input"]]}

    glossary.set_embedder_factory(lambda: glossary.Embedder(http_post_json=fake_model))
    for term, meaning in (("가", "소화기 자리"), ("나", "휴게실"), ("다", "하역장"), ("라", "사무실")):
        assert _add(api, term, meaning)["embedding_model"] == "ollama:bge-m3"
    assert calls[0][0].endswith("/api/embed")
    calls.clear()
    api.ask("불 끄는 통이랑 라 알림")
    sent = _system(api)
    assert '"가"' in sent and '"라"' in sent and '"나"' not in sent and '"다"' not in sent
    assert len(calls) == 1 and len(calls[0][1]["input"]) == 1  # 저장한 임베딩을 다시 쓴다


def test_query_works_when_embedding_model_is_off_or_changed(api, db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GLOSSARY_TOP_K", "1")
    monkeypatch.setenv("EMBEDDING_BACKEND", "ollama")
    cfg_mod.get_settings.cache_clear()
    glossary.set_embedder_factory(lambda: glossary.Embedder(http_post_json=lambda u, p: {"embeddings": [[1.0, 0.0]] * len(json.loads(p)["input"])}))
    _add(api, "뒷문", "북쪽 출입구")
    _add(api, "앞문", "남쪽 출입구")

    def off(url, payload):
        raise ConnectionRefusedError

    glossary.set_embedder_factory(lambda: glossary.Embedder(http_post_json=off))
    assert api.ask("뒷문 알림").json()["used_terms"] == ["뒷문"]
    assert set(db.scalars(select(GlossaryTerm.embedding_model))) == {"ollama:bge-m3"}  # 잠깐 꺼졌다고 버리지 않는다
    monkeypatch.setenv("EMBEDDING_BACKEND", "ngram")
    cfg_mod.get_settings.cache_clear()
    glossary.set_embedder_factory(None)
    assert api.ask("뒷문 알림").json()["used_terms"] == ["뒷문"]
    db.expire_all()
    assert set(db.scalars(select(GlossaryTerm.embedding_model))) == {"ngram"}


def test_external_embedding_hides_names_and_counts_bytes(api, db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("EMBEDDING_BACKEND", "api")
    monkeypatch.setenv("LLM_BACKEND", "mock")
    cfg_mod.get_settings.cache_clear()
    adapters.set_llm_adapter(LocalLLMAdapter())
    sent = []

    def post(url, payload):
        sent.append((url, payload.decode()))
        n = len(json.loads(payload)["input"])
        return {"data": [{"index": i, "embedding": [1.0, float(i)]} for i in reversed(range(n))]}

    glossary.set_embedder_factory(lambda: glossary.Embedder(http_post_json=post))
    zone = db.scalar(select(Zone).order_by(Zone.id))
    _add(api, "뒷문", zone.name)
    assert sent[0][0] == "https://llm.example/v1/embeddings" and zone.name not in sent[0][1] and "구역1" in sent[0][1]


def test_other_site_terms_are_not_used(api, db):  # noqa: F811
    zone = db.scalar(select(Zone))
    other = glossary.find_terms(db, "other-site", zone.name, glossary.get_embedder(), str)
    _add(api, "뒷문", "뜻")
    assert other == [] == glossary.find_terms(db, "other-site", "뒷문", glossary.get_embedder(), str)


def test_same_object_by_another_name(api, db):  # noqa: F811
    events = list(db.scalars(select(Event)))
    for e in events:
        e.object_classes = ""
    events[0].object_classes = ",cardboard_box,hand_cart,"
    db.commit()
    api.plan = {**api.plan, "filters": {"object_class": "hand_cart"}}
    r = api.ask("끌차 알림 보여줘").json()
    assert r["valid"] and [x["id"] for x in r["rows"]] == [events[0].id]
    assert "끌차" in _system(api) and "자키" not in _system(api)  # 자키는 대차가 아니다 (2026-12-25 결정)

    # LLM이 아는 이름을 모른다고 해도 물건 조건을 잃지 않는다
    api.plan = {**api.plan, "filters": {}, "unknown_terms": ["핸드 카트"]}
    r = api.ask("핸드 카트 알림 보여줘").json()
    assert r["valid"] and r["applied_plan"]["filters"] == {"object_class": "hand_cart"} and r["unknown_terms"] == []

    api.plan = {**api.plan, "filters": {"object_class": "%"}, "unknown_terms": []}
    assert not api.ask("알림").json()["valid"]
    assert ["대차", "끌차"] == next(n for n in api.client.get(URL, headers=_headers(api)).json()["builtin"] if n[0] == "대차")[:2]


@pytest.mark.parametrize(
    ("question", "cls", "said"),
    [("파레트 알림 보여줘", "wood_crate", "파레트"), ("나무 팔레트 알림", "wood_crate", "팔레트"), ("파렛트 알림", "hand_cart", "파렛트"), ("드럼통 알림", "jerrycan", "드럼통"),
     ("자키 이탈 알림", "hand_cart", "자키"), ("핸드자키 알림", "hand_cart", "자키"), ("핸드 파렛트 알림", "hand_cart", "파렛트")],
)
def test_similar_but_different_object_is_not_queried_as_the_other(api, question, cls, said):  # noqa: F811
    api.plan = {**api.plan, "filters": {"object_class": cls}}
    r = api.ask(question).json()
    assert not r["valid"] and r["rows"] == [] and r["unknown_terms"] == [said]


@pytest.mark.parametrize(
    ("question", "given", "applied"),
    [("소화기랑 말통 알림", "jerrycan", ["jerrycan", "fire_extinguisher"]), ("대차, 소화기 이탈 알림", ["hand_cart"], ["hand_cart", "fire_extinguisher"]), ("나무 상자와 상자 알림", "wood_crate", ["wood_crate", "cardboard_box"]),
     ("소화기 말고 말통 알림", "jerrycan", "jerrycan"), ("소화기 옆 말통 알림", "jerrycan", "jerrycan"), ("소화기랑 대차 말고 말통 알림", "jerrycan", "jerrycan"), ("소화기랑 말통 알림", None, None)],
)
def test_objects_named_together_are_all_queried(api, question, given, applied):  # noqa: F811
    """LLM이 "소화기랑 말통"에서 하나만 적어도 둘 다 찾는다. 빼라고 한 물건과 옆에 있는 물건은 더하지 않는다."""
    api.plan = {**api.plan, "filters": {"object_class": given} if given else {}}
    r = api.ask(question).json()
    assert r["valid"] and r["applied_plan"]["filters"].get("object_class") == applied


@pytest.mark.parametrize(
    ("question", "cls"),
    [("팔레트 위 나무 상자 알림", "wood_crate"), ("끌차 알림", "hand_cart"), ("자키 옆 대차 알림", "hand_cart"), ("제리캔 알림", "jerrycan"), ("드럼통 옆 말통 알림", "jerrycan")],
)
def test_the_right_object_is_still_queried(api, question, cls):  # noqa: F811
    api.plan = {**api.plan, "filters": {"object_class": cls}}
    r = api.ask(question).json()
    assert r["valid"] and r["applied_plan"]["filters"] == {"object_class": cls}


def test_site_can_explain_the_similar_word(api):  # noqa: F811
    _add(api, "드럼통", "우리 현장에서 말통을 부르는 말")
    api.plan = {**api.plan, "filters": {"object_class": "jerrycan"}}
    assert api.ask("드럼통 알림").json()["valid"]


def test_status_name_reported_as_unknown_becomes_a_filter(api):  # noqa: F811
    api.plan = {**api.plan, "table": "inspections", "unknown_terms": ["다른물건"]}
    r = api.ask("다른물건 몇개 보여?").json()
    assert r["valid"] and r["applied_plan"]["filters"] == {"inspection_verdict": "WRONG_ITEM"}
    # 다른 조건과 부딪히거나 그 표에 없는 조건이면 버리지 않고 묻는다
    api.plan = {**api.plan, "filters": {"inspection_verdict": "NORMAL"}}
    assert api.ask("다른물건 몇개 보여?").json()["unknown_terms"] == ["다른물건"]
    api.plan = {**api.plan, "table": "zones", "filters": {}}
    assert api.ask("다른물건 몇개 보여?").json()["unknown_terms"] == ["다른물건"]


def test_many_terms_are_embedded_in_small_batches(monkeypatch):
    monkeypatch.setenv("EMBEDDING_BACKEND", "ollama")
    cfg_mod.get_settings.cache_clear()
    sizes = []

    def post(url, payload):
        texts = json.loads(payload)["input"]
        sizes.append(len(texts))
        return {"embeddings": [[float(t), 1.0] for t in texts]}

    vectors = glossary.Embedder(http_post_json=post).embed([str(i) for i in range(70)])
    assert sizes == [32, 32, 6]
    assert [round(a / b) for a, b in vectors] == list(range(70))  # 순서가 그대로다


def test_one_zone_can_be_asked_in_zones_and_inspections(api, db):  # noqa: F811
    zone = db.scalar(select(Zone).order_by(Zone.id))
    api.plan = {**api.plan, "table": "zones", "filters": {"zone_id": "구역1"}}
    r = api.ask(f"{zone.name} 사용 중이야?").json()
    assert r["valid"] and [row["id"] for row in r["rows"]] == [zone.id]
    api.plan = {**api.plan, "table": "inspections"}
    r = api.ask(f"{zone.name} 점검 기록").json()
    assert r["valid"] and r["applied_plan"]["filters"] == {"zone_id": zone.id}


def test_zone_hint_is_added_only_to_zone_questions(api, db):  # noqa: F811
    """공통 지시문은 그대로 두고 구역의 상태를 묻는 질문에만 뜻을 덧붙인다."""
    zone = db.scalar(select(Zone).order_by(Zone.id))
    asks = {"알림 보여줘": None, "안전구역 알림 보여줘": None, "비우선 안전 구역": None, "어디가 안전구역이야?": "is_priority_safety=true",
            "안 쓰는 구역은?": "is_active=false", "사용 중인 구역": "is_active=true", f"{zone.name} 구역 사용 중이야?": "set only zone_id"}
    for question, hint in asks.items():
        api.ask(question)
        _, found, said = json.loads(api.sent[-1][1])["messages"][0]["content"].partition("\nHint: use table zones; ")
        assert (hint in said) if hint else not found, question


# ---- 직접 이름을 정한 물건 (이슈 89) ----
OWN = "파란_공구함"


def _own_object(db, zone, name=OWN, label="파란 공구함 1번"):  # noqa: F811
    db.add(ObjectProfile(site_id=zone.site_id, zone_id=zone.id, label=label, model_class_name=name))
    insp = Inspection(site_id=zone.site_id, camera_id=zone.camera_id, idempotency_key=f"own:{name}", captured_at=utcnow(), received_at=utcnow(), source_resolution="t", observation_status="DETECTED", inspection_verdict="NORMAL")
    db.add(insp)
    db.flush()
    for cls in (name, "파란x공구함", "cardboard_box"):
        db.add(Event(inspection_id=insp.id, site_id=zone.site_id, zone_id=zone.id, title=f"{cls} 알림", summary="", alert_level="NEEDS_REVIEW", inspection_verdict="VIOLATION_CANDIDATE", object_classes=f",{cls},", opened_at=utcnow(), last_seen_at=utcnow()))
    db.commit()


def test_own_object_name_is_asked_as_a_known_object_and_comes_back(api, db):  # noqa: F811
    _own_object(db, db.scalar(select(Zone).order_by(Zone.id)))
    api.plan = {**api.plan, "filters": {"object_class": "cardboard_box"}, "summary_ko": "종이 상자 이탈 알림"}
    for question in ("파란_공구함 이탈 알림 보여줘", "파란공구함1번 이탈 알림 보여줘"):
        r = api.ask(question).json()
        assert r["valid"], r["error"]
        assert [e["title"] for e in r["rows"]] == [f"{OWN} 알림"]  # _가 아무 글자나 뜻하지 않는다
        assert r["applied_plan"]["filters"] == {"object_class": OWN} and "공구함" in r["applied_plan"]["summary_ko"]
        sent = json.loads(api.sent[-1][1])["messages"][1]["content"]
        assert "공구함" not in api.sent[-1][1] and sent == "종이 상자 이탈 알림 보여줘"


def test_own_object_next_to_a_known_one_uses_another_stand_in(api, db):  # noqa: F811
    _own_object(db, db.scalar(select(Zone).order_by(Zone.id)))
    api.plan = {**api.plan, "filters": {"object_class": ["cardboard_box", "wood_crate"]}}
    r = api.ask("박스랑 파란_공구함 알림").json()
    assert json.loads(api.sent[-1][1])["messages"][1]["content"] == "박스랑 나무 상자 알림"
    assert r["applied_plan"]["filters"] == {"object_class": ["cardboard_box", OWN]}
    # 직접 정한 이름이 없는 질문은 그대로다
    api.plan = {**api.plan, "filters": {"object_class": "cardboard_box"}}
    assert api.ask("상자 알림").json()["applied_plan"]["filters"] == {"object_class": "cardboard_box"}


def test_registered_drum_is_not_reported_as_an_unknown_word(api, db):  # noqa: F811
    _own_object(db, db.scalar(select(Zone).order_by(Zone.id)), "드럼통", "드럼통")
    api.plan = {**api.plan, "filters": {"object_class": "cardboard_box"}}
    r = api.ask("드럼통 알림").json()
    assert r["valid"] and r["unknown_terms"] == [] and r["applied_plan"]["filters"] == {"object_class": "드럼통"}


def test_name_that_was_never_registered_is_refused(api):  # noqa: F811
    api.plan = {**api.plan, "filters": {"object_class": OWN}}
    assert not api.ask("파란_공구함 알림").json()["valid"]


@pytest.mark.parametrize(("raw", "expected"), [
    ("  안전 존 에서  구루마 를\n찾아줘 ", "우선 안전 구역에서 대차를 찾아줘"),
    ("존 에서만 나무박스는 제외", "구역에서만 나무 상자는 제외"),
    ("핸드 카트와 박스가 아닌 작업자", "대차와 종이 상자가 아닌 사람"),
    ("기존 보존 생존자 존중 미존재 아마존", "기존 보존 생존자 존중 미존재 아마존"),
    ("블랙박스와 작업자명, 드럼통 자키 팔레트", "블랙박스와 작업자명, 드럼통 자키 팔레트"),
])
def test_normalize_question(raw, expected):
    result = glossary.normalize_question(raw)
    assert result.original == raw
    assert result.normalized == expected
    assert glossary.normalize_question(expected).normalized == expected


@pytest.mark.parametrize(("model", "repo"), [("bge-m3", "BAAI/bge-m3"), ("KURE-v1", "nlpai-lab/KURE-v1")])
def test_local_embedding_is_lazy(monkeypatch, model, repo):
    monkeypatch.setenv("EMBEDDING_BACKEND", "local")
    monkeypatch.setenv("EMBEDDING_MODEL", model)
    cfg_mod.get_settings.cache_clear()
    calls = []

    class Model:
        def encode(self, texts, **kwargs):
            return [[3, 4] for _ in texts]

    def load(name):
        calls.append(name)
        return Model()

    monkeypatch.setattr(glossary, "_local_model", load)
    embedder = glossary.Embedder()
    assert not calls
    assert embedder.embed(["창고"]) == [[0.6, 0.8]]
    assert calls == [repo]


def test_scored_search_reindexes_on_dimension_change(api, db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("EMBEDDING_BACKEND", "ollama")
    cfg_mod.get_settings.cache_clear()
    dimension = 2
    calls = []

    def post(url, payload):
        texts = json.loads(payload)["input"]
        calls.append(texts)
        return {"embeddings": [[1.0] + [0.0] * (dimension - 1) for _ in texts]}

    glossary.set_embedder_factory(lambda: glossary.Embedder(http_post_json=post))
    _add(api, "운반구", "대차")
    row = db.scalar(select(GlossaryTerm))
    dimension = 3
    calls.clear()
    match, = glossary.search_terms(db, row.site_id, "구루마", glossary.get_embedder(), str)
    assert calls == [["대차"], ["운반구: 대차"]]
    assert row.embedding_tag == "v1:ollama:bge-m3:3"
    assert len(row.embedding_json) == 3
    assert match.score == 1 and not match.exact
    db.commit()
    calls.clear()
    api.ask("운반구 알림")
    assert calls == [["운반구 알림"]]
    assert '"운반구": 1.0' in _system(api)
    assert "Ignore unrelated entries" in _system(api)
