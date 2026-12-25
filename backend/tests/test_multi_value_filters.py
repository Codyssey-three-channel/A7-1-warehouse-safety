"""구역·카메라·상태를 여러 개 한 번에 묻기 (#73)."""
from sqlalchemy import select

from app.models import Event
from app.services.llm_query import validate_and_execute_plan
from tests.test_alert_confirm import db  # noqa: F401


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
