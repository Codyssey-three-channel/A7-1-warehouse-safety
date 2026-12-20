"""TDD 테스트: 공통 전자결재 엔진 F-15 (T-APP-01 ~ T-APP-09)."""

from __future__ import annotations

import datetime as dt

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import database as db_mod
from app.models import ApprovalRequest, ApprovalSnapshot, ApprovalStep, ObjectProfile, Report, User, Zone, ZoneRule
from app.services.approval_service import create_and_submit_request, escalate_overdue_steps, evaluate_safe_dsl
from conftest import get_demo_user_headers


def test_t_app_01_templates_and_draft_isolation(demo_client: TestClient):
    sh = get_demo_user_headers(demo_client, "safety@local")
    tmpls = demo_client.get("/api/v1/approval-templates", headers=sh).json()
    assert len(tmpls) == 11
    with db_mod.SessionLocal() as db:
        rule = db.scalar(select(ZoneRule).where(ZoneRule.name.like("%비상구%")))
        # 시드된 50 -> 65 결재가 아직 PENDING이므로 ACTIVE는 50.0 유지
        assert rule.safety_margin_cm == 50.0


def test_t_app_02_to_03_4eyes_reject_reason_withdraw_resubmit_and_snapshot(demo_client: TestClient):
    ah = get_demo_user_headers(demo_client, "assignee@local")
    sh = get_demo_user_headers(demo_client, "safety@local")
    mh = get_demo_user_headers(demo_client, "manager@local")

    doc = demo_client.get("/api/v1/approvals?tab=submitted", headers=ah).json()[0]
    aid = doc["id"]

    # 4-eyes: 기안자 본인 승인/반려 차단
    assert demo_client.post(f"/api/v1/approvals/{aid}/approve", headers=ah, json={"comment": "self"}).status_code == 403
    assert demo_client.post(f"/api/v1/approvals/{aid}/reject", headers=ah, json={"comment": "self"}).status_code == 403

    # 반려 사유 필수
    assert demo_client.post(f"/api/v1/approvals/{aid}/reject", headers=sh, json={"comment": ""}).status_code == 422

    # 정상 반려 -> 수정 재상신 v2
    assert demo_client.post(f"/api/v1/approvals/{aid}/reject", headers=sh, json={"comment": "마진 70cm로 상향 필요"}).status_code == 200
    r_resub = demo_client.post(
        f"/api/v1/approvals/{aid}/resubmit",
        headers=ah,
        json={"draft_payload_json": {"safety_margin_cm": 70.0, "boundary_tolerance_cm": 10.0}, "reason": "70cm 재상신"},
    )
    assert r_resub.status_code == 200
    aid2 = r_resub.json()["id"]
    assert r_resub.json()["revision_no"] == 2

    # 1차 승인 후 회수 차단(400)
    assert demo_client.post(f"/api/v1/approvals/{aid2}/approve", headers=sh, json={"comment": "검토 OK"}).status_code == 200
    assert demo_client.post(f"/api/v1/approvals/{aid2}/withdraw", headers=ah).status_code == 400

    # 최종 승인 -> SHA-256 스냅샷 + 운영 규칙 v2 반영
    assert demo_client.post(f"/api/v1/approvals/{aid2}/approve", headers=mh, json={"comment": "최종 승인"}).status_code == 200
    detail = demo_client.get(f"/api/v1/approvals/{aid2}", headers=mh).json()
    assert detail["request"]["status"] == "APPROVED"
    assert len(detail["snapshot"]["sha256_hash"]) == 64

    with db_mod.SessionLocal() as db:
        rule = db.scalar(select(ZoneRule).where(ZoneRule.name.like("%비상구%")))
        assert rule.safety_margin_cm == 70.0 and rule.version == 2


def test_t_app_04_optimistic_lock_409_vs_notify_only_memo(demo_client: TestClient):
    ah = get_demo_user_headers(demo_client, "assignee@local")
    sh = get_demo_user_headers(demo_client, "safety@local")
    mh = get_demo_user_headers(demo_client, "manager@local")

    # NOTIFY_ONLY 메모 수정 -> version 미증가
    with db_mod.SessionLocal() as db:
        obj = db.scalar(select(ObjectProfile))
        v_before = obj.version
        obj_id = obj.id
    r_memo = demo_client.patch(f"/api/v1/objects/{obj_id}/memo", headers=sh, json={"memo": "메모 테스트"})
    assert r_memo.status_code == 200 and r_memo.json()["version"] == v_before

    # 낙관적 락 충돌 (target_version 강제 불일치 -> 409)
    doc = demo_client.get("/api/v1/approvals?tab=submitted", headers=ah).json()[0]
    aid = doc["id"]
    with db_mod.SessionLocal() as db:
        rule = db.scalar(select(ZoneRule).where(ZoneRule.name.like("%비상구%")))
        rule.version = 99
        db.commit()
    assert demo_client.post(f"/api/v1/approvals/{aid}/approve", headers=sh, json={"comment": "ok"}).status_code == 200
    r_conflict = demo_client.post(f"/api/v1/approvals/{aid}/approve", headers=mh, json={"comment": "conflict"})
    assert r_conflict.status_code == 409


def test_t_app_05_safe_json_dsl_no_eval():
    ctx = {"doc_type": "OBJECT_CHANGE", "alert_level": "CAUTION", "importance": "NORMAL", "is_priority_safety": False}
    assert evaluate_safe_dsl(
        {
            "op": "and",
            "conditions": [
                {"op": "eq", "field": "doc_type", "value": "OBJECT_CHANGE"},
                {"op": "in", "field": "alert_level", "value": ["CAUTION"]},
            ],
        },
        ctx,
    ) is True
    assert evaluate_safe_dsl(
        {
            "op": "or",
            "conditions": [
                {"op": "eq", "field": "importance", "value": "HIGH"},
                {"op": "eq", "field": "is_priority_safety", "value": False},
            ],
        },
        ctx,
    ) is True
    assert evaluate_safe_dsl({"op": "__import__", "field": "doc_type", "value": "os"}, ctx) is False
    assert evaluate_safe_dsl({"op": "eq", "field": "__class__", "value": "bad"}, ctx) is False


def test_t_app_06_timebound_delegation_dual_audit(demo_client: TestClient):
    sh = get_demo_user_headers(demo_client, "safety@local")
    adh = get_demo_user_headers(demo_client, "admin@local")
    with db_mod.SessionLocal() as db:
        admin_u = db.scalar(select(User).where(User.email == "admin@local"))
        admin_id = admin_u.id
    now = dt.datetime.now(dt.timezone.utc)
    r_del = demo_client.post(
        "/api/v1/approval-delegations",
        headers=sh,
        json={
            "delegate_user_id": admin_id,
            "valid_from": (now - dt.timedelta(hours=1)).isoformat(),
            "valid_to": (now + dt.timedelta(days=2)).isoformat(),
            "reason": "출장 대결",
        },
    )
    assert r_del.status_code == 200

    # safety 대신 대결자(admin)가 1차 결재 승인 -> 원결재자/대결자 이중 기록
    doc = demo_client.get("/api/v1/approvals?tab=inbox", headers=sh).json()[0]
    r_app = demo_client.post(f"/api/v1/approvals/{doc['id']}/approve", headers=adh, json={"comment": "대결 승인"})
    assert r_app.status_code == 200, r_app.text
    steps = demo_client.get(f"/api/v1/approvals/{doc['id']}", headers=adh).json()["steps"]
    step1 = next(s for s in steps if s["step_order"] == 1)
    assert step1["delegated_from_user_name"] is not None
    assert "최시스템" in (step1["acted_by_user_name"] or "")


def test_t_app_07_escalation_and_field_manager_fallback(demo_client: TestClient):
    with db_mod.SessionLocal() as db:
        fm = db.scalar(select(User).where(User.email == "manager@local"))
        zone = db.scalar(select(Zone).where(Zone.name.like("%비상구%")))
        req = create_and_submit_request(
            db,
            site_id=fm.site_id,
            requester=fm,
            doc_type="SECTOR_CHANGE",
            target_type="ZONE",
            target_id=zone.id,
            title="현장 관리자 기안 폴백 테스트",
            reason="fallback check",
            draft_payload={"description": "updated"},
        )
        # 기안자가 FIELD_MANAGER면 최종 단계가 SITE_ADMIN으로 폴백(4-eyes)
        steps = db.scalars(select(ApprovalStep).where(ApprovalStep.request_id == req.id).order_by(ApprovalStep.step_order)).all()
        final_step = next(s for s in steps if s.step_type == "FINAL_APPROVE")
        admin_u = db.scalar(select(User).where(User.email == "admin@local"))
        assert final_step.assigned_user_id == admin_u.id

        # due_at 만료 -> 원 행 ESCALATED 보존 + 새 행 추가, 자동 승인 없음
        first_pending = next(s for s in steps if s.status == "PENDING")
        first_pending.due_at = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=2)
        db.commit()

        esc = escalate_overdue_steps(db, fm.site_id)
        db.commit()
        assert esc >= 1
        db.refresh(first_pending)
        db.refresh(req)
        assert first_pending.status == "ESCALATED"
        assert req.status == "PENDING"


def test_t_app_08_official_report_approval_pins_snapshot(demo_client: TestClient):
    mh = get_demo_user_headers(demo_client, "manager@local")
    sh = get_demo_user_headers(demo_client, "safety@local")
    adh = get_demo_user_headers(demo_client, "admin@local")

    r_sub = demo_client.post("/api/v1/reports/submit-official", headers=mh, json={"granularity": "WEEKLY", "year": 2026, "data_type": "INTERNAL_5S"})
    assert r_sub.status_code == 200
    aid = r_sub.json()["approval_request_id"]
    rep_id = r_sub.json()["report_id"]

    assert demo_client.post(f"/api/v1/approvals/{aid}/approve", headers=sh, json={"comment": "합의"}).status_code == 200
    assert demo_client.post(f"/api/v1/approvals/{aid}/approve", headers=adh, json={"comment": "최종 승인"}).status_code == 200
    with db_mod.SessionLocal() as db:
        rep = db.scalar(select(Report).where(Report.id == rep_id))
        assert rep.status == "APPROVED" and rep.snapshot_id is not None
        snap = db.scalar(select(ApprovalSnapshot).where(ApprovalSnapshot.id == rep.snapshot_id))
        assert snap is not None and len(snap.sha256_hash) == 64
