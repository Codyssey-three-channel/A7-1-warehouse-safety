"""질문의 날짜를 조회 기간으로 바꾼다."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models import Event, Zone
from app.services.date_range import KST, read_period
from app.services.llm_query import _without_date_excuse, validate_and_execute_plan
from tests.conftest import get_demo_user_headers
from tests.test_alert_confirm import db  # noqa: F401

NOW = dt.datetime(2026, 12, 23, 15, 30, tzinfo=KST)  # 수요일


@pytest.mark.parametrize(("question", "label"), [
    ("오늘 알림", "2026-12-23"), ("어제 생긴 우선 확인", "2026-12-22"), ("그저께 것", "2026-12-21"), ("3일 전 알림", "2026-12-20"),
    ("이번 주 알림", "2026-12-21~2026-12-27"), ("지난주 알림", "2026-12-14~2026-12-20"), ("저번 달 점검", "2026-11-01~2026-11-30"), ("이번달", "2026-12-01~2026-12-31"),
    ("최근 7일 알림 20건", "2026-12-17~2026-12-23"), ("최근 일주일간", "2026-12-17~2026-12-23"), ("지난 2주 동안", "2026-12-10~2026-12-23"), ("최근 한 달", "2026-11-24~2026-12-23"),
    ("최근 24시간", "2026-12-22 15:30~2026-12-23 15:30"), ("30일 이내", "2026-11-24~2026-12-23"),
    ("12월 5일 알림", "2026-12-05"), ("12/5 알림", "2026-12-05"), ("2026-12-05 알림", "2026-12-05"), ("2025년 3월 점검", "2025-03-01~2025-03-31"), ("12월 30일", "2025-12-30"),
    ("3월 알림", "2026-03-01~2026-03-31"), ("지난 3월 알림", "2026-03-01~2026-03-31"), ("작년 알림", "2025-01-01~2025-12-31"), ("2024년 알림", "2024-01-01~2024-12-31"),
    ("12월 1일부터 5일까지", "2026-12-01~2026-12-05"), ("11월 28일부터 12월 2일까지", "2026-11-28~2026-12-02"), ("지난주부터 어제까지", "2026-12-14~2026-12-22"),
    # NOW는 수요일이다
    ("지난 월요일 알림", "2026-12-21"), ("월요일 알림", "2026-12-21"), ("수요일 알림", "2026-12-23"), ("지난 수요일 알림", "2026-12-16"), ("금요일 알림", "2026-12-18"),
    ("지난주 월요일", "2026-12-14"), ("이번 주 화요일 점검", "2026-12-22"), ("지지난주 금요일", "2026-12-11"), ("지난주 월요일부터 수요일까지", "2026-12-14~2026-12-16"),
    ("지난주 금요일부터 월요일까지", "2026-12-18~2026-12-21"), ("토요일부터 월요일까지", "2026-12-19~2026-12-21"), ("월요일부터 목요일까지", "2026-12-14~2026-12-17"), ("어제 24시까지", "~2026-12-22"),
    ("지난 주말 알림", "2026-12-19~2026-12-20"), ("지난주 말고", "2026-12-14~2026-12-20"), ("이번 주말", "2026-12-26~2026-12-27"),
    ("2주 전 알림", "2026-12-07~2026-12-13"), ("2주 전부터", "2026-12-07~"), ("한 달 전 알림", "2026-11-01~2026-11-30"), ("3개월 전", "2026-09-01~2026-09-30"), ("1년 전", "2025-01-01~2025-12-31"),
    ("3시간 전부터 알림", "2026-12-23 12:30~"), ("최근 30분 알림", "2026-12-23 15:00~2026-12-23 15:30"), ("최근 두 시간", "2026-12-23 13:30~2026-12-23 15:30"),
    ("3분기 알림", "2026-07-01~2026-09-30"), ("작년 4분기", "2025-10-01~2025-12-31"), ("지난 분기", "2026-07-01~2026-09-30"), ("이번 분기", "2026-10-01~2026-12-31"),
    ("상반기 점검", "2026-01-01~2026-06-30"), ("2025년 하반기", "2025-07-01~2025-12-31"),
    ("작년 3월 알림", "2025-03-01~2025-03-31"), ("작년 12월 5일", "2025-12-05"), ("지난달 5일 알림", "2026-11-05"), ("이번 달 5일부터 10일까지", "2026-12-05~2026-12-10"),
    ("어제 오후 알림", "2026-12-22 12:00~2026-12-22 24:00"), ("오늘 새벽 알림", "2026-12-23 00:00~2026-12-23 06:00"), ("어제 저녁", "2026-12-22 18:00~2026-12-22 24:00"),
    ("어제 오후 3시 알림", "2026-12-22 15:00~2026-12-22 16:00"), ("어제 오후 3시부터 5시까지", "2026-12-22 15:00~2026-12-22 17:00"), ("어제 오후 3시 이후", "2026-12-22 15:00~"),
    ("어제 14시 30분부터", "2026-12-22 14:30~"), ("어제 오후 3시 반부터", "2026-12-22 15:30~"), ("어제 오후 6시부터 오늘 오전 9시까지", "2026-12-22 18:00~2026-12-23 09:00"), ("오늘 오전 9시까지", "~2026-12-23 09:00"),
    ("지난 월요일 오전", "2026-12-21 00:00~2026-12-21 12:00"),
    # 숫자 없는 "최근"은 7일, "밤새"는 어제 저녁 6시부터 오늘 아침 6시까지
    ("최근 구역5 알림", "2026-12-17~2026-12-23"), ("최근에 대차가 3개 부족했던 알림", "2026-12-17~2026-12-23"), ("요 며칠 구역9 상황", "2026-12-17~2026-12-23"), ("최근 며칠 알림", "2026-12-17~2026-12-23"), ("요즘 알림", "2026-12-17~2026-12-23"), ("요새 알림", "2026-12-17~2026-12-23"),
    ("밤새 구역7 상황", "2026-12-22 18:00~2026-12-23 06:00"), ("간밤에 뜬 알림", "2026-12-22 18:00~2026-12-23 06:00"), ("어젯밤 알림", "2026-12-22 18:00~2026-12-23 06:00"), ("지난밤에 뜬 알림", "2026-12-22 18:00~2026-12-23 06:00"),
    ("최근에 지난주 알림", "2026-12-14~2026-12-20"), ("지난주부터 최근까지", "2026-12-14~"),
    ("12월 10일부터 알림", "2026-12-10~"), ("12월 10일 이후", "2026-12-10~"), ("어제까지", "~2026-12-22"), ("12월 10일 이전", "~2026-12-09"),
])
def test_dates_in_korean(question, label):
    p = read_period(question, NOW)
    assert (p.label(), p.not_applied) == (label, [])


@pytest.mark.parametrize("question", ["최근 알림 20건", "제리캔 알림 최근 5개 보여줘", "점검 30건 최근꺼", "가장 최근 알림", "최근순으로 보여줘", "최근 것부터", "최근 알림 한 건만", "필요 며칠", "우선 확인 알림 5건", "2시간 넘게 사용 중", "구역1 알림", "30cm 넘은 물건", "수량 3개 부족", "24/7 감시", "확인한 주의 알림", "2시간 이상 사용 중", "점검 요일별 말고 전부"])
def test_other_numbers_are_not_dates(question):
    p = read_period(question, NOW)
    assert (p.found, p.not_applied) == (False, [])


@pytest.mark.parametrize(("question", "label", "missed"), [
    ("어제 3시 알림", "2026-12-22", ["3시"]), ("오후 3시 알림", None, ["오후", "3시"]), ("월요일마다 생긴 알림", None, ["월요일마다"]), ("주말 알림", None, ["주말"]), ("평일 알림", None, ["평일"]),
    ("2월 30일 알림", None, ["2월 30일"]), ("25일 알림", None, ["25일"]), ("내일 점검", None, ["내일"]), ("30분 전 알림", None, ["30분 전"]), ("작년 이맘때", "2025-01-01~2025-12-31", ["이맘때"]),
    ("어제 밤새 알림", "2026-12-22", ["밤새"]), ("요 며칠 밤새 알림", None, ["요 며칠", "밤새"]),
    ("어제와 12월 1일 비교", None, ["어제", "12월 1일"]), ("12월 5일부터 12월 1일까지", None, ["12월 5일 12월 1일"]),
])
def test_what_cannot_be_applied_is_reported(question, label, missed):
    p = read_period(question, NOW)
    assert (p.label() if p.found else None, p.not_applied) == (label, missed)


def test_month_end():
    assert read_period("최근 1개월", dt.datetime(2026, 3, 31, tzinfo=KST)).label() == "2026-03-01~2026-03-31"
    assert read_period("지난달", dt.datetime(2026, 1, 5, tzinfo=KST)).label() == "2025-12-01~2025-12-31"


def test_only_rows_of_the_period_newest_first(db):  # noqa: F811
    events = list(db.scalars(select(Event)))
    midnight = NOW.replace(hour=0, minute=0)
    # 한국 시간의 하루 경계: 오늘 0시, 어제 23시 59분, 어제 0시
    for ev, at in zip(events, (midnight, midnight - dt.timedelta(minutes=1), midnight - dt.timedelta(days=1)), strict=False):
        ev.opened_at = at.astimezone(dt.timezone.utc)
    for ev in events[3:]:
        ev.opened_at = dt.datetime(2020, 1, 1, tzinfo=dt.timezone.utc)
    db.flush()

    def ask(question, table="events"):
        return validate_and_execute_plan(db, events[0].site_id, question, {"table": table, "filters": {}, "limit": 50, "summary_ko": "알림 (날짜 조건은 적용하지 못함)"}, read_period(question, NOW))

    assert [r["id"] for r in ask("어제 알림")["rows"]] == [events[1].id, events[2].id]
    assert [r["id"] for r in ask("오늘 알림")["rows"]] == [events[0].id]
    assert [r["id"] for r in ask("알림")["rows"]][:3] == [e.id for e in events[:3]]
    assert ask("어제 알림")["applied_plan"]["summary_ko"] == "알림 (기간 2026-12-22, 알림이 생긴 시각 기준)"
    zones = ask("어제 구역", "zones")
    assert zones["applied_plan"]["period"] is None and "적용하지 못함: 어제" in zones["applied_plan"]["summary_ko"]


def test_zone_name_is_not_a_date(db, demo_client):  # noqa: F811
    db.scalar(select(Zone)).name = "12월 창고"
    db.commit()
    r = demo_client.post("/api/v1/llm/query", headers=get_demo_user_headers(demo_client, "manager@local"), json={"prompt": "12월 창고 우선 확인 알림"}).json()
    assert r["valid"] and r["applied_plan"]["period"] is None


def test_examples_only_for_local_model_and_not_from_the_exam():
    from app.services.adapters import _query_system_msg

    local, api = _query_system_msg([], local=True), _query_system_msg([])
    scored = [("뒷문", "3구역", 0.71)]  # 유사도 점수는 그 형식을 배운 로컬 모델에만 준다
    assert "0.71" in _query_system_msg(scored, local=True) and "similarity" not in _query_system_msg(scored) and "3구역" in _query_system_msg(scored)
    assert "Examples:" in local and "Examples:" not in api
    bench = Path(__file__).resolve().parents[2] / "scripts" / "bench"
    asked = [json.loads(line)["prompt"] for f in ("llm_gold_v1.jsonl", "llm_unseen_v1.jsonl") for line in (bench / f).read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(asked) == 120 and not [q for q in asked if q in local]


@pytest.mark.parametrize(("summary", "question", "left"), [
    ("지난주 날짜 조건은 적용하지 못함", "지난주 알림", ""), ("최근 7일 조건은 적용하지 못함.", "최근 7일 동안 알림", ""), ("어제 이후 조건은 적용하지 못함", "어제 이후 알림", ""),
    ("카메라1의 점검 기록을 조회합니다. 날짜 조건은 적용하지 못함.", "12월 1일 점검", "카메라1의 점검 기록을 조회합니다."),
    ("담당자와 날짜 조건은 적용하지 못함", "어제 알림", "담당자와 날짜 조건은 적용하지 못함"), ("담당자 조건은 적용하지 못함", "알림", "담당자 조건은 적용하지 못함"),
])
def test_model_excuse_about_dates_is_removed(summary, question, left):
    assert _without_date_excuse(summary, read_period(question, NOW).words) == left
