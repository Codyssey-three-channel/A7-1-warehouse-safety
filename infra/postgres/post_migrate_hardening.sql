-- PostgreSQL 16 마이그레이션 직후(app_migrator 권한) 실행하는 멱등 보안·무결성 강화 스크립트
-- 실행 예:
--   psql "$MIGRATOR_DATABASE_URL" -v ON_ERROR_STOP=1 -f infra/postgres/post_migrate_hardening.sql

-- 1) 감사/이력/스냅샷 테이블 append-only 강제 (Q32, Q33)
REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs, event_state_history, approval_snapshots FROM app_rw;

-- 2) 중복 대기 결재 상신 DB 레벨 차단 (부분 유니크 인덱스, Q25/Q33)
CREATE UNIQUE INDEX IF NOT EXISTS uq_pending_approval_per_target
    ON approval_requests (site_id, target_type, target_id)
    WHERE status = 'PENDING' AND target_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_pending_approval_new_draft
    ON approval_requests (site_id, doc_type, draft_name_norm)
    WHERE status = 'PENDING' AND target_id IS NULL AND draft_name_norm IS NOT NULL;

-- 3) 로컬 LLM 읽기 전용 최소 노출 뷰 (F-12a, 비밀정보/사용자 PII 제외)
--    주의: backend/alembic/versions/0010_meeting_decisions.py(이벤트), 0003(나머지) 및
--          backend/app/services/llm_query.py 와 컬럼 계약을 항상 일치시킵니다.
CREATE OR REPLACE VIEW v_llm_events AS
SELECT id, site_id, zone_id, alert_level, action_status, human_reason,
       inspection_verdict, absence_subtype, title, occurrence_count,
       opened_at, acknowledged_at, resolved_at, object_classes
FROM events;

CREATE OR REPLACE VIEW v_llm_zones AS
SELECT id, site_id, line_id, camera_id, name, is_priority_safety, is_active, version
FROM zones;

CREATE OR REPLACE VIEW v_llm_inspections AS
SELECT id, site_id, camera_id, zone_id, captured_at, observation_status,
       inspection_verdict, is_available, error_code, calibration_missing,
       model_id, model_version
FROM inspections;

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM llm_ro;
GRANT SELECT ON v_llm_events, v_llm_zones, v_llm_inspections TO llm_ro;

-- 4) 기본 SELECT/INSERT/UPDATE/DELETE 권한은 일반 업무 테이블에만 부여 (감사 테이블 제외)
GRANT USAGE ON SCHEMA public TO app_rw, llm_ro;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO app_rw;
REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs, event_state_history, approval_snapshots FROM app_rw;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO app_rw;
