"""운영 하드닝(Production Hardening) 검증 테스트."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import config as cfg_mod  # noqa: E402
from app.core import database as db_mod  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Camera, EvidenceAsset, Inspection  # noqa: E402
from app.services import adapters  # noqa: E402
from app.services.inspection_service import ingest_frame_and_evaluate  # noqa: E402
from app.services.demo_scenes import demo_frame  # noqa: E402
from app.core.security import utcnow  # noqa: E402
from app.workers import worker_entry  # noqa: E402
from sqlalchemy import select  # noqa: E402
from tests.mocks import MockStorageDrive  # noqa: E402


def test_readyz_checks_database_and_security_headers_present(demo_client: TestClient) -> None:
    r = demo_client.get("/readyz", headers={"X-Request-ID": "req-smoke-123"})
    assert r.status_code == 200
    assert r.json()["status"] == "ready"
    assert r.json()["database"] == "ok"
    assert r.headers["x-request-id"] == "req-smoke-123"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "same-origin"

    # /api/v1/system/mode 는 Cache-Control: no-store 포함
    m = demo_client.get("/api/v1/system/mode")
    assert m.status_code == 200
    assert m.headers["cache-control"] == "no-store"
    assert m.headers["x-request-id"]


def test_readyz_returns_503_when_database_unreachable(
    demo_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _boom():
        raise RuntimeError("DB down")

    monkeypatch.setattr(db_mod.engine, "connect", _boom)
    r = demo_client.get("/readyz")
    assert r.status_code == 503
    assert r.json()["status"] == "not_ready"
    assert r.json()["database"] == "error"


def test_production_rejects_wildcard_cors_and_masks_unhandled_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("APP_MODE", "production")
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("ENABLE_DEMO_SEED", "false")
    monkeypatch.setenv("ENABLE_DEMO_ENDPOINTS", "false")
    monkeypatch.setenv("ALLOW_SQLITE_IN_PROD", "true")
    monkeypatch.setenv("APP_SECRET_KEY", "s" * 40)
    monkeypatch.setenv("EDGE_API_TOKEN", "e" * 24)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/prod_mask.db")
    monkeypatch.setenv("CORS_ALLOW_ORIGINS", "*")
    cfg_mod.get_settings.cache_clear()

    with pytest.raises(ValueError, match="와일드카드"):
        cfg_mod.get_settings().validate_runtime_safety()

    monkeypatch.setenv("CORS_ALLOW_ORIGINS", "https://safety.company.internal")
    cfg_mod.get_settings.cache_clear()
    db_mod.reconfigure_database(f"sqlite:///{tmp_path}/prod_mask.db")
    db_mod.init_db()
    prod_app = create_app()

    @prod_app.get("/api/v1/_test_boom")
    def _boom_route():
        raise RuntimeError("SECRET_INTERNAL_TRACE")

    with TestClient(prod_app, raise_server_exceptions=False) as tc:
        resp = tc.get("/api/v1/_test_boom")
    assert resp.status_code == 500
    body = resp.json()
    assert "SECRET_INTERNAL_TRACE" not in body["detail"]
    assert body["request_id"]


def test_worker_cv_passes_bucket_to_storage_driver(demo_client: TestClient) -> None:
    _ = demo_client
    seen_buckets: list[str | None] = []

    class _BucketSpyStorage(MockStorageDrive):
        def read_bytes(self, storage_key: str, *, bucket: str | None = None) -> bytes | None:
            seen_buckets.append(bucket)
            return super().read_bytes(storage_key, bucket=bucket)

    spy = _BucketSpyStorage()
    adapters.set_storage_driver(spy)
    try:
        with db_mod.SessionLocal() as db:
            cam = db.scalar(select(Camera).where(Camera.name.like("%CAM-01%")))
            assert cam is not None
            res = ingest_frame_and_evaluate(
                db,
                site_id=cam.site_id,
                camera=cam,
                image_bytes=demo_frame("exit_carrying"),
                captured_at=utcnow(),
                idempotency_key="prod-hard:worker-cv-bucket",
                hint_detections=[
                    {"class_name": "cardboard_box", "confidence": 0.35, "bbox_xyxy": [550, 410, 595, 455], "mask_polygon": None}
                ],
                force_ambiguous=True,
            )
            insp = db.scalar(select(Inspection).where(Inspection.id == res["inspection_id"]))
            insp.recheck_result = "PENDING"
            asset = db.scalar(select(EvidenceAsset).where(EvidenceAsset.id == insp.recheck_asset_id))
            expected_bucket = asset.bucket
            db.commit()

        stats = worker_entry.run_once("cv")
        assert stats["rechecked"] >= 1
        assert expected_bucket in seen_buckets
    finally:
        adapters.reset_adapters()


def test_docker_and_infra_production_hardening_files() -> None:
    be_df = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "USER appuser" in be_df
    assert "COPY alembic ./alembic" in be_df
    assert "HEALTHCHECK" in be_df
    assert "--workers\", \"1\"" in be_df

    fe_df = (ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    assert "try_files $uri $uri/ /index.html;" in fe_df

    edge_df = (ROOT / "edge" / "Dockerfile").read_text(encoding="utf-8")
    assert "USER edgeuser" in edge_df

    nginx_conf = (ROOT / "infra" / "nginx" / "nginx.conf").read_text(encoding="utf-8")
    assert "limit_req_zone" in nginx_conf
    assert "limit_req zone=login_rl" in nginx_conf
    assert "X-Frame-Options" in nginx_conf
    assert "Content-Security-Policy" in nginx_conf
    assert "proxy_buffering off;" in nginx_conf

    pg_sql = (ROOT / "infra" / "postgres" / "post_migrate_hardening.sql").read_text(encoding="utf-8")
    assert "REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs" in pg_sql
    assert "uq_pending_approval_per_target" in pg_sql
    assert "GRANT SELECT ON v_llm_events, v_llm_zones, v_llm_inspections TO llm_ro" in pg_sql

    compose_prod = (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
    assert "migrator:" in compose_prod
    compose_base = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert '"alembic", "-c", "/app/alembic.ini", "upgrade", "head"' in compose_base
    assert compose_base.count("db-hardening:\n        condition: service_completed_successfully") == 3  # api, worker 2개


def test_llm_query_uses_v_llm_views_only(demo_client: TestClient) -> None:
    from app.services.llm_query import validate_and_execute_plan
    from sqlalchemy import text as sa_text

    _ = demo_client
    src = (ROOT / "backend" / "app" / "services" / "llm_query.py").read_text(encoding="utf-8")
    assert "select(Event)" not in src
    assert "select(Zone)" not in src
    assert "select(Inspection)" not in src

    pg_sql = (ROOT / "infra" / "postgres" / "post_migrate_hardening.sql").read_text(encoding="utf-8")
    for col in ("absence_subtype", "occurrence_count", "error_code"):
        assert col in pg_sql

    with db_mod.SessionLocal() as db:
        views = {
            r[0]
            for r in db.execute(sa_text("SELECT name FROM sqlite_master WHERE type='view'")).all()
        }
        assert {"v_llm_events", "v_llm_zones", "v_llm_inspections"}.issubset(views)

        site_id = db.scalar(select(EvidenceAsset)).site_id
        for tbl, view in (
            ("events", "v_llm_events"),
            ("zones", "v_llm_zones"),
            ("inspections", "v_llm_inspections"),
        ):
            res = validate_and_execute_plan(db, site_id, "read", {"table": tbl, "limit": 5})
            assert res["valid"] is True
            assert res["applied_plan"]["view"] == view

        ev_res = validate_and_execute_plan(
            db, site_id, "read", {"table": "events", "filters": {"absence_subtype": "FULL_ABSENCE"}, "limit": 5}
        )
        assert ev_res["valid"] is True
        if ev_res["rows"]:
            assert "occurrence_count" in ev_res["rows"][0]


def test_phase_a_compose_preflight_vite_and_ci() -> None:
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert ":latest" not in compose
    assert "chrislusf/seaweedfs:4.59" in compose
    assert "ollama/ollama:0.40.24" in compose
    assert "bluenviron/mediamtx:1.22.1" in compose
    assert compose.count("MINIO_BUCKET_EVIDENCE:") >= 3
    assert compose.count("MINIO_BUCKET_PERSISTENT:") >= 3

    vite_cfg = (ROOT / "frontend" / "vite.config.ts").read_text(encoding="utf-8")
    assert "'/readyz'" in vite_cfg

    ci_yml = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    for token in ("alembic -c backend/alembic.ini upgrade head", "pytest backend/tests", "npm test", "pip-audit", "npm audit"):
        assert token in ci_yml

    import importlib.util

    spec = importlib.util.spec_from_file_location("preflight_check", ROOT / "scripts" / "ops" / "preflight_check.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    base_env = {
        "APP_MODE": "production",
        "ENABLE_DEMO_SEED": "false",
        "ENABLE_DEMO_ENDPOINTS": "false",
        "ALLOW_MOCK_FALLBACK": "false",
        "APP_SECRET_KEY": "a" * 40,
        "EDGE_API_TOKEN": "b" * 24,
        "BOOTSTRAP_ADMIN_TOKEN": "c" * 24,
        "DATABASE_URL": "postgresql+psycopg://app_rw:strongpw@postgres:5432/safety_cv",
        "LLM_RO_DATABASE_URL": "postgresql+psycopg://llm_ro:strongro@postgres:5432/safety_cv",
        "DETECTOR_BACKEND": "onnx",
        "FACE_MODEL_PATH": "/opt/face.onnx",
        "LLM_BACKEND": "ollama",
        "STORAGE_BACKEND": "minio",
        **{k: "d" * 24 for k in ("POSTGRES_ADMIN_PASSWORD", "POSTGRES_APP_PASSWORD", "POSTGRES_LLM_RO_PASSWORD", "REDIS_PASSWORD", "MINIO_ACCESS_KEY", "MINIO_SECRET_KEY")},
        "CORS_ALLOW_ORIGINS": "https://safety.example.internal",
    }
    assert mod.check_prod_env(base_env) == []

    bad_same = dict(base_env, LLM_RO_DATABASE_URL=base_env["DATABASE_URL"])
    assert any("LLM_RO_DATABASE_URL" in e for e in mod.check_prod_env(bad_same))

    bad_placeholder = dict(base_env, LLM_RO_DATABASE_URL="postgresql+psycopg://llm_ro:REPLACE@postgres:5432/safety_cv")
    assert any("LLM_RO_DATABASE_URL" in e for e in mod.check_prod_env(bad_placeholder))


def test_storage_backup_round_trip_and_rejects_foreign_entries(monkeypatch) -> None:
    import io
    import tarfile

    from app import storage_backup

    class Store:
        def __init__(self, data):
            self.data = data

        def list_keys(self, *, bucket):
            return [k for b, k in self.data if b == bucket]

        def read_bytes(self, key, *, bucket):
            return self.data.get((bucket, key))

        def save_bytes(self, key, data, *, bucket):
            self.data[(bucket, key)] = data

    source, target = Store({("evidence", "raw/a.jpg"): b"1", ("assets-persistent", "pdf/b.pdf"): b"22"}), Store({})
    monkeypatch.setattr(storage_backup, "get_storage_adapter", lambda: source)
    buf = io.BytesIO()
    assert storage_backup.export_objects(buf) == 2
    monkeypatch.setattr(storage_backup, "get_storage_adapter", lambda: target)
    assert storage_backup.import_objects(io.BytesIO(buf.getvalue())) == 2
    assert target.data == source.data

    bad = io.BytesIO()
    with tarfile.open(fileobj=bad, mode="w") as tar:
        tar.addfile(tarfile.TarInfo("other/x"))
    with pytest.raises(RuntimeError):
        storage_backup.import_objects(io.BytesIO(bad.getvalue()))
