-- PostgreSQL 16 초기 역할 및 무결성 제약 (06_database_architecture.md 기준)
-- 운영 배포 시 비밀번호를 반드시 시크릿 매니저/환경변수로 교체하세요.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_rw') THEN
        CREATE ROLE app_rw LOGIN PASSWORD 'app_rw_change_me';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'llm_ro') THEN
        CREATE ROLE llm_ro LOGIN PASSWORD 'llm_ro_change_me';
    END IF;
END $$;

ALTER ROLE llm_ro SET default_transaction_read_only = on;
ALTER ROLE llm_ro SET statement_timeout = '3000ms';

-- 마이그레이션(alembic upgrade head) 완료 후 반드시 infra/postgres/post_migrate_hardening.sql 을 실행하세요.
-- (REVOKE UPDATE/DELETE/TRUNCATE, uq_pending_approval_* 부분 유니크 인덱스, v_llm_* 읽기 전용 뷰 포함)
