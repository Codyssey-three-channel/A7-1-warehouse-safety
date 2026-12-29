"""SQLAlchemy 2.0 ORM 전체 모델 (docs/design/06_database_architecture.md v1.4 기준)."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/models.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import (
    false,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.security import utcnow


def new_uuid() -> str:
    return str(uuid.uuid4())


# ---------------------------------------------------------------------------
# 1. 조직 · RBAC · 시스템 설정 · 감사 로그
# ---------------------------------------------------------------------------
class Site(Base):
    __tablename__ = "sites"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Seoul", nullable=False)
    annual_report_basis: Mapped[str] = mapped_column(String(32), default="CALENDAR_YEAR", nullable=False)
    settings_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("site_id", "email", name="uq_users_site_email"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(160), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class UserRole(Base):
    __tablename__ = "user_roles"
    __table_args__ = (
        CheckConstraint(
            "role_code IN ('SITE_ADMIN','FIELD_MANAGER','SAFETY_OFFICER','ZONE_ASSIGNEE','VIEWER')",
            name="chk_user_role_code",
        ),
    )

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role_code: Mapped[str] = mapped_column(String(32), primary_key=True)


class SystemSetting(Base):
    __tablename__ = "system_settings"

    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value_json: Mapped[dict | list | str | int | float | bool] = mapped_column(JSON, nullable=False)
    updated_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class AuditLog(Base):
    """append-only 감사 로그 (수정/삭제 API 미제공, PG에서 app_rw UPDATE/DELETE REVOKE)."""
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_site_created", "site_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    before_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    ip_addr: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


# ---------------------------------------------------------------------------
# 2. 공간 계층 · 카메라 · 보정 · 구역 · 규칙 · 객체 · 담당자
# ---------------------------------------------------------------------------
class Facility(Base):
    __tablename__ = "facilities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Line(Base):
    __tablename__ = "lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    facility_id: Mapped[str] = mapped_column(String(36), ForeignKey("facilities.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class EvidenceAsset(Base):
    __tablename__ = "evidence_assets"
    __table_args__ = (Index("ix_assets_site_exp", "site_id", "is_pinned", "expires_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)  # RAW/OVERLAY/RECHECK/REF/ACTION/CUSTOM_SAMPLE/REPORT_PDF
    bucket: Mapped[str] = mapped_column(String(64), default="evidence", nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(64), default="image/png", nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    blur_applied: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    expires_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Camera(Base):
    __tablename__ = "cameras"
    __table_args__ = (
        CheckConstraint("input_type IN ('UPLOAD','VIDEO','MOCK_RTSP','NVR')", name="chk_camera_input_type"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    line_id: Mapped[str] = mapped_column(String(36), ForeignKey("lines.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    input_type: Mapped[str] = mapped_column(String(24), default="MOCK_RTSP", nullable=False)
    stream_ref_env_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    channel: Mapped[str | None] = mapped_column(String(32), nullable=True)
    heartbeat_timeout_sec: Mapped[int] = mapped_column(Integer, default=90, nullable=False)
    ref_asset_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("evidence_assets.id"), nullable=True)
    ref_extra_ids_json: Mapped[list | None] = mapped_column(JSON, nullable=True)  # 밤이나 역광처럼 빛이 다를 때의 기준 사진 (A10)
    moved_since: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # 기준 사진과 다른 곳을 보기 시작한 때 (A15)
    moved_notified_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class CameraCalibration(Base):
    __tablename__ = "camera_calibrations"
    __table_args__ = (CheckConstraint("mode IN ('HOMOGRAPHY','NONE')", name="chk_calib_mode"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    camera_id: Mapped[str] = mapped_column(String(36), ForeignKey("cameras.id"), nullable=False, index=True)
    mode: Mapped[str] = mapped_column(String(20), default="NONE", nullable=False)
    image_points_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    world_size_cm_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    homography_matrix_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    reprojection_error_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    ref_asset_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("evidence_assets.id"), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Zone(Base):
    __tablename__ = "zones"
    __table_args__ = (Index("ix_zones_site_cam_active", "site_id", "camera_id", "is_active"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    line_id: Mapped[str] = mapped_column(String(36), ForeignKey("lines.id"), nullable=False, index=True)
    camera_id: Mapped[str] = mapped_column(String(36), ForeignKey("cameras.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    polygon_json: Mapped[list] = mapped_column(JSON, nullable=False)
    is_priority_safety: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ZoneSchedule(Base):
    __tablename__ = "zone_schedules"
    __table_args__ = (CheckConstraint("mode IN ('ALERT_ON','RECORD_ONLY')", name="chk_sched_mode"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    zone_id: Mapped[str] = mapped_column(String(36), ForeignKey("zones.id"), nullable=False, index=True)
    day_of_week: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 0=Mon .. 6=Sun
    start_time: Mapped[str] = mapped_column(String(5), nullable=False)  # "07:00"
    end_time: Mapped[str] = mapped_column(String(5), nullable=False)  # "19:00"
    mode: Mapped[str] = mapped_column(String(16), default="ALERT_ON", nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ZoneRule(Base):
    __tablename__ = "zone_rules"
    __table_args__ = (
        CheckConstraint("rule_type IN ('KEEP_IN','KEEP_OUT','ABSENCE_WATCH')", name="chk_rule_type"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    zone_id: Mapped[str] = mapped_column(String(36), ForeignKey("zones.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), default="기본 규칙", nullable=False)
    rule_type: Mapped[str] = mapped_column(String(24), nullable=False)
    target_classes_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    safety_margin_cm: Mapped[float] = mapped_column(Float, default=50.0, nullable=False)
    boundary_tolerance_cm: Mapped[float] = mapped_column(Float, default=10.0, nullable=False)
    check_interval_sec: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    # 일반 구역에서 첫 감지 후 알릴 때까지의 시간. 중요 구역은 PRIORITY_CONFIRM_COUNT를 쓴다
    violation_alert_sec: Mapped[int] = mapped_column(Integer, default=60, server_default="60", nullable=False)  # 이탈·걸침
    sustained_alert_sec: Mapped[int] = mapped_column(Integer, default=1800, nullable=False)  # 지정석이 빔·수량 부족
    cooldown_sec: Mapped[int] = mapped_column(Integer, default=600, nullable=False)
    allow_auto_resolve: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    consecutive_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # 지정석에 다른 종류의 물건이 있는지 본다 (C4)
    check_other_items: Mapped[bool] = mapped_column(Boolean, default=True, server_default=false(), nullable=False)
    is_legal_reference: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class RuleAlertStreak(Base):
    """규칙별 연속 관측 기록. 횟수를 채워야 이벤트를 연다 (통합 명세 A1·A4)."""

    __tablename__ = "rule_alert_streaks"

    rule_id: Mapped[str] = mapped_column(String(36), ForeignKey("zone_rules.id"), primary_key=True)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    counts_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)  # 상태 -> 연속 횟수
    first_seen_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_inspection_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    last_seen_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PlannedUse(Base):
    """미리 입력한 '사용 중'(IN_USE) 또는 '고장 수리 중'(UNDER_REPAIR) (A5). 이 시간에는 일반 구역의 알림을 내지 않고 점검 기록만 남긴다."""

    __tablename__ = "planned_uses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    zone_id: Mapped[str] = mapped_column(String(36), ForeignKey("zones.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), default="IN_USE", server_default="IN_USE", nullable=False)
    target: Mapped[str] = mapped_column(String(120), nullable=False)
    # 중요 구역은 결재를 받아야 하고, 이때 대신 둔 물건이 꼭 있다. 비어 있으면 결재를 거치지 않은 것이다
    substitute: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    starts_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ObjectProfile(Base):
    __tablename__ = "object_profiles"
    __table_args__ = (
        CheckConstraint("importance IN ('LOW','NORMAL','HIGH')", name="chk_obj_importance"),
        CheckConstraint("registration_mode IN ('MANUAL','SEGMENTED','CUSTOM')", name="chk_obj_reg_mode"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    zone_id: Mapped[str] = mapped_column(String(36), ForeignKey("zones.id"), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    model_class_name: Mapped[str] = mapped_column(String(64), nullable=False)
    importance: Mapped[str] = mapped_column(String(16), default="NORMAL", nullable=False)
    expected_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 있어야 하는 최소 수량
    max_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 비우면 상한 없음
    is_hazardous: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    safety_margin_cm: Mapped[float | None] = mapped_column(Float, nullable=True)  # 비우면 규칙의 값. 둘 중 큰 값을 쓴다 (B5)
    allowed_absence_sec: Mapped[int | None] = mapped_column(Integer, nullable=True)
    check_interval_sec: Mapped[int | None] = mapped_column(Integer, nullable=True)
    geometry_json: Mapped[dict | list] = mapped_column(JSON, default=dict, nullable=False)
    seg_mask_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    looks_json: Mapped[list | None] = mapped_column(JSON, nullable=True)  # 등록한 모습의 사진 번호 목록 (B10)
    registration_mode: Mapped[str] = mapped_column(String(20), default="MANUAL", nullable=False)
    memo: Mapped[str] = mapped_column(Text, default="", nullable=False)
    memo_updated_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Assignment(Base):
    __tablename__ = "assignments"
    __table_args__ = (
        UniqueConstraint("target_type", "target_id", "user_id", name="uq_assignment_target_user"),
        CheckConstraint("target_type IN ('ZONE','OBJECT')", name="chk_assign_target_type"),
        CheckConstraint("assignment_role IN ('PRIMARY','BACKUP','CC')", name="chk_assign_role"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(16), nullable=False)
    target_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    assignment_role: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


# ---------------------------------------------------------------------------
# 3. 점검 · 탐지 · 이벤트 · 알림 · 헬스 · 교육
# ---------------------------------------------------------------------------
class Inspection(Base):
    __tablename__ = "inspections"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_insp_idempotency"),
        Index("ix_insp_site_captured", "site_id", "captured_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    camera_id: Mapped[str] = mapped_column(String(36), ForeignKey("cameras.id"), nullable=False, index=True)
    zone_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("zones.id"), nullable=True, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    captured_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    source_resolution: Mapped[str] = mapped_column(String(32), default="640x360", nullable=False)
    observation_status: Mapped[str] = mapped_column(String(24), default="DETECTED", nullable=False)
    inspection_verdict: Mapped[str] = mapped_column(String(32), default="NORMAL", nullable=False)
    recheck_attempted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    recheck_result: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_available: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    calibration_missing: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    model_id: Mapped[str] = mapped_column(String(64), default="mock-detector", nullable=False)
    model_version: Mapped[str] = mapped_column(String(32), default="1.0.0", nullable=False)
    looks_key: Mapped[str] = mapped_column(String(16), default="", server_default="", nullable=False)  # 이때 쓴 등록한 모습들. 바뀌면 지난 탐지 결과를 다시 쓰지 않는다
    weights_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    conf_threshold: Mapped[float] = mapped_column(Float, default=0.40, nullable=False)
    raw_asset_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("evidence_assets.id"), nullable=True)
    overlay_asset_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("evidence_assets.id"), nullable=True)
    recheck_asset_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("evidence_assets.id"), nullable=True)
    # 변화 감지 게이트: DETECTOR(실제 추론) | REUSED(추론 생략) | SHADOW_MATCH | SHADOW_MISMATCH
    detection_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    detection_ref_inspection_id: Mapped[str | None] = mapped_column(String(36), nullable=True)  # 외래 키 없음(0005 참고)
    change_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    raw_detections_json: Mapped[list | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # 구역 id -> 그 구역의 판정. inspection_verdict는 이 가운데 가장 심한 것이다
    zone_verdicts_json: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # ",ABSENCE_CANDIDATE:fire_extinguisher,:fire_extinguisher,". 물건마다의 판정과 이 사진에서 본 물건. 비어 있으면(NULL) 적기 전의 기록이다
    object_verdicts: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Detection(Base):
    __tablename__ = "detections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    inspection_id: Mapped[str] = mapped_column(String(36), ForeignKey("inspections.id"), nullable=False, index=True)
    object_profile_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("object_profiles.id"), nullable=True)
    class_name: Mapped[str] = mapped_column(String(64), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    bbox_json: Mapped[list] = mapped_column(JSON, nullable=False)
    footpoint_px_json: Mapped[list] = mapped_column(JSON, nullable=False)
    footpoint_cm_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    margin_distance_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    outside_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    quality_features_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_rechecked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("alert_level IN ('CAUTION','NEEDS_REVIEW','PRIORITY')", name="chk_event_alert_level"),
        CheckConstraint(
            "absence_subtype IS NULL OR absence_subtype IN ('FULL_ABSENCE','LOW_QUANTITY')",
            name="chk_event_absence_subtype",
        ),
        Index("ix_events_site_status_opened", "site_id", "action_status", "opened_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    zone_id: Mapped[str] = mapped_column(String(36), ForeignKey("zones.id"), nullable=False, index=True)
    object_profile_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("object_profiles.id"), nullable=True)
    rule_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("zone_rules.id"), nullable=True)
    inspection_id: Mapped[str] = mapped_column(String(36), ForeignKey("inspections.id"), nullable=False)
    pending_approval_request_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    alert_level: Mapped[str] = mapped_column(String(20), nullable=False)
    inspection_verdict: Mapped[str] = mapped_column(String(32), nullable=False)
    absence_subtype: Mapped[str | None] = mapped_column(String(24), nullable=True)
    object_classes: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)  # ",hand_cart,person,"
    action_status: Mapped[str] = mapped_column(String(32), default="ALERT_OPEN", nullable=False)
    human_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    valid_until: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_provisional_alert: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_legal_reference: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    calibration_missing: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    detected_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expected_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    occurrence_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    cooldown_until: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    remind_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    last_notified_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    escalated_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    previous_event_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("events.id"), nullable=True)
    opened_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    acknowledged_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class EventStateHistory(Base):
    __tablename__ = "event_state_history"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    event_id: Mapped[str] = mapped_column(String(36), ForeignKey("events.id"), nullable=False, index=True)
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    changed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class EventAction(Base):
    __tablename__ = "actions"
    __table_args__ = (
        CheckConstraint(
            "action_type IN ('ACK','REASON','MITIGATE','EXTEND_TTL','POST_ACTION','CLOSE_REQUEST','FP_REQUEST')",
            name="chk_action_type",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    event_id: Mapped[str] = mapped_column(String(36), ForeignKey("events.id"), nullable=False, index=True)
    actor_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    action_type: Mapped[str] = mapped_column(String(24), nullable=False)
    content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    evidence_asset_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("evidence_assets.id"), nullable=True)
    approval_request_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class NotificationPolicy(Base):
    __tablename__ = "notification_policies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    zone_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("zones.id"), nullable=True)
    alert_level: Mapped[str] = mapped_column(String(20), nullable=False)
    channels_json: Mapped[list] = mapped_column(JSON, default=lambda: ["SSE"], nullable=False)
    remind_interval_sec: Mapped[int] = mapped_column(Integer, default=1800, nullable=False)
    escalate_after_sec: Mapped[int] = mapped_column(Integer, default=7200, nullable=False)
    escalation_target_role: Mapped[str] = mapped_column(String(32), default="SAFETY_OFFICER", nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class NotificationDelivery(Base):
    __tablename__ = "notification_deliveries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    event_id: Mapped[str] = mapped_column(String(36), ForeignKey("events.id"), nullable=False, index=True)
    recipient_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    channel: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class DeviceHealth(Base):
    __tablename__ = "device_health"
    __table_args__ = (Index("ix_health_cam_rec", "camera_id", "recorded_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    camera_id: Mapped[str] = mapped_column(String(36), ForeignKey("cameras.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)  # ONLINE / DEGRADED / OFFLINE
    last_success_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    clock_skew_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class TrainingRecord(Base):
    __tablename__ = "training_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    related_event_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("events.id"), nullable=True)
    target_group: Mapped[str] = mapped_column(String(120), nullable=False)
    trained_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    attendees_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    acknowledged_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


# ---------------------------------------------------------------------------
# 4. 공통 전자결재(F-15) · 보고서 · 맞춤 데이터셋 · LLM 초안
# ---------------------------------------------------------------------------
class ApprovalTemplate(Base):
    __tablename__ = "approval_templates"
    __table_args__ = (
        CheckConstraint("policy_mode IN ('MANDATORY','NOTIFY_ONLY','EXEMPT')", name="chk_tmpl_policy_mode"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    doc_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    zone_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("zones.id"), nullable=True)
    importance_filter: Mapped[str | None] = mapped_column(String(16), nullable=True)
    policy_mode: Mapped[str] = mapped_column(String(20), default="MANDATORY", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ApprovalTemplateStep(Base):
    __tablename__ = "approval_template_steps"
    __table_args__ = (
        CheckConstraint(
            "step_type IN ('REVIEW','AGREE','DELEGATED_FINAL','FINAL_APPROVE','CC')",
            name="chk_tmpl_step_type",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    template_id: Mapped[str] = mapped_column(String(36), ForeignKey("approval_templates.id", ondelete="CASCADE"), nullable=False, index=True)
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    step_type: Mapped[str] = mapped_column(String(24), nullable=False)
    assignee_type: Mapped[str] = mapped_column(String(16), default="ROLE", nullable=False)
    assignee_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    delegated_condition_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    due_hours: Mapped[int] = mapped_column(Integer, default=24, nullable=False)
    remind_hours: Mapped[int] = mapped_column(Integer, default=12, nullable=False)
    escalate_to_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('DRAFT','PENDING','APPROVED','REJECTED','WITHDRAWN')",
            name="chk_appr_req_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    doc_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(40), nullable=False)
    target_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    target_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    draft_name_norm: Mapped[str | None] = mapped_column(String(160), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    requester_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), default="DRAFT", nullable=False, index=True)
    previous_request_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("approval_requests.id"), nullable=True)
    revision_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    draft_payload_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    before_payload_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    submitted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ApprovalStep(Base):
    __tablename__ = "approval_steps"
    __table_args__ = (
        CheckConstraint(
            "status IN ('WAITING','PENDING','APPROVED','REJECTED','SKIPPED_BY_DELEGATED','ESCALATED','NOTIFIED')",
            name="chk_appr_step_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    request_id: Mapped[str] = mapped_column(String(36), ForeignKey("approval_requests.id", ondelete="CASCADE"), nullable=False, index=True)
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    step_type: Mapped[str] = mapped_column(String(24), nullable=False)
    assigned_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    acted_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    delegated_from_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    delegated_condition_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    escalate_to_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(28), default="WAITING", nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    due_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reminded_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    escalated_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ApprovalDelegation(Base):
    __tablename__ = "approval_delegations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    delegator_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    delegate_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    doc_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    valid_from: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_to: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ApprovalSnapshot(Base):
    __tablename__ = "approval_snapshots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    request_id: Mapped[str] = mapped_column(String(36), ForeignKey("approval_requests.id"), unique=True, nullable=False)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    snapshot_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    pdf_asset_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("evidence_assets.id"), nullable=True)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint("granularity IN ('DAILY','WEEKLY','MONTHLY','YEARLY')", name="chk_report_granularity"),
        CheckConstraint("data_type IN ('INTERNAL_5S','LEGAL_REF')", name="chk_report_data_type"),
        CheckConstraint("status IN ('DRAFT','PENDING_APPROVAL','APPROVED')", name="chk_report_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    granularity: Mapped[str] = mapped_column(String(16), nullable=False)
    period_start: Mapped[dt.date] = mapped_column(Date, nullable=False)
    period_end: Mapped[dt.date] = mapped_column(Date, nullable=False)
    data_type: Mapped[str] = mapped_column(String(20), default="INTERNAL_5S", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="DRAFT", nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    summary_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    cited_asset_ids_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    approval_request_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("approval_requests.id"), nullable=True)
    snapshot_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("approval_snapshots.id"), nullable=True)
    pdf_asset_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("evidence_assets.id"), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class CustomDataset(Base):
    __tablename__ = "custom_datasets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    object_profile_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("object_profiles.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    version: Mapped[str] = mapped_column(String(32), default="v1", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class CustomDatasetSample(Base):
    __tablename__ = "custom_dataset_samples"
    __table_args__ = (
        CheckConstraint("split IN ('train','val','test')", name="chk_ds_sample_split"),
        CheckConstraint("NOT (is_synthetic AND split = 'test')", name="chk_no_synthetic_in_test"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    dataset_id: Mapped[str] = mapped_column(String(36), ForeignKey("custom_datasets.id", ondelete="CASCADE"), nullable=False, index=True)
    split: Mapped[str] = mapped_column(String(10), nullable=False)
    asset_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("evidence_assets.id"), nullable=True)
    annotation_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class RevokedToken(Base):
    __tablename__ = "revoked_tokens"
    __table_args__ = (
        CheckConstraint("token_type IN ('access','refresh')", name="chk_revoked_token_type"),
    )

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    token_type: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(String(32), default="LOGOUT", nullable=False)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    revoked_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LLMDraft(Base):
    __tablename__ = "llm_drafts"
    __table_args__ = (CheckConstraint("draft_type IN ('QUERY_PLAN','CONFIG_CHANGE')", name="chk_llm_draft_type"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    requested_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    draft_type: Mapped[str] = mapped_column(String(20), nullable=False)
    prompt_text: Mapped[str] = mapped_column(Text, nullable=False)
    proposed_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    validation_result_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    approval_request_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("approval_requests.id"), nullable=True)
    applied_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class GlossaryTerm(Base):
    """현장 용어와 뜻 (통합 명세 5.9)."""

    __tablename__ = "glossary_terms"
    __table_args__ = (UniqueConstraint("site_id", "term_key", name="uq_glossary_term"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    term: Mapped[str] = mapped_column(String(60), nullable=False)
    term_key: Mapped[str] = mapped_column(String(60), nullable=False)  # 띄어쓰기와 대소문자를 없앤 말
    meaning: Mapped[str] = mapped_column(String(300), nullable=False)
    embedding_json: Mapped[list] = mapped_column(JSON, nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(120), nullable=False)
    embedding_tag: Mapped[str | None] = mapped_column(String(160))
    created_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class GlossaryGap(Base):
    """질문에 나왔지만 사전에 없던 말."""

    __tablename__ = "glossary_gaps"
    __table_args__ = (
        UniqueConstraint("site_id", "term_key", name="uq_glossary_gap"),
        CheckConstraint("status IN ('OPEN','ADDED','DISMISSED')", name="chk_glossary_gap_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    site_id: Mapped[str] = mapped_column(String(36), ForeignKey("sites.id"), nullable=False, index=True)
    term: Mapped[str] = mapped_column(String(60), nullable=False)
    term_key: Mapped[str] = mapped_column(String(60), nullable=False)
    question: Mapped[str] = mapped_column(String(500), default="", nullable=False)  # 가장 최근에 나온 질문
    status: Mapped[str] = mapped_column(String(12), default="OPEN", nullable=False)
    asked_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_asked_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
