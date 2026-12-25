"""올린 영상에서 일정한 간격으로 사진을 뽑아 카메라 사진과 똑같이 점검한다 (통합 명세 A14, 5.13절, F-17).

영상 파일은 점검이 끝나면 바로 지운다. 뽑은 사진만 다른 점검 사진과 같은 기간 동안 남는다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - cho backend/app/routers/inspections.py 80~148행 (커밋 108dc32): 올린 영상에서 간격마다 사진을 뽑아 이어서 점검하고 한 장씩 저장하기. 코드는 새로 썼다.

from __future__ import annotations

import datetime as dt
import hashlib
import tempfile
import threading
from collections.abc import Iterator
from typing import Any, BinaryIO

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import ensure_utc, utcnow
from app.models import Camera, Inspection
from app.services.approval_service import write_audit
from app.services.camera_moved import has_moved
from app.services.inspection_service import camera_interval_sec, ingest_frame_and_evaluate, reference_photo
from app.services.registered_look import LookUnavailable, _cv2

_ONE_AT_A_TIME = threading.Lock()  # 영상 하나가 서버의 계산을 오래 쓴다


class _TooLarge(Exception):
    pass


def _copy(source: BinaryIO, target: Any, limit: int) -> str:
    """영상을 임시 파일로 옮기고 SHA-256을 돌려준다."""
    digest, size = hashlib.sha256(), 0
    while chunk := source.read(1 << 20):
        size += len(chunk)
        if size > limit:
            raise _TooLarge
        digest.update(chunk)
        target.write(chunk)
    target.flush()
    return digest.hexdigest()


def video_seconds(path: str) -> float:
    """영상의 길이(초). 읽을 수 없으면 0."""
    cv2 = _cv2()
    cap = cv2.VideoCapture(path)
    try:
        fps, frames = cap.get(cv2.CAP_PROP_FPS), cap.get(cv2.CAP_PROP_FRAME_COUNT)
        ok = cap.isOpened() and cap.grab()
        return frames / fps if ok and fps > 0 and frames > 0 else 0.0
    finally:
        cap.release()


def frames_every(path: str, interval_sec: int, limit: int) -> Iterator[tuple[int, bytes]]:
    """(영상의 초, JPEG 사진). 첫 화면부터 interval_sec마다 하나씩."""
    cv2 = _cv2()
    cap = cv2.VideoCapture(path)
    try:
        fps, index, taken = cap.get(cv2.CAP_PROP_FPS), 0, 0
        while taken < limit and cap.grab():
            if index >= round(taken * interval_sec * fps):
                ok, img = cap.retrieve()
                if ok:
                    yield taken * interval_sec, cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes()
                taken += 1
            index += 1
    finally:
        cap.release()


def inspect_video(
    db: Session, site_id: str, camera: Camera, source: BinaryIO, *, interval_sec: int, recorded_at: dt.datetime | None, actor_user_id: str
) -> dict[str, Any]:
    if not _ONE_AT_A_TIME.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="다른 영상을 점검하고 있습니다. 끝난 뒤에 다시 올려 주세요.")
    try:
        with tempfile.NamedTemporaryFile(suffix=".video") as tmp:  # 끝나면 지워진다
            return _inspect(db, site_id, camera, source, tmp, interval_sec, recorded_at, actor_user_id)
    except LookUnavailable as exc:
        raise HTTPException(status_code=503, detail="opencv가 설치되지 않아 영상을 읽을 수 없습니다.") from exc
    finally:
        _ONE_AT_A_TIME.release()


def _inspect(
    db: Session, site_id: str, camera: Camera, source: BinaryIO, tmp: Any, interval_sec: int, recorded_at: dt.datetime | None, actor_user_id: str
) -> dict[str, Any]:
    settings = get_settings()
    try:
        sha = _copy(source, tmp, settings.max_video_upload_mb * 1024 * 1024)
    except _TooLarge:
        raise HTTPException(status_code=413, detail=f"영상은 {settings.max_video_upload_mb}MB까지 올릴 수 있습니다.") from None
    seconds = video_seconds(tmp.name)
    if not seconds:
        raise HTTPException(status_code=422, detail="영상을 읽을 수 없습니다. MP4나 MOV 파일을 올려 주세요.")
    if seconds > settings.max_video_minutes * 60:
        raise HTTPException(status_code=422, detail=f"영상은 {settings.max_video_minutes}분까지 올릴 수 있습니다. 나눠서 올려 주세요.")
    step = interval_sec or camera_interval_sec(db, camera)
    if seconds / step > settings.max_video_frames:
        need = int(-(-seconds // settings.max_video_frames))
        raise HTTPException(status_code=422, detail=f"사진이 너무 많습니다. 간격을 {need}초 이상으로 정해 주세요.")

    now = utcnow()
    start = ensure_utc(recorded_at) if recorded_at else now - dt.timedelta(seconds=seconds)
    if start + dt.timedelta(seconds=seconds) > now + dt.timedelta(seconds=settings.clock_skew_warn_sec):
        raise HTTPException(status_code=422, detail="찍은 시각이 지금보다 뒤입니다.")
    # 이미 더 나중 사진을 점검했으면 그보다 앞선 사진은 기록만 하고 알리지 않는다
    newest = ensure_utc(db.scalar(select(func.max(Inspection.captured_at)).where(Inspection.camera_id == camera.id, Inspection.is_available.is_(True))))
    reference = reference_photo(db, camera)

    frames: list[dict[str, Any]] = []
    other_view = None
    for sec, photo in frames_every(tmp.name, step, settings.max_video_frames):
        if not frames and reference:
            other_view = has_moved(reference, photo)
        at = start + dt.timedelta(seconds=sec)
        res = ingest_frame_and_evaluate(
            db, site_id=site_id, camera=camera, image_bytes=photo, captured_at=at,
            idempotency_key=f"video:{camera.id}:{sha[:16]}:{int(at.timestamp())}", source_resolution="video", uploaded=True, interval_sec=step,
        )
        db.commit()  # 한 장씩 끝낸다. 도중에 멈춰도 앞의 결과는 남는다
        insp = db.get(Inspection, res["inspection_id"])
        frames.append(
            {
                "sec": sec,
                "inspection_id": insp.id,
                "verdict": insp.inspection_verdict,
                "overlay_asset_id": insp.overlay_asset_id,
                "event_ids": res["events_created"],
                "duplicate": res["duplicate"],
                "record_only": bool(newest and at <= newest),
            }
        )
    if not frames:
        raise HTTPException(status_code=422, detail="영상에서 사진을 뽑지 못했습니다. MP4나 MOV 파일을 올려 주세요.")
    events = sorted({e for f in frames for e in f["event_ids"]})
    write_audit(
        db, site_id=site_id, actor_user_id=actor_user_id, action="VIDEO_INSPECTED", resource_type="CAMERA", resource_id=camera.id,
        after_json={"sha256": sha, "seconds": round(seconds, 1), "interval_sec": step, "frames": len(frames), "events": len(events)},
    )
    db.commit()
    return {"seconds": round(seconds, 1), "interval_sec": step, "started_at": start.isoformat(), "other_view": bool(other_view), "frames": frames, "event_ids": events}
