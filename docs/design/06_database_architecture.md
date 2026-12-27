# 06. DB 아키텍처 및 스키마 구조 (Database Architecture & Schema)

- **문서 버전:** v1.4 (`Q1`~`Q42` 반영)
- **상위 문서:** [`./README.md`](./README.md) · [`../mvp_spec_v1.md`](../mvp_spec_v1.md)
- **DBMS 기준:** **PostgreSQL 16+** (`[확정]` Q14, Q38) + Edge 로컬 버퍼 **SQLite 3** (`edge_outbox`, 최대 `2GB / 10,000건`, `Q13`·`Q36`)

---

## 1. DB 아키텍처 원칙

1. **멀티테넌트 논리 격리 (`[확정]` Q9):** 모든 업무 테이블에 `site_id UUID NOT NULL REFERENCES sites(id)` 보유 및 복합 인덱스 `(site_id, ...)` 기본 적용. (향후 PostgreSQL RLS 도입 여지 유지)
2. **역할별 DB 계정 분리 (`[확정]` Q14, Q19):**
   - `app_migrator`: Alembic DDL 마이그레이션 전용
   - `app_rw`: FastAPI/Celery 운영 계정 (`audit_logs`, `event_state_history`, `approval_snapshots`는 `INSERT/SELECT`만 부여 — **`UPDATE/DELETE` `REVOKE`**)
   - `llm_ro`: 로컬 소형 LLM 조회(`F-12a`) 전용 **읽기 전용 계정** (`default_transaction_read_only = on`, allowlist 뷰/테이블만 `SELECT`, `statement_timeout = 3s`)
3. **시각 표준 (`[확정]` Q22):** 모든 시각 컬럼은 `TIMESTAMPTZ`(UTC 저장). API/UI에서 `sites.timezone`(`Asia/Seoul`)으로 변환 표시.
4. **이중 저장·불변성 (`[확정]` Q25, Q28):**
   - 수정 중 초안은 `approval_requests.draft_payload_json`에 보관하고, 운영 테이블은 `version INT` 낙관적 락 컬럼으로 보호.
   - 승인 완료본은 `approval_snapshots`에 정규화 JSON + `sha256_hash`로 영구 잠금.
5. **증거 자산 분리 (`[확정]` Q11):** 이미지 바이너리는 **MinIO**에 저장하고 DB에는 메타데이터(`storage_key`, `expires_at`, `blur_applied`)만 보관.

---

## 2. 핵심 ERD (Mermaid)

```mermaid
erDiagram
    SITES ||--o{ USERS : has
    SITES ||--o{ FACILITIES : has
    FACILITIES ||--o{ LINES : has
    LINES ||--o{ ZONES : has
    LINES ||--o{ CAMERAS : has
    CAMERAS ||--o{ CAMERA_CALIBRATIONS : calibrated_by
    CAMERAS ||--o{ ZONES : monitors
    ZONES ||--o{ ZONE_SCHEDULES : scheduled_by
    ZONES ||--o{ ZONE_RULES : governed_by
    ZONES ||--o{ OBJECT_PROFILES : contains
    OBJECT_PROFILES ||--o{ CUSTOM_DATASETS : trains
    CUSTOM_DATASETS ||--o{ CUSTOM_DATASET_SAMPLES : includes

    CAMERAS ||--o{ INSPECTIONS : records
    ZONES ||--o{ INSPECTIONS : checks
    INSPECTIONS ||--o{ DETECTIONS : produces
    INSPECTIONS ||--o{ EVENTS : triggers
    EVENTS ||--o{ EVENT_STATE_HISTORY : tracks
    EVENTS ||--o{ ACTIONS : remediates
    EVENTS ||--o{ NOTIFICATION_DELIVERIES : notifies
    EVENTS ||--o{ TRAINING_RECORDS : educates

    APPROVAL_TEMPLATES ||--o{ APPROVAL_TEMPLATE_STEPS : defines
    APPROVAL_REQUESTS ||--o{ APPROVAL_STEPS : snapshots
    APPROVAL_REQUESTS ||--o| APPROVAL_SNAPSHOTS : freezes
    APPROVAL_REQUESTS ||--o| LLM_DRAFTS : gates
    APPROVAL_REQUESTS ||--o| REPORTS : approves
```

---

## 3. 전체 테이블 상세 정의서

> 공통: `id UUID PK DEFAULT gen_random_uuid()`, `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`. 아래 표는 핵심 업무 컬럼 중심 정의입니다. 코드(`models.py`)에서는 `UUID`가 앱이 만드는 `String(36)`, `JSONB`가 `JSON`, `INET`이 문자열입니다.

### 3.1 조직 · RBAC · 설정
| 테이블 | 컬럼 (타입 / 제약) | 인덱스 · 비고 |
|---|---|---|
| `sites` | `name TEXT NOT NULL`, `timezone TEXT DEFAULT 'Asia/Seoul'`, `annual_report_basis TEXT DEFAULT 'CALENDAR_YEAR'`, `settings_json JSONB` | 멀티테넌트 최상위 |
| `users` | `site_id FK`, `email TEXT NOT NULL`, `password_hash TEXT NOT NULL`, `name TEXT NOT NULL`, `failed_login_count INT DEFAULT 0`, `locked_until TIMESTAMPTZ NULL`, `is_active BOOL DEFAULT true` | `UNIQUE(site_id, email)`, **`5회/15분` 잠금(`Q36`)** |
| `user_roles` | `user_id FK`, `role_code TEXT CHECK IN ('SITE_ADMIN','FIELD_MANAGER','SAFETY_OFFICER','ZONE_ASSIGNEE','VIEWER')` | `PK(user_id, role_code)` |
| `system_settings` | `site_id FK`, `key TEXT`, `value_json JSONB`, `updated_by FK` | `PK(site_id, key)` (예: `evidence_retention_days=90`, `face_blur_enabled=false`) |
| `audit_logs` | `site_id FK`, `actor_user_id FK NULL`, `action TEXT`, `resource_type TEXT`, `resource_id UUID NULL`, `before_json JSONB`, `after_json JSONB`, `ip_addr INET`, `created_at` | **append-only** (`UPDATE/DELETE` `REVOKE`), `(site_id, created_at DESC)` |

### 3.2 공간 계층 · 카메라 · 보정 · 규칙 · 객체
| 테이블 | 컬럼 (타입 / 제약) | 인덱스 · 비고 |
|---|---|---|
| `facilities` | `site_id FK`, `name TEXT`, `version INT DEFAULT 1`, `is_active BOOL` | 낙관적 락 `version` |
| `lines` | `site_id FK`, `facility_id FK`, `name TEXT`, `version INT DEFAULT 1`, `is_active BOOL` | `(site_id, facility_id)` |
| `cameras` | `site_id FK`, `line_id FK`, `name TEXT`, `input_type TEXT CHECK IN ('UPLOAD','VIDEO','MOCK_RTSP','NVR')`, `stream_ref_env_key TEXT`, `channel TEXT`, `heartbeat_timeout_sec INT`, `ref_asset_id FK NULL`, `ref_extra_ids_json JSON NULL`(빛이 다른 기준 사진), `moved_since TIMESTAMPTZ NULL`, `moved_notified_at TIMESTAMPTZ NULL`, `version INT`, `is_active BOOL` | 자격증명 평문 저장 금지 |
| `camera_calibrations` | `site_id FK`, `camera_id FK`, `mode TEXT CHECK IN ('HOMOGRAPHY','NONE')`, `image_points_json JSONB`, `world_size_cm_json JSONB`, `homography_matrix_json JSONB`, `reprojection_error_cm FLOAT`, `ref_asset_id FK`, `version INT`, `is_active BOOL` | 4점 Homography (`Q17`) |
| `zones` | `site_id FK`, `line_id FK`, `camera_id FK`, `name TEXT`, `description TEXT`, `polygon_json JSONB`, `is_priority_safety BOOL DEFAULT false`, `version INT`, `is_active BOOL` | `(site_id, camera_id, is_active)` |
| `zone_schedules` | `site_id FK`, `zone_id FK`, `day_of_week SMALLINT`, `start_time TEXT`, `end_time TEXT`(`HH:MM`), `mode TEXT CHECK IN ('ALERT_ON','RECORD_ONLY')` | 안전 24h / 일반 작업시간 (`Q21`) |
| `zone_rules` | `site_id FK`, `zone_id FK`, `name TEXT`, `rule_type TEXT CHECK IN ('KEEP_IN','KEEP_OUT','ABSENCE_WATCH')`, `target_classes_json JSONB`, `safety_margin_cm FLOAT`, `boundary_tolerance_cm FLOAT`, `check_interval_sec INT`, `violation_alert_sec INT DEFAULT 60`, `sustained_alert_sec INT`, `cooldown_sec INT`, `allow_auto_resolve BOOL`, `consecutive_count INT DEFAULT 1`, `check_other_items BOOL`, `is_legal_reference BOOL DEFAULT false`, `version INT`, `is_active BOOL` | `version` 보호, 법정 vs 3정5S 분리 |
| `rule_alert_streaks` | `rule_id PK FK`, `site_id FK`, `counts_json JSONB`(상태별 연속 횟수), `first_seen_at`, `first_inspection_id`, `last_seen_at` | 연속 관측을 채운 뒤에만 알림 (통합 명세 A1·A4) |
| `object_profiles` | `site_id FK`, `zone_id FK`, `label TEXT`, `model_class_name TEXT`, `importance TEXT CHECK IN ('LOW','NORMAL','HIGH')`, `expected_qty INT NULL`, `max_qty INT NULL`, `is_hazardous BOOL`, `safety_margin_cm FLOAT NULL`, `allowed_absence_sec INT NULL`, `check_interval_sec INT NULL`, `geometry_json JSONB`, `seg_mask_json JSONB NULL`, `looks_json JSONB NULL`, `registration_mode TEXT CHECK IN ('MANUAL','SEGMENTED','CUSTOM')`, `memo TEXT`, `memo_updated_at TIMESTAMPTZ NULL`, `version INT`, `is_active BOOL` | `memo` 수정(`NOTIFY_ONLY`)은 `version` 미증가(`Q32`) |
| `planned_uses` | `site_id FK`, `zone_id FK`, `kind TEXT`(`IN_USE`/`UNDER_REPAIR`), `target TEXT`, `substitute TEXT`, `starts_at TIMESTAMPTZ`, `ends_at TIMESTAMPTZ`, `created_by FK`, `cancelled_at TIMESTAMPTZ NULL` | 미리 입력한 사용 중·고장 수리 중 (통합 명세 A5) |
| `assignments` | `site_id FK`, `target_type TEXT CHECK IN ('ZONE','OBJECT')`, `target_id UUID`, `user_id FK`, `assignment_role TEXT CHECK IN ('PRIMARY','BACKUP','CC')` | `UNIQUE(target_type, target_id, user_id)` |

### 3.3 점검 · 탐지 · 이벤트 · 알림 · 교육
| 테이블 | 컬럼 (타입 / 제약) | 인덱스 · 비고 |
|---|---|---|
| `inspections` | `site_id FK`, `camera_id FK`, `zone_id FK NULL`, `idempotency_key TEXT NOT NULL`, `captured_at TIMESTAMPTZ`, `received_at TIMESTAMPTZ`, `source_resolution TEXT`, `observation_status TEXT`, `inspection_verdict TEXT`, `recheck_attempted BOOL`, `recheck_result TEXT NULL`, `is_available BOOL`, `error_code TEXT NULL`, `calibration_missing BOOL`, `model_id TEXT`, `model_version TEXT`, `looks_key TEXT`, `weights_sha256 TEXT`, `conf_threshold FLOAT`, `raw_asset_id FK NULL`, `overlay_asset_id FK NULL`, `recheck_asset_id FK NULL`, `detection_source TEXT NULL`, `detection_ref_inspection_id NULL`, `change_score FLOAT NULL`, `raw_detections_json JSONB NULL`, `zone_verdicts_json JSONB NULL`, `object_verdicts TEXT NULL`(물건마다의 판정) | `UNIQUE(idempotency_key)`, `(site_id, captured_at DESC)` — 월별 파티셔닝 후보 |
| `detections` | `site_id FK`, `inspection_id FK`, `object_profile_id FK NULL`, `class_name TEXT`, `confidence FLOAT`, `bbox_json JSONB`, `footpoint_px_json JSONB`, `footpoint_cm_json JSONB NULL`, `margin_distance_cm FLOAT NULL`, `outside_ratio FLOAT NULL`, `quality_features_json JSONB`, `is_rechecked BOOL DEFAULT false` | `(inspection_id)` |
| `events` | `site_id FK`, `zone_id FK`, `object_profile_id FK NULL`, `rule_id FK NULL`, `inspection_id FK`, `pending_approval_request_id NULL`, `title TEXT`, `summary TEXT`, `alert_level TEXT CHECK IN ('CAUTION','NEEDS_REVIEW','PRIORITY')`, `inspection_verdict TEXT`, `absence_subtype TEXT CHECK IN ('FULL_ABSENCE','LOW_QUANTITY') NULL`, `object_classes TEXT`, `action_status TEXT`, `human_reason TEXT NULL`, `valid_until TIMESTAMPTZ NULL`, `is_provisional_alert BOOL`, `is_legal_reference BOOL`, `calibration_missing BOOL`, `detected_qty INT NULL`, `expected_qty INT NULL`, `occurrence_count INT DEFAULT 1`, `cooldown_until TIMESTAMPTZ NULL`, `remind_count INT DEFAULT 0`, `last_notified_at TIMESTAMPTZ NULL`, `escalated_at TIMESTAMPTZ NULL`, `previous_event_id FK NULL`, `opened_at TIMESTAMPTZ`, `acknowledged_at TIMESTAMPTZ NULL`, `last_seen_at TIMESTAMPTZ`, `resolved_at TIMESTAMPTZ NULL` | **`pending_approval_request_id`(외래 키 없음, `Q33`)**, **`acknowledged_at`·`resolved_at`(`Q31`)** |
| `event_state_history` | `site_id FK`, `event_id FK`, `from_status TEXT`, `to_status TEXT`, `actor_user_id FK NULL`, `note TEXT`, `changed_at TIMESTAMPTZ` | **append-only** |
| `actions` | `site_id FK`, `event_id FK`, `actor_user_id FK`, `action_type TEXT CHECK IN ('ACK','REASON','MITIGATE','EXTEND_TTL','POST_ACTION','CLOSE_REQUEST','FP_REQUEST')`, `content TEXT`, `evidence_asset_id FK NULL`, `approval_request_id NULL`(외래 키 없음) | 오탐/`우선 확인` 종결은 결재 연결 |
| `notification_policies` | `site_id FK`, `zone_id FK NULL`, `alert_level TEXT`, `channels_json JSONB`, `remind_interval_sec INT`, `escalate_after_sec INT`, `escalation_target_role TEXT`, `is_enabled BOOL`, `version INT` | 구역 오버라이드 우선 |
| `notification_deliveries` | `site_id FK`, `event_id FK`, `recipient_user_id FK`, `channel TEXT`, `status TEXT`, `attempt_no INT`, `sent_at TIMESTAMPTZ`, `error_message TEXT NULL` | 발송 성공/실패 이력 |
| `device_health` | `site_id FK`, `camera_id FK`, `status TEXT`, `last_success_at TIMESTAMPTZ`, `latency_ms INT`, `clock_skew_ms INT`, `error_detail TEXT`, `recorded_at TIMESTAMPTZ` | `(camera_id, recorded_at DESC)` |
| `training_records` | `site_id FK`, `related_event_id FK NULL`, `target_group TEXT`, `trained_at TIMESTAMPTZ`, `summary TEXT`, `attendees_json JSONB`, `acknowledged_by FK NULL` | F-11 교육 이력 (사후 통보) |

### 3.4 전자결재 (`F-15`) · 보고서 · 증거 · 데이터셋 · LLM
| 테이블 | 컬럼 (타입 / 제약) | 인덱스 · 비고 |
|---|---|---|
| `approval_templates` | `site_id FK`, `doc_type TEXT` (`ACTION_CLOSE`/`FALSE_POSITIVE`/`REPORT_OFFICIAL`/`SECTOR_CHANGE`/`OBJECT_CHANGE`/`RULE_CALIB_CHANGE`/`SCHEDULE_CHANGE`/`POLICY_CHANGE`/`CAMERA_CHANGE`/`ASSIGNMENT_CHANGE`/`LLM_CONFIG`), `name TEXT`, `zone_id FK NULL`, `importance_filter TEXT NULL`, `policy_mode TEXT CHECK IN ('MANDATORY','NOTIFY_ONLY','EXEMPT')`, `version INT`, `is_active BOOL` | 매칭 우선순위: 구역+중요도 > 구역 > 중요도 > 기본 (`Q32`·`Q34`) |
| `approval_template_steps` | `template_id FK`, `step_order INT`, `step_type TEXT CHECK IN ('REVIEW','AGREE','DELEGATED_FINAL','FINAL_APPROVE','CC')`, `assignee_type TEXT CHECK IN ('ROLE','USER')`, `assignee_ref TEXT`, `delegated_condition_json JSONB NULL`, `due_hours INT`, `remind_hours INT`, `escalate_to_ref TEXT NULL` | 전결 JSON은 안전 DSL만 허용(`Q33`) |
| `approval_requests` | `site_id FK`, `doc_type TEXT`, `target_type TEXT`, `target_id UUID NULL`, `target_version INT NULL`, `draft_name_norm TEXT NULL`, `title TEXT`, `reason TEXT`, `requester_id FK`, `status TEXT CHECK IN ('DRAFT','PENDING','APPROVED','REJECTED','WITHDRAWN')`, `previous_request_id FK NULL`, `revision_no INT DEFAULT 1`, `before_payload_json JSONB NULL`, `draft_payload_json JSONB`, `submitted_at TIMESTAMPTZ NULL`, `decided_at TIMESTAMPTZ NULL` | `draft_name_norm` 신규 등록 중복 방지(`Q33`) |
| `approval_steps` | `site_id FK`, `request_id FK`, `step_order INT`, `step_type TEXT`, `assigned_user_id FK`, `acted_by_user_id FK NULL`, `delegated_from_user_id FK NULL`, `status TEXT CHECK IN ('WAITING','PENDING','APPROVED','REJECTED','SKIPPED_BY_DELEGATED','ESCALATED','NOTIFIED')`, `delegated_condition_json JSONB NULL`, `escalate_to_ref TEXT NULL`, `comment TEXT NULL`, `due_at TIMESTAMPTZ NULL`, `reminded_at TIMESTAMPTZ NULL`, `escalated_at TIMESTAMPTZ NULL`, `acted_at TIMESTAMPTZ NULL` | **승격 시 원 행 `ESCALATED` 보존 + 새 행 추가(`Q33`)** |
| `approval_delegations` | `site_id FK`, `delegator_user_id FK`, `delegate_user_id FK`, `doc_type TEXT NULL`, `valid_from TIMESTAMPTZ`, `valid_to TIMESTAMPTZ`, `reason TEXT`, `is_active BOOL` | 시작이 종료보다 앞인지, 이미 지난 기간인지만 검사 |
| `approval_snapshots` | `site_id FK`, `request_id FK UNIQUE`, `entity_type TEXT`, `entity_id UUID`, `revision_no INT`, `snapshot_json JSONB`, `sha256_hash CHAR(64)`, `created_at` | **append-only 불변 잠금** (`pdf_asset_id`는 `reports` 테이블로 이관, Alembic `0002_report_pdf`) |
| `reports` | `site_id FK`, `title TEXT`, `granularity TEXT CHECK IN ('DAILY','WEEKLY','MONTHLY','YEARLY')`, `period_start DATE`, `period_end DATE`, `data_type TEXT CHECK IN ('INTERNAL_5S','LEGAL_REF')`, `status TEXT CHECK IN ('DRAFT','PENDING_APPROVAL','APPROVED')`, `revision_no INT`, `summary_json JSONB`, `cited_asset_ids_json JSONB`, `created_by FK NULL`, `approval_request_id FK NULL`, `snapshot_id FK NULL`, **`pdf_asset_id FK(evidence_assets.id) NULL`** | 달력연도 1/1~12/31 · 승인 시 `%PDF-1.4` (`assets-persistent`, `is_pinned=true`) 생성 연결 |
| `evidence_assets` | `site_id FK`, `kind TEXT`, `bucket TEXT`, `storage_key TEXT`, `mime_type TEXT`, `size_bytes BIGINT`, `sha256_hash CHAR(64)`, `blur_applied BOOL DEFAULT false`, `is_pinned BOOL DEFAULT false`, `expires_at TIMESTAMPTZ NULL`, `deleted_at TIMESTAMPTZ NULL` | **`is_pinned=true` 승인 보고서 증빙 파기 제외(`Q30`)** |
| `custom_datasets` | `site_id FK`, `object_profile_id FK`, `name TEXT`, `version TEXT`, `is_active BOOL` | P2 맞춤 촬영 세트 |
| `custom_dataset_samples` | `site_id FK`, `dataset_id FK`, `split TEXT CHECK IN ('train','val','test')`, `asset_id FK`, `annotation_json JSONB`, `is_synthetic BOOL DEFAULT false` | **`CHECK (NOT (is_synthetic AND split = 'test'))`** |
| `llm_drafts` | `site_id FK`, `requested_by FK`, `draft_type TEXT CHECK IN ('QUERY_PLAN','CONFIG_CHANGE')`, `prompt_text TEXT`, `proposed_json JSONB`, `validation_result_json JSONB`, `approval_request_id FK NULL`, `applied_at TIMESTAMPTZ NULL` | F-12 ↔ F-15 통합 |
| `glossary_terms` | `site_id FK`, `term TEXT`, `term_key TEXT`, `meaning TEXT`, `embedding_json JSONB`, `embedding_model TEXT`, `created_by FK`, `updated_at TIMESTAMPTZ` | `UNIQUE(site_id, term_key)`, 용어 사전 (통합 명세 5.9절) |
| `glossary_gaps` | `site_id FK`, `term TEXT`, `term_key TEXT`, `question TEXT`, `status TEXT CHECK IN ('OPEN','ADDED','DISMISSED')`, `asked_count INT`, `last_asked_at TIMESTAMPTZ` | `UNIQUE(site_id, term_key)`, 사전에 없던 말 |

### 3.5 Edge 로컬 SQLite 스키마 (`edge_outbox`)
| 컬럼 | 타입 / 제약 | 설명 |
|---|---|---|
| `idempotency_key` | `TEXT PRIMARY KEY` | `{camera_id}:{captured_at_ms}:{frame_hash8}` |
| `camera_id` | `TEXT NOT NULL` | 카메라 ID |
| `captured_at` | `TEXT NOT NULL` | UTC ISO-8601 |
| `payload_json` | `TEXT NOT NULL` | 원본 해상도 (물건 찾기는 중앙에서 한다) |
| `asset_local_path` | `TEXT` | 로컬 이미지 파일 경로 |
| `asset_size_bytes` | `INTEGER DEFAULT 0` | 로컬 이미지 크기. 버퍼 상한을 셀 때 쓴다 |
| `priority` | `INTEGER DEFAULT 0` | `우선 확인` 후보 우선 전송용 |
| `retry_count` | `INTEGER DEFAULT 0` | 백오프 재시도 횟수 |
| `next_retry_at` | `REAL DEFAULT 0` | 다음 재시도 시각 |
| `synced_at` | `TEXT NULL` | 중앙 `2xx` 수신 시각 |

---

## 4. 핵심 무결성 DDL 스니펫 (예시)

```sql
-- 1) 합성 데이터의 평가셋(test) 혼입 원천 차단 (Q7)
ALTER TABLE custom_dataset_samples
  ADD CONSTRAINT chk_no_synthetic_in_test
  CHECK (NOT (is_synthetic = TRUE AND split = 'test'));

-- 2) 불변/감사 테이블 수정·삭제 권한 회수 (Q14, Q28)
REVOKE UPDATE, DELETE ON audit_logs, event_state_history, approval_snapshots FROM app_rw;

-- 3) 동일 대상 및 신규 등록의 결재 대기 중복 상신 완화 인덱스 (Q25, Q33)
CREATE UNIQUE INDEX uq_pending_approval_per_target
  ON approval_requests (site_id, target_type, target_id)
  WHERE status = 'PENDING' AND target_id IS NOT NULL;

CREATE UNIQUE INDEX uq_pending_approval_new_draft
  ON approval_requests (site_id, doc_type, draft_name_norm)
  WHERE status = 'PENDING' AND target_id IS NULL AND draft_name_norm IS NOT NULL;

-- 4) 로컬 소형 LLM 전용 읽기 전용 계정 (Q19)
CREATE ROLE llm_ro LOGIN PASSWORD 'REPLACE_WITH_SECRET';
ALTER ROLE llm_ro SET default_transaction_read_only = on;
ALTER ROLE llm_ro SET statement_timeout = '3000ms';
-- 이후 허용된 안전한 뷰(v_llm_*)에만 GRANT SELECT 부여
```

---

## 5. 마이그레이션 · 시드 · 보존 전략

- **마이그레이션:** Alembic 순차 버전 관리(`0001_initial`, `0002_report_pdf`, `0003_llm_views`, `0004_revoked_tokens`, `0005_change_gate`, `0006_alert_confirm` ~ `0015_inspection_objects`), CI/테스트에서 빈 DB `upgrade head` → `check` → `downgrade base` → `upgrade head` 검증. PostgreSQL 운영 환경에서는 마이그레이션 직후 `infra/postgres/post_migrate_hardening.sql` 실행 필수.
- **JWT 폐기/회전 (`revoked_tokens`, `0004_revoked_tokens`):** `jti` PK, `site_id`, `user_id`, `token_type` (`access`/`refresh`), `reason` (`LOGOUT`/`ROTATED`), `expires_at` 인덱스를 추가해 로그아웃·Refresh Rotation 시 즉시 재사용 차단.
- **참고 (`approval_snapshots.pdf_asset_id`):** ORM(`models.py`)에 향후 결재 스냅샷 직접 PDF 연결용 nullable FK로 예약되어 있으며, 현재 공식 보고서 PDF는 `reports.pdf_asset_id`(`0002_report_pdf`)를 사용한다.
- **`llm_ro` 최소 노출 뷰 통일 완료 (`0003_llm_views`):** `v_llm_events`(`absence_subtype`·`occurrence_count`·`object_classes` 포함), `v_llm_zones`, `v_llm_inspections`(`error_code` 포함) 뷰를 Alembic 및 `post_migrate_hardening.sql`에서 동일 컬럼 계약으로 유지하며, `backend/app/services/llm_query.py`는 원본 테이블 대신 `v_llm_*` 뷰만 파라미터 바인딩으로 조회한다.
- **필수 시드 계정 (`Q27`·`Q34`, `[임시 프리셋]`):** `4-eyes` 및 순차 3단계 결재(`FIELD_MANAGER` 기안 시 `SITE_ADMIN` 폴백 포함) 검증을 위해 개발/시연 환경에 **최소 4인** 생성(`assignee@local`, `safety@local`, `manager@local`, `admin@local` — 실제 운영 배포 전 교체/삭제 필수).
- **기본 결재 템플릿 시드 (`Q34`):** `ACTION_CLOSE`/`FALSE_POSITIVE`/`SECTOR`/`OBJECT`/`RULE_CALIB`/`SCHEDULE`/`POLICY`/`CAMERA`/`ASSIGNMENT` → `REVIEW(SAFETY)→FINAL(FIELD)` `[24h/12h/36h]`, `REPORT_OFFICIAL` → `AGREE(SAFETY)→FINAL(SITE_ADMIN)` `[48h/24h/72h]`, `LLM_CONFIG` → `REVIEW(SAFETY)→FINAL(SITE_ADMIN)` `[24h/12h/36h]`.
- **장기 데이터 증가 대응:** `inspections`, `detections`, `device_health`, `audit_logs`는 데이터량 증가 시 **월별 Range 파티셔닝(`captured_at` / `created_at`)** 전환.
- **90일 보존 (`Q30`):** `evidence_assets`의 `raw`/`overlay`/`recheck` 중 **`is_pinned=false`**만 `expires_at = created_at + 90 days`로 정리(`is_pinned=true` 승인 보고서 증빙은 파기 제외).
