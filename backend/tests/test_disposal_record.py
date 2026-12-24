"""지운 사진의 파일 이름과 파기 담당자 (B3, 표준 개인정보 보호지침 제42조제2항)."""

from __future__ import annotations

from sqlalchemy import select

from app.models import AuditLog, EvidenceAsset, Site, User, UserRole
from app.services import record_retention
from app.services.inspection_service import run_retention_sweep, save_asset
from app.services.sites import create_site
from tests.conftest import get_demo_user_headers
from tests.test_alert_confirm import Rig, db  # noqa: F401
from tests.test_gap_plan import aged_alert, days_ago

URL = "/api/v1/sites/disposal-manager"


def _users(db, role):  # noqa: F811
    return list(db.scalars(select(User).join(UserRole, UserRole.user_id == User.id).where(UserRole.role_code == role)))


def _logs(db):  # noqa: F811
    return list(db.scalars(select(AuditLog).where(AuditLog.action == "RETENTION_RUN").order_by(AuditLog.created_at)))


def _old_photos(db, site_id, n):  # noqa: F811
    keys = []
    for i in range(n):
        asset = save_asset(db, site_id=site_id, kind="RAW", data=f"photo{i}".encode(), ext="jpg", mime_type="image/jpeg")
        asset.expires_at = days_ago(1)
        keys.append(asset.storage_key)
    db.flush()
    return keys


def test_deleted_file_names_and_manager_are_logged(demo_client, db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(record_retention, "FILES_PER_LOG", 2)
    (admin,) = _users(db, "SITE_ADMIN")
    headers = get_demo_user_headers(demo_client, admin.email)
    assert demo_client.put(URL, headers=headers, json={"user_id": admin.id}).status_code == 200
    assert demo_client.get("/api/v1/sites", headers=headers).json()[0]["disposal_manager_id"] == admin.id
    db.expire_all()
    before = len(_logs(db))
    keys = _old_photos(db, admin.site_id, 3)
    run_retention_sweep(db, site_id=admin.site_id)
    db.flush()
    logs = [log.after_json for log in _logs(db)[before:]]
    assert sorted(f for log in logs for f in log["files"]) == sorted(keys)
    assert sorted(len(log["files"]) for log in logs) == [1, 2]  # 많으면 나눠 적는다
    assert all(log["disposal_manager_id"] == admin.id and log["automatic"] is True for log in logs)
    assert sum(log.get("deleted_count", 0) for log in logs) == 3

    # 정지되면 담당자로 적지 않는다
    admin.is_active = False
    _old_photos(db, admin.site_id, 1)
    run_retention_sweep(db, site_id=admin.site_id)
    db.flush()
    assert [log.after_json["disposal_manager_id"] for log in _logs(db)].count(None) == 1


def test_original_replaced_by_blurred_copy_is_logged(db, monkeypatch):  # noqa: F811
    event, raw = aged_alert(Rig(db), db, 40)
    original = raw.storage_key
    monkeypatch.setattr("app.services.inspection_service.blurred_event_photo", lambda *_: b"blurred")
    run_retention_sweep(db, site_id=event.site_id)
    db.flush()
    assert original in _logs(db)[-1].after_json["files"] and db.get(EvidenceAsset, raw.id).deleted_at is None


def test_only_an_active_admin_of_the_site_can_be_manager(demo_client, db):  # noqa: F811
    (admin,), manager = _users(db, "SITE_ADMIN"), _users(db, "FIELD_MANAGER")[0]
    site, other = create_site(db, name="다른 곳", admin_email="other@local", admin_name="관리자", admin_password="long-password-1")
    db.commit()
    assert db.get(Site, site.id).settings_json["disposal_manager_id"] == other.id  # 첫 관리자가 처음 담당자다
    headers = get_demo_user_headers(demo_client, admin.email)
    for user_id in (manager.id, other.id, "nobody"):
        assert demo_client.put(URL, headers=headers, json={"user_id": user_id}).status_code == 422
    assert demo_client.put(URL, headers=get_demo_user_headers(demo_client, manager.email), json={"user_id": admin.id}).status_code == 403
