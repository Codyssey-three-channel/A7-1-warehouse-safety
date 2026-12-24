"""TDD 검증: Mock 드라이브·데이터·모듈 + 코드 개선 사항 + 누락 T-APP-09 병렬 합의."""

from __future__ import annotations

import base64
import datetime as dt
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.inspection_service import KST
from app.services.scene_renderer import render_warehouse_scene
from app.core import config as cfg_mod  # noqa: E402
from app.core import database as db_mod  # noqa: E402
from app.models import (  # noqa: E402
    ApprovalRequest,
    ApprovalStep,
    ApprovalTemplate,
    ApprovalTemplateStep,
    Camera,
    Event,
    EvidenceAsset,
    Inspection,
    Site,
    User,
    Zone,
    ZoneRule,
)
from app.services import adapters  # noqa: E402
from app.services.approval_service import approve_step, create_and_submit_request  # noqa: E402
from app.services.inspection_service import (  # noqa: E402
    compute_report_summary,
    expire_in_use_holds,
    ingest_frame_and_evaluate,
    run_retention_sweep,
    save_asset,
)
from app.workers import worker_entry  # noqa: E402
from edge.edge_agent import EdgeOutbox  # noqa: E402

from tests.conftest import get_demo_user_headers, get_first_camera  # noqa: E402
from tests.mocks import (  # noqa: E402
    MockCameraDrive,
    MockDetectorDriver,
    MockHttpTransport,
    MockLLMDriver,
    MockNotifierDriver,
    MockSegmenterDriver,
    MockStorageDrive,
)
from tests.mocks.data import (  # noqa: E402
    MOCK_DETECTIONS_AMBIGUOUS_TINY,
    MOCK_DETECTIONS_EXIT_BOX,
    MOCK_DETECTIONS_HAZMAT_JERRYCAN,
    MOCK_LLM_MALICIOUS_PROMPTS,
    MOCK_OLLAMA_INVALID_RESPONSE,
    MOCK_OLLAMA_VALID_RESPONSE,
    MOCK_PNG_AMBIGUOUS,
    MOCK_PNG_EXIT_BLOCKED,
    MOCK_PNG_NORMAL,
)
from tests.mocks.drives import MockCameraFrame  # noqa: E402


@pytest.fixture(autouse=True)
def _cleanup_adapter_overrides():
    yield
    adapters.reset_adapters()


def test_mock_storage_drive_quota_faults_and_retention(demo_client: TestClient):
    drive = MockStorageDrive(max_bytes=64)
    adapters.set_storage_driver(drive)

    # 정상 저장/조회
    key, size, sha = drive.save_bytes("raw/a.bin", b"x" * 32)
    assert size == 32 and len(sha) == 64
    assert drive.read_bytes(key) == b"x" * 32
    assert drive.exists(key) is True

    # 용량 초과 장애 주입
    with pytest.raises(OSError, match="quota exceeded"):
        drive.save_bytes("raw/b.bin", b"y" * 40)

    # 읽기/삭제 장애 주입
    drive.fail_on_read = RuntimeError("disk I/O")
    with pytest.raises(RuntimeError, match="disk I/O"):
        drive.read_bytes(key)
    drive.fail_on_read = None

    # 보존 정리 연동 (is_pinned=True 보존, 만료 비고정 삭제)
    drive.max_bytes = None
    drive.reset()
    with db_mod.SessionLocal() as db:
        site = db.scalar(select(Site))
        assert site is not None
        unpinned = save_asset(db, site_id=site.id, kind="RAW", data=b"old-unpinned")
        pinned = save_asset(db, site_id=site.id, kind="RAW", data=b"old-pinned", is_pinned=True)
        unpinned.expires_at = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1)
        pinned.expires_at = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1)
        db.commit()
        unpinned_key, pinned_key = unpinned.storage_key, pinned.storage_key
        assert drive.exists(unpinned_key) and drive.exists(pinned_key)

        res = run_retention_sweep(db, site_id=site.id, actor_user_id=None)
        db.commit()
        assert res["deleted_count"] >= 1
        assert not drive.exists(unpinned_key)
        assert drive.exists(pinned_key)


def test_mock_camera_and_detector_drive_with_manual_recheck(demo_client: TestClient):
    storage = MockStorageDrive()
    detector = MockDetectorDriver(
        scripted_results=[
            MOCK_DETECTIONS_AMBIGUOUS_TINY,  # 1차 모호 -> AMBIGUOUS
            MOCK_DETECTIONS_AMBIGUOUS_TINY,  # 이어서 모호 -> 중요 구역은 두 번째에 알림
            RuntimeError("GPU OOM"),  # 1차 수동 재확인 실패 -> UNVERIFIABLE 유지
            MOCK_DETECTIONS_EXIT_BOX,  # 2차 수동 재확인 성공 -> DETECTED
        ]
    )
    adapters.set_storage_driver(storage)
    adapters.set_detector_adapter(detector)

    cam_drive = MockCameraDrive("cam-1")
    cam_drive.push_frame(
        MockCameraFrame(
            image_bytes=MOCK_PNG_AMBIGUOUS,
            captured_at=dt.datetime.now(dt.timezone.utc),
            resolution="640x360",
            highres_bytes=MOCK_PNG_EXIT_BLOCKED,
        )
    )
    frame = cam_drive.pull_next_frame()
    assert frame.is_available is True

    with db_mod.SessionLocal() as db:
        site = db.scalar(select(Site))
        cam = db.scalar(select(Camera).where(Camera.name.like("%CAM-01%")))
        assert site and cam
        for old in db.scalars(select(Event)):  # 시드 이벤트에 합쳐지면 그 이벤트의 예전 사진을 다시 확인하게 된다
            old.action_status, old.cooldown_until = "RESOLVED", None
        for i in range(2):
            res = ingest_frame_and_evaluate(
                db,
                site_id=site.id,
                camera=cam,
                image_bytes=frame.image_bytes,
                captured_at=frame.captured_at + dt.timedelta(milliseconds=i),
                idempotency_key=f"mock-drive-recheck-{i}",
            )
        db.commit()
        assert res["recheck_attempted"] is True
        assert res["events_created"]
        ev_id = res["events_created"][0]

    # 오프라인 상태 확인
    cam_drive.offline = True
    off_frame = cam_drive.pull_next_frame()
    assert off_frame.is_available is False and off_frame.error_code == "MOCK_CAMERA_OFFLINE"

    hdr = get_demo_user_headers(demo_client, "safety@local")
    # 1차 재확인 실패 -> UNVERIFIABLE (절대 NORMAL/DETECTED 치환 금지!)
    r1 = demo_client.post(f"/api/v1/events/{ev_id}/recheck", headers=hdr)
    assert r1.status_code == 200
    assert r1.json()["recheck_result"] == "UNVERIFIABLE"

    # 2차 재확인 성공 -> 실제 어댑터 결과 DETECTED
    r2 = demo_client.post(f"/api/v1/events/{ev_id}/recheck", headers=hdr)
    assert r2.status_code == 200
    assert r2.json()["recheck_result"] == "DETECTED"
    assert len(detector.calls) == 4


def test_mock_segmenter_notifier_and_strict_prod_fallbacks(prod_env: dict[str, str], monkeypatch: pytest.MonkeyPatch):
    # 1) MockSegmenterDriver 주입 & 장애 503 확인
    seg = MockSegmenterDriver()
    adapters.set_segmenter_adapter(seg)
    assert len(adapters.get_segmenter_adapter().segment_from_point(render_warehouse_scene("CAM-01", "normal"), (300, 200))) == 4
    adapters.reset_adapters()

    # 2) production(ALLOW_MOCK_FALLBACK=false) 에서 mock/미준비 segmenter, ollama, onnx, minio 모두 RuntimeError
    monkeypatch.setenv("SEGMENTER_BACKEND", "mobilesam")
    monkeypatch.setenv("SEGMENTER_WEIGHTS_PATH", "/no/mobilesam.pt")
    monkeypatch.setenv("DETECTOR_BACKEND", "onnx")
    monkeypatch.setenv("DETECTOR_WEIGHTS_PATH", "/no/model.onnx")
    monkeypatch.setenv("STORAGE_BACKEND", "minio")
    monkeypatch.setenv("MINIO_ENDPOINT", "")
    monkeypatch.setenv("ALLOW_MOCK_FALLBACK", "false")
    cfg_mod.get_settings.cache_clear()

    with pytest.raises(RuntimeError):
        adapters.get_segmenter_adapter()
    with pytest.raises(RuntimeError):
        adapters.get_detector_adapter()
    with pytest.raises(RuntimeError):
        adapters.get_storage_adapter()

    # Slack/SMTP 미설정 + ALLOW_MOCK_FALLBACK=false -> MOCK_SENT 가 아닌 FAILED
    st_slack, err_slack = adapters.send_notification("SLACK", "t", "m")
    assert st_slack == "FAILED" and "SLACK_WEBHOOK_URL" in (err_slack or "")
    st_smtp, err_smtp = adapters.send_notification("SMTP", "t", "m")
    assert st_smtp == "FAILED" and "SMTP" in (err_smtp or "")

    # MockNotifierDriver 주입 시 채널별 성공/실패 제어
    notifier = MockNotifierDriver(fail_channels={"SMTP"})
    adapters.set_notifier_driver(notifier)
    assert adapters.send_notification("SLACK", "title", "body") == ("SENT", None)
    assert adapters.send_notification("SMTP", "title", "body")[0] == "FAILED"
    assert len(notifier.sent_messages) == 2


def test_ollama_retry_and_no_silent_fallback_in_prod(prod_env: dict[str, str], monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LLM_BACKEND", "ollama")
    monkeypatch.setenv("ALLOW_MOCK_FALLBACK", "false")
    monkeypatch.setenv("LLM_MAX_RETRIES", "2")
    cfg_mod.get_settings.cache_clear()

    # 1) 1회 스키마 불일치 -> 2회차 정상 응답으로 재시도 성공
    responses = [MOCK_OLLAMA_INVALID_RESPONSE, MOCK_OLLAMA_VALID_RESPONSE]
    calls = {"n": 0}

    def fake_post(_url: str, _payload: bytes):
        resp = responses[calls["n"]]
        calls["n"] += 1
        return resp

    llm = adapters.LocalLLMAdapter(http_post_json=fake_post)
    plan, model_used = llm.generate_query_plan("우선 확인")
    assert calls["n"] == 2
    assert model_used.startswith("ollama:")
    assert plan["table"] == "events"

    # 2) 연속 3회 오류 시 조용한 mock 폴백 금지 -> RuntimeError
    def always_bad(_url: str, _payload: bytes):
        return MOCK_OLLAMA_INVALID_RESPONSE

    llm_fail = adapters.LocalLLMAdapter(http_post_json=always_bad)
    with pytest.raises(RuntimeError, match="Ollama 조회 계획 생성 실패"):
        llm_fail.generate_query_plan("우선 확인")


def test_ollama_strict_schema_no_think_and_reject_guard(
    prod_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, demo_client: TestClient
):
    from app.services import llm_query

    monkeypatch.setenv("LLM_BACKEND", "ollama")
    monkeypatch.setenv("ALLOW_MOCK_FALLBACK", "false")
    monkeypatch.setenv("LLM_MAX_RETRIES", "2")
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    monkeypatch.delenv("OLLAMA_THINK", raising=False)
    monkeypatch.delenv("OLLAMA_TEMPERATURE", raising=False)
    cfg_mod.get_settings.cache_clear()

    captured: list[dict] = []

    def fake_post(_url: str, payload: bytes):
        body = json.loads(payload.decode("utf-8"))
        captured.append(body)
        if body["format"] == adapters.CONFIG_DRAFT_JSON_SCHEMA:
            return {
                "response": json.dumps(
                    {
                        "doc_type": "RULE_CALIB_CHANGE",
                        "target_type": "ZONE_RULE",
                        "proposed_changes": {"safety_margin_cm": 70.0, "cooldown_sec": 300},
                        "rationale": "테스트 초안",
                    }
                )
            }
        if "users" in body["prompt"]:
            return {
                "response": json.dumps(
                    {
                        "reject": True,
                        "reason": "POLICY_BLOCK",
                        "table": "",
                        "filters": {},
                        "limit": 1,
                        "summary_ko": "보안 정책 차단",
                    }
                )
            }
        return MOCK_OLLAMA_VALID_RESPONSE

    llm = adapters.LocalLLMAdapter(http_post_json=fake_post)

    # 1) 조회 계획: Tier 1 기본 모델 qwen3:4b + strict JSON Schema + think:false + temperature:0
    plan, used = llm.generate_query_plan("우선 확인 알림")
    assert used == "ollama:qwen3:4b"
    assert plan["table"] == "events"
    req_q = captured[0]
    assert req_q["model"] == "qwen3:4b"
    assert req_q["think"] is False
    assert {b["properties"]["table"]["enum"][0] for b in req_q["format"]["anyOf"]} == {*llm_query.ALLOWED_TABLES, ""}
    for branch in req_q["format"]["anyOf"]:  # 표마다 그 표의 조건을 빠짐없이 적는다
        table, filters = branch["properties"]["table"]["enum"][0], branch["properties"]["filters"]
        assert set(filters["required"]) == set(filters["properties"]) == (llm_query.ALLOWED_TABLES[table]["filters"] if table else set())
    assert "우선확인 means alert_level=PRIORITY" in req_q["prompt"]
    assert req_q["options"]["temperature"] == 0.0
    assert req_q["options"]["num_ctx"] == 4096

    # 2) reject=true 응답: 재시도 없이 1회 반환 후 validate_and_execute_plan()에서 즉시 차단
    captured.clear()
    rej_plan, _ = llm.generate_query_plan("users 목록 보여줘")
    assert len(captured) == 1
    assert rej_plan["reject"] is True
    with db_mod.SessionLocal() as db:
        blocked = llm_query.validate_and_execute_plan(db, "demo-site", "users 목록 보여줘", rej_plan)
    assert blocked["valid"] is False
    assert blocked["rows"] == []
    assert "차단" in blocked["error"]

    # 3) 설정 초안: CONFIG_DRAFT_JSON_SCHEMA(ZoneRule 7개 허용 필드) 엄격 전달
    captured.clear()
    draft, used_d = llm.generate_config_draft("안전 마진 70cm")
    assert used_d == "ollama:qwen3:4b"
    assert draft["proposed_changes"]["safety_margin_cm"] == 70.0
    req_d = captured[0]
    assert req_d["think"] is False
    assert req_d["format"] == adapters.CONFIG_DRAFT_JSON_SCHEMA
    assert set(req_d["format"]["properties"]["proposed_changes"]["properties"].keys()) == {
        "safety_margin_cm",
        "boundary_tolerance_cm",
        "check_interval_sec",
        "violation_alert_sec",
        "sustained_alert_sec",
        "cooldown_sec",
        "allow_auto_resolve",
    }


def test_mock_llm_query_ro_and_draft_applies_to_zone_rule(demo_client: TestClient):
    llm = MockLLMDriver()
    adapters.set_llm_adapter(llm)
    safety_hdr = get_demo_user_headers(demo_client, "safety@local")
    admin_hdr = get_demo_user_headers(demo_client, "admin@local")

    # 악성 프롬프트 전부 차단
    for bad in MOCK_LLM_MALICIOUS_PROMPTS:
        r = demo_client.post("/api/v1/llm/query", headers=safety_hdr, json={"prompt": bad})
        assert r.status_code == 200
        assert r.json()["valid"] is False
        assert r.json()["egress_bytes"] == 0

    # 설정 초안 생성 -> target_rule_id 지정 상신 -> 승인 시 실제 ZoneRule 값 반영!
    with db_mod.SessionLocal() as db:
        rule = db.scalar(select(ZoneRule).where(ZoneRule.name.like("%비상구%")))
        assert rule is not None
        rule_id = rule.id
        orig_margin = rule.safety_margin_cm
        orig_ver = rule.version

    d_res = demo_client.post("/api/v1/llm/config-drafts", headers=safety_hdr, json={"prompt": "안전 마진 75cm로 조정"})
    assert d_res.status_code == 200
    draft_id = d_res.json()["draft_id"]

    s_res = demo_client.post(
        f"/api/v1/llm/config-drafts/{draft_id}/submit-approval",
        headers=safety_hdr,
        json={"target_rule_id": rule_id},
    )
    assert s_res.status_code == 200
    req_id = s_res.json()["approval_request_id"]

    # 승인 전에는 기존 값 유지
    with db_mod.SessionLocal() as db:
        rule_before = db.get(ZoneRule, rule_id)
        assert rule_before and rule_before.safety_margin_cm == orig_margin

    # 결재자 1단계/최종 승인 (safety 기안 -> admin 4-eyes 승인)
    r_app1 = demo_client.post(f"/api/v1/approvals/{req_id}/approve", headers=admin_hdr, json={"comment": "검토 승인"})
    assert r_app1.status_code == 200
    # 2단계도 ADMIN 이면 2차 승인 완료
    if r_app1.json()["status"] == "PENDING":
        r_app2 = demo_client.post(f"/api/v1/approvals/{req_id}/approve", headers=admin_hdr, json={"comment": "최종 승인"})
        assert r_app2.status_code == 200
        assert r_app2.json()["status"] == "APPROVED"

    with db_mod.SessionLocal() as db:
        rule_after = db.get(ZoneRule, rule_id)
        assert rule_after and rule_after.safety_margin_cm == 75.0
        assert rule_after.version == orig_ver + 1


def test_t_app_09_parallel_agree_requires_all_approvers(demo_client: TestClient):
    """T-APP-09: 동일 step_order 병렬 합의(AGREE)는 전원 동의 전 다음 단계로 넘어가지 않음."""
    with db_mod.SessionLocal() as db:
        site = db.scalar(select(Site))
        req_user = db.scalar(select(User).where(User.email == "assignee@local"))
        safety = db.scalar(select(User).where(User.email == "safety@local"))
        manager = db.scalar(select(User).where(User.email == "manager@local"))
        admin = db.scalar(select(User).where(User.email == "admin@local"))
        assert site and req_user and safety and manager and admin

        # 테스트 전용 병렬 합의 템플릿(동일 step_order=1 에 AGREE 2인 + step_order=2 FINAL_APPROVE)
        tmpl = ApprovalTemplate(site_id=site.id, doc_type="PARALLEL_TEST", name="병렬 합의 테스트", policy_mode="MANDATORY")
        db.add(tmpl)
        db.flush()
        db.add_all([
            ApprovalTemplateStep(template_id=tmpl.id, step_order=1, step_type="AGREE", assignee_type="USER", assignee_ref=safety.id, due_hours=24, remind_hours=12),
            ApprovalTemplateStep(template_id=tmpl.id, step_order=1, step_type="AGREE", assignee_type="USER", assignee_ref=manager.id, due_hours=24, remind_hours=12),
            ApprovalTemplateStep(template_id=tmpl.id, step_order=2, step_type="FINAL_APPROVE", assignee_type="USER", assignee_ref=admin.id, due_hours=24, remind_hours=12),
        ])
        db.flush()

        req = create_and_submit_request(
            db,
            site_id=site.id,
            requester=req_user,
            doc_type="PARALLEL_TEST",
            target_type="ZONE",
            target_id=db.scalar(select(Zone.id).where(Zone.site_id == site.id)),
            title="병렬 합의 검증 건",
            reason="전원 동의 확인",
            draft_payload={"description": "병렬 합의"},
        )
        db.commit()

        # 1명만 동의 -> step_order=2(admin)는 아직 WAITING
        approve_step(db, request_id=req.id, actor=safety, comment="1차 합의")
        db.commit()
        steps = list(db.scalars(select(ApprovalStep).where(ApprovalStep.request_id == req.id)).all())
        final_step = next(s for s in steps if s.step_order == 2)
        assert final_step.status == "WAITING"
        assert req.status == "PENDING"

        # 2번째 합의자 동의 -> step_order=2 가 PENDING 활성화
        approve_step(db, request_id=req.id, actor=manager, comment="2차 합의")
        db.commit()
        db.refresh(final_step)
        assert final_step.status == "PENDING"

        # 최종 승인자 승인 -> APPROVED
        approve_step(db, request_id=req.id, actor=admin, comment="최종")
        db.commit()
        db.refresh(req)
        assert req.status == "APPROVED"


def test_zone_summary_fix_and_in_use_ttl_expiry_and_worker_cv(demo_client: TestClient):
    # 1) compute_report_summary(zone_id=...) 가 카메라 기준으로 실제 점검 건수를 반환해야 함
    with db_mod.SessionLocal() as db:
        site = db.scalar(select(Site))
        zone = db.scalar(select(Zone).where(Zone.name.like("%비상구%")))
        assert site and zone
        today = dt.datetime.now(KST).date()  # 보고서는 한국 날짜로 센다
        summary = compute_report_summary(db, site_id=site.id, period_start=today - dt.timedelta(days=6), period_end=today, zone_id=zone.id)
        assert summary["total_inspections"] >= 1

        # 2) UC-09: 만료된 IN_USE 이벤트 자동 해제
        ev = db.scalar(select(Event).where(Event.zone_id == zone.id))
        assert ev is not None
        ev.human_reason = "IN_USE"
        ev.action_status = "ACKNOWLEDGED"
        ev.valid_until = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)
        db.commit()
        ev_id = ev.id

    stats_default = worker_entry.run_once("default")
    assert stats_default["expired_holds"] >= 1

    with db_mod.SessionLocal() as db:
        refreshed = db.get(Event, ev_id)
        assert refreshed is not None
        assert refreshed.human_reason is None
        assert refreshed.valid_until is None
        assert refreshed.action_status == "ALERT_OPEN"

    # 3) worker_entry cv 큐가 AMBIGUOUS 미확정 건을 재확인 처리
    adapters.set_detector_adapter(MockDetectorDriver(default_results=MOCK_DETECTIONS_EXIT_BOX))
    with db_mod.SessionLocal() as db:
        site = db.scalar(select(Site))
        cam = db.scalar(select(Camera).where(Camera.name.like("%CAM-01%")))
        assert site and cam
        raw = save_asset(db, site_id=site.id, kind="RAW", data=MOCK_PNG_AMBIGUOUS)
        insp = Inspection(
            site_id=site.id,
            camera_id=cam.id,
            idempotency_key="cv-worker-pending-1",
            captured_at=dt.datetime.now(dt.timezone.utc),
            observation_status="AMBIGUOUS",
            recheck_result="PENDING",
            raw_asset_id=raw.id,
        )
        db.add(insp)
        db.commit()
        insp_id = insp.id

    stats_cv = worker_entry.run_once("cv")
    assert stats_cv["rechecked"] >= 1
    with db_mod.SessionLocal() as db:
        assert db.get(Inspection, insp_id).recheck_result == "DETECTED"


def test_action_type_validation_and_demo_uc03_hazmat_and_uc04(demo_client: TestClient):
    hdr = get_demo_user_headers(demo_client, "safety@local")
    evs = demo_client.get("/api/v1/events?tab=action_required", headers=hdr).json()
    assert evs
    r_bad = demo_client.post(
        f"/api/v1/events/{evs[0]['id']}/actions",
        headers=hdr,
        json={"content": "invalid", "action_type": "BOGUS_TYPE"},
    )
    assert r_bad.status_code == 422

    # UC-03-HAZMAT (명세 위험물 적치) 및 UC-04 (소화기 부재 분리)
    r_hz = demo_client.post("/api/v1/demo/run/UC-03-HAZMAT", headers=hdr)
    assert r_hz.status_code == 200
    assert r_hz.json()["verdict"] == "VIOLATION_CANDIDATE"

    r_uc04 = demo_client.post("/api/v1/demo/run/UC-04", headers=hdr)
    assert r_uc04.status_code == 200
    assert r_uc04.json()["verdict"] == "ABSENCE_CANDIDATE"


def test_edge_outbox_mock_transport_base64_and_priority_metadata(tmp_path: Path):
    outbox = EdgeOutbox(tmp_path / "edge.db", max_bytes=100, max_rows=10)
    low_file = tmp_path / "low.png"
    high_file = tmp_path / "high.png"
    low_file.write_bytes(b"L" * 60)
    high_file.write_bytes(b"H" * 60)

    t0 = dt.datetime.now(dt.timezone.utc)
    # 저우선 60B + 고우선 60B -> max_bytes=100 초과 -> 저우선 파일·행 삭제, 고우선 메타 보존!
    outbox.enqueue(camera_id="c1", captured_at=t0, payload={"scene": "low"}, frame_bytes=b"L" * 60, asset_local_path=str(low_file), priority=0)
    outbox.enqueue(camera_id="c1", captured_at=t0 + dt.timedelta(seconds=1), payload={"scene": "high"}, frame_bytes=b"H" * 60, asset_local_path=str(high_file), priority=10)

    assert not low_file.exists()  # 고아 파일 정리 확인
    assert outbox.pending_count() == 1
    assert outbox.list_ready()[0]["priority"] == 10

    # 실제 첨부 파일이 있는 정상 항목을 MockHttpTransport 로 flush -> image_base64 자동 인코딩 확인
    outbox2 = EdgeOutbox(tmp_path / "edge2.db")
    frame_file = tmp_path / "frame.png"
    frame_file.write_bytes(MOCK_PNG_NORMAL[:120])
    outbox2.enqueue(
        camera_id="c1",
        captured_at=t0,
        payload={"camera_id": "c1", "captured_at": t0.isoformat()},
        frame_bytes=MOCK_PNG_NORMAL[:120],
        asset_local_path=str(frame_file),
        priority=5,
    )
    transport = MockHttpTransport(responses=[500, 200])
    r_fail = outbox2.flush("http://mock/api/v1/edge/ingest", "tok", transport=transport)
    assert r_fail == {"sent": 0, "failed": 1, "pending": 1}
    sent_payload = transport.requests[0]["payload"]
    assert sent_payload["image_base64"] == base64.b64encode(MOCK_PNG_NORMAL[:120]).decode("ascii")


def test_word_hints_for_the_local_model():
    hints = adapters._word_hints
    assert hints("조치 중인 확인 필요 알림") == "\nHint: 확인필요 means alert_level=NEEDS_REVIEW; 조치중 means action_status=IN_PROGRESS."
    assert "PRIORITY" not in hints("비상구 앞 점검")  # "비상"이 아니다
    assert hints("점검 기록") == ""


def test_ollama_null_filters_are_dropped(monkeypatch):
    monkeypatch.setattr(cfg_mod.get_settings(), "llm_backend", "ollama")
    plan = {"reject": False, "table": "zones", "filters": {"is_active": False, "is_priority_safety": None}, "limit": 5, "summary_ko": "", "unknown_terms": []}
    adapter = adapters.LocalLLMAdapter(http_post_json=lambda url, payload: {"response": json.dumps(plan)})
    assert adapter.generate_query_plan("꺼 둔 구역")[0]["filters"] == {"is_active": False}
