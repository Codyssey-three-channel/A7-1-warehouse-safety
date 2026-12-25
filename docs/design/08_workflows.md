# 08. 워크플로우 & 시퀀스 설계 (Workflows: W-1 ~ W-8)

- **문서 버전:** v1.4 (`Q1`~`Q42` 반영)
- **상위 문서:** [`./README.md`](./README.md) · [`./07_pipelines.md`](./07_pipelines.md)

---

## W-1. `'우선 확인'` 잠정 알림 → 확인 → 조치 → 결재 종결 (`UC-01`~`UC-03`)

```mermaid
sequenceDiagram
    participant E as Edge
    participant S as 중앙 API/Worker
    participant A as 구역 담당자(PRIMARY)
    participant O as 안전 담당자
    participant W as F-15 결재 엔진
    E->>S: POST /edge/ingest (KEEP_OUT 막힘/사람/위험물)
    S->>S: EVENT 생성 (ALERT_OPEN, PRIORITY, 잠정=true)
    S-->>A: SSE 즉시 푸시 (결재 예외)
    S-->>O: 외부 채널 알림 (P1)
    A->>S: POST /events/{id}/ack → ACKNOWLEDGED
    A->>S: POST /events/{id}/actions (조치·증빙) → IN_PROGRESS
    S->>S: 현장 해소 관측 → EVENT_ENDED → POST_ACTION_PENDING (자동 종결 금지)
    A->>W: [우선 확인 종결] 결재 상신 (POST /approvals)
    O->>W: 검토·승인 (4-eyes: 기안자 ≠ 결재자)
    W->>S: 최종 승인 → RESOLVED + approval_snapshots(SHA-256)
```

---

## W-2. 정위치 부재 30분 경고 & `'사용 중'`/`'이동 작업'` 2시간 TTL (`UC-04`, `UC-09`)

1. 필수 물품 미탐지(`FULL_ABSENCE`) → 일반 품목은 후보 기록 + 타이머 시작.
2. `30분` `[임시 프리셋]`(또는 `allowed_absence_sec`) 이상 계속 미탐지 → **`'확인 필요'`** 경고 유지(작업 시간대만 알림 발송).
3. 담당자가 `IN_USE` 또는 `MOVING_WORK` 선택 + `valid_until = now + 2시간` (`Q21`) 저장 → TTL 동안 추가 경고 억제(1회 이상 연장 가능, 감사 로그 기록).
4. **TTL 만료 시(Beat):** 자동으로 재점검 스케줄 트리거 → 여전히 미탐지이면 **`'확인 필요'`** 재활성화.
5. 오탐 요청(`FP_REQUEST`) 시 직접 종결되지 않고 `F-15`(`FALSE_POSITIVE`, `MANDATORY`) 결재 상신.

---

## W-3. 수량 감소(`3 → 2 → 0`) & 경계 `'걸침'` 자동 종결 (`UC-05`, `UC-06`)

```text
[말통 expected_qty=3]
  qty=3 → NORMAL
  qty=2 → LOW_QUANTITY / '주의'(보충 필요) ──(qty=3 보충 관측)──► 자동 RESOLVED
  qty=0 → FULL_ABSENCE / 우선 품목 '우선 확인' (사후 처리 + 결재 종결 필수)

[박스 1/3 돌출, 접지점이 마진 근처]
  → BOUNDARY ('걸침', '주의', 위반 건수 제외)
  ──(다음 점검에서 NORMAL 관측)──► allow_auto_resolve=true → 자동 RESOLVED
```

---

## W-4. 애매함 비동기 2단계 재확인 & Edge 단절/복구 (`UC-07`, `UC-08`)

```mermaid
sequenceDiagram
    participant E as Edge
    participant S as 중앙 API / MinIO
    participant Q as Redis/Celery (cv.recheck)
    participant DB as PostgreSQL
    E->>S: POST /edge/ingest (640px AMBIGUOUS + 원본 1080p+ 선업로드, Q29)
    S->>DB: 1차 AMBIGUOUS 저장 (즉시)
    S->>Q: 재확인 태스크 발행
    Q->>S: MinIO에서 선업로드 원본(1080p+) 로드
    alt 원본 로드 + 재추론 성공
        S-->>Q: 원본 프레임
        Q->>DB: 명확 결과 갱신 (is_rechecked=true)
    else 타임아웃 / 조회 실패 / 여전히 모호
        Q->>DB: UNVERIFIABLE 또는 NEEDS_REVIEW ('확인 필요', 정상 치환 금지)
    end
```

**Edge 단절 시(`UC-08`):**
1. 중앙 API 응답 실패 → Edge가 `edge_outbox`에 영속 저장(`priority` 기반 정렬).
2. 중앙은 `heartbeat_timeout` 초과 시 `INSPECTION_UNAVAILABLE` + 대시보드 장애 배너 표시.
3. 연결 복구 → 오래된 `captured_at` 순 재전송(`idempotency_key`로 중복 저장 `0`건).

---

## W-5. 공통 전자결재(`F-15`) 전체 흐름 (`UC-11`, `Q23`~`Q28`)

```mermaid
stateDiagram-v2
    [*] --> DRAFT: 초안 작성 (기존 ACTIVE 유지)
    DRAFT --> PENDING: 상신 (결재선 스냅샷 고정)
    PENDING --> WITHDRAWN: 기안자 회수 (첫 결재 전만)
    PENDING --> PENDING: 순차 REVIEW / 병렬 AGREE(전원동의) / 대결 / 미결 승격
    PENDING --> REJECTED: 반려 (사유 필수)
    REJECTED --> PENDING: 수정 후 재상신 (revision_no+1, 이전 연결)
    PENDING --> APPROVED: 최종 결재 또는 전결 조건 충족 (4-eyes 필수)
    APPROVED --> [*]: target_version 검증 → ACTIVE 반영 + SHA-256 불변 스냅샷
```

- **병렬 합의(`AGREE`, P1):** 동일 `step_order`의 합의자 **전원**이 승인해야 다음 단계로 진행(1명이라도 반려 시 전체 `REJECTED`).
- **전결(`DELEGATED_FINAL`, P1):** `eval` 금지 안전 JSON DSL(`doc_type`, `alert_level`, `importance`, `is_priority_safety` + `eq`/`in`/`and`/`or`, `Q33`) 충족 시 후속 단계를 `SKIPPED_BY_DELEGATED` 처리하고 조기 `APPROVED`(단, 기안자 본인 전결 금지).
- **미결 독촉·에스컬레이션(P1, `Q33`·`Q34`):** `due_at` 초과 시 리마인드 → 임계 초과 시 원 `approval_steps` 행을 **`ESCALATED`**로 보존하고 상위 결재자용 **새 행 추가**(**자동 승인 절대 금지**). `FIELD_MANAGER` 기안 시 `SITE_ADMIN` 폴백.
- **충돌 방지 (`Q32`):** 승인 시점 `target_version != 현재 ACTIVE version`이면 `409 Conflict`를 반환해 최신본 기준 재검토·재상신을 유도한다. `memo` 등 `NOTIFY_ONLY` 수정은 `version`을 증가시키지 않아 대기 중 결재 건과 충돌하지 않는다.

---

## W-6. 공식 보고서 확정 & 교육 이력 (`F-10`, `F-11`)

- **공식 보고서:** `SCR-08`에서 기간(주/월/달력연도)·데이터 유형(`INTERNAL_5S`/`LEGAL_REF`) 지정 → `[공식 보고서 결재 상신]`(`Q34`: `기안→합의(SAFETY)→최종(SITE_ADMIN)`, `[48h/24h/72h]`) → `F-15` 승인 → `reports.status=APPROVED` + `approval_snapshots` **JSON+SHA-256 잠금 + PDF 변환 동시 저장(P1, `Q33`) + 인용 증빙 `is_pinned=true` 파기 제외(`Q30`)**. 정정 필요 시 **`revision_no + 1`(`v2`)**로 신규 상신.
- **교육 이력(P1):** 반복 위반 이벤트 연결 → 등록 즉시 DB 반영 + 결재선 **`NOTIFY_ONLY` 사후 통보**(열람 기록만 저장).

---

## W-7. 로컬 소형 LLM 조회 & 설정 초안 (`UC-10`, `F-12`)

- **조회(`F-12a`, P1):** 질문 → 로컬 소형 모델(기본값 `qwen3:4b`) → JSON 조회 계획 검증 → `llm_ro` SELECT 실행 → 결과 + 조건 반환(결재 불필요).
- **설정 초안(`F-12b`, P2):** 요청 → 로컬 LLM diff JSON 초안 → `llm_drafts` 저장 → `[결재 상신]` 클릭 → **`W-5` 공통 결재라인(`LLM_CONFIG`, `4-eyes`)** 승인 후에만 운영 설정 반영.

---

## W-8. 운영 시간대 전환 & 중복 병합·쿨다운 흐름 (`Q15`, `Q21`)

1. 점검 결과 도착 → 해당 `Zone`의 `zone_schedules`를 `captured_at`(KST) 기준으로 평가:
   - `is_priority_safety=true` → 항상 `ALERT_ON`(24h).
   - 일반 구역 + 비작업 시간(`RECORD_ONLY`, 기본 작업 시간 **월~토 `07:00~19:00 KST`**, `Q35`) → `inspections`/`detections` 기록만 저장, 알림 발송·재알림 생략.
2. `ALERT_ON` 구간에서 이상 판정 시:
   - 열린 이벤트 있음 → 병합(`occurrence_count++`, `last_seen_at` 갱신, 증거 누적).
   - 최근 종결 건의 `cooldown_until > captured_at` → 재오픈 억제(우선 구역은 `cooldown_sec=0` 가능).
   - 위 두 조건 외 → 새 이벤트 오픈 + `previous_event_id` 연결 + `P-6` 알림 발송.
