"""Wave 3 테스트: JWT jti 폐기/회전, custom-datasets Export/FP 풀, PDF TTF, Edge RTSP, 백업/TLS/CI."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import database as db_mod  # noqa: E402
from app.core.security import decode_token  # noqa: E402
from app.models import ApprovalRequest, EvidenceAsset, User  # noqa: E402
from app.services.pdf_builder import build_official_report_pdf, find_korean_ttf  # noqa: E402
from conftest import get_demo_user_headers  # noqa: E402


def _login_pair(client: TestClient, email: str, password: str = "Safety2026!") -> dict:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


def test_jwt_jti_logout_and_refresh_rotation(demo_client: TestClient) -> None:
    pair = _login_pair(demo_client, "safety@local")
    access = pair["access_token"]
    refresh = pair["refresh_token"]
    assert decode_token(access).get("jti")
    assert decode_token(refresh).get("jti")

    # Refresh rotation: 새 access + 새 refresh 발급, 이전 refresh는 즉시 폐기
    r_rot = demo_client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
    assert r_rot.status_code == 200
    new_access = r_rot.json()["access_token"]
    new_refresh = r_rot.json()["refresh_token"]
    assert new_refresh != refresh
    assert demo_client.post("/api/v1/auth/refresh", json={"refresh_token": refresh}).status_code == 401

    # Logout: access + refresh 동시 폐기
    r_out = demo_client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {new_access}"},
        json={"refresh_token": new_refresh},
    )
    assert r_out.status_code == 200
    assert demo_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {new_access}"}).status_code == 401
    assert demo_client.post("/api/v1/auth/refresh", json={"refresh_token": new_refresh}).status_code == 401


def test_custom_dataset_asset_export_and_false_positive_retrain_pool(demo_client: TestClient) -> None:
    sh = get_demo_user_headers(demo_client, "safety@local")
    with db_mod.SessionLocal() as db:
        asset = db.scalar(select(EvidenceAsset))
        user = db.scalar(select(User).where(User.email == "safety@local"))
        assert asset and user
        aid, site_id, uid = asset.id, asset.site_id, user.id
        db.add(
            ApprovalRequest(
                site_id=site_id,
                doc_type="FALSE_POSITIVE",
                target_type="EVENT",
                target_id="evt-fp-01",
                title="적색 박스 오탐 확정",
                reason="소화기 아님",
                requester_id=uid,
                status="APPROVED",
                draft_payload_json={"evidence_asset_id": aid},
            )
        )
        db.commit()

    ds = demo_client.post("/api/v1/custom-datasets", headers=sh, json={"name": "소화기 보강", "version": "v1.1"}).json()
    assert (
        demo_client.post(
            f"/api/v1/custom-datasets/{ds['id']}/samples",
            headers=sh,
            json={"split": "train", "is_synthetic": False, "asset_id": "non-existent"},
        ).status_code
        == 404
    )
    s_ok = demo_client.post(
        f"/api/v1/custom-datasets/{ds['id']}/samples",
        headers=sh,
        json={"split": "train", "is_synthetic": False, "asset_id": aid, "annotation_json": {"cls": "fire_extinguisher"}},
    )
    assert s_ok.status_code == 200 and s_ok.json()["asset_id"] == aid

    exp = demo_client.get(f"/api/v1/custom-datasets/{ds['id']}/export", headers=sh)
    assert exp.status_code == 200
    assert exp.json()["total"] == 1
    assert exp.json()["samples"][0]["asset_id"] == aid

    pool = demo_client.post("/api/v1/custom-datasets/from-false-positives", headers=sh, json={"name": "fp-pool", "version": "v1.2"})
    assert pool.status_code == 200
    assert pool.json()["added_count"] >= 1
    assert pool.json()["split"] == "train"


def test_pdf_builder_ttf_discovery_and_fallback(tmp_path: Path) -> None:
    fake_ttf = tmp_path / "CustomKR.ttf"
    fake_ttf.write_bytes(b"ttf")
    assert find_korean_ttf(str(fake_ttf)) == fake_ttf
    pdf = build_official_report_pdf(
        report_id="rep-1",
        title="테스트 공식 보고서",
        granularity="WEEKLY",
        data_type="LEGAL_REF",
        period_start="2026-12-14",
        period_end="2026-12-20",
        revision_no=1,
        snapshot_sha256="a" * 64,
        approved_by="admin@local",
        decided_at_iso="2026-12-20T00:00:00+00:00",
        summary={"total_inspections": 10, "normal_rate_pct": 90.0},
        font_path=str(fake_ttf),
    )
    assert pdf.startswith(b"%PDF-1.4") and b"%%EOF" in pdf


def test_edge_rtsp_fail_closed_and_systemd_unit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spec = importlib.util.spec_from_file_location("edge_agent", ROOT / "edge" / "edge_agent.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ob = mod.EdgeOutbox(tmp_path / "edge.db")
    with pytest.raises(ValueError, match="RTSP_URL"):
        mod.capture_rtsp_loop(rtsp_url="", camera_id="CAM-01", outbox=ob, ingest_url="http://x", edge_token="t")
    monkeypatch.setitem(sys.modules, "cv2", None)  # 엣지 장비에 opencv가 없을 때
    with pytest.raises(RuntimeError, match="opencv"):
        mod.capture_rtsp_loop(rtsp_url="rtsp://127.0.0.1:8554/cam", camera_id="CAM-01", outbox=ob, ingest_url="http://x", edge_token="t")

    svc = (ROOT / "edge" / "safety-cv-edge.service").read_text(encoding="utf-8")
    assert "User=edgeuser" in svc and "WatchdogSec=180" in svc and mod.WATCHDOG_PING_SEC < 180 and "Restart=always" in svc


def test_ops_tls_backup_preflight_compose_and_ci(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location("preflight_check", ROOT / "scripts" / "ops" / "preflight_check.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert mod.check_compose_pinned_tags(ROOT / "docker-compose.yml") == []
    bad_compose = tmp_path / "bad.yml"
    bad_compose.write_text("services:\n  x:\n    image: foo/bar:latest\n", encoding="utf-8")
    assert len(mod.check_compose_pinned_tags(bad_compose)) == 1

    tls = (ROOT / "infra" / "nginx" / "nginx.tls.conf.example").read_text(encoding="utf-8")
    for token in ("TLSv1.2 TLSv1.3", "Strict-Transport-Security", "limit_req zone=login_rl", "proxy_buffering off;"):
        assert token in tls

    ci_yml = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    for token in ("gitleaks", "backup_restore.sh", "test_training_pipeline.py", "--audit-level=critical"):
        assert token in ci_yml
