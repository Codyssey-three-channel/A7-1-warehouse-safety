# 현장 안전선 CV 점검 시스템 — 통합 MVP 명세서 (v1.4)

> **먼저 읽을 것:** 아래 내용 가운데 보관 기간, 알림 조건, 외부 LLM 사용 등은 2026-12-22에 바뀌었다. 다른 곳은 [통합 명세](team_spec_2026-12-22.md)가 우선한다.

- **문서 상태:** 초안 v1.4 (`Q1`~`Q42` 반영 — 현장 전용 서버 배치·PC 사양 예산·공개 데이터셋 후보 포함, 팀·현장 최종 승인 전)
- **작성일:** 2026-12-20
- **기준 브랜치:** `arena/e8cfbc49-a7-1-kim-giyeop`
- **선행 문서:** [`decisions_2026-12-20.md`](./decisions_2026-12-20.md), [`design/README.md`](./design/README.md), `2026-12-19.md`, `origin/main` (`4690162`) 인수인계 패키지(`01`~`06`)

> **중요 고지**
> - 본 시스템의 자동 스냅샷 점검은 **법정 안전 점검 및 사람의 현장 확인을 대체하지 않습니다.**
> - 기준 저장소 및 CV 모델은 **팀 미결정(Q1)** 상태이며, 본 명세는 `A7-1-Kim_giyeop` 베이스라인 구현(`Q38`: `Python 3.12`/`FastAPI`/`React 19+Vite+TS`/`YOLOv8n`) 및 12/22 팀 비교를 위한 표준 설계입니다.
> - MVP 기준 사업장 시나리오는 **`연구소 겸 소형 창고`(`Q40`)**이며, 파인튜닝 대상 5종(`cardboard_box`/`wood_crate`/`fire_extinguisher`/`jerrycan`/`hand_cart`) 및 수량 PoC 2종(`jerrycan` 3개·`fire_extinguisher` 2개)을 기준으로 합니다(`Q37`).
> - 실촬영 분리 평가셋으로 검증하기 전에는 모델 성능 수치를 보장하지 않습니다.

---

## 1. 제품 목적 · 계층 · 핵심 원칙

### 1.1 제품 목적
현장 관리자가 사용하는 **내부 안전 점검 지원 도구**로서 두 가지 축으로 동작합니다.
1. **평상시 기록:** 3정 5S와 구역 준수 상태를 주기적으로 관측·기록하고 주간·월간·연간(달력연도) 리포트로 제공하여 감사 대비 및 재교육 근거를 마련합니다.
2. **안전 알림:** 우선 확인이 필요한 상황(통로·비상구·소방설비 막힘, 지정 외 위험물 적치, 안전 구역 진입, 필수 물품 전량 부재 등)을 골라 상주 담당자에게 **`"안전 알림"` 3단계(`주의` / `확인 필요` / `우선 확인`)**로 알립니다.

### 1.2 관리 계층 (멀티테넌트 확장 반영)
```text
Site (사업장, site_id)
  └─ Facility (공장)
       └─ Line (라인)
            └─ Zone (구역: 카메라, 다각형, 규칙, 대상 객체, 담당자, 주기, 알림 정책)
```
- MVP는 **사업장 1곳**을 기준으로 운영하되, 모든 주요 업무 테이블에 `site_id`를 포함해 타 사업장 확장에 대비합니다.

### 1.3 사용자 역할 (RBAC)
| 역할 코드 | 이름 | 핵심 책임 |
|---|---|---|
| `SITE_ADMIN` | 시스템 관리자 | 사업장·계정·RBAC·카메라·보존기간·감사 로그·LLM 승인 정책 관리 |
| `FIELD_MANAGER` | 현장 관리자 | 초기 대시보드 확인, 공장/라인/구역·객체·규칙·담당자 설정, 보고서·교육 검토 |
| `SAFETY_OFFICER` | 안전 담당자 | 구역별 중요도·안전 마진·알림 기준 설정, 사건 확인·사후 검토, LLM 설정 초안 승인 |
| `ZONE_ASSIGNEE` | 구역/설비/자재 담당자 | 알림 수신·확인, 정상 사용/이탈 사유 입력, 조치 진행·종결·사후 처리 기록 |
| `VIEWER` | 열람 전용 (선택) | 대시보드·보고서 조회 (쓰기·반출 불가) |

- 한 구역 또는 객체에 **주 담당자(`PRIMARY`) / 보조 담당자(`BACKUP`) / 추가 수신자(`CC`)**를 복수 지정할 수 있습니다.
- **권한·승인 분리(`Q22`):**
  - 확인/조치 입력: `PRIMARY`·`BACKUP` 가능 (`CC`는 열람 전용)
  - `'오탐 확정'` 및 `'우선 확인'` 최종 종결: **`SAFETY_OFFICER` 또는 `FIELD_MANAGER` 이상만 확정 가능** (`ZONE_ASSIGNEE`는 요청만 가능)
  - **결재·승인 통합(`Q27`·`Q32`·`Q34`):** `LLM` 설정 초안·`오탐 확정`·`'우선 확인'` 최종 종결·공식 보고서·**`memo`/설명 외 모든 설정 변경(담당자·시간표·알림 정책·카메라 포함)**은 **`F-15` 공통 결재라인** 경유(**전 업무 기안자 본인 결재·전결 금지 `4-eyes`**, `FIELD_MANAGER` 기안 폴백 포함 **최소 4인 시드 권장**: `ZONE_ASSIGNEE` / `SAFETY_OFFICER` / `FIELD_MANAGER` / `SITE_ADMIN`)

### 1.4 비목표 및 제한
- 법정 점검 대체 불가, 작업자 개인·얼굴 식별 비목표(블러 처리는 옵션 설계·MVP 기본 OFF).
- 이미지 한 장만으로 이동 의도(사용 중 / 이동 작업 / 방치)를 자동 단정하지 않음.
- LLM의 임의 SQL 직접 실행 및 승인 없는 설정 변경 금지.

---

## 2. P0 / P1 / P2 단계별 구현 로드맵

확정된 전체 범위(`Q2`~`Q28`)를 누락 없이 설계하되, **주말 제외 약 15일 · 최대 45시간 제약**을 고려해 3단계로 나눕니다.

| 단계 | 목표 시점 | 포함 범위 |
|---|---|---|
| **P0 — 핵심 E2E 베이스라인** | **12/22 회의 전** | • **인프라 골격(Docker Compose):** PostgreSQL 16 + MinIO(S3 호환) + Redis/Celery + 중앙 FastAPI(Python 3.12)/React 19+Vite+TS + **Edge 워커 분리 구조**(`edge_outbox` `2GB/10,000건` 버퍼·재전송)<br>• `site_id` 스키마 + RBAC 기본 인증(**4인 시드:** `ZONE_ASSIGNEE`/`SAFETY_OFFICER`/`FIELD_MANAGER`/`SITE_ADMIN`, 로그인 `5회/15분` 잠금) + 감사 로그 + **SSE 실시간 알림 푸시**<br>• `Site→Facility→Line→Zone` CRUD, **바닥 4점 Homography 보정**, 운영 시간표(`안전 24h`/`일반 월~토 07:00~19:00 KST`)<br>• **공통 결재 엔진(`F-15`, P0):** 순차 결재(`기안→검토→최종 결재+참조`, `Q34` 기본 매트릭스), `Draft` 병행(기존 승인본 유지), **`4-eyes` 본인 결재 금지**, 반려 사유 필수·회수·재상신, 불변 스냅샷(JSON+SHA-256·버전), **5탭 결재함**<br>• 카메라 입력(이미지 업로드 `20MB` + 동영상 `200MB` + **모의 RTSP**), 프레임 1회 추론 팬아웃, 스냅샷 판정(트래킹 미사용)<br>• **플러거블 탐지 어댑터**(기본 `YOLOv8n conf 0.40` + `Mock`) + **비동기 2단계 재확인(`AMBIGUOUS` 시 Edge가 `1080p+` 선업로드 → Celery, `Q29`)**<br>• **접지점 우선 + 실측 `cm` 마진(`50cm/10cm` 임시) + `'걸침'`(`BOUNDARY`) 분리** + 수량 감소 PoC 2종(`jerrycan` 3개·`fire_extinguisher` 2개) + `'계속 없음'`(30분) + 중복 병합·쿨다운(일반 10분/우선 0초)<br>• `"안전 알림"` **3단계** + 상태 머신(`주의`만 자동 종결 허용, `사용 중` 2시간 TTL) + 대시보드(`당일 종결=resolved_at`/`조치 필요`) + 주/월/달력연도 보고서(`정상률`·확인/처리시간 분리) |
| **P1 — 확장 기능 완성** | **평가 전** | • **`MobileSAM` 클릭 자동 세그멘테이션**(점 프롬프트 + 확인 + 실패 시 수동 보정 fallback, `Q39`)<br>• **결재라인 확장(`F-15`, P1):** 병렬 합의(전원 동의)·안전 JSON 전결 DSL·기간 지정 대결 위임·미결 리마인드/상위 에스컬레이션(`ESCALATED` 보존+새 행)·공식 보고서 PDF 스냅샷(`is_pinned`)·동적 템플릿 관리 UI<br>• **공개 데이터 + 합성 데이터(학습 전용)** 파인튜닝 5종(`Q37`) & **직접 촬영 분리 평가셋**(`Q40` 연구소 겸 소형 창고)<br>• 다채널 알림 플러그인(**`Slack` 웹훅 + `SMTP` 이메일**, `Q39`) + **재알림·상위 승격 스케줄러**<br>• **교육 관리(F-11)** 이력 CRUD 및 반복 위반 연계(사후 통보)<br>• **로컬 소형 LLM 조회 전용(F-12a, `Ollama` + `Gemma` 소형, `Q39`):** JSON 스키마 강제·재시도 → allowlist 검증 → 읽기 전용 SELECT<br>• MinIO 90일 수명주기(`is_pinned` 승인 보고서 증빙 파기 제외) + 비밀정보 env 검증 + `UC-01`~`UC-11` 수용 테스트 |
| **P2 — PoC · 승인 전제** | **평가 전후 / 확장** | • **맞춤 데이터셋 다각도 촬영**·검수·재학습 파이프라인(F-13)<br>• **실제 NVR 원본 프레임 조회 PoC**(제조사 API·NTP·타임존 검증, 실패 시 Mock 폴백)<br>• **경량 ML 기반 2단계 재확인 점수 모델**(성공/실패 사례 축적 후) 및 연속 영상 구역 **트래킹(ByteTrack 등)** 확장<br>• **내부 소형 LLM 설정 초안/승인(F-12b):** diff 미리보기 → `F-15` 공통 결재라인(`4-eyes`) 승인 후 저장<br>• **결재라인 연동 확장(`F-15`, P2):** 전자서명 이미지, 외부 그룹웨어 연동<br>• 얼굴 블러 전처리 활성화(설정 `ON` 전환 시) |

---

## 3. 기능 명세 (`F-01` ~ `F-15`)

| 코드 | 기능명 | 단계 | 핵심 요구사항 | 수용 기준 (요약) |
|---|---|---|---|---|
| **F-01** | 섹터 관리 | P0 | `Site→Facility→Line→Zone` 생성/수정/비활성화, 카메라·복수 담당자 연결. **핵심 등록/변경은 `F-15` 결재라인 경유(`ACTIVE` 유지 + `Draft` 병행)** | 모든 엔티티 `site_id` 격리, 미승인 변경은 운영 반영 금지 |
| **F-02** | 카메라·입력 관리 | P0 / P2 | 이미지 업로드, 동영상 프레임, **모의 RTSP** 수집(P0); 실제 NVR 연동(P2). 장치 상태·마지막 성공 시각 표시 | 장애/지연 시 `INSPECTION_UNAVAILABLE` 기록, 정상으로 집계되지 않음 |
| **F-03** | 구역·보정 설정 | P0 | 기준 이미지 위 다각형(`KEEP_IN` / `KEEP_OUT` / `ABSENCE_WATCH`), **바닥 4점 Homography 보정**, 실측 `cm` 안전 마진, 점검 주기 설정. **변경은 `F-15` 결재 필수** | 저장 전 미리보기·유효성 검증, 최종 승인 전 기존 보정/규칙 유지 |
| **F-04** | 물체 등록 & 세그멘테이션 | P0 / P1 | **P0:** 수동 `bbox`/다각형·필수 위치·중요도·기준 수량(`expected_qty`)·허용 부재 시간(선택)·확인 주기·복수 담당자 등록(**핵심 변경 `F-15` 결재 / 사소한 메모는 즉시+사후 통보**).<br>**P1:** 화면 클릭 → 자동 세그멘테이션 → "이게 맞나요?" 확인 → 실패 시 수동 보정 | 모든 저장은 관리자 확인 필수. 미인식 클래스도 수동 라벨 등록 가능 |
| **F-05** | 탐지·3상태·구역 판정 | P0 | 1차 저해상도 탐지 → `DETECTED` / `NOT_DETECTED` / `AMBIGUOUS`. 접지점(`bbox` 하단 중앙/마스크 바닥) + 실측 `cm` 마진 + `'걸침'`(`BOUNDARY`) 판정. 수량 비교 | 내부/외부/걸침/오목 다각형/다중 구역/미보정 fallback 단위 테스트 통과 |
| **F-06** | 2단계 원본 재확인 | P0 / P2 | `AMBIGUOUS` 또는 의심 점수 구간 건에 대해 프레임 시각·채널 보존 후 **비동기 고해상도 원본 재확인**(`640px`→원본 `1080p+`, Celery). P0: Mock NVR / P2: 경량 ML·실제 NVR PoC | 재확인 실패 시 정상이 아닌 `UNVERIFIABLE` 또는 `NEEDS_REVIEW`로 유지 |
| **F-07** | 이벤트·상태 머신 | P0 | 관측·점검·조치 상태를 분리 저장하고 모든 전이 이력 보존(§4). **`오탐 확정`·`'우선 확인'` 종결은 `F-15` 필수 결재** | 미완료/결재 대기 알림은 최종 종결 전까지 `조치 필요` 목록에 유지 |
| **F-08** | 위치 이탈·사용 중·수량 | P0 | 첫 이탈은 후보 기록. `'계속 없음'`(기본 30분) 초과 시 담당자 확인까지 경고 유지. 수량 감소(일부→`LOW_QUANTITY`/`주의`, 0개→`FULL_ABSENCE`/`우선 확인`). 담당자 원인 선택 + 유효 시간(`2시간`) 만료 재확인 | 시스템이 원인을 자동 단정하지 않음. 유효 시간 만료 시 자동 재점검 이벤트 생성 |
| **F-09** | 안전 알림 · 다채널 · 승격 | P0 / P1 | `"안전 알림"` 3단계(`주의`/`확인 필요`/`우선 확인`) **실시간 발송(결재 예외)**. **`당일 종결` 탭과 `조치 필요` 탭 분리.** 주기·채널·재알림·상위 승격 전부 설정값화 | 알림 발송/실패/재알림/승격 이력을 `notification_deliveries`에 기록 |
| **F-10** | 보고서 | P0 | 주간·월간·**연간(달력연도 1~12월)** 필터, 섹터/유형/담당자 집계, CSV 내보내기. **공식 보고서 확정은 `F-15` 필수 결재 + 불변 스냅샷(해시·버전)** | 법정 참고 vs 내부 3정5S 구분, `'걸침'` 위반 제외, `INSPECTION_UNAVAILABLE` 별도 집계 |
| **F-11** | 교육·개선 관리 | P1 | 교육 대상·일자·내용·참석/확인 기록, 반복 위반 이벤트와 연결(**즉시 반영 + 결재선 사후 통보/열람**) | 모델이 교육 효과를 자동 판정하지 않음 |
| **F-12** | LLM 조회 & 설정 초안 | P1 / P2 | **P1(F-12a 조회):** 내부 소형 LLM 자연어 → JSON 조회 계획 → 서버 allowlist 검증 → 읽기 전용 SELECT.<br>**P2(F-12b 설정 초안):** 초안 생성 → **`F-15` 결재라인(`4-eyes`) 승인** 후 저장 | 임의 SQL·DDL/DML 차단. 외부 전송 0. 승인 전 DB 변경 0건 보장 |
| **F-13** | 맞춤 데이터셋 촬영 | P2 | 현장에서 특정 물체를 여러 각도로 촬영/업로드, 자동 제안+수동 보정 라벨링, 버전별 데이터셋 관리 및 파인튜닝 잡 연계 | 학습셋과 평가셋(`split`) 혼입 차단 검증 포함 |
| **F-14** | RBAC · 감사 로그 · 보존 | P0 / P1 | 역할별 API 접근 제어, 민감 작업(설정 변경·알림 해제·반출·로그인·결재) 감사 로그, 증거 보존기간 기본 **90일**(MinIO 수명주기), 얼굴 블러 옵션(기본 OFF) | 권한 없는 접근 403 차단, 감사 로그 삭제/수정 불가(append-only) |
| **F-15** | 공통 전자결재 · 결재라인 | P0 / P1 / P2 | **P0:** 단일 공통 엔진(`ApprovalWorkflow`), 순차 결재(`기안→검토→최종 결재+참조`), `Draft` 병행·기존 `ACTIVE` 유지, **`4-eyes` 본인 결재/전결 금지**, 반려 사유 필수·회수·재상신, 불변 스냅샷(SHA-256·버전·개정판 `v2`), **5탭 결재함**.<br>**P1:** 병렬 합의(전원 동의)·전결·기간 지정 대결 위임·미결 리마인드/상위 에스컬레이션(자동 승인 금지)·템플릿 관리 UI.<br>**P2:** 전자서명 이미지·외부 그룹웨어 연동 | 상신 시점 결재선 스냅샷 고정, 동일 대상 동시 수정 버전 충돌 방지, 승인 전 운영 데이터 미반영 |

---

## 4. 상태 머신 및 `"안전 알림"` 3단계 정책

### 4.1 상태 집합 (3계층 분리)

1. **관측 상태 (`observation_status`):**
   - `DETECTED` (탐지)
   - `NOT_DETECTED` (비탐지)
   - `AMBIGUOUS` (애매함 — 신뢰도/크기/가림/품질 기준 미충족)

2. **점검 판정 상태 (`inspection_verdict`):**
   - `NORMAL` (정상)
   - `BOUNDARY` (경계 걸침 — **`'걸침'`, 위반 집계 제외**)
   - `VIOLATION_CANDIDATE` (위치 이탈·구역 침범 후보)
   - `ABSENCE_CANDIDATE` (필수 객체 부재 후보) + 세부유형 `absence_subtype`:
     - `FULL_ABSENCE` (전량 없음 / 필수 객체 미탐지)
     - `LOW_QUANTITY` (수량 감소: `0 < detected_qty < expected_qty`)
   - `NEEDS_REVIEW` (원본 재확인 후에도 모호하거나 사람 확인 필요)
   - `UNVERIFIABLE` (원본 조회 실패 등으로 확인 불가)
   - `INSPECTION_UNAVAILABLE` (카메라·네트워크·분석기 장애로 점검 불가)

3. **이벤트/조치 상태 (`action_status`):**
   - `ALERT_OPEN` (알림 열림)
   - `ACKNOWLEDGED` (담당자 확인)
   - `IN_PROGRESS` (조치 진행 중)
   - `EVENT_ENDED` (현장 이벤트 해소 관측됨)
   - `POST_ACTION_PENDING` (사후 처리 대기: 원인·조치·재발방지 미입력)
   - `RESOLVED` (최종 종결 — **`당일 종결` 탭 집계 대상**)
   - `FALSE_POSITIVE` (오탐 종결 — **`당일 종결` 탭 집계 대상, 모델 개선 피드백으로 저장**)

4. **담당자 판정 사유 (`human_reason`):**
   - `IN_USE` (사용 중 — `valid_until` 권장, 만료 시 재확인)
   - `MOVING_WORK` (이동 작업 중 — `valid_until` 권장, 만료 시 재확인)
   - `MISPLACED_VIOLATION` (정위치 이탈/위반 확정)
   - `FALSE_POSITIVE` (오탐)
   - `UNVERIFIABLE` (확인 불가)

### 4.2 상태 전이 흐름
```text
[관측]
  AMBIGUOUS ──(2단계 재확인)──► DETECTED / NOT_DETECTED
      │                              │
      └──(실패/모호)──► UNVERIFIABLE / NEEDS_REVIEW

[이벤트/조치]
  ALERT_OPEN ──► ACKNOWLEDGED ──► IN_PROGRESS ──► EVENT_ENDED
      │               │                               │
      │               └──► FALSE_POSITIVE (종결)      ▼
      │                                       POST_ACTION_PENDING
      └──(장기 미확인: 재알림/상위 승격)              │
                                                      ▼
                                                  RESOLVED (종결)
```
- **규칙:**
  - `RESOLVED` / `FALSE_POSITIVE` 외의 모든 상태는 **`조치 필요` 탭**에 유지됩니다.
  - **`당일 종결` 탭**은 당일(`captured_at` 또는 `resolved_at` 기준 — 아래 시각 원칙 적용, 사업장 타임존 `KST` `00:00~23:59`)에 `RESOLVED` 또는 `FALSE_POSITIVE`로 종결된 건만 노출합니다(`Q10`).
  - **중복 병합 및 쿨다운(`Q15`):** 동일 구역·객체에 열린 이벤트가 있으면 새 이벤트를 만들지 않고 기존 이벤트를 갱신·증거 누적합니다. 종결 후 **쿨다운(임시 `10분`, 설정값; 우선 구역은 `0분` 허용)** 동안은 동일 조건의 재오픈을 억제하고, 쿨다운 이후 재발생 시 새 이벤트를 생성해 `previous_event_id`로 연결합니다.
  - **자동 종결 규칙(`Q21`):** 현장 해소(`EVENT_ENDED`) 시 **`'주의'`**(`CAUTION`: 경계 `'걸침'`, 수량 보충 등) 등급만 자동 `RESOLVED` 전환을 허용합니다. **`'확인 필요'`·`'우선 확인'`**은 담당자 사후 처리 입력 전까지 `POST_ACTION_PENDING`으로 유지합니다.
  - **결재 게이트(`Q23` · `Q27`):** `오탐 확정`(`FALSE_POSITIVE`)과 `'우선 확인'` 최종 종결(`RESOLVED`)은 **`F-15` 공통 결재라인 최종 승인 완료 시에만 전이**됩니다(결재 대기 중에는 `조치 필요` 탭에 유지).
  - **운영 시간대 예외(`Q21`):** 안전 구역(`is_priority_safety=true`)은 **24시간 상시** 알림, 일반 3정5S 구역은 **작업 시간대에만 알림 발송**(비작업 시간에는 점검 기록만 저장).
  - **시각 기준(`Q22`):** 모든 타임라인·정렬·집계 기준은 **촬영/수집 시각 `captured_at`(UTC 저장 · KST 표시)**이며, 서버 수신 시각 `received_at`도 함께 저장해 Edge NTP 시계 드리프트를 감시합니다.

### 4.3 `"안전 알림"` 3단계 매핑표

| 알림 단계 (`alert_level`) | 발생 조건 (예시) | 발송 방식 (기본 프리셋) | 위반 집계 여부 |
|---|---|---|---|
| **`주의` (`CAUTION`)** | • 구역 경계 **`'걸침'`(`BOUNDARY`)**<br>• 수량 감소 **`LOW_QUANTITY`** (일부 사용, 보충 필요) | 대시보드 표시(선택: 일반 요약 알림) | **제외** (별도 `걸침`/`보충` 집계) |
| **`확인 필요` (`NEEDS_REVIEW`)** | • 정위치 이탈 후보(`VIOLATION_CANDIDATE`, 일반 구역)<br>• 부재 후보(`ABSENCE_CANDIDATE` + `FULL_ABSENCE`, 일반 필수품)<br>• **`'계속 없음'` 기준 시간(프리셋 30분) 초과**<br>• 원본 재확인 실패/모호(`NEEDS_REVIEW` / `UNVERIFIABLE`) | 대시보드 + 설정 채널; **30분 지속 시 담당자 확인 전까지 경고 유지** | 담당자 확인(`MISPLACED_VIOLATION`) 시에만 확정 위반 집계 |
| **`우선 확인` (`PRIORITY`)** | • 통로·비상구·소방설비 앞 막힘 후보<br>• 지정 외 위험물 적치(예: 깻묵 적재 금지 구역) 후보<br>• 안전 구역 사람 진입 후보<br>• 핵심 필수 물품 수량 **0개(`FULL_ABSENCE`, 우선 품목)** | **잠정 즉시 알림** (대시보드 + 활성 외부 채널), 미확인 시 재알림·상위 승격 | 통계에서 **`잠정 안전 알림`**과 **`확정 위반`**을 분리 |

### 4.4 기본 설정 프리셋 (보수적 프리셋 — `Q35`·`Q36`, 현장 확정 전 임시값)
> 아래 수치는 모두 `notification_policies` / `zone_rules` / `system_settings` 테이블 및 환경변수에서 수정 가능합니다.

| 항목 | 임시 프리셋 값 | 비고 |
|---|---|---|
| 안전 마진 / 경계 허용 오차 | `50cm` / `10cm` | `Q35` 보수적 데모 프리셋 (실측 규정 미확인) |
| 애매함 구간 / 최소 박스 / 재확인 제한 | `0.20 ~ 0.60` / `400px` / `30초` | `Q35` (실촬영 평가 후 조정) |
| 우선 구역 점검 주기 | `30초` | 통로·비상구·소방설비·안전구역 (24h 상시) |
| 일반 구역 점검 주기 | `5분` | 3정5S 일반 자재/정위치 구역 (**월~토 `07:00~19:00 KST`**, `Q35`) |
| `'계속 없음'` 경고 유지 기준 | `30분` | 물체별 허용 부재 시간 설정 시 개별값 우선 |
| `'사용 중'/'이동 작업 중'` 유효 시간 | `2시간` | 연장 가능, 만료 시 자동 재확인 (`Q21`) |
| 이벤트 종결 후 쿨다운 | 우선 `0초` / 일반 `10분` | 설정값 (`Q15`·`Q35`) |
| 연속 관측 확정 보조(옵션) | `2~3회 연속` | 현장 오탐 검증 후 조정 |
| 미확인 재알림 / 상위 승격 간격 | 우선 `5분 / 15분` · 확인 필요 `30분 / 2시간` | `BACKUP` → `SAFETY_OFFICER` → `FIELD_MANAGER` |
| `edge_outbox` 로컬 버퍼 상한 | `2GB` 또는 `10,000건` | 초과 시 저우선 `RAW` FIFO 정리, `PRIORITY` 메타 보존+경보 (`Q36`) |
| 업로드 용량 상한 | 이미지 `20MB` / 동영상 `200MB` / JSON `2MB` | `Q36` |
| 로그인 잠금 / JWT / NTP 경고 | `5회 실패·15분` / `Access 30분·Refresh 7일` / `30초` | `Q36` |
| 증거 이미지 보존기간 | `90일` (승인 보고서 인용 증빙 `is_pinned` 파기 제외) | MinIO 수명주기 + `Q30` |
| 얼굴 블러 전처리 | `OFF` (옵션 구조만 구현) | 실사업장 배포 전 재검토 |
| `당일 종결` / 발생 추이 / 연간 기준 | **`resolved_at`(KST)** / **`captured_at`(KST)** / **`CALENDAR_YEAR`** | 확정 (`Q10`·`Q31`) |
| 정상률 / 시간 지표 산식 | **`정상 / (총 점검 - 점검 불가 - 걸침)`** · **확인/처리 시간 분리** | 분모 0일 때 `N/A` (`Q31`) |

---

## 5. CV 파이프라인 · 구역 기하 · 데이터 전략

### 5.1 논리·배포 아키텍처 (`Q13`·`Q14`·`Q19` 반영)
```text
┌─ [현장 Edge 노드] ──────────────────────────────────────────────────┐
│ [이미지 / 동영상 / 모의 RTSP / (P2) 실제 NVR]                       │
│   → 전처리(640px 정규화 · CLAHE · 옵션 블러 OFF)                     │
│   → ObjectDetector Adapter (1회 추론 팬아웃, Q15)                   │
│   → 3상태 분류 (스냅샷 기반, 트래킹 미사용 · Q16)                    │
│   → edge_outbox 로컬 버퍼 (단절 시 store-and-forward, idempotency)  │
└───────────────────────────┬─────────────────────────────────────────┘
                            │ HTTPS / 내부망 API (NTP 동기화, captured_at UTC)
                            ▼
┌─ [중앙 서버] ───────────────────────────────────────────────────────┐
│ [FastAPI 백엔드]  ◄──► [React 대시보드 · SSE/WebSocket 실시간 푸시] │
│   ├─ [Redis / Celery 워커]                                          │
│   │    ├─ 비동기 2단계 원본 재확인 (640px → 원본 1080p+, Q18)       │
│   │    ├─ 구역 팬아웃/4점 Homography/마진/'걸침'/수량 판정 (Q17)    │
│   │    ├─ 이벤트 병합·쿨다운·운영시간·자동종결·재알림/승격          │
│   │    └─ MobileSAM/SAM 2 클릭 세그멘테이션(P1) · 90일 만료 정리    │
│   ├─ [PostgreSQL] (site_id 격리, LLM용 SELECT 전용 계정 분리)       │
│   ├─ [MinIO (S3 호환)] (원본/오버레이/재확인/샘플, 90일 TTL)        │
│   └─ [로컬 소형 LLM Gateway] (Gemma 소형 등 · 외부 전송 0, Q19)     │
│        └─ JSON 스키마 강제·재시도 → allowlist 검증 → 조회/승인초안  │
└─────────────────────────────────────────────────────────────────────┘
```
- 로컬 개발/소규모 MVP에서는 **현장 전용 온프레미스 서버(`Q41`: 권장 `32GB RAM + RTX 3060 12GB / 4060 8GB+`)**에 Docker Compose(`central` + `edge` 프로필)를 배치하고, **현장 담당자 사무용 PC는 브라우저 클라이언트 전용**으로 운영합니다. 다중 카메라 확장 시 `edge`만 카메라 인접 미니PC로 분리합니다. 저사양 CPU 환경(`16GB RAM`) 대응은 [`design/03_system_architecture.md`](./design/03_system_architecture.md) §7 참조.

### 5.2 플러거블 탐지 어댑터 인터페이스 (Q1 반영)
```python
class DetectionResult(TypedDict):
    class_name: str
    confidence: float
    bbox_xyxy: tuple[float, float, float, float]
    mask_polygon: list[tuple[float, float]] | None  # Segmentation 사용 시

class DetectorAdapter(Protocol):
    model_id: str
    model_version: str
    def detect(self, image, conf_threshold: float) -> list[DetectionResult]: ...

class SegmenterAdapter(Protocol):
    def segment_from_point(self, image, point_xy: tuple[float, float]) -> list[tuple[float, float]] | None: ...
```
- **모델 설정 분리:** `model_backend`, `weights_path`, `conf_threshold`, `ambiguous_low`, `ambiguous_high`, `min_box_area_px`를 환경/DB 설정으로 관리해 `giyeop-cody/-`와 `A7-1-cho` 어느 쪽으로도 교체 가능하게 합니다.

### 5.3 2단계 재확인 (비동기 `640px` → 원본 `1080p+`, `Q18` · `Q29`)
- **실행 방식:** Edge가 1차 저해상도(`640px` 기본) 관측을 수행하고, **`AMBIGUOUS`/의심 판정일 때만 `POST /edge/ingest`에 원본(`1080p+`)을 함께 선업로드**해 MinIO에 적재한다(`Q29`, Edge 인바운드 `0` 원칙 유지). 중앙 **Redis/Celery 비동기 큐**가 적재된 원본을 읽어 재확인한다.
- **의심 판정 조건 (P0 규칙 기반):**
  - `0.20 <= confidence < 0.60` (`Q35` 임시 프리셋), 또는
  - `bbox` 크기가 최소 픽셀(`400px`) 이하, 또는
  - 필수 객체가 기대 구역에서 직전 프레임 대비 급작스럽게 사라짐, 또는
  - 블러/저조도 품질 지표 미달.
- **P2 경량 ML 점수 확장:**
  - 성공·실패 사례의 특징값(`conf`, `area_ratio`, `aspect_ratio`, `laplacian_blur`, `brightness`, `edge_density`, `iou_with_prev`)을 저장(`detections.quality_features_json`)해 추후 점수 모델로 교체합니다.
- **재확인 실패 처리:** 원본 타임스탬프 매칭 실패·타임아웃·재추론 모호 시 정상으로 치환하지 않고 `UNVERIFIABLE` 또는 `NEEDS_REVIEW`로 기록합니다.
- **트래킹 정책(`Q16`):** MVP는 정기 스냅샷 기반(구역 존재·수량·지속 시간만 판정)으로 단순화하고, `ByteTrack` 등 트래커는 연속 영상 구역이 필요해질 때 P2로 확장합니다.

### 5.4 구역 판정 & 바닥 4점 Homography(`cm`) & 접지점 우선 `'걸침'` (`Q17`)
1. **접지점 계산:** `bbox` 하단 중앙 `( (x1+x2)/2, y2 )`을 기본으로 사용. 세그멘테이션 마스크가 존재하는 경우 **마스크 바닥 접지 영역(최하단 접지선/폴리곤)**을 우선 사용합니다.
2. **좌표 변환:** **바닥 4점 Homography(`camera_calibrations`, 실제 가로·세로 `cm` 입력)**로 평면 실측 좌표(`cm`)로 변환합니다. 미보정 시 픽셀 fallback을 쓰되 UI와 이벤트에 `calibration_missing=true` 경고 배지를 표시합니다.
3. **판정 우선순위 (`접지점 우선`, 원근 오탐 방지):**
   - 물체가 키가 커서 원근 때문에 `bbox`/마스크 윗부분만 선 밖으로 나온 경우 오탐을 막기 위해 **접지점(바닥 기준)을 우선**합니다.
   - `KEEP_IN`: 접지점이 다각형 내부이고 경계 최단 거리 `d >= safety_margin_cm` → **`NORMAL`** / 경계 근처(`-tolerance_cm <= d < safety_margin_cm`) → **`BOUNDARY` (`'걸침'`, `주의`)** / 외부(허용치 초과) → **`VIOLATION_CANDIDATE`**.
4. **`KEEP_OUT` (통로·비상구·위험물 적재 금지):**
   - 금지 구역 내부 또는 `safety_margin_cm` 이내 침범 → **`VIOLATION_CANDIDATE`** (안전상 우선 구역은 즉시 **`우선 확인`** 잠정 알림).
5. **수량 감소 PoC (`ABSENCE_WATCH` + `expected_qty > 0`):**
   - `detected_qty >= expected_qty` → `NORMAL`
   - `0 < detected_qty < expected_qty` → `ABSENCE_CANDIDATE` (`absence_subtype = LOW_QUANTITY`, **`주의`/보충 필요**)
   - `detected_qty == 0` → `ABSENCE_CANDIDATE` (`absence_subtype = FULL_ABSENCE`, 우선 품목이면 즉시 **`우선 확인`**, 일반 필수품은 `확인 필요` + `'계속 없음'` 타이머 작동)

### 5.5 물체 등록 UX 흐름 (`F-04` + `F-13`, `Q18`)
1. 관리자가 카메라 기준 이미지에서 대상 물체를 선택:
   - **경로 A (P0 기본):** 직접 `bbox`/다각형 그리기
   - **경로 B (P1):** 물체 클릭 → **`MobileSAM` / `SAM 2` 경량 계열(`SegmenterAdapter`, 점 프롬프트)**이 모양 자동 추출 → *"이게 맞나요?"* 확인(실패/오추출·지연 시 경로 A로 즉시 수동 보정)
   - **경로 C (P2):** 물체 다각도 사진 촬영/업로드 → 맞춤 데이터셋 등록(`custom_datasets`)
2. 관리자가 구역 연결, 중요도, 확인 주기, 기준 수량(선택), 허용 부재 시간(선택), 담당자를 입력해 저장.

### 5.6 데이터 · 파인튜닝 전략 (`Q7` · `Q42`)
- **학습셋(`train`):** 공개 데이터셋 후보(`Q42`: AI-Hub 「물류창고 내 작업 안전」 576,908장 승인 필요, Roboflow CC BY 4.0 `FireExtinguisher` 3,262장 / `Projet 3A` 580장 / `Jerrycans` 36~86장 / `Cart Detection` 102장 / `warehouse`·`wood pallet` 검색군) + 부족 클래스(`jerrycan`·`hand_cart` 등) **합성 데이터(배경 합성·증강)**
- **검증셋(`val`):** 공개 데이터 분리분 (임계값/하이퍼파라미터 튜닝 보조)
- **평가셋(`test`):** **팀 직접 촬영 실촬영 데이터 전용**(`Q40` 연구소 겸 소형 창고, 장소·시간 기준 완전 분리, **합성 데이터 혼입 절대 금지**)
- **주의:** 웹 검색 참고 이미지(예: `image-search/`)는 **Git 커밋·학습·평가에 사용하지 않습니다.** 상세 목록은 [`design/07_pipelines.md`](./design/07_pipelines.md) P-5 참조.
- **오탐 피드백 루프:** 운영 중 `FALSE_POSITIVE` 확정 이벤트의 증거 이미지를 비식별 검토 후 별도 데이터 버전(`retrain_pool`)으로 적재.

---

## 6. 데이터 모델 초안 (핵심 엔티티)

> **PostgreSQL 단일 기준**(`Q14`, LLM 읽기 전용 계정 분리 용이) + **MinIO(S3 호환)** 증거 객체 저장소(`90일` 수명주기). 모든 업무 테이블은 `site_id` FK(및 인덱스)를 보유합니다.

| 테이블 | 주요 컬럼 (초안) | 비고 |
|---|---|---|
| `sites` | `id`, `name`, `timezone`, `annual_report_basis` (`CALENDAR_YEAR`), `settings_json`, `created_at` | 멀티테넌트 최상위 |
| `users` | `id`, `site_id`, `email`, `password_hash`, `name`, `is_active` | RBAC 계정 |
| `user_roles` | `user_id`, `role_code` (`SITE_ADMIN`/`FIELD_MANAGER`/`SAFETY_OFFICER`/`ZONE_ASSIGNEE`/`VIEWER`) | 복수 역할 가능 |
| `facilities` | `id`, `site_id`, `name`, `is_active` | 공장 |
| `lines` | `id`, `site_id`, `facility_id`, `name`, `is_active` | 라인 |
| `cameras` | `id`, `site_id`, `line_id`, `name`, `input_type` (`UPLOAD`/`VIDEO`/`MOCK_RTSP`/`NVR`), `stream_ref_env_key`, `channel`, `is_active` | 자격증명은 평문 저장 금지 |
| `camera_calibrations` | `id`, `camera_id`, `mode` (`HOMOGRAPHY`/`SCALE`/`NONE`), `homography_matrix_json`, `px_per_cm`, `reference_image_asset_id`, `updated_by` | 실측 `cm` 마진 근거 |
| `zones` | `id`, `site_id`, `line_id`, `camera_id`, `name`, `polygon_json`, `is_priority_safety`, `is_active` | 구역 다각형 |
| `object_profiles` | `id`, `site_id`, `zone_id`, `label`, `model_class_name`, `importance`, `expected_qty`, `allowed_absence_sec`, `check_interval_sec`, `geometry_json`, `seg_mask_json`, `registration_mode` (`MANUAL`/`SEGMENTED`/`CUSTOM`) | 관리 객체 정의 |
| `zone_rules` | `id`, `site_id`, `zone_id`, `rule_type` (`KEEP_IN`/`KEEP_OUT`/`ABSENCE_WATCH`), `target_classes_json`, `safety_margin_cm`, `boundary_ratio_threshold`, `check_interval_sec`, `sustained_alert_sec`, `cooldown_sec`, `allow_auto_resolve`, `consecutive_count`, `is_legal_reference` | 법정 vs 내부 3정5S, 쿨다운·자동 종결 플래그 |
| `assignments` | `id`, `site_id`, `target_type` (`ZONE`/`OBJECT`), `target_id`, `user_id`, `assignment_role` (`PRIMARY`/`BACKUP`/`CC`) | 복수 담당자 지정 |
| `custom_datasets` / `custom_dataset_samples` | `id`, `site_id`, `object_profile_id`, `version`, `split` (`train`/`val`/`test`), `asset_id`, `annotation_json`, `is_synthetic` | P2 맞춤 촬영·분리 검증 |
| `inspections` | `id`, `site_id`, `camera_id`, `zone_id`, `idempotency_key`, `captured_at`, `received_at`, `source_resolution`, `observation_status`, `recheck_attempted`, `recheck_result`, `is_available`, `error_code`, `model_id`, `model_version` | `captured_at` UTC 기준 + `received_at` 드리프트 감시 |
| `detections` | `id`, `inspection_id`, `object_profile_id`, `class_name`, `confidence`, `bbox_json`, `footpoint_px_json`, `footpoint_cm_json`, `margin_distance_cm`, `outside_ratio`, `quality_features_json`, `is_rechecked` | P2 ML 점수 피처 포함 |
| `events` | `id`, `site_id`, `zone_id`, `object_profile_id`, `rule_id`, `inspection_id`, `alert_level` (`CAUTION`/`NEEDS_REVIEW`/`PRIORITY`), `inspection_verdict`, `absence_subtype` (`FULL_ABSENCE`/`LOW_QUANTITY`/null), `action_status`, `human_reason`, `valid_until`, `is_provisional_alert`, `occurrence_count`, `cooldown_until`, `previous_event_id`, `opened_at`, `last_seen_at`, `resolved_at` | 중복 병합·쿨다운·유효 시간 추적 |
| `event_state_history` | `id`, `event_id`, `from_status`, `to_status`, `actor_user_id`, `note`, `changed_at` | 전이 이력 append-only |
| `actions` | `id`, `event_id`, `actor_user_id`, `action_type` (`ACK`/`REASON`/`MITIGATE`/`POST_ACTION`/`CLOSE`), `content`, `evidence_asset_id`, `created_at` | 진행/사후 처리 기록 |
| `notification_policies` | `id`, `site_id`, `zone_id`, `alert_level`, `channels_json`, `remind_interval_sec`, `escalate_after_sec`, `escalation_target_role`, `is_enabled` | 다채널·재알림·승격 설정 |
| `notification_deliveries` | `id`, `event_id`, `recipient_user_id`, `channel`, `status`, `attempt_no`, `sent_at`, `error_message` | 발송 이력 |
| `training_records` | `id`, `site_id`, `related_event_id`, `target_group`, `trained_at`, `summary`, `attendees_json`, `acknowledged_by` | F-11 교육·개선 관리 |
| `evidence_assets` | `id`, `site_id`, `kind` (`RAW`/`OVERLAY`/`RECHECK`/`REF`/`ACTION`/`CUSTOM_SAMPLE`), `storage_path`, `blur_applied`, `expires_at`, `deleted_at` | 90일 보존·정리 대상 |
| `device_health` | `id`, `site_id`, `camera_id`, `status`, `last_success_at`, `latency_ms`, `error_detail`, `recorded_at` | 장애 추적 |
| `llm_drafts` | `id`, `site_id`, `requested_by`, `draft_type` (`QUERY_PLAN`/`CONFIG_CHANGE`), `prompt_text`, `proposed_json`, `validation_result_json`, `approval_request_id` *(FK→`approval_requests`)*, `applied_at` | F-12 조회·`F-15` 통합 결재 게이트 (`Q27`) |
| `approval_templates` | `id`, `site_id`, `doc_type` (`ACTION_CLOSE`/`FALSE_POSITIVE`/`REPORT_OFFICIAL`/`SECTOR_CHANGE`/`OBJECT_CHANGE`/`RULE_CALIB_CHANGE`/`LLM_CONFIG`), `zone_id` *(null 허용)*, `importance_filter`, `policy_mode` (`MANDATORY`/`NOTIFY_ONLY`/`EXEMPT`), `is_active` | 업무·구역·중요도별 결재 정책 (`Q23`·`Q24`) |
| `approval_template_steps` | `id`, `template_id`, `step_order`, `step_type` (`REVIEW`/`AGREE`/`DELEGATED_FINAL`/`FINAL_APPROVE`/`CC`), `assignee_type` (`ROLE`/`USER`), `assignee_ref`, `delegated_condition_json`, `due_hours`, `escalate_to_ref` | 동적 결재선·합의·전결·승격 규칙 |
| `approval_requests` | `id`, `site_id`, `doc_type`, `target_type`, `target_id`, `target_version`, `title`, `requester_id`, `status` (`DRAFT`/`PENDING`/`APPROVED`/`REJECTED`/`WITHDRAWN`), `previous_request_id`, `draft_payload_json`, `revision_no`, `submitted_at`, `decided_at` | 공통 결재 인스턴스·버전 충돌 방지 (`Q25`·`Q26`) |
| `approval_steps` | `id`, `request_id`, `step_order`, `step_type`, `assigned_user_id`, `acted_by_user_id`, `delegated_from_user_id`, `status` (`WAITING`/`PENDING`/`APPROVED`/`REJECTED`/`SKIPPED_BY_DELEGATED`/`NOTIFIED`), `comment`, `due_at`, `reminded_at`, `escalated_at`, `acted_at` | 상신 시점 **결재선 스냅샷 고정** · 대결·독촉 기록 |
| `approval_delegations` | `id`, `site_id`, `delegator_user_id`, `delegate_user_id`, `doc_type` *(null=전체)*, `valid_from`, `valid_to`, `reason`, `is_active` | 기간 지정 대결(부재 위임, `Q26`) |
| `approval_snapshots` | `id`, `request_id`, `entity_type`, `entity_id`, `revision_no`, `snapshot_json`, `sha256_hash`, `created_at` | 최종 승인본 **불변 스냅샷** (`Q28`) |
| `reports` | `id`, `site_id`, `granularity` (`WEEKLY`/`MONTHLY`/`YEARLY`), `period_start`, `period_end`, `data_type` (`INTERNAL_5S`/`LEGAL_REF`), `status` (`DRAFT`/`PENDING_APPROVAL`/`APPROVED`), `revision_no`, `approval_request_id`, `snapshot_id` | 공식 보고서 버전·잠금 (`Q10`·`Q28`) |
| `audit_logs` | `id`, `site_id`, `actor_user_id`, `action`, `resource_type`, `resource_id`, `before_json`, `after_json`, `ip_addr`, `created_at` | append-only |
| `edge_outbox` *(Edge 로컬)* | `idempotency_key`, `camera_id`, `captured_at`, `payload_json`, `asset_local_path`, `retry_count`, `synced_at` | 단절 시 `store-and-forward` 버퍼 (`Q13`) |
| `zone_schedules` | `id`, `zone_id`, `day_of_week`, `start_time`, `end_time`, `mode` (`ALERT_ON`/`RECORD_ONLY`) | 안전 24h / 일반 작업시간 (`Q21`) |
| `system_settings` | `site_id`, `key`, `value_json`, `updated_by`, `updated_at` | 보존기간(90일)·블러 OFF·쿨다운 등 |

---

## 7. REST API 엔드포인트 초안 (`/api/v1`)

| 도메인 | 메서드 · 경로 | 권한 | 설명 |
|---|---|---|---|
| **Auth** | `POST /auth/login`, `POST /auth/logout`, `GET /auth/me` | 공개 / 인증 | JWT(또는 HttpOnly 세션) 로그인 및 역할 조회 |
| **Hierarchy** | `GET/POST /sites`, `GET/POST /facilities`, `GET/POST /lines`, `GET/POST/PATCH /zones/{id}` | 관리자·현장관리자 (조회는 담당자) | 계층·구역 다각형 CRUD |
| **Camera & Calibration** | `GET/POST/PATCH /cameras`, `GET /cameras/{id}/health`, `PUT /cameras/{id}/calibration` | 시스템/현장관리자 | 카메라 등록, 헬스 조회, Homography/스케일 보정 |
| **Objects & Seg** | `GET/POST/PATCH /zones/{zone_id}/objects`, `POST /objects/segment-preview` *(P1)* | 현장관리자·안전담당자 | 수동 등록, 클릭 세그멘테이션 미리보기(저장은 별도 승인 POST) |
| **Custom Dataset** *(P2)* | `POST /custom-datasets`, `POST /custom-datasets/{id}/samples`, `POST /custom-datasets/{id}/export` | 현장관리자·안전담당자 | 다각도 촬영 이미지/라벨 적재 및 분리 내보내기 |
| **Rules & Assignments** | `GET/POST/PATCH /zones/{zone_id}/rules`, `GET/PUT /assignments` | 현장관리자·안전담당자 | `cm` 마진·주기·부재 시간 규칙, 복수 담당자 지정 |
| **Ingestion & Recheck** | `POST /edge/ingest` *(idempotent)*, `POST /inspections/upload`, `POST /inspections/video`, `POST /streams/mock-rtsp/start`, `POST /events/{id}/recheck` | Edge 토큰 / 운영 권한 | Edge 버퍼 재전송 수신, 업로드·모의 RTSP 수집, 수동 원본 재확인 |
| **Alerts & Events** | `GET /events?tab=today_closed\|action_required`, `GET /events/stream` *(SSE)*, `GET /events/{id}`, `POST /events/{id}/ack`, `POST /events/{id}/verdict`, `POST /events/{id}/actions`, `POST /events/{id}/resolve` | `PRIMARY/BACKUP` 조치 · `SAFETY_OFFICER+` 오탐/`우선 확인` 확정 (`CC` 열람) | 실시간 SSE 푸시, 목록 분리, 확인·사유·유효시간 연장·조치·종결 |
| **Reports** | `GET /reports/summary?granularity=weekly\|monthly\|yearly&year=2026&data_type=internal_5s\|legal_ref`, `GET /reports/export.csv` | 열람 이상 | 주/월/달력연도 집계 및 내부·법정 데이터 분리 |
| **Training** *(P1)* | `GET/POST/PATCH /training-records` | 현장·안전담당자 | 교육 이력 및 반복 위반 연계 |
| **Notification Policy** | `GET/PUT /notification-policies`, `GET /events/{id}/deliveries` | 안전·시스템관리자 | 채널·재알림·승격 설정 및 발송 로그 |
| **LLM** *(P1/P2)* | `POST /llm/query` *(P1)*, `POST /llm/config-drafts` *(P2)* *(승인은 `/approvals` 경유)* | 조회: 열람+ / 초안 제출: 운영+ | 허용 JSON 조회 계획 실행, 설정 초안 생성 → `F-15` 공통 결재 상신 |
| **Approvals** *(F-15)* | `GET /approvals?tab=inbox\|submitted\|completed\|rejected\|cc`, `POST /approvals` *(초안/상신)*, `GET /approvals/{id}`, `POST /approvals/{id}/approve`, `POST /approvals/{id}/reject`, `POST /approvals/{id}/withdraw`, `POST /approvals/{id}/resubmit`, `GET/POST/PUT /approval-templates` *(P1)*, `GET/POST/PATCH /approval-delegations` *(P1)* | 본인 결재 금지(`4-eyes`), 템플릿: `SITE_ADMIN`/`FIELD_MANAGER` | 5탭 결재함, 순차/병렬 합의·전결·반려 사유 필수·회수·재상신·대결·불변 스냅샷 생성 |
| **Audit & Settings** | `GET /audit-logs`, `GET/PUT /settings`, `POST /retention/run` | 시스템관리자 | 감사 로그 조회, 90일 보존·블러 옵션 설정 |

---

## 8. 주요 화면 구성

1. **초기 대시보드:** 담당 섹터 카드, 실시간 상태(`정상`/`걸침`/`확인 필요`/`우선 확인`/`점검 불가`), 미완료 알림 수, 장치 헬스 배너, 법정 점검 미대체 안내.
2. **섹터 상세 (공장→라인→구역):** 다각형·안전 마진(`cm`) 오버레이, 등록 객체·기준 수량·중요도·담당자, 최근 점검·이벤트 목록.
3. **물체 등록 / 보정 화면:** 수동 `bbox`/다각형 그리기, (P1) 클릭 자동 세그멘테이션 미리보기 및 확인/수동 보정, (P2) 다각도 촬영 업로더, 카메라 4점 보정 UI.
4. **알림 목록:** **`당일 종결`** 탭과 **`조치 필요`** 탭 명확히 분리. `"안전 알림"` 3단계 배지, `잠정`/`확정` 구분, `FULL_ABSENCE`/`LOW_QUANTITY` 배지.
5. **알림 상세:** 원본/오버레이/재확인 증거 이미지, 타임라인, 원인 선택(`사용 중`/`이동 작업 중`/`정위치 이탈`/`오탐`/`확인 불가`), 유효 시간 입력, 조치·사후 처리 폼, 발송 이력.
6. **보고서:** 주간/월간/달력연도 전환, 섹터/유형/담당자 필터, **`걸침`·`점검 불가` 분리 카드**, `내부 3정5S` vs `법정 참고` 구분, CSV 내보내기.
7. **교육 관리 (P1):** 교육 이력 CRUD, 반복 위반 연결 목록.
8. **LLM 질의 / 설정 초안 (P1/P2):** 자연어 검색 결과 표 + 실행된 검증 조건 표시, 설정 초안 diff 미리보기 및 `결재 상신` 버튼.
9. **결재함 (`F-15`, 5탭):** **`결재 대기`** / **`진행 중(상신함)`** / **`완료`** / **`반려`** / **`참조(열람)`** 탭. 변경 전·후 diff 비교, 결재선 진행 단계 타임라인, 반려 사유 입력·회수·재상신, 불변 스냅샷 해시·개정판(`v1`/`v2`) 표시, (P1) 대결 위임 및 동적 템플릿 설정 화면.
10. **관리 · 설정:** RBAC 사용자/역할, 알림 정책(채널·재알림·승격), 보존기간(`90일`)·얼굴 블러(`OFF`), 감사 로그 뷰어.

---

## 9. 보안 · 개인정보 · 보존 원칙

- **인증·권한:** 모든 비공개 API는 RBAC 미들웨어 통과 필수(`site_id` 교차 접근 차단).
- **비밀정보 관리:** DB/MinIO/Redis/RTSP/NVR/외부 알림 웹훅/내부 LLM 접속 정보는 환경변수 또는 비밀관리 도구로만 주입. Git·로그·DB 평문 저장 금지.
- **개인정보·보존:** 기본 보존기간 **90일**(설정값). 만료 이미지는 배치로 삭제하고 통계 메타데이터와 감사 로그는 유지하되, **공식 승인 보고서(`approval_snapshots`)가 인용한 핵심 증빙은 `is_pinned=true`로 파기 제외**(`Q30`). 이미지 서빙은 **FastAPI 스트리밍 프록시**로 단일화한다(MinIO 외부 미노출). 얼굴 블러 전처리는 인터페이스만 두고 **MVP 기본 OFF**(실사업장 배포 전 재검토).
- **LLM 보안 (`Q19` · `Q22` · `Q27` · `Q39`):** **`Ollama` + `Gemma` 소형 모델**(외부 데이터 전송 0, P1 전 `MockLLMAdapter` 병행) 사용. JSON 스키마 강제·검증 실패 시 제한 재시도, 읽기 전용 DB 계정, 테이블/컬럼 allowlist, `SELECT` 단일 문장 제한, row limit·timeout 강제. 설정 변경(`F-12b`)은 **`F-15` 공통 결재라인** 최종 승인 없이 절대 적용 불가.
- **결재 무결성 · 권한 분리 (`Q22` ~ `Q28` · `Q32` ~ `Q34`):**
  - `PRIMARY`/`BACKUP`은 확인·조치 입력 가능(`CC` 열람 전용). `'오탐 확정'` 및 `'우선 확인'` 최종 종결은 `SAFETY_OFFICER`·`FIELD_MANAGER` 이상 포함 결재라인 승인 필수.
  - **`memo`/설명·소폭 표시명 수정(`NOTIFY_ONLY`, `version` 미증가) 외 모든 설정·담당자·시간표·알림 정책·카메라 변경은 `MANDATORY` 필수 결재(`Q32`).**
  - **전 업무 본인 결재·전결 금지(`4-eyes` 강제)** 및 **모든 유형 자동 승인 금지**(`FIELD_MANAGER` 기안 시 `SITE_ADMIN` 폴백, `Q34`).
  - 대결 시 원 결재자·실제 대결자 이중 기록, **에스컬레이션 시 원 `approval_steps`는 `ESCALATED` 보존 후 새 행 추가**, 전결 조건식은 `eval` 금지 안전 JSON DSL만 허용(`Q33`).
  - 승인 완료 문서는 **`approval_snapshots` SHA-256 해시 불변 잠금** + **공식 보고서(`REPORT_OFFICIAL`)만 PDF 변환 동시 저장(P1, `Q33`)**.
- **감사 로그:** 설정 변경, 권한 변경, 알림 해제/오탐 확정, CSV 반출, 결재 상신/승인/반려/회수/대결/에스컬레이션, LLM 초안 생성, 로그인 실패 등을 append-only로 기록.

---

## 10. 공식 E2E 유즈 케이스 세트 (`UC-01` ~ `UC-11`, `Q20` · `Q23`~`Q28`)

| 코드 | 시나리오 | 핵심 조건 · 입력 | 기대 판정 · 알림 단계 | 검증 포인트 |
|---|---|---|---|---|
| **UC-01** | 통로·비상구·소방설비 앞 막힘 | `KEEP_OUT` 우선 구역에 박스/자재 적치 (`captured_at`) | `VIOLATION_CANDIDATE` → **`우선 확인`** (잠정 즉시 알림) | 24h 상시 작동, SSE 푸시, 사후 처리+종결 결재 필수 |
| **UC-02** | 안전 구역 사람 진입 | `KEEP_OUT` 안전 구역 내 `person` 탐지 | `VIOLATION_CANDIDATE` → **`우선 확인`** (잠정 즉시 알림) | 24h 상시, 잠정 vs 확정 통계 분리 |
| **UC-03** | 지정 외 위험물 적치 | 금지 구역에 지정 위험물(예: 깻묵 등) 적치 | `VIOLATION_CANDIDATE` → **`우선 확인`** (잠정 즉시 알림) | 비표준 클래스(파인튜닝/수동 등록 연계) |
| **UC-04** | 정위치 물품 이탈 · 장기 부재 | 필수품 미탐지 지속 ≥ `30분` *(소방설비 구역 `is_priority_safety=true`: `소화기존-03`, 일반 필수품: 핸드카트 등)* | `ABSENCE_CANDIDATE`(`FULL_ABSENCE`) → 소방설비(우선 안전 구역): **`우선 확인`(`PRIORITY`)**, 일반 필수품: **`확인 필요`(`NEEDS_REVIEW`)** | `FULL_ABSENCE` 자동 종결 금지, 우선 안전 구역은 결재 종결 필수 (`seed.py` 일치 확정) |
| **UC-05** | 필수 물품 수량 감소 | 말통 `expected_qty=3` → `2`개 → `0`개 | `2`개: `LOW_QUANTITY`→**`주의`**(보충) / `0`개: `FULL_ABSENCE`→**`우선 확인`** | 단계 전환, `주의`는 보충 시 자동 종결 |
| **UC-06** | 일반 자재 경계 `'걸침'` | 바닥 Homography 기준 접지점이 마진 안쪽/경계 근처(박스 1/3 돌출 등) | `BOUNDARY` → **`주의`** | **위반 건수 제외**, 현장 해소 시 자동 종결 |
| **UC-07** | 애매함 → 비동기 2단계 재확인 | `640px` 저해상도에서 `AMBIGUOUS` → Celery 원본 `1080p+` 재확인 | 명확 시 `DETECTED`/`NOT_DETECTED` 갱신 / 실패 시 `UNVERIFIABLE` | 정상 치환 금지, 타임아웃 처리 |
| **UC-08** | 카메라·네트워크·분석기 장애 | 모의 RTSP 단절 또는 Edge 통신 단절 후 복구 | `INSPECTION_UNAVAILABLE` + 복구 시 `edge_outbox` idempotent 재전송 | 정상 집계 금지, 중복 저장 0건 |
| **UC-09** | `'사용 중'` 지정 및 유효 시간 만료 | 담당자가 `IN_USE` 사유 입력(기본 `2시간` TTL) 후 만료 | TTL 동안 경고 억제 → 만료 시 자동 재점검 이벤트 생성 | 연장 가능, 원인 단정 금지 |
| **UC-10** | LLM 질의 · 설정 초안 · 교육 연계 | 반복 위반 → 교육(F-11, 사후 통보) + 로컬 LLM 조회(F-12a) + 설정 초안(F-12b) | 조회 allowlist 준수, 설정 초안 **`F-15` 결재 승인 전 미반영**, 승인 후 반영 | 외부 전송 0, 본인 승인 403 차단 |
| **UC-11** | 공통 결재라인 E2E (변경·보고서·반려·대결) | ① 구역/오브젝트 변경 상신(기존 `ACTIVE` 유지) ② 반려(사유 필수)→회수/재상신 ③ 병렬 합의·전결·대결·에스컬레이션 ④ 공식 보고서 확정 | 승인 전 기존 운영본 유지 → 최종 승인 시 운영 반영·**SHA-256 불변 스냅샷 잠금**·개정판 `v2` 결재 | 5탭 결재함 일치, 자동 승인 0건, `target_version` 충돌 차단 |

---

## 11. 검증 · 테스트 기준 (DoD)

1. **기하 판정 단위 테스트:** 바닥 4점 Homography 변환 오차, 접지점 우선(원근 상단 돌출 오탐 방지), 경계(`cm` 마진 안/밖), 오목 다각형, 다중 구역, 미보정 카메라 fallback 경고.
2. **수량 감소 · 중복 병합 테스트:** `qty == expected` → `NORMAL`, `0 < qty < expected` → `LOW_QUANTITY`(`주의`), `qty == 0` → `FULL_ABSENCE`(`확인 필요`/`우선 확인`), 열린 이벤트 병합·쿨다운(10분 / 우선 0분).
3. **상태 머신 · 시간대 테스트:** `AMBIGUOUS` → 비동기 재확인 실패 → `UNVERIFIABLE`, `'계속 없음'` 30분 경과 경고 유지, `IN_USE` 2시간 만료 재확인, `주의` 자동 종결 vs `확인 필요`/`우선 확인` 사후 처리 필수, 안전 24h vs 일반 작업 시간대.
4. **집계 정합성 테스트:** `당일 종결` 탭에 진행 중 미포함, `captured_at` UTC→KST 정렬, 연간=달력연도(1~12월), `'걸침'` 위반 건수 미합산, `INSPECTION_UNAVAILABLE` 정상 미합산.
5. **Edge · 장애·복구 테스트:** 프레임 누락, 모의 RTSP 단절/재연결, **Edge 네트워크 단절 시 `edge_outbox` 적재 및 복구 시 중복 없는 재전송**, Celery Mock NVR 타임아웃, 외부 채널 실패 로그.
6. **CV 평가 분리 테스트:** `test` 평가셋 내 `is_synthetic=true` 혼입 0건 검증, 장소·시간 분리 검증, CPU 추론 시간·애매함 비율·재확인 성공률 리포트.
7. **보안·LLM·RBAC·`4-eyes` 테스트:** `CC` 쓰기 차단, `ZONE_ASSIGNEE` 오탐 확정/`우선 확인` 종결 차단, **작성자 본인 결재·전결 403 차단**, 로컬 LLM 외부 네트워크 호출 0건, allowlist 밖 테이블/DDL/DML 차단, 감사 로그 append-only 확인.
8. **결재라인(`F-15`) 테스트:** 상신 중 기존 `ACTIVE` 유지·미승인 변경 미반영, 템플릿 수정 후 진행 중 결재선 스냅샷 불변, `target_version` 충돌 차단, 반려 사유 미입력 차단, 첫 결재 후 회수 차단, 재상신 버전 연결, 병렬 합의 전원 동의/전결 조기 종결, 대결 기간 검증 및 이중 기록, 미결 시 리마인드·승격(**자동 승인 금지**), 최종 승인본 SHA-256 불변 스냅샷 잠금.
9. **완료 정의(DoD):** `UC-01`~`UC-11` 중 **P0 시나리오(`UC-01`~`UC-09`, `UC-11` P0 순차 결재 부분)** E2E 시연 성공 및 위 P0 테스트 통과, P1/P2 시나리오 단계별 통과.

---

## 12. 참고 법적 모니터링 표 (초안 · 검증 전)

> `01_product_brief.md` §7(참고 이미지 요약)에서 이관한 **참고 초안**입니다. **법률 자문이 아니며**, 최신 법령·적용 대상·사업장별 의무를 안전 담당자가 별도 검증하기 전에는 UI에서 `참고용 · 법정 점검 미대체` 고지와 함께만 노출합니다.

| 대상 | 참고 이미지 기재 근거 | 참고 이미지 기재 주기 | 시스템 보조 역할 |
|---|---|---|---|
| 통로·보행로 적치 | 산업안전보건기준에 관한 규칙 제22조, 제3조 | 상시 확인·감독 / 도급사업 제조업 순회 2일 1회, 합동 분기 1회 이상 | 통로 내 물체 후보 기록 · `우선 확인` 알림 |
| 일반 자재 적치 | 제3조 전도 방지, 작업장 정리정돈 | 상시 유지, 내부 3정5S 일·주·월(법정 주기 아님) | 구역 이탈 · `'걸침'` · 과다 적치 후보 기록 |
| 설비·소화전·비상구 주변 | 소방설비 주변 적재 금지, 비상구 앞 방치물 금지 | 소방시설 자체점검 연 1회 이상, 금지 구역 비움 상시 | 침범 후보의 `우선 확인` 알림 |
| 정위치 물품 | 직접 조항 없음 (3정5S 정위치 원칙) | 사업장 내부 일·주·월 기준 | 부재·수량 감소 후보 이력 |
| 위험물 보관 (확장) | 화학물질관리법 제26조 | 주 1회 자체 점검 · 5년 기록 · 1~4년 정기검사 | 지정 외 보관 · 혼입 후보 기록 |
