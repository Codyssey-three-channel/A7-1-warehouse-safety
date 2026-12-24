"""보안 유틸리티: 비밀번호 해싱(scrypt), JWT, 4-eyes, 마스킹."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/core/security.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import secrets
from typing import Any

import jwt

from app.core.config import get_settings

SENSITIVE_KEYS = {"password", "password_hash", "token", "secret", "api_key", "webhook", "authorization"}


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1, dklen=32)
    return f"scrypt${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt, expected_hex = stored_hash.split("$", 2)
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1, dklen=32)
    return hmac.compare_digest(dk.hex(), expected_hex)


def create_token(subject: str, site_id: str, roles: list[str], token_type: str = "access") -> str:
    settings = get_settings()
    now = dt.datetime.now(dt.timezone.utc)
    if token_type == "refresh":
        exp = now + dt.timedelta(days=settings.jwt_refresh_expire_days)
    else:
        exp = now + dt.timedelta(minutes=settings.jwt_access_expire_minutes)
    payload = {
        "jti": secrets.token_hex(16),
        "sub": subject,
        "site_id": site_id,
        "roles": roles,
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return jwt.encode(payload, settings.app_secret_key, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    return jwt.decode(token, settings.app_secret_key, algorithms=[settings.jwt_algorithm])


def is_token_revoked(db, jti: str | None) -> bool:
    if not jti:
        return False
    from sqlalchemy import select

    from app.models import RevokedToken

    return db.scalar(select(RevokedToken.jti).where(RevokedToken.jti == jti)) is not None


def revoke_token_payload(db, payload: dict[str, Any], *, reason: str = "LOGOUT") -> None:
    from sqlalchemy import select

    from app.models import RevokedToken

    jti = payload.get("jti")
    sub = payload.get("sub")
    site_id = payload.get("site_id")
    token_type = payload.get("type")
    if not (jti and sub and site_id and token_type in ("access", "refresh")):
        return
    if db.scalar(select(RevokedToken.jti).where(RevokedToken.jti == jti)):
        return
    exp_ts = payload.get("exp")
    expires_at = (
        dt.datetime.fromtimestamp(int(exp_ts), tz=dt.timezone.utc)
        if exp_ts
        else utcnow() + dt.timedelta(days=7)
    )
    db.add(
        RevokedToken(
            jti=str(jti),
            site_id=str(site_id),
            user_id=str(sub),
            token_type=str(token_type),
            reason=reason,
            expires_at=expires_at,
        )
    )


def mask_sensitive(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: ("<REDACTED>" if any(sk in k.lower() for sk in SENSITIVE_KEYS) else mask_sensitive(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [mask_sensitive(v) for v in obj]
    return obj


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def ensure_utc(ts: dt.datetime | None) -> dt.datetime | None:
    if ts is None:
        return None
    if ts.tzinfo is None:
        return ts.replace(tzinfo=dt.timezone.utc)
    return ts.astimezone(dt.timezone.utc)
