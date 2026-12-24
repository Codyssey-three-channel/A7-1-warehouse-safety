"""SQLAlchemy 2.0 데이터베이스 세션 (SQLite 로컬 데모 / PostgreSQL 16 운영 + LLM 읽기 전용 세션)."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/core/database.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.schema import CreateColumn
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


def _build_engine(database_url: str, *, read_only: bool = False):
    is_sqlite = database_url.startswith("sqlite")
    connect_args = {"check_same_thread": False} if is_sqlite else {}
    if is_sqlite and "///" in database_url and not read_only:
        db_file = database_url.split("///", 1)[1]
        if db_file and db_file != ":memory:":
            Path(db_file).parent.mkdir(parents=True, exist_ok=True)
    engine_kwargs: dict = {"connect_args": connect_args, "future": True, "pool_pre_ping": True}
    if not is_sqlite:
        engine_kwargs.update({"pool_size": 5 if read_only else 10, "max_overflow": 10 if read_only else 20, "pool_recycle": 1800})
    engine = create_engine(database_url, **engine_kwargs)
    if is_sqlite:
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _connection_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON;")
            if read_only:
                cursor.execute("PRAGMA query_only=ON;")
            else:
                cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.close()
    elif read_only:
        @event.listens_for(engine, "connect")
        def _set_pg_readonly(dbapi_conn, _connection_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("SET default_transaction_read_only = on;")
            cursor.execute("SET statement_timeout = 3000;")
            cursor.close()
    return engine


settings = get_settings()
engine = _build_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

llm_ro_engine = _build_engine(settings.llm_ro_database_url, read_only=True) if settings.llm_ro_database_url else None
LlmRoSessionLocal = (
    sessionmaker(bind=llm_ro_engine, autoflush=False, autocommit=False, future=True)
    if llm_ro_engine is not None
    else None
)


def reconfigure_database(database_url: str, llm_ro_database_url: str | None = None) -> None:
    """테스트 격리를 위한 엔진 재설정 (쓰기 엔진 + LLM 읽기 전용 엔진)."""
    global engine, SessionLocal, llm_ro_engine, LlmRoSessionLocal
    engine = _build_engine(database_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    ro_url = llm_ro_database_url if llm_ro_database_url is not None else get_settings().llm_ro_database_url
    if ro_url:
        llm_ro_engine = _build_engine(ro_url, read_only=True)
        LlmRoSessionLocal = sessionmaker(bind=llm_ro_engine, autoflush=False, autocommit=False, future=True)
    else:
        llm_ro_engine = None
        LlmRoSessionLocal = None


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_llm_ro_db() -> Generator[Session, None, None]:
    """F-12a LLM 조회 전용 읽기 전용 DB 세션 (LLM_RO_DATABASE_URL 미설정 시 query_only 보호는 앱 allowlist와 병행)."""
    factory = LlmRoSessionLocal or SessionLocal
    db = factory()
    try:
        yield db
    finally:
        db.close()


def _add_new_columns() -> None:
    """예전에 만든 시연용 DB에는 새 열이 없다. create_all은 이미 있는 표를 바꾸지 않으므로 직접 더한다."""
    have = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            names = {c["name"] for c in have.get_columns(table.name)}
            for col in table.columns:
                if col.name not in names and (col.nullable or col.server_default is not None):
                    conn.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {CreateColumn(col).compile(dialect=engine.dialect)}"))


def init_db() -> None:
    """시연용 SQLite에 표를 만든다. PostgreSQL의 표는 Alembic(migrator)이 만들고, 앱 계정에는 만들 권한이 없다."""
    if engine.dialect.name != "sqlite":
        return
    from app import models  # noqa: F401
    from app.services.llm_query import ensure_llm_ro_views

    Base.metadata.create_all(bind=engine)
    _add_new_columns()
    ensure_llm_ro_views(engine)
