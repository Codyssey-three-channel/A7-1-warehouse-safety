"""FastAPI 인증 · RBAC · site_id 격리 의존성."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/api/deps.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import decode_token, is_token_revoked
from app.models import Assignment, User, UserRole


@dataclass
class AuthContext:
    user: User
    site_id: str
    roles: list[str]

    def has_any(self, *allowed: str) -> bool:
        return any(r in self.roles for r in allowed)


def _extract_token(authorization: str | None, access_token: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization.split(" ", 1)[1].strip()
    if access_token:
        return access_token.strip()
    return None


def get_current_user(
    authorization: str | None = Header(default=None),
    access_token: str | None = Query(default=None, alias="token"),
    db: Session = Depends(get_db),
) -> AuthContext:
    token = _extract_token(authorization, access_token)
    if not token:
        raise HTTPException(status_code=401, detail="인증 토큰이 필요합니다.")
    try:
        payload = decode_token(token)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="유효하지 않거나 만료된 토큰입니다.") from exc
    if payload.get("type") != "access":
        raise HTTPException(status_code=401, detail="Access 토큰이 필요합니다.")
    if is_token_revoked(db, payload.get("jti")):
        raise HTTPException(status_code=401, detail="로그아웃 또는 폐기된 토큰입니다.")
    user = db.scalar(select(User).where(User.id == payload.get("sub"), User.is_active.is_(True)))
    if not user:
        raise HTTPException(status_code=401, detail="비활성화되었거나 존재하지 않는 사용자입니다.")
    roles = [r.role_code for r in db.scalars(select(UserRole).where(UserRole.user_id == user.id)).all()]
    return AuthContext(user=user, site_id=user.site_id, roles=roles)


def require_roles(*allowed_roles: str) -> Callable[[AuthContext], AuthContext]:
    def _dep(ctx: AuthContext = Depends(get_current_user)) -> AuthContext:
        if not ctx.has_any(*allowed_roles):
            raise HTTPException(
                status_code=403,
                detail=f"권한이 없습니다. 필요 역할: {', '.join(allowed_roles)}",
            )
        return ctx

    return _dep


MANAGERS = ("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")


def covers_zone(db: Session, ctx: AuthContext, zone_id: str) -> bool:
    """관리자이거나 그 구역에 지정된 사람인가 (A13)."""
    return ctx.has_any(*MANAGERS) or db.scalar(
        select(Assignment.id).where(Assignment.target_type == "ZONE", Assignment.target_id == zone_id, Assignment.user_id == ctx.user.id)
    ) is not None


def can_handle_alerts(db: Session, ctx: AuthContext, zone_id: str) -> bool:
    """이 구역의 알림을 처리할 수 있는가 (C3). 지정된 사람이 없는 구역은 알림이 묻히지 않게 구역 담당자 누구나 처리한다."""
    if not ctx.has_any(*MANAGERS, "ZONE_ASSIGNEE"):
        return False
    return covers_zone(db, ctx, zone_id) or db.scalar(
        select(Assignment.id)
        .join(User, User.id == Assignment.user_id)
        .where(Assignment.target_type == "ZONE", Assignment.target_id == zone_id, User.is_active.is_(True))
        .limit(1)
    ) is None
