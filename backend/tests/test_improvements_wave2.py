"""Wave 2 미구현·미일치 해결 검증 테스트.

검증 항목:
1. Alembic 0001_initial 마이그레이션 upgrade head -> check -> downgrade base -> upgrade head 정합성
2. REPORT_OFFICIAL 최종 승인 시 실제 %PDF-1.4 생성(pdf_asset_id != None, assets-persistent, is_pinned=True) + 다운로드 API
3. POST /api/v1/zones/validate-polygon (정상, 자기교차, 꼭짓점 부족, 프레임 범위 초과)
4. 실제 weights_sha256, outside_ratio(내부=0.0 / 걸침=0..1 / 외부=1.0), Pillow face_blur_enabled 픽셀 변형
5. MinIO 2버킷 매핑(evidence vs assets-persistent) 및 레거시 MINIO_BUCKET 오버라이드
6. onnx / mobilesam 가중치 누락 + ALLOW_MOCK_FALLBACK=false 시 fail-closed 차단
"""

from __future__ import annotations

import hashlib
import io
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import config as cfg_mod  # noqa: E402
from app.core import database as db_mod  # noqa: E402
from app.models import (  # noqa: E402
    ApprovalRequest,
    ApprovalStep,
    Camera,
    Detection,
    EvidenceAsset,
    Inspection,
    Report,
    User,
)
from app.services import adapters  # noqa: E402
from app.services.geometry import bbox_outside_ratio, polygon_area  # noqa: E402
from app.services.inspection_service import ingest_frame_and_evaluate  # noqa: E402
from app.core.security import utcnow  # noqa: E402
from tests.conftest import get_demo_user_headers, get_first_camera  # noqa: E402


def _make_textured_png(width: int = 400, height: int = 300) -> bytes:
    """안면 블러 검증이 가능하도록 고대비 줄무늬가 들어간 테스트 PNG 생성."""
    img = Image.new("RGB", (width, height), (220, 220, 220))
    px = img.load()
    for x in range(width):
        for y in range(height):
            if (x // 4 + y // 4) % 2 == 0:
                px[x, y] = (20, 40, 200)
            else:
                px[x, y] = (240, 200, 30)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_alembic_initial_migration_roundtrip_and_check(tmp_path: Path) -> None:
    db_file = tmp_path / "alembic_verify.db"
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db_file}"}
    alembic_cmd = [sys.executable, "-m", "alembic"]
    ini_path = str(ROOT / "backend" / "alembic.ini")
    for args in (
        [*alembic_cmd, "-c", ini_path, "upgrade", "head"],
        [*alembic_cmd, "-c", ini_path, "check"],
        [*alembic_cmd, "-c", ini_path, "downgrade", "base"],
        [*alembic_cmd, "-c", ini_path, "upgrade", "head"],
    ):
        proc = subprocess.run(args, cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=30)
        assert proc.returncode == 0, f"{args} 실패:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


@pytest.fixture()
def no_korean_font(monkeypatch):
    """한글 글꼴이 있는 PC에서도 간이 PDF로 검사한다."""
    monkeypatch.setattr("app.services.pdf_builder._CANDIDATE_KOREAN_FONTS", ())


def test_official_report_approval_generates_and_serves_real_pdf(demo_client: TestClient, no_korean_font) -> None:
    assignee_h = get_demo_user_headers(demo_client, "assignee@local")
    safety_h = get_demo_user_headers(demo_client, "safety@local")
    manager_h = get_demo_user_headers(demo_client, "manager@local")
    admin_h = get_demo_user_headers(demo_client, "admin@local")

    # 상신 (safety가 기안)
    sub = demo_client.post(
        "/api/v1/reports/submit-official",
        headers=safety_h,
        json={"granularity": "WEEKLY", "year": 2026, "data_type": "INTERNAL_5S", "title": "Wave2 PDF 검증 보고서"},
    )
    assert sub.status_code == 200, sub.text
    report_id = sub.json()["report_id"]
    req_id = sub.json()["approval_request_id"]

    # 결재 단계별 승인 (기안자 제외 4-eyes)
    role_headers = {
        "assignee@local": assignee_h,
        "safety@local": safety_h,
        "manager@local": manager_h,
        "admin@local": admin_h,
    }
    for _ in range(5):
        with db_mod.SessionLocal() as db:
            req = db.scalar(select(ApprovalRequest).where(ApprovalRequest.id == req_id))
            if req.status == "APPROVED":
                break
            pending = db.scalar(
                select(ApprovalStep).where(
                    ApprovalStep.request_id == req_id, ApprovalStep.status == "PENDING"
                )
            )
            assert pending is not None
            approver = db.scalar(select(User).where(User.id == pending.assigned_user_id))
            email = approver.email
        resp = demo_client.post(
            f"/api/v1/approvals/{req_id}/approve",
            headers=role_headers[email],
            json={"comment": "PDF 생성 승인"},
        )
        assert resp.status_code == 200, resp.text

    # DB pdf_asset_id / bucket / is_pinned 검증
    with db_mod.SessionLocal() as db:
        rep = db.scalar(select(Report).where(Report.id == report_id))
        assert rep.status == "APPROVED"
        assert rep.pdf_asset_id is not None
        asset = db.scalar(select(EvidenceAsset).where(EvidenceAsset.id == rep.pdf_asset_id))
        assert asset is not None
        assert asset.kind == "REPORT_PDF"
        assert asset.bucket == "assets-persistent"
        assert asset.is_pinned is True
        assert asset.mime_type == "application/pdf"
        expected_sha = asset.sha256_hash

    # summary API에 pdf_asset_id 노출 확인
    summary = demo_client.get("/api/v1/reports/summary?granularity=weekly&year=2026", headers=manager_h)
    assert summary.status_code == 200
    saved = next(r for r in summary.json()["saved_reports"] if r["id"] == report_id)
    assert saved["pdf_asset_id"] == asset.id

    # 실제 PDF 다운로드 및 헤더/시그니처 검증
    pdf_resp = demo_client.get(f"/api/v1/reports/{report_id}/pdf", headers=manager_h)
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"].startswith("application/pdf")
    assert pdf_resp.headers["x-asset-sha256"] == expected_sha
    assert pdf_resp.content.startswith(b"%PDF-1.4")
    assert b"%%EOF" in pdf_resp.content
    assert b"SHA-256" in pdf_resp.content


def test_validate_polygon_post_endpoint(demo_client: TestClient) -> None:
    h = get_demo_user_headers(demo_client, "safety@local")

    # 정상 사각형
    ok = demo_client.post(
        "/api/v1/zones/validate-polygon",
        headers=h,
        json={"polygon_json": [[100, 100], [300, 100], [300, 250], [100, 250]], "image_width": 1280, "image_height": 720},
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["valid"] is True
    assert body["area_px2"] == 30000.0
    assert body["bbox"] == {"x1": 100.0, "y1": 100.0, "x2": 300.0, "y2": 250.0}

    # 자기교차 (나비넥타이)
    bowtie = demo_client.post(
        "/api/v1/zones/validate-polygon",
        headers=h,
        json={"polygon_json": [[0, 0], [100, 100], [100, 0], [0, 100]]},
    )
    assert bowtie.status_code == 200
    assert bowtie.json()["valid"] is False
    assert any("자기교차" in e for e in bowtie.json()["errors"])

    # 프레임 범위 초과
    oob = demo_client.post(
        "/api/v1/zones/validate-polygon",
        headers=h,
        json={"polygon_json": [[10, 10], [1500, 10], [1500, 200], [10, 200]], "image_width": 1280, "image_height": 720},
    )
    assert oob.status_code == 200
    assert oob.json()["valid"] is False
    assert oob.json()["out_of_bounds_indices"] == [1, 2]

    # 꼭짓점 부족
    few = demo_client.post("/api/v1/zones/validate-polygon", headers=h, json={"polygon_json": [[0, 0], [10, 10]]})
    assert few.status_code == 200
    assert few.json()["valid"] is False


def test_geometry_area_and_outside_ratio() -> None:
    sq = [(100.0, 100.0), (200.0, 100.0), (200.0, 200.0), (100.0, 200.0)]
    assert polygon_area(sq) == 10000.0
    assert bbox_outside_ratio([120, 120, 180, 180], sq) == 0.0
    assert bbox_outside_ratio([300, 300, 360, 360], sq) == 1.0
    partial = bbox_outside_ratio([150, 120, 250, 180], sq, grid=10)
    assert 0.4 <= partial <= 0.6


def test_weights_sha256_outside_ratio_and_real_face_blur(
    demo_client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_weights = tmp_path / "weights.pt"
    fake_weights.write_bytes(b"FAKE_YOLO_WEIGHTS_CONTENT_2026")
    expected_w_sha = hashlib.sha256(b"FAKE_YOLO_WEIGHTS_CONTENT_2026").hexdigest()

    monkeypatch.setenv("DETECTOR_WEIGHTS_PATH", str(fake_weights))
    monkeypatch.setenv("FACE_BLUR_ENABLED", "true")
    cfg_mod.get_settings.cache_clear()

    png_bytes = _make_textured_png(1280, 720)
    with db_mod.SessionLocal() as db:
        cam = db.scalar(select(Camera).where(Camera.name.like("%CAM-01%")))
        assert cam is not None
        res = ingest_frame_and_evaluate(
            db,
            site_id=cam.site_id,
            camera=cam,
            image_bytes=png_bytes,
            captured_at=utcnow(),
            idempotency_key="wave2:blur-and-sha",
            hint_detections=[
                {"class_name": "person", "confidence": 0.94, "bbox_xyxy": [500, 260, 620, 520], "mask_polygon": None},
                {"class_name": "cardboard_box", "confidence": 0.90, "bbox_xyxy": [985, 420, 1075, 540], "mask_polygon": None},
            ],
        )
        db.commit()

        insp = db.scalar(select(Inspection).where(Inspection.id == res["inspection_id"]))
        assert insp.weights_sha256 == expected_w_sha

        dets = list(db.scalars(select(Detection).where(Detection.inspection_id == insp.id)).all())
        assert dets
        assert all(d.outside_ratio is not None and 0.0 <= d.outside_ratio <= 1.0 for d in dets)

        raw_asset = db.scalar(select(EvidenceAsset).where(EvidenceAsset.id == insp.raw_asset_id))
        assert raw_asset.blur_applied is True
        saved_raw = adapters.get_storage_adapter().read_bytes(raw_asset.storage_key, bucket=raw_asset.bucket)
        assert saved_raw is not None
        assert saved_raw != png_bytes  # 실제로 안면 영역 픽셀이 블러 처리되어 바이트가 변함!


def test_minio_two_bucket_resolution_and_fail_closed_adapters(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MINIO_BUCKET", "")
    monkeypatch.setenv("MINIO_BUCKET_EVIDENCE", "ev-custom")
    monkeypatch.setenv("MINIO_BUCKET_PERSISTENT", "persist-custom")
    cfg_mod.get_settings.cache_clear()
    assert adapters.resolve_storage_bucket("evidence") == "ev-custom"
    assert adapters.resolve_storage_bucket("assets-persistent") == "persist-custom"

    # 레거시 단일 버킷 오버라이드 호환
    monkeypatch.setenv("MINIO_BUCKET", "legacy-one")
    cfg_mod.get_settings.cache_clear()
    assert adapters.resolve_storage_bucket("assets-persistent") == "legacy-one"

    # onnx / mobilesam 가중치 누락 + ALLOW_MOCK_FALLBACK=false -> fail-closed RuntimeError
    monkeypatch.setenv("DETECTOR_BACKEND", "onnx")
    monkeypatch.setenv("DETECTOR_WEIGHTS_PATH", "/nonexistent/model.onnx")
    monkeypatch.setenv("SEGMENTER_BACKEND", "mobilesam")
    monkeypatch.setenv("SEGMENTER_WEIGHTS_PATH", "/nonexistent/mobile_sam.pt")
    monkeypatch.setenv("ALLOW_MOCK_FALLBACK", "false")
    cfg_mod.get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="DETECTOR_BACKEND=onnx"):
        adapters.get_detector_adapter()
    with pytest.raises(RuntimeError, match="SEGMENTER_BACKEND=mobilesam"):
        adapters.get_segmenter_adapter()
