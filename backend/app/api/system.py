"""시스템 런타임 모드 조회 및 운영(production) 최초 1회 관리자 부트스트랩 API."""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import hash_password
from app.models import ApprovalTemplate, ApprovalTemplateStep, Site, User, UserRole
from app.services.approval_service import write_audit
from app.services.seed import DEFAULT_TEMPLATES, add_default_policies

router = APIRouter()


@router.get("/system/mode")
def get_system_mode() -> dict[str, Any]:
    """공개 런타임 메타데이터 (비밀정보 미포함) — 프론트엔드가 Demo/Production UI를 분기."""
    settings = get_settings()
    demo_enabled = settings.is_demo_mode and settings.enable_demo_endpoints
    return {
        "mode": "production" if settings.is_production else "demo",
        "demo_features_enabled": demo_enabled,
        "detector_backend": settings.detector_backend,
        "segmenter_backend": settings.segmenter_backend,
        "llm_backend": settings.llm_backend,
        "storage_backend": settings.storage_backend,
        "is_mock_ai": settings.is_mock_ai,
    }


class BootstrapAdminBody(BaseModel):
    site_name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=255)
    name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=12, max_length=128)


@router.post("/system/bootstrap-admin", status_code=201)
def bootstrap_admin(
    body: BootstrapAdminBody,
    x_bootstrap_token: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """운영 최초 기동 시 1회에 한해 사업장·최고 관리자·Q34 기본 결재 템플릿 초기화."""
    settings = get_settings()
    if not settings.bootstrap_admin_token or not x_bootstrap_token or not hmac.compare_digest(
        x_bootstrap_token, settings.bootstrap_admin_token
    ):
        raise HTTPException(status_code=401, detail="유효하지 않은 Bootstrap 토큰입니다.")

    existing_user = db.scalar(select(User).limit(1))
    if existing_user is not None:
        raise HTTPException(status_code=409, detail="이미 초기화된 시스템입니다 (최초 1회만 허용).")

    site = Site(
        name=body.site_name.strip(),
        timezone=settings.timezone,
        annual_report_basis="CALENDAR_YEAR",
        settings_json={"mode": "production"},
    )
    db.add(site)
    db.flush()

    user = User(
        site_id=site.id,
        email=body.email.strip().lower(),
        password_hash=hash_password(body.password),
        name=body.name.strip(),
    )
    db.add(user)
    db.flush()
    db.add(UserRole(user_id=user.id, role_code="SITE_ADMIN"))

    add_default_policies(db, site.id)

    # 운영 기본 Q34 결재 템플릿 11종 적재 (데모 계정/이벤트는 생성하지 않음)
    for doc_type, tname, steps in DEFAULT_TEMPLATES:
        tmpl = ApprovalTemplate(site_id=site.id, doc_type=doc_type, name=tname, policy_mode="MANDATORY")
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

    write_audit(
        db,
        site_id=site.id,
        actor_user_id=user.id,
        action="SYSTEM_BOOTSTRAP_ADMIN",
        resource_type="SITE",
        resource_id=site.id,
        after_json={"email": user.email, "mode": settings.app_mode},
    )
    db.commit()
    return {"site_id": site.id, "user_id": user.id, "email": user.email, "role": "SITE_ADMIN"}
