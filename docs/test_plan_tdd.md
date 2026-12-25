# TDD 테스트 계획 및 추적성 매트릭스 (Test Plan v1.4)

> **먼저 읽을 것:** 아래 내용 가운데 보관 기간, 알림 조건, 외부 LLM 사용 등은 2026-12-22에 바뀌었다. 다른 곳은 [통합 명세](team_spec_2026-12-22.md)가 우선한다. 2026-12-20 뒤에 더한 시험은 이 표에 없다. 전체는 [`backend/tests/`](../backend/tests/)에 있다.

- **작성일:** 2026-12-20
- **목적:** 요구사항(`F-01`~`F-15`), 유즈 케이스(`UC-01`~`UC-11`), 결정 로그(`Q1`~`Q42`), **데모/실제 서비스(운영) 완전 분리**, 보안/RBAC, Edge 버퍼, 프론트엔드 UI, 데이터셋 파이프라인에 대한 TDD 테스트 항목 및 자동화 검증 매트릭스 정의.
- **원칙:** 모든 신규/변경 보안·분리 요건은 **Red(실패 테스트 먼저 작성) → Green(최소 구현) → Refactor/Verify** 사이클로 검증합니다.

---

## 1. 테스트 계층 및 실행 명령

| 계층 | 위치 | 도구 | 실행 명령 |
|---|---|---|---|
| Backend Unit/Integration/Security/Mode | `backend/tests/` | `pytest` | `.venv/bin/pytest backend/tests -v` |
| Edge Outbox Unit | `backend/tests/test_edge_agent.py` | `pytest` | `.venv/bin/pytest backend/tests/test_edge_agent.py -v` |
| Frontend Unit/Component/Mode | `frontend/src/__tests__/` | `vitest` + Testing Library | `cd frontend && npm test` |
| Frontend Type & Prod Build | `frontend/` | `tsc` + `vite` | `cd frontend && npx tsc --noEmit && npm run build` |
| Dataset Pipeline Unit | `scripts/dataset/test_dataset_pipeline.py` | `unittest` | `python3 -m unittest scripts/dataset/test_dataset_pipeline.py -v` |
| Production Preflight | `scripts/ops/preflight_check.py` | Python CLI | `.venv/bin/python scripts/ops/preflight_check.py --env-file .env.prod.example` |
| Live Proxy Smoke (Demo / Prod) | `http://127.0.0.1:5173/api/v1` | `httpx`/`urllib` | `docs/demo_runbook.md` §3 |

---

## 2. 테스트 항목 추적성 매트릭스

### A. 데모 vs 실제 서비스(운영) 분리 (`T-MODE-*`)

| Test ID | 요구사항 | 검증 내용 | 기대 결과 | 테스트 파일 |
|---|---|---|---|---|
| `T-MODE-01` | 분리 | `GET /api/v1/system/mode` (Demo 모드) | `mode="demo"`, `demo_features_enabled=true`, `is_mock_ai=true` 반환 | `test_mode_separation.py` |
| `T-MODE-02` | 분리 | `GET /api/v1/demo/accounts` (Demo vs Prod) | Demo는 5개 시연 계정 반환, Prod는 `404` | `test_mode_separation.py` |
| `T-MODE-03` | 운영 안전 | `APP_MODE=production` Fail-Fast 가드 | `enable_demo_seed=true`, `enable_demo_endpoints=true`, 기본/약한 `APP_SECRET_KEY`/`EDGE_API_TOKEN`, `sqlite:` URL(옵트인 없음) 시 기동 예외(`ValueError`) | `test_mode_separation.py` |
| `T-MODE-04` | 운영 안전 | Prod 모드 데모 라우터 미마운트 | `/api/v1/demo/run/UC-01` → `404`, `/openapi.json`에 `/demo/` 경로 `0건` | `test_mode_separation.py` |
| `T-MODE-05` | 운영 안전 | Prod 모드 자동 시드 차단 | 기동 후 `users` 테이블 `0건` (데모 계정 `Safety2026!` 미생성) | `test_mode_separation.py` |
| `T-MODE-06` | 운영 수집 | Prod `/api/v1/edge/ingest` 모의 필드 차단 | `image_base64` 누락 `422`, `hint_detections`/`force_ambiguous`/`recheck_fail`/`scene` override 시 `403`, 실제 PNG base64는 `200` | `test_mode_separation.py` |
| `T-MODE-07` | 운영 초기화 | Prod 초기 관리자 부트스트랩 `/system/bootstrap-admin` | 사용자 `0명`일 때만 `201`(X-Bootstrap-Token 필수), 이후 재호출 시 `409` | `test_mode_separation.py` |
| `T-MODE-08` | 운영 AI | `allow_mock_fallback=false`일 때 미준비 `yolov8` 어댑터 | 조용한 Mock 폴백 금지, 명시적 예외 발생 | `test_mode_separation.py` |
| `T-MODE-09` | FE 분리 | Prod 모드 `LoginPage` UI | 데모 배너/빠른 로그인 버튼/`Safety2026!` 문구 미렌더링 | `runtime_mode.test.tsx` |
| `T-MODE-10` | FE 분리 | Demo 모드 `LoginPage` + `DemoControlBar` | `/api/v1/demo/accounts`에서 계정 로드, `[DEMO]` 배너 및 시연 버튼 렌더링 | `runtime_mode.test.tsx` |
| `T-MODE-11` | FE 분리 | Prod 모드 `DemoControlBar` 및 `Layout` | `DemoControlBar`가 `null` 반환, 헤더에 `운영 환경(LIVE)` 배지 표시 | `runtime_mode.test.tsx` |

### B. 기하 · Homography · 구역/수량 판정 (`T-GEO-*`, `F-03`/`F-05`/`Q4`/`Q17`)

| Test ID | 검증 내용 | 기대 결과 | 테스트 파일 |
|---|---|---|---|
| `T-GEO-01` | 4점 Homography 정/역투영 | 꼭짓점 → `(0,0)`, `(W,0)`, `(W,H)`, `(0,H)` 오차 `< 0.5cm` | `test_geometry.py` |
| `T-GEO-02` | 비정상/일직선 4점 및 중복 다각형 검증 | `validate_polygon` / `compute_homography` 예외 발생 | `test_geometry.py` |
| `T-GEO-03` | 오목(L자) 다각형 ray-casting & 부호 거리 | 오목 외부 음수(`-`), 내부 양수(`+`), 경계 `0` | `test_geometry.py` |
| `T-GEO-04` | 접지점 우선 추출(bbox 하단 중앙 vs 마스크 바닥) | 상단 돌출 무시, 마스크 최하단 대역 중심점 사용 | `test_geometry.py` |
| `T-GEO-05` | `KEEP_IN` 마진/`BOUNDARY` 걸침/위반 | `dist>=margin` `NORMAL`, `-tol<=dist<margin` `BOUNDARY`, `<-tol` `VIOLATION_CANDIDATE` | `test_geometry.py` |
| `T-GEO-06` | `KEEP_OUT` 마진 침범 | `dist > -margin` `VIOLATION_CANDIDATE` | `test_geometry.py` |
| `T-GEO-07` | 미보정 카메라 fallback | `calibration_missing=True` 경고 플래그 설정 | `test_geometry.py` |
| `T-GEO-08` | `ABSENCE_WATCH` 수량 `3→2→0` (`Q3`, `UC-05`) | `3` `NORMAL`, `2` `LOW_QUANTITY/CAUTION`, `0` `FULL_ABSENCE`(`PRIORITY` or `NEEDS_REVIEW`) | `test_geometry.py` |
| `T-GEO-09` | 단일 프레임 다중 구역 팬아웃 (`Q15`) | 서로 다른 규칙 구역에 동시 정확 판정 | `test_geometry.py` |

### C. 인증 · RBAC · 멀티테넌트 · 감사 로그 (`T-SEC-*`, `F-14`/`Q22`/`Q36`)

| Test ID | 검증 내용 | 기대 결과 | 테스트 파일 |
|---|---|---|---|
| `T-SEC-01` | 로그인/토큰 재발급/로그아웃 | Access/Refresh 타입 혼용 차단(`401`), 로그아웃 감사 로그 기록 | `test_auth_rbac.py` |
| `T-SEC-02` | 연속 5회 로그인 실패 잠금 (`Q36`) | 5회 실패 시 `423 Locked` + `LOGIN_FAILED` 감사 기록 | `test_auth_rbac.py` |
| `T-SEC-03` | `VIEWER` 읽기 전용 강제 | 모든 쓰기/감사/보존/데모 API `403` | `test_auth_rbac.py` |
| `T-SEC-04` | `ZONE_ASSIGNEE` 권한 경계 (`Q22`) | 오탐 직접 확정/`PRIORITY` 직접 종결 불가(결재 상신 경유) | `test_auth_rbac.py` |
| `T-SEC-05` | `site_id` 테넌트 격리 | 타 사업장 구역/이벤트/자산 조회 시 `404` | `test_auth_rbac.py` |
| `T-SEC-06` | `audit_logs` append-only | `DELETE`/`PATCH /audit-logs` 허용 안 됨(`404`/`405`) | `test_auth_rbac.py` |

### D. 점검 수집 · 재확인 · 상태 머신 · 알림 (`T-INSP-*`, `F-02`/`F-06`~`F-09`/`UC-01`~`UC-09`)

| Test ID | 검증 내용 | 기대 결과 | 테스트 파일 |
|---|---|---|---|
| `T-INSP-01` | `idempotency_key` 중복 방지 | 재전송 시 `duplicate=true`, DB 중복 `0건` | `test_inspection_events.py` |
| `T-INSP-02` | 업로드 용량/빈 파일/잘못된 Edge 토큰 | 빈 파일 `422`, `20MB` 초과 `413`, 오토큰 `401` | `test_inspection_events.py` |
| `T-INSP-03` | `UC-01`/`UC-02` `KEEP_OUT` → `PRIORITY` | 두 번째 관측에서 알림(`is_provisional_alert=false`), SSE 브로커 전파 | `test_inspection_events.py` |
| `T-INSP-04` | `UC-03` 비상구 해소 시 자동 종결 금지 | `PRIORITY` → `POST_ACTION_PENDING` (자동 `RESOLVED` 금지) | `test_inspection_events.py` |
| `T-INSP-05` | `UC-04` 소화기 부재 / `UC-05` 말통 `3→2→0` | `소화기존-03`(`is_priority_safety=true`) `FULL_ABSENCE`→`PRIORITY`(일반 필수품은 `NEEDS_REVIEW`), `LOW_QUANTITY` 자동 종결 허용, `FULL_ABSENCE` 미허용 | `test_inspection_events.py` |
| `T-INSP-06` | `UC-06` 경계 걸침 / `UC-07` 재확인 불가 / `UC-08` 장애 | `BOUNDARY`(위반 제외), `UNVERIFIABLE`(정상 치환 금지), `INSPECTION_UNAVAILABLE` | `test_inspection_events.py` |
| `T-INSP-07` | `UC-09` `IN_USE`/`MOVING_WORK` 2시간 TTL | `human_reason` 및 `valid_until`(~+2h) 저장 | `test_inspection_events.py` |
| `T-INSP-08` | 운영 시간표 가드 (`Q21`/`Q35`) | 우선 구역 `24h`, 일반 구역 일요일 `RECORD_ONLY`(알림 생략) | `test_inspection_events.py` |
| `T-INSP-09` | 중복 이벤트 병합 & 쿨다운 (`Q15`) | 열린 이벤트 `occurrence_count++`, 쿨다운 내 재오픈 억제 | `test_inspection_events.py` |

### E. 공통 전자결재 엔진 (`T-APP-*`, `F-15`/`UC-11`/`Q23`~`Q28`/`Q32`~`Q34`)

| Test ID | 검증 내용 | 기대 결과 | 테스트 파일 |
|---|---|---|---|
| `T-APP-01` | 11종 `Q34` 템플릿 및 `Draft` 병행 | 승인 전 기존 `ACTIVE` 규칙 값 유지 | `test_approvals_f15.py` |
| `T-APP-02` | `4-eyes` 본인 승인/반려 차단 | 기안자 승인·반려 시 `403` | `test_approvals_f15.py` |
| `T-APP-03` | 반려 사유 필수 / 회수 시점 제한 / 재상신 `v2` | 빈 사유 `422`, 첫 결재 후 회수 `400`, 재상신 `revision_no=2` | `test_approvals_f15.py` |
| `T-APP-04` | 낙관적 락 충돌(`409`) vs `NOTIFY_ONLY` 메모 | 버전 변경 후 승인 시 `409`; 메모 수정은 버전 미증가 | `test_approvals_f15.py` |
| `T-APP-05` | 안전 JSON 전결 DSL (`eval` 금지) | `eq`/`in`/`and`/`or` 정상 평가, 비허용 키/연산자 `False` | `test_approvals_f15.py` |
| `T-APP-06` | 기간 지정 대결 위임 이중 기록 | 원결재자/대결자 동시 기록 | `test_approvals_f15.py` |
| `T-APP-07` | 미결 에스컬레이션 & `FIELD_MANAGER` 폴백 | 원 행 `ESCALATED` 보존 + 새 행 추가(자동 승인 금지), `SITE_ADMIN` 폴백 | `test_approvals_f15.py` |
| `T-APP-08` | 최종 승인 SHA-256 불변 스냅샷 & `REPORT_OFFICIAL` pin | 스냅샷 해시 일치, 보고서 인용 증빙 `is_pinned=true` | `test_approvals_f15.py` |
| `T-APP-09` | 병렬 `AGREE` 전원 동의 검증 | 1명만 승인 시 미진행, 전원 승인 시 다음 단계 활성 | `test_approvals_f15.py` |

### F. 보고서 · 교육 · 로컬 LLM · 데이터셋 · 보존 (`T-LLM-*`/`T-REP-*`, `F-10`~`F-14`/`UC-10`)

| Test ID | 검증 내용 | 기대 결과 | 테스트 파일 |
|---|---|---|---|
| `T-REP-01` | 정상률 산식(`normal/(total-unavail-boundary)`) & 0분모 | 정확 소수 계산, 분모 `0` 시 `None`, `CALENDAR_YEAR` `01-01~12-31` | `test_llm_reports_admin.py` |
| `T-REP-02` | CSV 내보내기 및 법정 참고 면책 문구 | `# 법정 점검 미대체 고지` 헤더 포함 | `test_llm_reports_admin.py` |
| `T-EDU-01` | `F-11` 교육 이력 즉시 반영 + 사후 통보 감사 | `TRAINING_RECORD_NOTIFY_ONLY` 감사 로그 기록 | `test_llm_reports_admin.py` |
| `T-LLM-01` | `F-12a` 자연어 allowlist 조회 (`egress=0`) | 정상 조회 통과, DDL/DML/`UNION`/민감 테이블 차단 | `test_llm_reports_admin.py` |
| `T-LLM-02` | `F-12b` LLM 설정 초안 → `F-15` 승인 전 미반영 | 직접 저장 차단, `LLM_CONFIG` 승인 후에만 적용 | `test_llm_reports_admin.py` |
| `T-DS-01` | 맞춤 데이터셋 `is_synthetic=true` + `test` 차단 | `422` 거부, `train`/`val` 허용 | `test_llm_reports_admin.py` |
| `T-RET-01` | 30일 보관 정리 (보고서 사진 1년, 보고서 PDF 3년) | 만료 비고정 증빙 `410 Gone`, 고정 증빙 `200 OK` | `test_llm_reports_admin.py` |
| `T-DS-02` | AI-Hub `510` / Roboflow 리매핑·분할 검증 | `test_dataset_pipeline.py` 13건 통과 (`image-search/` 차단, `UA-02/04`·`UC-18/19/20` 필터, `UC-18` 빈 라벨 보존, `SO-22` 수동 선별 jsonl, 래퍼 CLI 플래그 검증 포함) | `test_dataset_pipeline.py` |

### G. Edge `edge_outbox` (`T-EDGE-*`)

| Test ID | 검증 내용 | 기대 결과 | 테스트 파일 |
|---|---|---|---|
| `T-EDGE-01` | `max_rows` / `max_bytes` 우선순위 FIFO 정리 | 저우선 행 먼저 삭제, `PRIORITY` 보존 | `test_edge_agent.py` |
| `T-EDGE-02` | `idempotency_key` 결정론성 | 동일 입력 → 동일 키 | `test_edge_agent.py` |
| `T-EDGE-03` | 실패 지수 백오프 `(2, 5, 15, 60)` | 재시도 횟수 증가에 따라 지연 상승 및 `60s` 상한 | `test_edge_agent.py` |
| `T-EDGE-04` | `flush()` 성공/실패 HTTP 처리 | `200` 시 `synced_at` 기록, 오류 시 대기 유지+백오프 | `test_edge_agent.py` |

### H. 프론트엔드 UI & API 클라이언트 (`T-FE-*`)

| Test ID | 검증 내용 | 기대 결과 | 테스트 파일 |
|---|---|---|---|
| `T-FE-01` | `formatKST` / 세션 저장·삭제 / `apiFetch` 에러 처리 | KST 표시, `401` 시 세션 삭제 | `api.test.ts` |
| `T-FE-02` | `AlertBadge` 3단계 색+아이콘+텍스트 / `StatusBadge` | `우선 확인`/`확인 필요`/`주의` 텍스트+아이콘 | `components.test.tsx` |
| `T-FE-03` | `AuthImage` HTTP `410` 만료 플레이스홀더 | 파기 안내 문구 표시 | `components.test.tsx` |
| `T-FE-04` | Demo/Prod 모드별 `LoginPage`, `DemoControlBar`, `Layout` | `T-MODE-09`~`11` 충족 | `runtime_mode.test.tsx` |
| `T-FE-05` | Mock Fetch 기반 `DashboardPage` / `ReportsPage` / 한국어 정책 배지 | `MANDATORY`/`NOTIFY_ONLY`/`EXEMPT`/`EVENT_ENDED` 한글 표시, 운영 대시보드 데모 바 미표시 | `dashboard_and_status.test.tsx` |
| `T-FE-06` | `apiFetch` `/auth/refresh` 자동 재시도 & `Layout` RBAC 네비 필터링 | `401` 시 single-flight 토큰 갱신 후 재요청 성공, `VIEWER` 역할에 관리/보정/결재 설정 메뉴 미노출 | `auth_refresh_and_rbac.test.tsx` |

### I. TDD Mock 드라이브 · 모듈 · 개선 검증 (`T-MOCK-*`)

| Test ID | 검증 내용 | 기대 결과 | 테스트 파일 |
|---|---|---|---|
| `T-MOCK-01` | `MockStorageDrive` (quota/읽기 장애/보존 정리) | 용량 초과 `OSError`, 장애 전파, `is_pinned=true` 보존 | `test_mock_drivers_and_improvements.py` |
| `T-MOCK-02` | `MockCameraDrive` + `MockDetectorDriver` + `manual_recheck` | 오프라인 `MOCK_CAMERA_OFFLINE`, 재확인 실패 `UNVERIFIABLE`, 성공 `DETECTED` | `test_mock_drivers_and_improvements.py` |
| `T-MOCK-03` | `MockSegmenterDriver` / `MockNotifierDriver` / 운영 Strict 차단 | `ALLOW_MOCK_FALLBACK=false` 시 `mobilesam`/`onnx`/`minio` `RuntimeError`, Slack/SMTP `FAILED` | `test_mock_drivers_and_improvements.py` |
| `T-MOCK-04` | `LocalLLMAdapter` Ollama 재시도 및 무폴백 가드 | 스키마 불일치 시 최대 2회 재시도, 연속 실패 `RuntimeError` | `test_mock_drivers_and_improvements.py` |
| `T-MOCK-05` | `MockLLMDriver` + `LLM_DRAFT` 승인 시 규칙 실반영 | 악성 프롬프트 차단, 승인 전 유지 → 승인 후 `ZoneRule.safety_margin_cm` 및 `version+1` 반영 | `test_mock_drivers_and_improvements.py` |
| `T-MOCK-06` | `zone_id` 요약 집계, `UC-09` TTL 만료, `worker-cv` 재확인 | `compute_report_summary(zone_id)` 정상 집계, 만료 `IN_USE` 자동 해제, `cv` 큐 재확인 | `test_mock_drivers_and_improvements.py` |
| `T-MOCK-07` | `MockHttpTransport` Edge Flush & `priority` 메타 보존 | `asset_local_path` → `image_base64` 자동 동봉, 저우선 파일·행 정리 시 고우선 메타 보존 | `test_mock_drivers_and_improvements.py` |

### J. Wave 2 미구현·미일치 해소 검증 (`T-W2-*`)

| Test ID | 검증 내용 | 기대 결과 | 테스트 파일 |
|---|---|---|---|
| `T-W2-01` | Alembic `0001_initial` → `0002_report_pdf` 마이그레이션 왕복 & 드리프트 체크 | `upgrade head` / `check` / `downgrade base` / `upgrade head` 전부 exit 0 | `test_improvements_wave2.py` |
| `T-W2-02` | `REPORT_OFFICIAL` 최종 승인 PDF 생성 및 다운로드 API | `%PDF-1.4` 생성, `reports.pdf_asset_id` 기록, `assets-persistent`·`is_pinned=true`, `GET /reports/{id}/pdf` | `test_improvements_wave2.py` |
| `T-W2-03` | `POST /zones/validate-polygon` 실검증 | 정상 면적/bbox 반환, 자기교차·꼭짓점 부족·프레임 초과 감지 | `test_improvements_wave2.py` |
| `T-W2-04` | `polygon_area` & `bbox_outside_ratio` | 내부 `0.0`, 외부 `1.0`, 걸침 `0.4~0.6` | `test_improvements_wave2.py` |
| `T-W2-05` | `weights_sha256`, `outside_ratio`, Pillow `face_blur_enabled` | 가중치 SHA-256 일치, `outside_ratio` 저장, `blur_applied=true` 및 픽셀 바이트 변형 | `test_improvements_wave2.py` |
| `T-W2-06` | MinIO 2버킷 매핑 & `onnx`/`mobilesam` fail-closed | `evidence`/`assets-persistent` 라우팅, 레거시 오버라이드, 가중치 누락 시 `RuntimeError` | `test_improvements_wave2.py` |

### K. 운영 하드닝 검증 (`T-PROD-*`)

| Test ID | 검증 내용 | 기대 결과 | 테스트 파일 |
|---|---|---|---|
| `T-PROD-01` | `/readyz` 실제 DB `SELECT 1` 프로브 & 보안 헤더/`X-Request-ID` | 정상 `200`, DB 장애 `503`, `nosniff`/`DENY`/`no-store` 헤더 확인 | `test_production_hardening.py` |
| `T-PROD-02` | 운영 `CORS="*"` 차단 & 미처리 예외 마스킹 | `validate_runtime_safety()` 차단, `500` 응답 내부 트레이스 은닉 | `test_production_hardening.py` |
| `T-PROD-03` | `worker_entry.py` `cv` 큐 `bucket` 전달 | `storage.read_bytes(..., bucket=asset.bucket)` 호출 확인 | `test_production_hardening.py` |
| `T-PROD-04` | Dockerfile / Nginx / PostgreSQL 하드닝 / Compose 정합성 | 비루트 `USER`, `alembic/` 포함, SPA `try_files`, `limit_req`, `REVOKE`, `migrator` | `test_production_hardening.py` |
| `T-PROD-05` | `llm_ro` ↔ `v_llm_*` 최소 노출 뷰 통일 | `v_llm_events`/`v_llm_zones`/`v_llm_inspections` 존재, 원본 테이블 미참조, `occurrence_count`/`error_code`/`absence_subtype` 반영 | `test_production_hardening.py` |
| `T-PROD-06` | Phase A 태그 고정·버킷·preflight·vite·CI | `:latest` 제거, `MINIO_BUCKET_*` 명시, `LLM_RO_DATABASE_URL` 검증, `/readyz` 프록시, `.github/workflows/ci.yml` | `test_production_hardening.py` |

### L. Wave 3 보안·백업·학습 툴킷 검증 (`T-W3-*`)

| Test ID | 검증 내용 | 기대 결과 | 테스트 파일 |
|---|---|---|---|
| `T-W3-01` | JWT `jti` 폐기 + Refresh Rotation (`0004_revoked_tokens`) | `/auth/refresh` 이전 토큰 `401`, `/auth/logout` access/refresh 동시 `401` | `test_wave3_hardening.py` |
| `T-W3-02` | `custom-datasets` `asset_id` / `/export` / `/from-false-positives` | 미존재 `asset_id` `404`, 승인 `FALSE_POSITIVE` → `train` `retrain_pool` 생성 | `test_wave3_hardening.py` |
| `T-W3-03` | `pdf_builder.py` 한글 TTF 탐색 + `%PDF-1.4` 폴백 | `find_korean_ttf()` 검출 및 `reportlab` 미설치 시 `%PDF-1.4` 정상 발행 | `test_wave3_hardening.py` |
| `T-W3-04` | Edge RTSP fail-closed & `systemd` 유닛 | `RTSP_URL`/cv2 미비 시 fail-closed 에러, `WatchdogSec=180`/`User=edgeuser` | `test_wave3_hardening.py` |
| `T-W3-05` | TLS 템플릿 / `--check-compose` / `backup_restore.sh` / `gitleaks` CI | `:latest` 탐지, `TLSv1.2/1.3`+`HSTS`, CI `gitleaks`·`--audit-level=critical` | `test_wave3_hardening.py` |
| `T-W3-06` | `scripts/training/` Replay Buffer·Q7·승격 게이트·SHA-256 | `test` 혼입 차단, 합성 상한 제어, 안전 클래스 Recall 하락 거부 | `test_training_pipeline.py` |
