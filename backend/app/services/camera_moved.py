"""카메라가 기준 사진을 찍은 때와 다른 곳을 보고 있으면 관리자에게 알린다 (통합 명세 A15, 5.12절).

구역의 점과 바닥 거리 보정은 사진 위의 자리로 저장한다. 카메라가 움직이면 엉뚱한 바닥을 판정하므로 다시 맞춰야 한다.
기준 사진과 점검 사진의 특징점(SIFT)을 짝짓고 RANSAC으로 화면이 얼마나 옮겨 갔는지 구한다.
사람이나 차가 잠깐 가린 것을 움직임으로 보지 않도록, 같은 상태가 이어질 때만 알린다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - cheol zonecheck/judge/aligned.py 163~184행 (커밋 dd4f949): 특징점과 RANSAC으로 기준 사진에 맞추기. 맞추는 데 쓰지 않고 움직였는지만 본다.

from __future__ import annotations

import datetime as dt
import io
import logging
from functools import lru_cache

import numpy as np
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import ensure_utc
from app.models import Camera, Inspection, User, UserRole
from app.services.adapters import send_notification
from app.services.approval_service import write_audit
from app.services.change_gate import is_usable_photo
from app.services.pubsub import broker
from app.services.registered_look import LookUnavailable, _cv2, _extract

log = logging.getLogger(__name__)

MOVED_RATIO = 0.01  # 화면 가로의 1% 넘게 옮겨 가면 움직인 것으로 본다. 바닥에서 대개 몇 cm다
_WIDTH = 640
_FEATURES = 1500
_MIN_MATCHES = 15


@lru_cache(maxsize=32)  # 기준 사진은 계속 다시 쓴다
def _features(photo: bytes) -> tuple[np.ndarray, np.ndarray | None, tuple[int, int]]:
    img = Image.open(io.BytesIO(photo)).convert("L")
    size = (_WIDTH, max(1, round(img.height * _WIDTH / img.width)))
    return *_extract(np.asarray(img.resize(size, Image.Resampling.BOX)), None, _FEATURES), size


def shift_ratio(reference: bytes, current: bytes) -> float | None:
    """화면의 네 귀퉁이가 평균 얼마나 옮겨 갔는가(가로 길이에 대한 비율). 두 사진에 맞는 곳이 없으면 None."""
    cv2 = _cv2()
    (a, da, size), (b, db_, other) = _features(reference), _features(current)
    if size != other or da is None or db_ is None or min(len(a), len(b)) < _MIN_MATCHES:
        return None
    pairs = [p for p in cv2.BFMatcher(cv2.NORM_L2).knnMatch(da, db_, k=2) if len(p) == 2]
    good = [m for m, n in pairs if m.distance < 0.75 * n.distance]
    if len(good) < _MIN_MATCHES:
        return None
    cv2.setRNGSeed(0)
    move, kept = cv2.estimateAffinePartial2D(a[[m.queryIdx for m in good]], b[[m.trainIdx for m in good]], method=cv2.RANSAC, ransacReprojThreshold=2.0)
    if move is None or int(kept.sum()) < _MIN_MATCHES:
        return None
    w, h = size
    corners = np.array([[0, 0], [w, 0], [w, h], [0, h]], dtype=np.float64)
    return float(np.linalg.norm(corners @ move[:, :2].T + move[:, 2] - corners, axis=1).mean() / w)


def has_moved(reference: bytes, current: bytes) -> bool | None:
    """움직였으면 True. 어둡거나 가려져 알 수 없으면 None. 맞는 곳이 전혀 없으면 다른 곳을 보는 것이므로 True."""
    if not (is_usable_photo(reference) and is_usable_photo(current)):
        return None
    shift = shift_ratio(reference, current)
    return shift is None or shift > MOVED_RATIO


def watch_camera(db: Session, camera: Camera, reference: bytes | None, photo: bytes, captured_at: dt.datetime) -> None:
    """점검 사진 한 장을 보고, 움직인 상태가 camera_moved_alert_sec만큼 이어졌으면 한 번 알린다."""
    limit = get_settings().camera_moved_alert_sec
    if reference is None or limit <= 0:
        return
    if db.scalar(select(Inspection.id).where(Inspection.camera_id == camera.id, Inspection.captured_at > captured_at).limit(1)):
        return  # 늦게 도착한 사진
    try:
        moved = has_moved(reference, photo)
    except LookUnavailable as exc:
        log.warning("%s", exc)
        return
    except Exception as exc:  # 점검은 멈추지 않는다
        log.warning("카메라가 움직였는지 보지 못했습니다: %s", exc)
        return
    if moved is None:
        return
    if not moved:
        if camera.moved_notified_at:
            broker.publish(camera.site_id, "camera.health", {"camera_id": camera.id, "status": "IN_PLACE"})
        camera.moved_since = camera.moved_notified_at = None
        return
    if camera.moved_since is None:
        camera.moved_since = captured_at
    elif camera.moved_notified_at is None and (captured_at - ensure_utc(camera.moved_since)).total_seconds() >= limit:
        camera.moved_notified_at = captured_at
        _tell_managers(db, camera)


def _tell_managers(db: Session, camera: Camera) -> None:
    emails = list(
        db.scalars(
            select(User.email).join(UserRole, UserRole.user_id == User.id)
            .where(User.site_id == camera.site_id, User.is_active.is_(True), UserRole.role_code.in_(("SITE_ADMIN", "FIELD_MANAGER"))).distinct()
        )
    )
    title = f"[확인 필요] {camera.name} 카메라가 움직인 것 같습니다"
    body = "화면이 기준 사진과 다른 곳을 보고 있어 구역 판정이 틀릴 수 있습니다.\n카메라를 원래대로 돌리거나, 기준 사진과 바닥 거리 보정, 구역의 점을 다시 정하세요."
    sent = {channel: send_notification(channel, title, body, to=emails)[0] for channel in ("SMTP", "SLACK")}
    write_audit(db, site_id=camera.site_id, actor_user_id=None, action="CAMERA_MOVED", resource_type="CAMERA", resource_id=camera.id, after_json={"recipients": len(emails), "sent": sent})
    broker.publish(camera.site_id, "camera.health", {"camera_id": camera.id, "status": "MOVED"})
