"""MVP 핵심 백엔드 · 기하 · Edge outbox · F-15 결재 · 보안 · UC-01~11 통합 테스트."""

from __future__ import annotations

import datetime as dt
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "edge"))

from app.core import database as db_mod  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.security import utcnow  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import ApprovalRequest, ApprovalStep, EvidenceAsset, ZoneRule  # noqa: E402
from app.services.approval_service import evaluate_safe_dsl  # noqa: E402
from app.services.geometry import (  # noqa: E402
    compute_homography,
    evaluate_absence_qty,
    evaluate_keep_in_point,
    extract_footpoint_px,
    point_in_polygon,
    validate_polygon,
)
from app.services.inspection_service import save_asset  # noqa: E402
from app.services.seed import DEMO_PASSWORD, ensure_demo_seed  # noqa: E402
from edge_agent import EdgeOutbox  # noqa: E402


# ---------------------------------------------------------------------------
# 1. 순수 기하 · Homography · 접지점 · 수량 · 안전 DSL 단위 테스트
# ---------------------------------------------------------------------------
def test_geometry_homography_concave_footpoint_and_qty() -> None:
    h, err = compute_homography([(100, 100), (300, 100), (340, 300), (60, 300)], 200.0, 200.0)
    assert err < 0.01
    assert len(h) == 3

    # 오목 다각형(L자 형태)
    l_poly = validate_polygon([[0, 0], [100, 0], [100, 40], [40, 40], [40, 100], [0, 100]])
    assert point_in_polygon((20, 80), l_poly) is True
    assert point_in_polygon((80, 80), l_poly) is False

    # 자기교차 다각형 차단
    with pytest.raises(ValueError):
        validate_polygon([[0, 0], [100, 100], [100, 0], [0, 100]])

    # 접지점 우선: 키 큰 박스 윗부분만 나가도 하단 접지점이 내부면 NORMAL
    fp_box = extract_footpoint_px([100, 10, 180, 220])
    assert fp_box == (140.0, 220.0)
    verdict, dist = evaluate_keep_in_point((50.0, 50.0), [(0, 0), (100, 0), (100, 100), (0, 100)], 20.0, 10.0)
    assert verdict == "NORMAL" and dist == 50.0
    verdict_b, _ = evaluate_keep_in_point((105.0, 50.0), [(0, 0), (100, 0), (100, 100), (0, 100)], 20.0, 10.0)
    assert verdict_b == "BOUNDARY"

    # 수량 3 -> 2 -> 0
    assert evaluate_absence_qty(3, 3)["verdict"] == "NORMAL"
    assert evaluate_absence_qty(2, 3) == {"verdict": "ABSENCE_CANDIDATE", "absence_subtype": "LOW_QUANTITY", "alert_level": "CAUTION"}
    assert evaluate_absence_qty(0, 3, is_priority_item=True) == {"verdict": "ABSENCE_CANDIDATE", "absence_subtype": "FULL_ABSENCE", "alert_level": "PRIORITY"}


def test_safe_json_dsl_no_eval() -> None:
    cond = {
        "op": "and",
        "conditions": [
            {"op": "eq", "field": "doc_type", "value": "ACTION_CLOSE"},
            {"op": "in", "field": "alert_level", "value": ["CAUTION", "NEEDS_REVIEW"]},
        ],
    }
    assert evaluate_safe_dsl(cond, {"doc_type": "ACTION_CLOSE", "alert_level": "CAUTION"}) is True
    assert evaluate_safe_dsl(cond, {"doc_type": "ACTION_CLOSE", "alert_level": "PRIORITY"}) is False
    assert evaluate_safe_dsl({"op": "eq", "field": "__import__", "value": "os"}, {"__import__": "os"}) is False


def test_edge_outbox_priority_fifo_eviction() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        ob = EdgeOutbox(Path(tmp) / "outbox.db", max_bytes=10_000, max_rows=2)
        now = utcnow()
        k1 = ob.enqueue(camera_id="cam1", captured_at=now, payload={"seq": 1}, frame_bytes=b"A", priority=0)
        k2 = ob.enqueue(camera_id="cam1", captured_at=now + dt.timedelta(seconds=1), payload={"seq": 2}, frame_bytes=b"B", priority=10)
        k3 = ob.enqueue(camera_id="cam1", captured_at=now + dt.timedelta(seconds=2), payload={"seq": 3}, frame_bytes=b"C", priority=0)
        assert ob.pending_count() == 2
        keys = {r["idempotency_key"] for r in ob.list_ready()}
        assert k2 in keys and k3 in keys and k1 not in keys  # 저우선 오래된 항목 FIFO 제거


# ---------------------------------------------------------------------------
# 2. FastAPI 통합 테스트 (격리된 임시 SQLite DB)
# ---------------------------------------------------------------------------
@pytest.fixture()
def client(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "test_safety.db"
    storage_dir = tmp_path / "storage"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(storage_dir))
    monkeypatch.setenv("ENABLE_DEMO_SEED", "true")
    get_settings.cache_clear()
    db_mod.reconfigure_database(f"sqlite:///{db_file}")
    db_mod.init_db()
    with db_mod.SessionLocal() as db:
        ensure_demo_seed(db)
    app = create_app()
    with TestClient(app) as tc:
        yield tc
    get_settings.cache_clear()


def _login(client: TestClient, email: str, password: str = DEMO_PASSWORD) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_rbac_lockout_and_viewer_readonly(client: TestClient) -> None:
    viewer_h = _login(client, "viewer@local")
    assert client.get("/api/v1/events", headers=viewer_h).status_code == 200
    evs = client.get("/api/v1/events", headers=viewer_h).json()
    assert client.post(f"/api/v1/events/{evs[0]['id']}/ack", headers=viewer_h).status_code == 403

    # 5회 실패 -> 15분 잠금 (423)
    for _ in range(5):
        r = client.post("/api/v1/auth/login", json={"email": "viewer@local", "password": "wrong"})
        assert r.status_code == 401
    r_locked = client.post("/api/v1/auth/login", json={"email": "viewer@local", "password": DEMO_PASSWORD})
    assert r_locked.status_code == 423


def test_edge_idempotency_and_uc_scenarios(client: TestClient) -> None:
    mgr = _login(client, "manager@local")
    cams = client.get("/api/v1/cameras", headers=mgr).json()
    cam1 = cams[0]["id"]
    settings = get_settings()

    payload = {
        "camera_id": cam1,
        "idempotency_key": "idem-unique-001",
        "captured_at": utcnow().isoformat(),
        "scene": "person_in_zone",
        "hint_detections": [{"class_name": "person", "confidence": 0.94, "bbox_xyxy": [560, 310, 630, 540], "mask_polygon": None}],
    }
    r1 = client.post("/api/v1/edge/ingest", json=payload, headers={"X-Edge-Token": settings.edge_api_token})
    r2 = client.post("/api/v1/edge/ingest", json=payload, headers={"X-Edge-Token": settings.edge_api_token})
    assert r1.status_code == 200 and r1.json()["duplicate"] is False
    assert r2.status_code == 200 and r2.json()["duplicate"] is True

    # UC-06 경계 걸침, UC-07 AMBIGUOUS 재확인 실패 -> UNVERIFIABLE, UC-08 점검 불가
    assert client.post("/api/v1/demo/run/UC-06", headers=mgr).status_code == 200
    r7 = client.post("/api/v1/demo/run/UC-07", headers=mgr)
    assert r7.status_code == 200 and r7.json()["verdict"] == "UNVERIFIABLE"
    r8 = client.post("/api/v1/demo/run/UC-08", headers=mgr)
    assert r8.status_code == 200 and r8.json()["verdict"] == "INSPECTION_UNAVAILABLE"

    # 보고서 산식 검증 (unavailable / boundary 별도 집계)
    rep = client.get("/api/v1/reports/summary?granularity=weekly&data_type=INTERNAL_5S", headers=mgr).json()
    assert rep["unavailable_count"] >= 1
    csv_r = client.get("/api/v1/reports/export.csv?granularity=weekly&data_type=INTERNAL_5S", headers=mgr)
    assert csv_r.status_code == 200 and "법정 점검 미대체" in csv_r.text


def test_f15_approval_4eyes_reject_resubmit_snapshot_and_escalation(client: TestClient) -> None:
    assignee = _login(client, "assignee@local")
    safety = _login(client, "safety@local")
    manager = _login(client, "manager@local")
    admin = _login(client, "admin@local")

    # 시드된 대기 중 RULE_CALIB_CHANGE 문서 확인 (기안: assignee)
    submitted = client.get("/api/v1/approvals?tab=submitted", headers=assignee).json()
    assert len(submitted) >= 1
    req_id = submitted[0]["id"]

    # 1) 4-eyes: 기안자 본인 결재 시도 -> 403
    assert client.post(f"/api/v1/approvals/{req_id}/approve", json={"comment": "self"}, headers=assignee).status_code == 403

    # 2) 반려 사유 미입력 -> 422
    assert client.post(f"/api/v1/approvals/{req_id}/reject", json={"comment": "  "}, headers=safety).status_code == 422

    # 3) 반려 -> 재상신(v2) -> 순차 승인 -> 스냅샷 SHA-256 생성 & 운영 규칙 반영
    assert client.post(f"/api/v1/approvals/{req_id}/reject", json={"comment": "수치 재검토 필요"}, headers=safety).status_code == 200
    r_re = client.post(
        f"/api/v1/approvals/{req_id}/resubmit",
        json={"reason": "현장 실측 반영 재상신", "draft_payload_json": {"safety_margin_cm": 70.0}},
        headers=assignee,
    )
    assert r_re.status_code == 200 and r_re.json()["revision_no"] == 2
    v2_id = r_re.json()["id"]

    # 1단계 승인(safety) 후 회수 시도 -> 차단(400)
    assert client.post(f"/api/v1/approvals/{v2_id}/approve", json={"comment": "검토 완료"}, headers=safety).status_code == 200
    assert client.post(f"/api/v1/approvals/{v2_id}/withdraw", headers=assignee).status_code == 400

    # 최종 승인(manager) -> APPROVED + 불변 스냅샷 + 규칙 version 2 / margin 70.0
    assert client.post(f"/api/v1/approvals/{v2_id}/approve", json={"comment": "최종 승인"}, headers=manager).status_code == 200
    detail = client.get(f"/api/v1/approvals/{v2_id}", headers=admin).json()
    assert detail["request"]["status"] == "APPROVED"
    assert len(detail["snapshot"]["sha256_hash"]) == 64

    with db_mod.SessionLocal() as db:
        rule = db.get(ZoneRule, detail["request"]["target_id"])
        assert rule is not None and rule.safety_margin_cm == 70.0 and rule.version == 2

    # 4) FIELD_MANAGER 기안 시 SITE_ADMIN 폴백 + 기한 초과 에스컬레이션(ESCALATED 보존)
    zones = client.get("/api/v1/zones", headers=manager).json()
    z0 = client.get(f"/api/v1/zones/{zones[0]['id']}", headers=manager).json()
    rule_id = z0["rules"][0]["id"]
    r_fm = client.patch(f"/api/v1/zones/{zones[0]['id']}/rules/{rule_id}", json={"cooldown_sec": 300, "reason": "매니저 기안"}, headers=manager)
    assert r_fm.status_code == 200
    fm_req_id = r_fm.json()["approval_request_id"]
    with db_mod.SessionLocal() as db:
        step = db.query(ApprovalStep).filter(ApprovalStep.request_id == fm_req_id, ApprovalStep.status == "PENDING").first()
        assert step is not None
        step.due_at = utcnow() - dt.timedelta(hours=1)
        db.commit()
    esc = client.post("/api/v1/approvals/escalate-overdue", headers=admin).json()
    assert esc["escalated_count"] >= 1
    with db_mod.SessionLocal() as db:
        statuses = {s.status for s in db.query(ApprovalStep).filter(ApprovalStep.request_id == fm_req_id).all()}
        assert "ESCALATED" in statuses and "PENDING" in statuses
        assert db.get(ApprovalRequest, fm_req_id).status == "PENDING"  # 자동 승인 금지


def test_memo_no_version_bump_llm_guard_synthetic_block_and_retention(client: TestClient) -> None:
    mgr = _login(client, "manager@local")
    admin = _login(client, "admin@local")

    # 1) NOTIFY_ONLY 메모 수정은 version 미증가 (Q32)
    z_list = client.get("/api/v1/zones", headers=mgr).json()
    obj_id = None
    orig_ver = None
    for z in z_list:
        zd = client.get(f"/api/v1/zones/{z['id']}", headers=mgr).json()
        if zd["objects"]:
            obj_id = zd["objects"][0]["id"]
            orig_ver = zd["objects"][0]["version"]
            break
    assert obj_id is not None
    r_memo = client.patch(f"/api/v1/objects/{obj_id}/memo", json={"memo": "메모 수정 테스트"}, headers=mgr)
    assert r_memo.status_code == 200 and r_memo.json()["version"] == orig_ver

    # 2) 로컬 LLM DDL/DML 차단 + 정상 조회
    bad_llm = client.post("/api/v1/llm/query", json={"prompt": "DROP TABLE events;"}, headers=mgr).json()
    assert bad_llm["valid"] is False and bad_llm["egress_bytes"] == 0
    ok_llm = client.post("/api/v1/llm/query", json={"prompt": "우선 확인 미완료 알림 보여줘"}, headers=mgr).json()
    assert ok_llm["valid"] is True and ok_llm["egress_bytes"] == 0

    # 3) 합성 데이터셋 test 혼입 하드 차단 (Q7)
    ds = client.post("/api/v1/custom-datasets", json={"name": "말통 커스텀"}, headers=mgr).json()
    assert client.post(f"/api/v1/custom-datasets/{ds['id']}/samples", json={"split": "test", "is_synthetic": True}, headers=mgr).status_code == 422
    assert client.post(f"/api/v1/custom-datasets/{ds['id']}/samples", json={"split": "train", "is_synthetic": True}, headers=mgr).status_code == 200

    # 4) 보존기간(90일) 정리: 일반 만료 삭제(410), is_pinned=True 보존(200) (Q30)
    with db_mod.SessionLocal() as db:
        site_id = db.query(ApprovalRequest).first().site_id
        unpinned = save_asset(db, site_id=site_id, kind="RAW", data=b"UNPINNED_OLD", is_pinned=False)
        unpinned.expires_at = utcnow() - dt.timedelta(days=1)
        pinned = save_asset(db, site_id=site_id, kind="RAW", data=b"PINNED_KEEP", is_pinned=True)
        pinned.expires_at = utcnow() - dt.timedelta(days=1)
        db.commit()
        uid, pid = unpinned.id, pinned.id

    sweep = client.post("/api/v1/retention/run", headers=admin).json()
    assert sweep["deleted_count"] >= 1
    assert client.get(f"/api/v1/assets/{uid}/content", headers=admin).status_code == 410
    assert client.get(f"/api/v1/assets/{pid}/content", headers=admin).status_code == 200
