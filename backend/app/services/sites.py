"""사업장 만들기 (C3). 사업장, 첫 관리자, 알림 정책, 결재선을 함께 만든다."""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models import ApprovalTemplate, ApprovalTemplateStep, Site, User, UserRole
from app.services.seed import DEFAULT_TEMPLATES, add_default_policies


def create_site(db: Session, *, name: str, admin_email: str, admin_name: str, admin_password: str) -> tuple[Site, User]:
    settings, email = get_settings(), admin_email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):  # 로그인이 이메일만으로 사람을 찾는다
        raise HTTPException(status_code=409, detail="이미 등록된 이메일입니다. 한 계정은 사업장 한 곳에만 속합니다.")
    site = Site(name=name.strip(), timezone=settings.timezone, annual_report_basis="CALENDAR_YEAR", settings_json={"mode": settings.app_mode})
    db.add(site)
    db.flush()
    user = User(site_id=site.id, email=email, password_hash=hash_password(admin_password), name=admin_name.strip())
    db.add(user)
    db.flush()
    db.add(UserRole(user_id=user.id, role_code="SITE_ADMIN"))
    site.settings_json = {**site.settings_json, "disposal_manager_id": user.id}  # 관리 화면에서 바꿀 수 있다
    add_default_policies(db, site.id)
    for doc_type, template_name, steps in DEFAULT_TEMPLATES:
        template = ApprovalTemplate(site_id=site.id, doc_type=doc_type, name=template_name, policy_mode="MANDATORY")
        db.add(template)
        db.flush()
        for order, (step_type, role, due, remind, escalate_to) in enumerate(steps, start=1):
            db.add(ApprovalTemplateStep(
                template_id=template.id, step_order=order, step_type=step_type, assignee_type="ROLE", assignee_ref=role,
                due_hours=due, remind_hours=remind, escalate_to_ref=escalate_to,
            ))
    return site, user
