"""현장 안전선 CV 점검 시스템 — FastAPI 메인 엔트리포인트 (Demo/Production 완전 분리)."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/main.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api import auth_hierarchy, demo, events_approvals, registration, reports_admin, system
from app.core import database as db_mod
from app.core.config import get_settings
from app.services.seed import ensure_demo_seed
from app.services.virtual_cctv import ensure_live_cameras, ensure_virtual_cctv, ensure_virtual_videos

logger = logging.getLogger("safety_cv.api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    settings.validate_runtime_safety()
    # 운영(production) 환경에서는 Alembic migrator(app_migrator)가 DDL을 담당
    if not settings.is_production or settings.allow_sqlite_in_prod:
        db_mod.init_db()
    if settings.is_demo_mode and settings.enable_demo_seed:
        with db_mod.SessionLocal() as db:
            site = ensure_demo_seed(db)
            if settings.demo_virtual_cctv:
                ensure_virtual_cctv(db, site)
            if settings.demo_virtual_videos:
                ensure_virtual_videos(db, site)
            if settings.demo_live_cameras:
                ensure_live_cameras(db, site)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    settings.validate_runtime_safety()
    app = FastAPI(
        title="현장 안전선 CV 점검 시스템 API",
        version="1.4.0",
        description=(
            "[DEMO 모의 시뮬레이션] " if settings.is_demo_mode else "[PRODUCTION 운영] "
        )
        + "3정5S/안전선 CV 점검 · 공통 전자결재(F-15) · 폐쇄형 로컬 LLM 지원 백엔드",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def security_and_request_id_middleware(request: Request, call_next):
        req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        request.state.request_id = req_id
        response = await call_next(request)
        response.headers.setdefault("X-Request-ID", req_id)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if request.url.path.startswith("/api/") and "/assets/" not in request.url.path:
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        req_id = getattr(request.state, "request_id", "-")
        logger.exception("unhandled_error request_id=%s path=%s err=%s", req_id, request.url.path, exc)
        detail = "내부 서버 오류가 발생했습니다." if settings.is_production else f"Internal error: {exc}"
        return JSONResponse(status_code=500, content={"detail": detail, "request_id": req_id})

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "mode": "production" if settings.is_production else "demo"}

    @app.get("/readyz")
    def readyz():
        db_ok = False
        db_err: str | None = None
        try:
            with db_mod.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            db_ok = True
        except Exception as exc:
            db_err = str(exc)[:160]
        payload = {
            "status": "ready" if db_ok else "not_ready",
            "mode": "production" if settings.is_production else "demo",
            "database": "ok" if db_ok else "error",
            "detector_backend": settings.detector_backend,
            "llm_backend": settings.llm_backend,
            "storage_backend": settings.storage_backend,
        }
        if not db_ok and not settings.is_production:
            payload["database_error"] = db_err or "unknown"
        return JSONResponse(status_code=200 if db_ok else 503, content=payload)

    app.include_router(system.router, prefix="/api/v1", tags=["System"])
    app.include_router(auth_hierarchy.router, prefix="/api/v1", tags=["Auth & Hierarchy"])
    app.include_router(registration.router, prefix="/api/v1", tags=["Registration"])
    app.include_router(events_approvals.router, prefix="/api/v1", tags=["Events & Approvals"])
    app.include_router(reports_admin.router, prefix="/api/v1", tags=["Reports, LLM & Admin"])

    # 데모 전용 라우터는 demo 모드에서만 마운트 (production에서는 404 + OpenAPI 미노출)
    if settings.is_demo_mode and settings.enable_demo_endpoints:
        app.include_router(demo.router, prefix="/api/v1", tags=["Demo Only"])

    return app


app = create_app()
