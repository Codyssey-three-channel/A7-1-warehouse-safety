"""비동기 워커 엔트리포인트 (Docker Compose `worker-default` / `worker-cv` 대응).

Celery/Redis 미연결 개발 환경에서는 주기적인 보존 정리 및 미결 결재 에스컬레이션 루프를 실행하며,
운영 환경(REDIS_URL 설정 시)에서는 큐 상태를 점검하고 안전한 스케줄러 데몬으로 동작합니다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/workers/worker_entry.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import argparse
import signal
import sys
import time

from sqlalchemy import select

from app.core import database as db_mod
from app.core.config import get_settings
from app.core.security import utcnow
from app.models import Camera, EvidenceAsset, Inspection, Site
from app.services.adapters import get_detector_adapter, get_storage_adapter
from app.services.approval_service import escalate_overdue_steps
from app.services.inspection_service import _classify_observation, expire_in_use_holds, run_retention_sweep
from app.services.record_retention import purge_old_records
from app.services.reminders import run_reminders, send_daily_digest
from app.services.unseen import check_unseen

_RUNNING = True


def _stop(_sig, _frame) -> None:
    global _RUNNING
    _RUNNING = False


def run_once(queue: str) -> dict[str, int]:
    """단발성 점검(테스트·cron·운영 점검용)."""
    totals = {"escalated": 0, "retention_deleted": 0, "records_deleted": 0, "expired_holds": 0, "rechecked": 0, "reminded": 0, "event_escalated": 0, "digest": 0, "unseen": 0}
    with db_mod.SessionLocal() as db:
        for site in db.scalars(select(Site)).all():
            if queue == "default":
                totals["escalated"] += escalate_overdue_steps(db, site.id)
                totals["expired_holds"] += expire_in_use_holds(db, site.id)
                for key, n in run_reminders(db, site.id).items():
                    totals[key] += n
                totals["digest"] += send_daily_digest(db, site.id)
                if get_settings().is_production:  # 데모 카메라는 계속 찍지 않으므로 끊김으로 보지 않는다
                    for cam in db.scalars(select(Camera).where(Camera.site_id == site.id, Camera.is_active.is_(True))).all():
                        totals["unseen"] += len(check_unseen(db, cam, utcnow()))
                res = run_retention_sweep(db, site_id=site.id, actor_user_id=None)
                totals["retention_deleted"] += res.get("deleted_count", 0)
                totals["records_deleted"] += sum(purge_old_records(db, site.id).values())
            elif queue == "cv":
                pending_insps = list(
                    db.scalars(
                        select(Inspection).where(
                            Inspection.site_id == site.id,
                            Inspection.observation_status == "AMBIGUOUS",
                            Inspection.recheck_result.in_(["PENDING", "NEEDS_REVIEW"]),
                        )
                    ).all()
                )
                storage = get_storage_adapter()
                conf_thr = get_settings().detector_confidence
                for insp in pending_insps:
                    asset_id = insp.recheck_asset_id or insp.raw_asset_id
                    asset = db.scalar(select(EvidenceAsset).where(EvidenceAsset.id == asset_id)) if asset_id else None
                    data = (
                        storage.read_bytes(asset.storage_key, bucket=asset.bucket)
                        if asset and asset.deleted_at is None
                        else None
                    )
                    if not data:
                        insp.recheck_attempted = True
                        insp.recheck_result = "UNVERIFIABLE"
                        totals["rechecked"] += 1
                        continue
                    try:
                        dets = get_detector_adapter().detect(data, conf_thr)
                        insp.recheck_result = _classify_observation(dets)
                    except Exception:
                        insp.recheck_result = "UNVERIFIABLE"
                    insp.recheck_attempted = True
                    totals["rechecked"] += 1
        db.commit()
    return totals


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="현장 안전선 CV 비동기 워커")
    parser.add_argument("--queue", choices=("default", "cv"), default="default")
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--interval-sec", type=int, default=60)
    parser.add_argument("--once", action="store_true", help="1회만 실행 후 종료")
    args = parser.parse_args(argv)

    settings = get_settings()
    settings.validate_runtime_safety()
    if not settings.is_production or settings.allow_sqlite_in_prod:
        db_mod.init_db()

    if args.once:
        print(run_once(args.queue))
        return 0

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    print(f"[worker] started queue={args.queue} concurrency={args.concurrency} mode={settings.app_mode}", flush=True)
    while _RUNNING:
        try:
            stats = run_once(args.queue)
            if any(stats.values()):
                print(f"[worker:{args.queue}] {stats}", flush=True)
        except Exception as exc:
            print(f"[worker:{args.queue}] error: {exc}", file=sys.stderr, flush=True)
        for _ in range(max(1, args.interval_sec)):
            if not _RUNNING:
                break
            time.sleep(1)
    print(f"[worker:{args.queue}] stopped cleanly", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
