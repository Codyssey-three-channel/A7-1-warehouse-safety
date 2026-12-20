"""TDD 테스트: 보고서·교육·로컬 LLM·맞춤 데이터셋·보존 (T-REP/EDU/LLM/DS/RET)."""

from __future__ import annotations

import datetime as dt

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import database as db_mod
from app.models import AuditLog, EvidenceAsset
from app.services.inspection_service import compute_report_summary, save_asset
from app.services.llm_query import validate_and_execute_plan
from conftest import get_demo_user_headers


def test_t_rep_01_and_02_formula_zero_denom_calendar_year_and_csv(demo_client: TestClient):
    sh = get_demo_user_headers(demo_client, "safety@local")
    # 과거 빈 기간 -> 분모 0 -> normal_rate_pct is None
    with db_mod.SessionLocal() as db:
        asset = db.scalar(select(EvidenceAsset))
        empty = compute_report_summary(db, site_id=asset.site_id, period_start=dt.date(2020, 1, 1), period_end=dt.date(2020, 1, 7), data_type="LEGAL_REF")
        assert empty["normal_rate_pct"] is None
        assert "대체하지 않습니다" in empty["disclaimer"]

    yr = demo_client.get("/api/v1/reports/summary?granularity=yearly&year=2026&data_type=LEGAL_REF", headers=sh).json()
    assert yr["period_start"] == "2026-01-01" and yr["period_end"] == "2026-12-31"
    assert yr["annual_report_basis"] == "CALENDAR_YEAR"

    csv_r = demo_client.get("/api/v1/reports/export.csv?granularity=weekly&year=2026&data_type=LEGAL_REF", headers=sh)
    assert csv_r.status_code == 200
    assert "법정 점검 미대체 고지" in csv_r.text


def test_t_edu_01_training_record_notify_only(demo_client: TestClient):
    sh = get_demo_user_headers(demo_client, "safety@local")
    r = demo_client.post("/api/v1/training-records", headers=sh, json={"target_group": "라인 A", "summary": "안전선 재교육", "attendees_json": ["김구역"]})
    assert r.status_code == 200 and r.json()["policy_mode"] == "NOTIFY_ONLY"
    with db_mod.SessionLocal() as db:
        assert any(a.action == "TRAINING_RECORD_NOTIFY_ONLY" for a in db.scalars(select(AuditLog)).all())


def test_t_llm_01_and_02_allowlist_guard_and_draft_approval(demo_client: TestClient):
    sh = get_demo_user_headers(demo_client, "safety@local")
    r_ok = demo_client.post("/api/v1/llm/query", headers=sh, json={"prompt": "우선 확인 미완료 알림 보여줘"})
    assert r_ok.status_code == 200 and r_ok.json()["valid"] is True and r_ok.json()["egress_bytes"] == 0

    with db_mod.SessionLocal() as db:
        site_id = db.scalar(select(EvidenceAsset)).site_id
        for bad_prompt, bad_plan in [
            ("DROP TABLE users; SELECT 1", {"table": "events"}),
            ("show users", {"table": "users"}),
            ("union select", {"table": "events", "filters": {"alert_level": "PRIORITY UNION"}}),
        ]:
            res = validate_and_execute_plan(db, site_id, bad_prompt, bad_plan)
            assert res["valid"] is False, (bad_prompt, res)

    r_draft = demo_client.post("/api/v1/llm/config-drafts", headers=sh, json={"prompt": "비상구 마진 65cm 초안"})
    assert r_draft.status_code == 200 and r_draft.json()["direct_save_allowed"] is False
    r_sub = demo_client.post(f"/api/v1/llm/config-drafts/{r_draft.json()['draft_id']}/submit-approval", headers=sh)
    assert r_sub.status_code == 200 and r_sub.json()["approval_request_id"]


def test_t_ds_01_synthetic_in_test_blocked(demo_client: TestClient):
    sh = get_demo_user_headers(demo_client, "safety@local")
    ds = demo_client.post("/api/v1/custom-datasets", headers=sh, json={"name": "테스트셋"}).json()
    assert demo_client.post(f"/api/v1/custom-datasets/{ds['id']}/samples", headers=sh, json={"split": "test", "is_synthetic": True}).status_code == 422
    assert demo_client.post(f"/api/v1/custom-datasets/{ds['id']}/samples", headers=sh, json={"split": "train", "is_synthetic": True}).status_code == 200


def test_t_ret_01_90d_retention_spares_pinned(demo_client: TestClient):
    adh = get_demo_user_headers(demo_client, "admin@local")
    with db_mod.SessionLocal() as db:
        site_id = db.scalar(select(EvidenceAsset)).site_id
        unpinned = save_asset(db, site_id=site_id, kind="RAW", data=b"old-raw-data", is_pinned=False)
        pinned = save_asset(db, site_id=site_id, kind="RAW", data=b"old-pinned-data", is_pinned=True)
        past = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1)
        unpinned.expires_at = past
        pinned.expires_at = past
        db.commit()
        uid, pid = unpinned.id, pinned.id

    r_ret = demo_client.post("/api/v1/retention/run", headers=adh)
    assert r_ret.status_code == 200 and r_ret.json()["deleted_count"] >= 1
    assert demo_client.get(f"/api/v1/assets/{uid}/content", headers=adh).status_code == 410
    assert demo_client.get(f"/api/v1/assets/{pid}/content", headers=adh).status_code == 200
