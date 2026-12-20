"""TDD 테스트: 데모 vs 실제 서비스(운영) 완전 분리 (T-MODE-01 ~ T-MODE-08)."""

from __future__ import annotations

import base64
import datetime as dt

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import config as cfg_mod
from app.core import database as db_mod
from app.main import create_app
from app.models import Camera, Facility, Line, Site, User
from app.services.adapters import get_detector_adapter
from app.services.scene_renderer import render_warehouse_scene


def test_t_mode_01_system_mode_demo(demo_client: TestClient):
    r = demo_client.get("/api/v1/system/mode")
    assert r.status_code == 200
    body = r.json()
    assert body["mode"] == "demo"
    assert body["demo_features_enabled"] is True
    assert body["is_mock_ai"] is True
    assert body["detector_backend"] == "mock"


def test_t_mode_02_demo_accounts_only_in_demo(demo_client: TestClient, prod_client: TestClient):
    r_demo = demo_client.get("/api/v1/demo/accounts")
    assert r_demo.status_code == 200
    accs = r_demo.json()["accounts"]
    assert len(accs) == 5
    assert {a["email"] for a in accs} == {
        "assignee@local",
        "safety@local",
        "manager@local",
        "admin@local",
        "viewer@local",
    }

    r_prod = prod_client.get("/api/v1/demo/accounts")
    assert r_prod.status_code == 404


@pytest.mark.parametrize(
    "override",
    [
        {"ENABLE_DEMO_SEED": "true"},
        {"ENABLE_DEMO_ENDPOINTS": "true"},
        {"APP_SECRET_KEY": "dev-local-only-secret-change-in-production-32bytes"},
        {"APP_SECRET_KEY": "short"},
        {"EDGE_API_TOKEN": "dev-edge-token-change-in-production"},
        {"EDGE_API_TOKEN": "tiny"},
        {"ALLOW_SQLITE_IN_PROD": "false"},
    ],
)
def test_t_mode_03_production_fail_fast_guards(prod_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, override: dict[str, str]):
    for k, v in override.items():
        monkeypatch.setenv(k, v)
    cfg_mod.get_settings.cache_clear()
    with pytest.raises(ValueError):
        cfg_mod.get_settings().validate_runtime_safety()


def test_t_mode_04_production_hides_demo_routes_and_openapi(prod_client: TestClient):
    r = prod_client.post("/api/v1/demo/run/UC-01")
    assert r.status_code == 404
    schema = prod_client.get("/openapi.json").json()
    demo_paths = [p for p in schema["paths"] if "/demo/" in p]
    assert demo_paths == []


def test_t_mode_05_production_never_runs_demo_seed(prod_client: TestClient):
    with db_mod.SessionLocal() as db:
        users = db.scalars(select(User)).all()
        assert users == []
    r = prod_client.post("/api/v1/auth/login", json={"email": "admin@local", "password": "Safety2026!"})
    assert r.status_code == 401


def test_t_mode_06_production_edge_ingest_rejects_mock_fields_and_requires_image(
    prod_client: TestClient, prod_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
):
    with db_mod.SessionLocal() as db:
        site = Site(name="실운영 공장", timezone="Asia/Seoul")
        db.add(site)
        db.flush()
        fac = Facility(site_id=site.id, name="1공장")
        db.add(fac)
        db.flush()
        line = Line(site_id=site.id, facility_id=fac.id, name="라인1")
        db.add(line)
        db.flush()
        cam = Camera(site_id=site.id, line_id=line.id, name="REAL-CAM-01", input_type="NVR")
        db.add(cam)
        db.commit()
        cam_id = cam.id

    hdr = {"X-Edge-Token": prod_env["EDGE_API_TOKEN"]}
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()

    # 1) 이미지 없는 요청 거부 (422)
    r_no_img = prod_client.post(
        "/api/v1/edge/ingest",
        headers=hdr,
        json={"camera_id": cam_id, "idempotency_key": "prod-1", "captured_at": now_iso},
    )
    assert r_no_img.status_code == 422

    # 2) 모의 hint_detections / scene 주입 차단 (403)
    png_b64 = base64.b64encode(render_warehouse_scene("REAL-CAM-01", "normal")).decode()
    r_hint = prod_client.post(
        "/api/v1/edge/ingest",
        headers=hdr,
        json={
            "camera_id": cam_id,
            "idempotency_key": "prod-2",
            "captured_at": now_iso,
            "image_base64": png_b64,
            "hint_detections": [{"class_name": "person", "confidence": 0.9, "bbox_xyxy": [10, 10, 50, 50]}],
        },
    )
    assert r_hint.status_code == 403

    r_scene = prod_client.post(
        "/api/v1/edge/ingest",
        headers=hdr,
        json={
            "camera_id": cam_id,
            "idempotency_key": "prod-3",
            "captured_at": now_iso,
            "image_base64": png_b64,
            "scene": "exit_blocked",
        },
    )
    assert r_scene.status_code == 403

    # 3) 실제 image_base64 프레임 수신 허용 (200) — CI 샌드박스는 YOLO 가중치 미탑재로 이 케이스만 어댑터 fallback 허용
    monkeypatch.setenv("ALLOW_MOCK_FALLBACK", "true")
    cfg_mod.get_settings.cache_clear()
    r_ok = prod_client.post(
        "/api/v1/edge/ingest",
        headers=hdr,
        json={
            "camera_id": cam_id,
            "idempotency_key": "prod-4",
            "captured_at": now_iso,
            "image_base64": png_b64,
        },
    )
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json()["duplicate"] is False


def test_t_mode_07_production_bootstrap_admin_once(prod_client: TestClient, prod_env: dict[str, str]):
    # 토큰 없이 호출 -> 401
    r_unauth = prod_client.post(
        "/api/v1/system/bootstrap-admin",
        json={"site_name": "운영 사업장", "email": "ops@company.local", "name": "운영관리자", "password": "StrongPassword!2026"},
    )
    assert r_unauth.status_code == 401

    hdr = {"X-Bootstrap-Token": prod_env["BOOTSTRAP_ADMIN_TOKEN"]}
    r_ok = prod_client.post(
        "/api/v1/system/bootstrap-admin",
        headers=hdr,
        json={"site_name": "운영 사업장", "email": "ops@company.local", "name": "운영관리자", "password": "StrongPassword!2026"},
    )
    assert r_ok.status_code == 201, r_ok.text

    # 재호출 -> 409 Conflict (최초 1회만 허용)
    r_dup = prod_client.post(
        "/api/v1/system/bootstrap-admin",
        headers=hdr,
        json={"site_name": "운영 사업장", "email": "ops2@company.local", "name": "중복", "password": "StrongPassword!2026"},
    )
    assert r_dup.status_code == 409

    # 생성된 운영 계정으로 로그인 성공
    r_login = prod_client.post("/api/v1/auth/login", json={"email": "ops@company.local", "password": "StrongPassword!2026"})
    assert r_login.status_code == 200
    assert "SITE_ADMIN" in r_login.json()["user"]["roles"]


def test_t_mode_08_production_disallows_silent_mock_detector_fallback(prod_env: dict[str, str], monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DETECTOR_BACKEND", "yolov8")
    monkeypatch.setenv("DETECTOR_WEIGHTS_PATH", "/nonexistent/weights.pt")
    monkeypatch.setenv("ALLOW_MOCK_FALLBACK", "false")
    cfg_mod.get_settings.cache_clear()
    with pytest.raises(RuntimeError):
        get_detector_adapter()
