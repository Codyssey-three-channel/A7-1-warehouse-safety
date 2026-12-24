# 04. 서브 아키텍처 (Sub-Architectures)

- **문서 버전:** v1.4 (`Q1`~`Q42` 반영)
- **상위 문서:** [`./README.md`](./README.md) · [`./03_system_architecture.md`](./03_system_architecture.md)

6개 핵심 서브시스템의 내부 컴포넌트 구조와 인터페이스 경계를 정의합니다.

---

## 4.1 Edge 수집 · 1차 추론 · `edge_outbox` 서브 아키텍처 (`Q13`)

```text
[Source Adapter]                [Inference Pipeline]              [Reliable Sync]
UPLOAD / VIDEO / MOCK_RTSP ──► Preprocessor (640px, CLAHE, ──► EdgeOutbox (SQLite)
/ NVR(P2)                      블러 옵션 OFF)                  - idempotency_key
      │                            │                           - captured_at (UTC)
      ▼                            ▼                           - local image path
Heartbeat / Error ───────► DetectorAdapter (1회 추론)          - retry_count / backoff
      │                     + 3상태 분류 (D / ND / AMB)                │
      └──────────────────────────►│                                   ▼
                                   └──► SyncWorker ──(HTTPS + Edge Token)──► POST /edge/ingest
                                                                      (2xx 시 로컬 삭제)
```

- **단절 대응 (`store-and-forward`):**
  - 중앙 연결 실패 시 지수 백오프(예: `2s → 5s → 15s → 60s` `[임시 프리셋]`)로 재시도.
  - 버퍼 상한(`Q36`, `[임시 프리셋]`): **최대 `2GB` 또는 `10,000건`**. 초과 시 저우선 `RAW` 이미지부터 오래된 순(FIFO) 정리, `PRIORITY` 후보 메타데이터 최우선 보존 + `buffer_overflow` 경보 기록.
  - NTP 시계 동기화 상태를 주기적으로 체크해 `clock_skew_ms`를 함께 보고(`30초` 초과 시 `CLOCK_SKEW_WARNING`, `Q36`).
- **원본 프레임 선업로드 (`Q29`):** Edge 인바운드 `0` 원칙을 유지하기 위해, `AMBIGUOUS` 판정일 때만 `POST /edge/ingest` 페이로드에 원본(`1080p+`) 프레임을 함께 첨부해 중앙 MinIO에 선업로드한다(정상 프레임은 `640px`만 전송).

---

## 4.2 CV 탐지 · 세그멘테이션 · 재확인 · 기하 서브 아키텍처 (`Q1`, `Q4`, `Q15`~`Q18`)

```text
                ┌────────────────────────────────────────────────────┐
                │                 Adapter Registry                   │
                │  • DetectorAdapter: YOLOv8n-PT(기본 0.40)          │
                │                     | YOLO26s-ONNX | Mock  (Q1/Q38)│
                │  • SegmenterAdapter: MobileSAM(기본) | Mock (Q39)  │
                │  • NVRAdapter: UploadedOrig(P0) | RealNVR(P2)      │
                └────────────────────────────────────────────────────┘
                                          │
          ┌───────────────────────────────┼───────────────────────────────┐
          ▼                               ▼                               ▼
[3-State Classifier]             [Recheck Worker (Celery)]      [Geometry & Qty Engine]
• conf_threshold / ambiguous     • 640px→원본 1080p+ 요청        • 바닥 4점 Homography H
  구간 [임시 프리셋/평가 조정]    • 타임아웃 시 UNVERIFIABLE      • 접지점 우선 (마스크 바닥
• 박스 최소 면적 · 블러/조도      • quality_features_json 적재      / bbox 하단 중앙)
• 직전 대비 급작 소실 검출          (P2 경량 ML 점수 모델 대비)    • safety_margin_cm · '걸침'
                                                                • expected_qty 비교
```

- **모듈 경계 규칙:**
  - `GeometryEngine`은 순수 함수/라이브러리로 구현해 DB·CV 의존성 없이 단위 테스트(내부/외부/걸침/오목 다각형/미보정 fallback)가 가능하게 한다.
  - `ModelRegistry`는 `(model_id, model_version, weights_sha256, conf_threshold, ambiguous_low, ambiguous_high)`를 매 `inspections` 행에 기록해 재현성을 보장한다. *(파인튜닝·추가 학습·섀도우 검증·`F-15` 승격/롤백 절차는 [`../fine_tuning_and_continual_learning_plan.md`](../fine_tuning_and_continual_learning_plan.md) 참고)*
  - **스냅샷 우선(`Q16`):** 트래커 인터페이스(`TrackerAdapter`)는 P2 확장 슬롯으로만 두고 MVP는 스냅샷 판정으로 고정한다.
  - **온디맨드 메모리 보호 (`Q41`):** `worker-cv` 동시성 `1` 고정, **`MobileSAM`은 클릭 요청 시 로드 → 유휴 `60s` 언로드**, `YOLOv8n` 운영 추론은 **`ONNX Runtime` 우선 최적화** 검토(PyTorch 대비 경량).

---

## 4.3 이벤트 상태 머신 · 안전 알림 · 다채널 · SSE 서브 아키텍처 (`Q2`, `Q8`, `Q14`, `Q15`, `Q21`)

```text
[Inspection/Recheck Result]
          │
          ▼
[Schedule Guard] ──(일반 구역 비작업 시간)──► 기록만 저장 (알림 Skip)
          │ (알림 활성)
          ▼
[Event Engine]
  ├─ Dedup/Merge: 열린 이벤트 → occurrence_count++, 증거 누적
  ├─ Cooldown: 종결 후 cooldown_sec 이내 억제 (우선 구역 0 허용)
  ├─ Auto-Resolve: EVENT_ENDED + '주의'(allow_auto_resolve) → RESOLVED
  ├─ Approval Gate: 오탐/'우선 확인' 종결 → F-15 승인 시 전이
  └─ State History: append-only 전이 기록
          │
          ▼
[Alert Dispatcher]
  ├─ Redis Pub/Sub ──► FastAPI SSE (/api/v1/events/stream) ──► 브라우저
  └─ Celery Notification Task ──► NotifierAdapter (Slack 웹훅 / SMTP 이메일, P1 · Q39)
                                   └─ 실패 시 재시도 + notification_deliveries 기록
          ▲
          │
[Celery Beat Timers]
  • 지속 부재 30분 초과 → '확인 필요' 경고 유지
  • IN_USE / MOVING_WORK 2시간 TTL 만료 → 자동 재점검 이벤트 생성
  • 미확인 재알림 · 상위 승격 (BACKUP → SAFETY_OFFICER → FIELD_MANAGER)
```

- **SSE 다중 워커 정합성:** FastAPI 인스턴스가 여러 개여도 `Redis Pub/Sub`을 통해 모든 클라이언트 스트림에 일관되게 푸시한다. 클라이언트는 재연결 시 `Last-Event-ID`(또는 `since` 타임스탬프)로 누락 건을 REST API로 보충 조회한다.

---

## 4.4 공통 전자결재 (`ApprovalWorkflow` / `F-15`) 서브 아키텍처 (`Q23`~`Q28`)

```text
[Domain Services]
  Sector / ZoneRule / Calibration / Object / Report / Event(Close·FP) / LLM Draft
          │
          ▼ submit(doc_type, target, target_version, draft_payload)
[Policy Resolver] ──► approval_templates 매칭 (doc_type, zone_id, importance)
          ├─ EXEMPT        → 즉시 반영
          ├─ NOTIFY_ONLY   → 즉시 반영 + approval_steps(NOTIFIED) 발송
          └─ MANDATORY     → approval_requests(PENDING) + approval_steps 스냅샷 고정
                                   │
                    ┌──────────────┼──────────────┐
                    ▼              ▼              ▼
             [Guard Chain]   [Step Engine]   [Beat Escalator]
             • 4-eyes 차단   • REVIEW(순차)   • due_at 초과
             • 대결 기간 검증 • AGREE(병렬전원)  리마인드+상위승격
             • 반려 사유 필수 • DELEGATED_FINAL  (자동 승인 금지)
             • 첫 결재 전 회수• FINAL_APPROVE
                                   │ (최종 승인 트랜잭션)
                                   ▼
                          [Apply & Snapshot Worker]
                          1. target_version 낙관적 락 검증 (불일치 → 409)
                          2. 도메인 handler 실행 (ACTIVE 반영 / 이벤트 종결)
                          3. approval_snapshots (JSON + SHA-256) 불변 저장
                          4. audit_logs 기록 + 참조(CC)/기안자 통보
```

- **도메인 핸들러 레지스트리(Strategy 패턴):** `doc_type`별 `validate_draft()`, `apply_approved()`, `build_diff()` 인터페이스를 등록해 신규 결재 대상 추가 시 엔진 코어를 수정하지 않는다.
- **불변성 & 에스컬레이션(`Q33`):** `approval_snapshots`는 `UPDATE`/`DELETE` 금지 권한으로 보호(공식 보고서는 P1 PDF 동시 저장, `is_pinned`). 미결 `due_at` 초과 시 원 `approval_steps` 행은 **`status='ESCALATED'`**로 보존하고 상위 결재자용 **새 행 추가**.
- **전결 조건식 DSL(`Q33`):** `eval` 금지. 허용 키(`doc_type`, `alert_level`, `importance`, `is_priority_safety`)와 연산자(`eq`, `in`, `and`, `or`)만 평가하는 안전 JSON 규칙 엔진을 사용한다.

---

## 4.5 내부(로컬) 소형 LLM 게이트웨이 서브 아키텍처 (`Q19`, `Q9`, `Q27`)

```text
[사용자 질문 / 설정 요청]
          │
          ▼
[Prompt Builder]  ← 허용 스키마 메타데이터만 주입 (이미지·개인정보·타 site 미주입)
          │
          ▼
[LLMAdapter] ──► 내부 로컬 서빙 (Ollama: Gemma 소형 모델, Q39 · Mock 병행)
                 * 외부 인터넷 Egress 완전 차단
          │
          ▼ (원시 텍스트 응답)
[JSON Schema Validator] ──(실패 시 최대 2회 교정 프롬프트 재시도)──► 오류 안내 반환
          │
     ┌────┴──────────────────────┐
     ▼ (F-12a 조회, P1)           ▼ (F-12b 설정 초안, P2)
[Query Plan Allowlist 검증]   [Config Draft Diff 검증]
• 허용 테이블/컬럼/연산자만     • 허용 엔티티/필드만
• site_id 강제 주입            • 직접 DB 반영 금지
• LIMIT/Timeout 강제           • approval_requests(LLM_CONFIG) 상신
     ▼                           ▼
[PostgreSQL llm_ro 계정]       [F-15 공통 결재라인 (4-eyes)]
(SELECT 전용 · read_only)
```

- **소형 모델 안정성 · 메모리 대책 (`Q41`):** JSON 모드/Grammar 제약(서빙 엔진 지원 시) + 서버 측 결정론적 검증 + 파라미터화된 쿼리 빌더(LLM이 원시 SQL 문자열을 실행하지 않음; **AST가 아닌 구조화된 JSON 조회 계획 → 서버가 안전 SQL 생성**). 서빙 시 **`OLLAMA_KEEP_ALIVE=2m` + `num_ctx=4096` 기본 제한**을 적용하고, 권장 GPU 서버는 **`gemma3:4b` Q4_K_M**, 소형 CPU 환경은 **`gemma3:1b` Q4_K_M** 또는 `MockLLMAdapter`로 전환한다.

---

## 4.6 스토리지 · 인증/RBAC · 감사 로그 서브 아키텍처 (`Q11`, `Q14`, `Q22`)

- **MinIO 버킷 레이아웃 (`[설계 예시]`):**
  - `evidence/{site_id}/{yyyy}/{mm}/{dd}/{kind}/{asset_id}.{ext}`
  - `kind`: `raw` / `overlay` / `recheck` / `ref` / `action` / `custom_sample`
  - **보존 (`Q30`):** MinIO ILM(Lifecycle) `90일` 만료 자동 삭제(설정값 동기화). 단, **공식 승인 보고서(`approval_snapshots`)가 인용한 증빙은 `is_pinned=true`로 파기 제외**하고 `custom_sample`/`ref`/`reports-pdf`는 영구 버킷(`assets-persistent`)에 보관한다.
  - **접근 (`Q30`):** 클라이언트에 버킷 공개 URL 및 MinIO `9000` 포트 노출 전면 금지 — **FastAPI 스트리밍 프록시(`GET /api/v1/assets/{id}/content`, RBAC + `site_id` 검증)로 단일화**한다.
- **인증/RBAC (`Q36`):**
  - `JWT`(`Access 30분` + `Refresh 7일` HttpOnly 쿠키), 연속 **`5회` 실패 시 `15분` 잠금**. Edge는 별도 `Edge Token` + (운영) `mTLS`.
  - FastAPI 의존성 주입(`require_roles(...)`, `enforce_site_scope(...)`)으로 모든 엔드포인트 일괄 적용.
- **감사 로그:**
  - 서비스 레이어 Interceptor/Helper로 `before_json`/`after_json` 기록(비밀 필드 자동 마스킹).
  - PostgreSQL `app_rw` 역할에 `audit_logs`의 `INSERT`/`SELECT`만 부여(`UPDATE`/`DELETE` `REVOKE`).
