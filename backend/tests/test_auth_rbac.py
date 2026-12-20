"""TDD 테스트: 인증·RBAC·잠금·멀티테넌트·감사 로그 (T-SEC-01 ~ T-SEC-06)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core import database as db_mod
from app.models import AuditLog, Site, Zone
from app.services.seed import DEMO_PASSWORD
from conftest import auth_headers, get_demo_user_headers


def test_t_sec_01_login_refresh_and_logout_audit(demo_client: TestClient):
    r = demo_client.post("/api/v1/auth/login", json={"email": "safety@local", "password": DEMO_PASSWORD})
    assert r.status_code == 200
    access = r.json()["access_token"]
    refresh = r.json()["refresh_token"]

    # access 토큰을 refresh 엔드포인트에 혼용 시 401
    assert demo_client.post("/api/v1/auth/refresh", json={"refresh_token": access}).status_code == 401
    # 정상 refresh
    rr = demo_client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
    assert rr.status_code == 200 and rr.json()["access_token"]
    # logout 감사 로그
    assert demo_client.post("/api/v1/auth/logout", headers=auth_headers(access)).status_code == 200
    with db_mod.SessionLocal() as db:
        actions = [a.action for a in db.query(AuditLog).all()]
        assert "LOGOUT" in actions


def test_t_sec_02_login_5_failures_lockout_423(demo_client: TestClient):
    for i in range(5):
        r = demo_client.post("/api/v1/auth/login", json={"email": "assignee@local", "password": "wrong"})
        assert r.status_code == 401, f"attempt {i+1}"
    r_locked = demo_client.post("/api/v1/auth/login", json={"email": "assignee@local", "password": DEMO_PASSWORD})
    assert r_locked.status_code == 423


def test_t_sec_03_viewer_readonly_enforcement(demo_client: TestClient):
    vh = get_demo_user_headers(demo_client, "viewer@local")
    assert demo_client.get("/api/v1/facilities", headers=vh).status_code == 200
    assert demo_client.get("/api/v1/audit-logs", headers=vh).status_code == 403
    assert demo_client.post("/api/v1/demo/run/UC-01", headers=vh).status_code == 403
    assert demo_client.post("/api/v1/retention/run", headers=vh).status_code == 403
    assert demo_client.post("/api/v1/training-records", headers=vh, json={"target_group": "x", "summary": "y"}).status_code == 403


def test_t_sec_04_zone_assignee_cannot_direct_close_priority_or_fp(demo_client: TestClient):
    ah = get_demo_user_headers(demo_client, "assignee@local")
    evs = demo_client.get("/api/v1/events?tab=action_required", headers=ah).json()
    prio = next(e for e in evs if e["alert_level"] == "PRIORITY")

    # FALSE_POSITIVE 요청 -> 직접 종결이 아닌 F-15 결재 상신
    r_fp = demo_client.post(f"/api/v1/events/{prio['id']}/verdict", headers=ah, json={"human_reason": "FALSE_POSITIVE"})
    assert r_fp.status_code == 200
    assert r_fp.json().get("approval_request_id")

    ev_after = demo_client.get(f"/api/v1/events/{prio['id']}", headers=ah).json()["event"]
    assert ev_after["action_status"] != "FALSE_POSITIVE"


def test_t_sec_05_site_id_tenant_isolation(demo_client: TestClient):
    from app.models import Camera, Facility, Line

    with db_mod.SessionLocal() as db:
        other = Site(name="타 사업장", timezone="Asia/Seoul")
        db.add(other)
        db.flush()
        fac = Facility(site_id=other.id, name="타사 공장")
        db.add(fac)
        db.flush()
        ln = Line(site_id=other.id, facility_id=fac.id, name="타사 라인")
        db.add(ln)
        db.flush()
        cam = Camera(site_id=other.id, line_id=ln.id, name="타사 카메라", input_type="NVR")
        db.add(cam)
        db.flush()
        other_zone = Zone(site_id=other.id, line_id=ln.id, camera_id=cam.id, name="타사 구역", polygon_json=[[0, 0], [1, 0], [1, 1]])
        db.add(other_zone)
        db.commit()
        other_zone_id = other_zone.id

    sh = get_demo_user_headers(demo_client, "safety@local")
    assert demo_client.get(f"/api/v1/zones/{other_zone_id}", headers=sh).status_code == 404


def test_t_sec_06_audit_logs_append_only(demo_client: TestClient):
    ah = get_demo_user_headers(demo_client, "admin@local")
    assert demo_client.delete("/api/v1/audit-logs", headers=ah).status_code in (404, 405)
    assert demo_client.patch("/api/v1/audit-logs", headers=ah, json={}).status_code in (404, 405)
