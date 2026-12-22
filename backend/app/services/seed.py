"""연구소 겸 소형 창고(Q40) 데모 시드 (idempotent, 최소 4인 시드 Q34 포함)."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password, utcnow
from app.models import (
    ApprovalTemplate,
    ApprovalTemplateStep,
    Assignment,
    Camera,
    CameraCalibration,
    Facility,
    Line,
    NotificationPolicy,
    ObjectProfile,
    Report,
    Site,
    SystemSetting,
    TrainingRecord,
    User,
    UserRole,
    Zone,
    ZoneRule,
    ZoneSchedule,
)
from app.services.approval_service import create_and_submit_request, write_audit
from app.services.geometry import compute_homography
from app.services.inspection_service import compute_report_summary, ingest_frame_and_evaluate, save_asset
from app.services.scene_renderer import render_warehouse_scene

KST = ZoneInfo("Asia/Seoul")
DEMO_PASSWORD = "Safety2026!"

# Q34 기본 결재선 매트릭스 (11종 doc_type)
DEFAULT_TEMPLATES = [
    ("ACTION_CLOSE", "우선 확인 조치 종결", [("REVIEW", "SAFETY_OFFICER", 24, 12, "FIELD_MANAGER"), ("FINAL_APPROVE", "FIELD_MANAGER", 24, 12, "SITE_ADMIN")]),
    ("FALSE_POSITIVE", "오탐 확정", [("REVIEW", "SAFETY_OFFICER", 24, 12, "FIELD_MANAGER"), ("FINAL_APPROVE", "FIELD_MANAGER", 24, 12, "SITE_ADMIN")]),
    ("REPORT_OFFICIAL", "공식 보고서 확정", [("AGREE", "SAFETY_OFFICER", 48, 24, "SITE_ADMIN"), ("FINAL_APPROVE", "SITE_ADMIN", 48, 24, "SITE_ADMIN")]),
    ("SECTOR_CHANGE", "섹터·구역 변경", [("REVIEW", "SAFETY_OFFICER", 24, 12, "FIELD_MANAGER"), ("FINAL_APPROVE", "FIELD_MANAGER", 24, 12, "SITE_ADMIN")]),
    ("OBJECT_CHANGE", "물체 등록·핵심 변경", [("REVIEW", "SAFETY_OFFICER", 24, 12, "FIELD_MANAGER"), ("FINAL_APPROVE", "FIELD_MANAGER", 24, 12, "SITE_ADMIN")]),
    ("RULE_CALIB_CHANGE", "규칙·4점 보정 변경", [("REVIEW", "SAFETY_OFFICER", 24, 12, "FIELD_MANAGER"), ("FINAL_APPROVE", "FIELD_MANAGER", 24, 12, "SITE_ADMIN")]),
    ("SCHEDULE_CHANGE", "운영 시간표 변경", [("REVIEW", "SAFETY_OFFICER", 24, 12, "FIELD_MANAGER"), ("FINAL_APPROVE", "FIELD_MANAGER", 24, 12, "SITE_ADMIN")]),
    ("POLICY_CHANGE", "알림 정책 변경", [("REVIEW", "SAFETY_OFFICER", 24, 12, "FIELD_MANAGER"), ("FINAL_APPROVE", "FIELD_MANAGER", 24, 12, "SITE_ADMIN")]),
    ("CAMERA_CHANGE", "카메라 설정 변경", [("REVIEW", "SAFETY_OFFICER", 24, 12, "FIELD_MANAGER"), ("FINAL_APPROVE", "FIELD_MANAGER", 24, 12, "SITE_ADMIN")]),
    ("ASSIGNMENT_CHANGE", "담당자 지정 변경", [("REVIEW", "SAFETY_OFFICER", 24, 12, "FIELD_MANAGER"), ("FINAL_APPROVE", "FIELD_MANAGER", 24, 12, "SITE_ADMIN")]),
    ("LLM_CONFIG", "LLM 설정 초안 반영", [("REVIEW", "SAFETY_OFFICER", 24, 12, "SITE_ADMIN"), ("FINAL_APPROVE", "SITE_ADMIN", 24, 12, "SITE_ADMIN")]),
]


def _seed_observations(db: Session, *, first_at: dt.datetime, count: int, key: str, **frame) -> None:
    for i in range(count):
        ingest_frame_and_evaluate(
            db, captured_at=first_at + dt.timedelta(seconds=30 * i), idempotency_key=f"{key}-{i + 1}", **frame
        )


def ensure_demo_seed(db: Session) -> Site:
    existing = db.scalar(select(Site).order_by(Site.created_at.asc()))
    if existing:
        return existing

    site = Site(
        name="연구소 겸 소형 창고 (MVP 시연)",
        timezone="Asia/Seoul",
        annual_report_basis="CALENDAR_YEAR",
        settings_json={"scenario": "Q40_LAB_WAREHOUSE", "preset_note": "보수적 임시 프리셋(Q35)"},
    )
    db.add(site)
    db.flush()

    # 최소 4인 시드(Q34) + 열람 전용 1인
    pw = hash_password(DEMO_PASSWORD)
    users_spec = [
        ("assignee@local", "김구역 (구역 담당)", "ZONE_ASSIGNEE"),
        ("safety@local", "박안전 (안전 담당)", "SAFETY_OFFICER"),
        ("manager@local", "이현장 (현장 관리)", "FIELD_MANAGER"),
        ("admin@local", "최시스템 (시스템 관리)", "SITE_ADMIN"),
        ("viewer@local", "정열람 (열람 전용)", "VIEWER"),
    ]
    users: dict[str, User] = {}
    for email, name, role in users_spec:
        u = User(site_id=site.id, email=email, password_hash=pw, name=name)
        db.add(u)
        db.flush()
        db.add(UserRole(user_id=u.id, role_code=role))
        users[role] = u

    # 기본 시스템 설정 (Q35/Q36)
    for key, val in [
        ("evidence_retention_days", 30),
        ("face_blur_enabled", False),
        ("default_cooldown_sec", 600),
        ("priority_cooldown_sec", 0),
        ("sustained_absence_sec", 1800),
        ("in_use_ttl_hours", 2),
        ("annual_report_basis", "CALENDAR_YEAR"),
        ("safety_margin_cm_default", 50),
        ("boundary_tolerance_cm_default", 10),
    ]:
        db.add(SystemSetting(site_id=site.id, key=key, value_json=val, updated_by=users["SITE_ADMIN"].id))

    # 기본 알림 정책
    for lvl, chs, rem, esc, role in [
        ("CAUTION", ["SSE"], 1800, 14400, "ZONE_ASSIGNEE"),
        ("NEEDS_REVIEW", ["SSE", "SLACK"], 1800, 7200, "SAFETY_OFFICER"),
        ("PRIORITY", ["SSE", "SLACK", "SMTP"], 300, 900, "FIELD_MANAGER"),
    ]:
        db.add(
            NotificationPolicy(
                site_id=site.id,
                alert_level=lvl,
                channels_json=chs,
                remind_interval_sec=rem,
                escalate_after_sec=esc,
                escalation_target_role=role,
            )
        )

    # 기본 결재 템플릿 11종 (Q34)
    for doc_type, name, steps in DEFAULT_TEMPLATES:
        tmpl = ApprovalTemplate(site_id=site.id, doc_type=doc_type, name=name, policy_mode="MANDATORY")
        db.add(tmpl)
        db.flush()
        for idx, (stype, role_ref, due_h, rem_h, esc_ref) in enumerate(steps, start=1):
            db.add(
                ApprovalTemplateStep(
                    template_id=tmpl.id,
                    step_order=idx,
                    step_type=stype,
                    assignee_type="ROLE",
                    assignee_ref=role_ref,
                    due_hours=due_h,
                    remind_hours=rem_h,
                    escalate_to_ref=esc_ref,
                )
            )
        # 참조(CC) 기본 추가: ZONE_ASSIGNEE
        if doc_type in ("ACTION_CLOSE", "FALSE_POSITIVE", "REPORT_OFFICIAL"):
            db.add(
                ApprovalTemplateStep(
                    template_id=tmpl.id,
                    step_order=99,
                    step_type="CC",
                    assignee_type="ROLE",
                    assignee_ref="ZONE_ASSIGNEE",
                    due_hours=72,
                    remind_hours=72,
                )
            )

    # 공간 계층: Site -> Facility -> Line -> Cameras -> Zones
    fac = Facility(site_id=site.id, name="본관 1층 연구소·창고동")
    db.add(fac)
    db.flush()
    line = Line(site_id=site.id, facility_id=fac.id, name="라인 A — 출입·보관 구역")
    db.add(line)
    db.flush()

    cam1_bytes = render_warehouse_scene("CAM-01 EXIT & 5S", "normal")
    cam2_bytes = render_warehouse_scene("CAM-02 JERRYCAN & EXT", "normal")
    ref1 = save_asset(db, site_id=site.id, kind="REF", data=cam1_bytes, is_pinned=True)
    ref2 = save_asset(db, site_id=site.id, kind="REF", data=cam2_bytes, is_pinned=True)

    cam1 = Camera(site_id=site.id, line_id=line.id, name="CAM-01 비상구·자재 구역", input_type="MOCK_RTSP", channel="ch1", ref_asset_id=ref1.id)
    cam2 = Camera(site_id=site.id, line_id=line.id, name="CAM-02 말통·소화기 구역", input_type="MOCK_RTSP", channel="ch2", ref_asset_id=ref2.id)
    db.add_all([cam1, cam2])
    db.flush()

    # 4점 바닥 Homography 보정
    pts1 = [(400.0, 260.0), (800.0, 260.0), (860.0, 610.0), (340.0, 610.0)]
    h1, e1 = compute_homography(pts1, 200.0, 300.0)
    db.add(CameraCalibration(site_id=site.id, camera_id=cam1.id, mode="HOMOGRAPHY", image_points_json=pts1, world_size_cm_json={"width_cm": 200.0, "height_cm": 300.0}, homography_matrix_json=h1, reprojection_error_cm=e1, ref_asset_id=ref1.id))

    pts2 = [(120.0, 320.0), (1180.0, 320.0), (1200.0, 600.0), (100.0, 600.0)]
    h2, e2 = compute_homography(pts2, 500.0, 240.0)
    db.add(CameraCalibration(site_id=site.id, camera_id=cam2.id, mode="HOMOGRAPHY", image_points_json=pts2, world_size_cm_json={"width_cm": 500.0, "height_cm": 240.0}, homography_matrix_json=h2, reprojection_error_cm=e2, ref_asset_id=ref2.id))

    # 4개 구역
    z_exit = Zone(site_id=site.id, line_id=line.id, camera_id=cam1.id, name="비상구-통로-01", description="24시간 상시 확보 대상 비상구 앞 통로", polygon_json=[[400, 260], [800, 260], [860, 610], [340, 610]], is_priority_safety=True)
    z_5s = Zone(site_id=site.id, line_id=line.id, camera_id=cam1.id, name="자재정위치-04", description="일반 3정5S 박스·대차 정위치 보관선", polygon_json=[[870, 320], [1210, 320], [1235, 615], [890, 615]], is_priority_safety=False)
    z_jry = Zone(site_id=site.id, line_id=line.id, camera_id=cam2.id, name="말통존-02", description="수량 감소 PoC (말통 3개 기준)", polygon_json=[[120, 320], [620, 320], [650, 600], [100, 600]], is_priority_safety=True)
    z_ext = Zone(site_id=site.id, line_id=line.id, camera_id=cam2.id, name="소화기존-03", description="소방설비 수량 PoC (소화기 2개 기준, 법정 참고)", polygon_json=[[740, 320], [1180, 320], [1200, 600], [720, 600]], is_priority_safety=True)
    db.add_all([z_exit, z_5s, z_jry, z_ext])
    db.flush()

    # 운영 시간표: 일반 구역 월~토 07:00~19:00 KST (Q35)
    for dow in range(6):
        db.add(ZoneSchedule(site_id=site.id, zone_id=z_5s.id, day_of_week=dow, start_time="07:00", end_time="19:00", mode="ALERT_ON"))
    db.add(ZoneSchedule(site_id=site.id, zone_id=z_5s.id, day_of_week=6, start_time="00:00", end_time="23:59", mode="RECORD_ONLY"))

    # 규칙
    r_exit = ZoneRule(site_id=site.id, zone_id=z_exit.id, name="비상구 적치 금지", rule_type="KEEP_OUT", target_classes_json=["cardboard_box", "wood_crate", "hand_cart", "jerrycan"], safety_margin_cm=50.0, boundary_tolerance_cm=10.0, check_interval_sec=30, cooldown_sec=0, allow_auto_resolve=False, is_legal_reference=True)
    r_5s = ZoneRule(site_id=site.id, zone_id=z_5s.id, name="3정5S 정위치 준수", rule_type="KEEP_IN", target_classes_json=["cardboard_box", "wood_crate", "hand_cart"], safety_margin_cm=15.0, boundary_tolerance_cm=10.0, check_interval_sec=30, cooldown_sec=600, allow_auto_resolve=True, is_legal_reference=False)
    r_jry = ZoneRule(site_id=site.id, zone_id=z_jry.id, name="말통 기준 수량 감시", rule_type="ABSENCE_WATCH", target_classes_json=["jerrycan"], safety_margin_cm=10.0, boundary_tolerance_cm=15.0, check_interval_sec=30, cooldown_sec=0, allow_auto_resolve=True, is_legal_reference=False)
    r_ext = ZoneRule(site_id=site.id, zone_id=z_ext.id, name="소화기 비치 감시(법정 참고)", rule_type="ABSENCE_WATCH", target_classes_json=["fire_extinguisher"], safety_margin_cm=10.0, boundary_tolerance_cm=15.0, check_interval_sec=30, cooldown_sec=0, allow_auto_resolve=False, is_legal_reference=True)
    db.add_all([r_exit, r_5s, r_jry, r_ext])
    db.flush()

    # 물체 프로필
    db.add_all([
        ObjectProfile(site_id=site.id, zone_id=z_jry.id, label="위험물 말통(20L)", model_class_name="jerrycan", importance="HIGH", expected_qty=3, is_hazardous=True, allowed_absence_sec=1800, geometry_json={"bbox": [175, 410, 557, 545]}, memo="수량 PoC 2종 중 하나 (3→2→0 단계 전환)"),
        ObjectProfile(site_id=site.id, zone_id=z_ext.id, label="분말 소화기(3.3kg)", model_class_name="fire_extinguisher", importance="HIGH", expected_qty=2, allowed_absence_sec=900, geometry_json={"bbox": [835, 398, 1082, 545]}, memo="법정 참고 대상 — 최신 소방법 검증 필요"),
        ObjectProfile(site_id=site.id, zone_id=z_5s.id, label="포장 박스 적재물", model_class_name="cardboard_box", importance="NORMAL", expected_qty=2, geometry_json={"bbox": [985, 420, 1190, 548]}, memo="황색 구획선 안쪽 정위치 보관"),
    ])

    # 담당자 복수 지정
    for z in (z_exit, z_5s, z_jry, z_ext):
        db.add(Assignment(site_id=site.id, target_type="ZONE", target_id=z.id, user_id=users["ZONE_ASSIGNEE"].id, assignment_role="PRIMARY"))
        db.add(Assignment(site_id=site.id, target_type="ZONE", target_id=z.id, user_id=users["SAFETY_OFFICER"].id, assignment_role="BACKUP"))
        db.add(Assignment(site_id=site.id, target_type="ZONE", target_id=z.id, user_id=users["FIELD_MANAGER"].id, assignment_role="CC"))

    # 초기 시연 이벤트 (실시간 대시보드 즉시 활성화). 연속 관측을 채워야 알리므로 30초 간격으로 넣는다
    now = utcnow()
    # 1) 비상구 막힘 (UC-01 우선 확인)
    _seed_observations(
        db,
        site_id=site.id,
        camera=cam1,
        image_bytes=render_warehouse_scene("CAM-01 EXIT & 5S", "exit_blocked"),
        first_at=now - dt.timedelta(minutes=18),
        count=3,
        key="seed-cam1-uc01",
        hint_detections=[
            {"class_name": "cardboard_box", "confidence": 0.91, "bbox_xyxy": [500, 360, 670, 515], "mask_polygon": None},
            {"class_name": "cardboard_box", "confidence": 0.88, "bbox_xyxy": [985, 420, 1075, 540], "mask_polygon": None},
        ],
    )
    # 2) 말통 수량 감소 2/3 (UC-05 주의)
    _seed_observations(
        db,
        site_id=site.id,
        camera=cam2,
        image_bytes=render_warehouse_scene("CAM-02 JERRYCAN & EXT", "qty_2"),
        first_at=now - dt.timedelta(minutes=12),
        count=2,
        key="seed-cam2-uc05-low",
        hint_detections=[
            {"class_name": "jerrycan", "confidence": 0.89, "bbox_xyxy": [175, 410, 267, 545], "mask_polygon": None},
            {"class_name": "jerrycan", "confidence": 0.86, "bbox_xyxy": [320, 410, 412, 545], "mask_polygon": None},
            {"class_name": "fire_extinguisher", "confidence": 0.93, "bbox_xyxy": [835, 398, 907, 545], "mask_polygon": None},
            {"class_name": "fire_extinguisher", "confidence": 0.92, "bbox_xyxy": [1010, 398, 1082, 545], "mask_polygon": None},
        ],
    )
    # 3) 소화기 1/2 부재(법정 참고)
    _seed_observations(
        db,
        site_id=site.id,
        camera=cam2,
        image_bytes=render_warehouse_scene("CAM-02 JERRYCAN & EXT", "ext_missing"),
        first_at=now - dt.timedelta(minutes=6),
        count=2,
        key="seed-cam2-ext-missing",
        hint_detections=[
            {"class_name": "jerrycan", "confidence": 0.89, "bbox_xyxy": [175, 410, 267, 545], "mask_polygon": None},
            {"class_name": "jerrycan", "confidence": 0.86, "bbox_xyxy": [320, 410, 412, 545], "mask_polygon": None},
            {"class_name": "fire_extinguisher", "confidence": 0.93, "bbox_xyxy": [835, 398, 907, 545], "mask_polygon": None},
        ],
    )

    # 결재 대기 샘플 1건 (RULE_CALIB_CHANGE — 기존 운영본 유지 중!)
    create_and_submit_request(
        db,
        site_id=site.id,
        requester=users["ZONE_ASSIGNEE"],
        doc_type="RULE_CALIB_CHANGE",
        target_type="ZONE_RULE",
        target_id=r_exit.id,
        title="비상구-통로-01 안전 마진 상향 (50cm → 65cm)",
        reason="지게차/대차 회전 반경 확보를 위한 임시 마진 상향 요청",
        draft_payload={"safety_margin_cm": 65.0, "boundary_tolerance_cm": 10.0},
        zone_id=z_exit.id,
    )

    # 교육 이력 샘플 1건
    db.add(
        TrainingRecord(
            site_id=site.id,
            target_group="라인 A 자재·안전 담당자",
            trained_at=now - dt.timedelta(days=2),
            summary="비상구 앞 일시 적치 금지 및 3정5S 황색 안전선 준수 리마인드 교육",
            attendees_json=["김구역", "박안전", "이현장"],
            acknowledged_by=users["SAFETY_OFFICER"].id,
        )
    )

    # 보고서 초안 1건
    today_kst = now.astimezone(KST).date()
    summary = compute_report_summary(db, site_id=site.id, period_start=today_kst - dt.timedelta(days=6), period_end=today_kst, data_type="INTERNAL_5S")
    db.add(
        Report(
            site_id=site.id,
            title=f"{today_kst.strftime('%Y-%m')} 주간 내부 3정5S 점검 보고서 (초안)",
            granularity="WEEKLY",
            period_start=today_kst - dt.timedelta(days=6),
            period_end=today_kst,
            data_type="INTERNAL_5S",
            status="DRAFT",
            summary_json=summary,
            created_by=users["FIELD_MANAGER"].id,
        )
    )

    write_audit(db, site_id=site.id, actor_user_id=users["SITE_ADMIN"].id, action="DEMO_SEED_INIT", resource_type="SITE", resource_id=site.id, after_json={"scenario": "Q40_LAB_WAREHOUSE"})
    db.commit()
    return site
