"""공통 pytest 픽스처 (격리된 임시 SQLite/스토리지 + Demo/Production 모드 전환)."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
for p in (str(ROOT), str(BACKEND)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.core import config as cfg_mod  # noqa: E402
from app.core import database as db_mod  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.seed import DEMO_PASSWORD  # noqa: E402


def _clear_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "APP_MODE",
        "APP_ENV",
        "APP_SECRET_KEY",
        "EDGE_API_TOKEN",
        "ENABLE_DEMO_SEED",
        "ENABLE_DEMO_ENDPOINTS",
        "DEMO_VIRTUAL_CCTV",
        "DATABASE_URL",
        "LOCAL_STORAGE_DIR",
        "DETECTOR_BACKEND",
        "DETECTOR_WEIGHTS_PATH",
        "SEGMENTER_BACKEND",
        "SEGMENTER_WEIGHTS_PATH",
        "FACE_BLUR_ENABLED",
        "MINIO_BUCKET",
        "MINIO_BUCKET_EVIDENCE",
        "MINIO_BUCKET_PERSISTENT",
        "ALLOW_MOCK_FALLBACK",
        "ALLOW_SQLITE_IN_PROD",
        "BOOTSTRAP_ADMIN_TOKEN",
    ):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture()
def demo_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """격리된 DEMO 모드 FastAPI TestClient."""
    _clear_env_overrides(monkeypatch)
    db_file = tmp_path / "demo_test.db"
    storage_dir = tmp_path / "storage"
    monkeypatch.setenv("APP_MODE", "demo")
    monkeypatch.setenv("APP_ENV", "dev")
    monkeypatch.setenv("ENABLE_DEMO_SEED", "true")
    monkeypatch.setenv("ENABLE_DEMO_ENDPOINTS", "true")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(storage_dir))
    monkeypatch.setenv("EDGE_API_TOKEN", "test-edge-token-demo")
    # 개발자의 .env에 진짜 키가 있어도 테스트가 밖으로 나가지 않는다
    for key, value in {"LLM_BACKEND": "mock", "LLM_API_KEY": "", "LLM_API_HEADERS": "", "EMBEDDING_BACKEND": "ngram"}.items():
        monkeypatch.setenv(key, value)
    cfg_mod.get_settings.cache_clear()
    db_mod.reconfigure_database(f"sqlite:///{db_file}")
    app = create_app()
    with TestClient(app) as client:
        yield client
    cfg_mod.get_settings.cache_clear()


@pytest.fixture()
def prod_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """운영(production) 모드 기본 안전 환경변수 세트."""
    _clear_env_overrides(monkeypatch)
    db_file = tmp_path / "prod_test.db"
    storage_dir = tmp_path / "prod_storage"
    env = {
        "APP_MODE": "production",
        "APP_ENV": "prod",
        "APP_SECRET_KEY": "p" * 48,
        "EDGE_API_TOKEN": "prod-edge-token-9876543210abcdef",
        "BOOTSTRAP_ADMIN_TOKEN": "bootstrap-secret-token-1234567890",
        "ENABLE_DEMO_SEED": "false",
        "ENABLE_DEMO_ENDPOINTS": "false",
        "ALLOW_SQLITE_IN_PROD": "true",
        "ALLOW_MOCK_FALLBACK": "false",
        "DATABASE_URL": f"sqlite:///{db_file}",
        "LOCAL_STORAGE_DIR": str(storage_dir),
    }
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    cfg_mod.get_settings.cache_clear()
    return env


@pytest.fixture()
def prod_client(prod_env: dict[str, str]):
    """격리된 PRODUCTION 모드 FastAPI TestClient (시드 없음)."""
    db_mod.reconfigure_database(prod_env["DATABASE_URL"])
    app = create_app()
    with TestClient(app) as client:
        yield client
    cfg_mod.get_settings.cache_clear()


def login_token(client: TestClient, email: str, password: str = DEMO_PASSWORD) -> str:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def get_demo_user_headers(client: TestClient, email: str) -> dict[str, str]:
    return auth_headers(login_token(client, email))


def get_first_camera(client: TestClient, headers: dict[str, str], substr: str = "CAM-01") -> dict[str, Any]:
    cams = client.get("/api/v1/cameras", headers=headers).json()
    return next(c for c in cams if substr in c["name"])
