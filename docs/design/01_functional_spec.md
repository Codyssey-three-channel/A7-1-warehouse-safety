# 01. 기능 명세서 (Functional Specification)

- **문서 버전:** v1.4 (`Q1`~`Q42` 반영)
- **상위 문서:** [`./README.md`](./README.md) · [`../mvp_spec_v1.md`](../mvp_spec_v1.md)

---

## 1. 공통 기능 원칙

1. **멀티테넌트 격리 (`[확정]` Q9):** 모든 업무 데이터는 `site_id`로 논리 격리하며, 요청 사용자의 `site_id` 외 데이터 조회·수정을 차단한다.
2. **관측·판정·조치 3계층 분리 (`[확정]` Q3):** 모델은 관측(`DETECTED`/`NOT_DETECTED`/`AMBIGUOUS`)만 수행하며 `'사용 중'`/`'이동 작업'`/`'방치'` 의도를 자동 단정하지 않는다.
3. **시각 정합성 (`[확정]` Q22):** 타임라인·정렬·집계의 기준 시각은 **`captured_at`(UTC 저장, KST 표시)**이며, 서버 수신 시각 `received_at`을 병행 저장해 시계 드리프트를 감시한다.
4. **결재 무결성 (`[확정]` Q23~Q28):** 필수 결재 대상의 변경·확정은 `F-15` 최종 승인 시에만 운영본(`ACTIVE`)에 반영되며, 전 업무 **본인 결재·전결 금지(`4-eyes`)** 및 **자동 승인 금지**를 강제한다.
5. **장애 비정상 처리 (`[확정]`):** 점검 누락·장비 장애·원본 재확인 실패는 절대 `NORMAL`로 치환하지 않는다.

---

## 2. 기능별 상세 명세 (`F-01` ~ `F-15`)

### F-01. 섹터 관리 (`P0`)
- **목적:** `Site → Facility → Line → Zone` 3단 이상 계층과 담당자를 관리한다.
- **입력:** 계층 명칭, 상위 ID, `is_active`, `is_priority_safety`(안전 우선 여부), 연결 카메라 ID, 담당자 목록(`PRIMARY`/`BACKUP`/`CC`), 운영 시간표(`zone_schedules`).
- **처리 규칙:**
  - 생성/수정/비활성화 요청은 `F-15` 결재라인(`SECTOR_CHANGE`, `MANDATORY`)에 `DRAFT`/`PENDING` 초안으로 상신한다.
  - 기존 `ACTIVE` 레코드는 최종 승인 전까지 그대로 유지된다(`Q25`).
  - 비활성 구역은 점검 스케줄에서 제외되지만 과거 이벤트·보고서 이력은 유지된다.
- **예외:** 하위 활성 `Zone`이 있는 `Line`/`Facility` 비활성화 요청 시 영향 구역 목록 경고를 표시하고 명시 확인 후 상신한다.
- **권한:** 열람(전 역할, `site_id` 범위) / 상신(`FIELD_MANAGER`, `SAFETY_OFFICER`, `SITE_ADMIN`) / 결재(`F-15`).
- **수용 기준:**
  - 타 `site_id` 접근 시 `403`/`404`.
  - 결재 대기 중 `Zone` 이름/활성 상태 변경이 운영 DB에 반영되지 않음.

### F-02. 카메라 · 입력 관리 (`P0` / `P2`)
- **목적:** 이미지 업로드, 동영상 프레임, 모의 RTSP(`P0`) 및 실제 NVR(`P2`) 입력 소스를 등록하고 헬스 상태를 추적한다.
- **입력:** 카메라명, 소속 `Line`, `input_type`(`UPLOAD`/`VIDEO`/`MOCK_RTSP`/`NVR`), 접속 정보 환경변수 키(`stream_ref_env_key`), 채널, 해상도 프로필(`640px` 1차 / 원본 `1080p+`).
- **처리 규칙:**
  - 비밀번호/토큰/RTSP URL 자격증명은 평문으로 DB·로그·Git에 저장하지 않는다.
  - 주기 수집 실패·프레임 누락·지연 임계 초과 시 `device_health` 및 `inspections`(`is_available=false`, `INSPECTION_UNAVAILABLE`)를 기록한다.
  - Edge 단절 시 `edge_outbox`에 적재하고 복구 시 `idempotency_key`로 중복 없이 중앙에 재전송한다(`Q13`).
- **권한:** 관리(`SITE_ADMIN`, `FIELD_MANAGER`) / 헬스 열람(전 역할).
- **수용 기준:** 모의 RTSP 강제 중단 시 1주기 내 `INSPECTION_UNAVAILABLE` 기록 및 대시보드 장애 배너 표시; 복구 후 중복 `inspections` 0건.

### F-03. 구역 · 바닥 4점 Homography 보정 설정 (`P0`)
- **목적:** 카메라 기준 이미지 위에 다각형 경계, 규칙 유형, 실측 안전 마진(`cm`), 4점 Homography 보정값을 설정한다.
- **입력:** 기준 이미지, 다각형 꼭짓점 배열(최소 3점), `rule_type`(`KEEP_IN`/`KEEP_OUT`/`ABSENCE_WATCH`), `safety_margin_cm`(임시 프리셋 `50cm`, 실측 규정 `[검증 필요]`), `boundary_tolerance_cm`(임시 `10cm`), `check_interval_sec`(`30s`/`300s` `[임시 프리셋]`), `cooldown_sec`(우선 `0s` / 일반 `600s` `[임시 프리셋]`), `allow_auto_resolve`, 4점 이미지 좌표 + 실측 가로/세로 `cm`.
- **처리 규칙:**
  - 자기교차 다각형, 음수 마진, 0/음수 실측 길이는 저장/상신 단계에서 `422` 차단한다.
  - 4점 Homography가 유효하면 역변환 오차 미리보기를 보여 주고, 미보정 시 저장은 가능하되 `calibration_missing=true` 경고 배지를 상시 노출한다(`Q17`).
  - 운영 중인 구역·규칙·보정 변경은 **`F-15`(`RULE_CALIB_CHANGE`, `MANDATORY`)** 승인 후 반영한다.
- **수용 기준:** 오목 다각형 저장 가능, 자기교차 다각형 거부, 미보정 카메라 이벤트에 경고 플래그 자동 기록.

### F-04. 물체 등록 & 클릭 자동 세그멘테이션 (`P0` / `P1`)
- **목적:** 관리자가 사업장별 중요 물체를 등록·검수하고 영역·중요도·수량·확인 주기를 지정한다.
- **입력:**
  - `P0` 수동 등록: `bbox`/다각형, 물체명(`label`), `model_class_name`, `importance`, `expected_qty`(수량 감시 시 `>=1`), `allowed_absence_sec`(선택), `check_interval_sec`, 담당자 연결.
  - `P1` 클릭 세그멘테이션: 기준 이미지 + 클릭 좌표 `(x, y)` → **`MobileSAM`**(`Q39`, CPU 친화) 마스크 반환 → *"이게 맞나요?"* 확인(오추출·지연 시 `P0` 수동 보정으로 전환).
- **처리 규칙 (`Q23` · `Q32`):**
  - **`MANDATORY`(필수 결재):** 섹터/구역 다각형, 규칙/마진/보정, 카메라 추가·삭제·스트림 변경, `object_profiles` 핵심(위치/마스크/클래스/중요도/기준수량/허용부재/주기), **`zone_schedules`**, **`notification_policies`**, **`assignments`** 변경 전부.
  - **`NOTIFY_ONLY`(즉시 반영 + 사후 통보, `version` 미증가):** `memo`/설명·소폭 표시명 수정(`memo_updated_at` 분리로 대기 중 결재 건의 `target_version` 충돌 방지), 교육 이력(`F-11`), 경미 `'주의'`/`'확인 필요'` 조치.
- **수용 기준:** 모델이 자동으로 관리 대상을 확정 저장하는 경로가 없으며, 세그멘테이션 실패 시 수동 폴리곤 저장 가능.

### F-05. 탐지 · 3상태 분류 · 구역 기하 판정 (`P0`)
- **목적:** 스냅샷 프레임당 **1회 추론 팬아웃**(`Q15`)으로 카메라 소속 모든 구역의 객체 존재·위치·수량을 판정한다.
- **처리 규칙:**
  - `DetectorAdapter` 인터페이스로 모델·가중치·`conf_threshold`를 설정값으로 교체한다(`Q1` `[팀 미결정]`).
  - **스냅샷 기반 판정(`Q16`):** 프레임 간 트래킹 ID는 MVP에서 사용하지 않는다.
  - **3상태 관측:** `DETECTED` / `NOT_DETECTED` / `AMBIGUOUS`(신뢰도 구간·최소 박스 크기·블러/저조도·직전 대비 급작 소실).
  - **접지점 우선 판정(`Q17`):** 마스크가 있으면 바닥 접지 영역, 없으면 `bbox` 하단 중앙을 Homography `cm` 좌표로 변환해 판정.
  - **판정 결과:** `NORMAL` / `BOUNDARY`(`'걸침'`) / `VIOLATION_CANDIDATE` / `ABSENCE_CANDIDATE`(`FULL_ABSENCE` | `LOW_QUANTITY`) / `NEEDS_REVIEW` / `UNVERIFIABLE` / `INSPECTION_UNAVAILABLE`.
- **수용 기준:** 동일 프레임에 3개 구역이 있어도 탐지 추론은 1회 수행, 원근 때문에 박스 상단만 선 밖으로 나간 케이스에서 접지점이 마진 내이면 `NORMAL`.

### F-06. 비동기 2단계 원본 재확인 (`P0` / `P2`)
- **목적:** 저해상도(`640px`) 1차 관측에서 애매/의심(`0.20~0.60`, `min_box_area_px=400`, `Q35`)으로 분류된 건만 고해상도 원본(`1080p+`)으로 재확인한다(`Q18` · `Q29`).
- **처리 규칙:**
  - **`AMBIGUOUS`일 때만 Edge가 `POST /edge/ingest`에 원본(`1080p+`)을 함께 선업로드**해 MinIO에 적재한다(`Q29`, Edge 인바운드 `0` 원칙 유지).
  - 중앙은 1차 결과를 즉시 기록하고, Redis/Celery 비동기 큐로 재확인 잡을 발행한다(타임아웃 `[임시 프리셋]`: 30초).
  - `P0`: 적재된 원본(`Mock NVR` 포함) + 규칙 기반 의심 조건.
  - `P2`: 실제 NVR API(NTP·타임존 정합성 검증 필수) + 경량 ML 점수 모델(`quality_features_json` 기반).
  - 원본 조회 실패·타임아웃·재추론 모호 → **`UNVERIFIABLE`** 또는 **`NEEDS_REVIEW`**(절대 `NORMAL` 치환 금지).
- **수용 기준:** 재확인 중 장애/타임아웃 시 이벤트가 유실되지 않고 `UNVERIFIABLE`로 전환되며 감사 증거에 실패 코드가 남음.

### F-07. 이벤트 · 상태 머신 (`P0`)
- **목적:** 관측·판정·조치 상태를 분리 저장하고 모든 상태 전이 이력(`event_state_history`)을 append-only로 보존한다.
- **처리 규칙:**
  - **중복 병합(`Q15`):** 동일 `(zone_id, object_profile_id/rule_id)`에 열린 이벤트 존재 시 새 이벤트를 만들지 않고 `occurrence_count += 1`, `last_seen_at`, 증거 누적.
  - **쿨다운(`Q15`):** 종결 후 `cooldown_sec`(임시 `10분`, 우선 구역 `0` 허용) 내 동일 조건 재오픈 억제. 이후 재발생 시 `previous_event_id`로 연결.
  - **자동 종결(`Q21`):** 현장 해소(`EVENT_ENDED`) 시 **`'주의'`** 등급만 자동 `RESOLVED` 허용. **`'확인 필요'`·`'우선 확인'`**은 `POST_ACTION_PENDING`으로 유지.
  - **결재 게이트(`Q23`·`Q27`):** `FALSE_POSITIVE` 확정과 `'우선 확인'` 최종 종결은 `F-15` 승인 완료 시에만 전환.
- **수용 기준:** 미완료·결재 대기 건은 `조치 필요` 탭에 유지되고 `당일 종결` 탭에 섞이지 않음(`Q10`).

### F-08. 위치 이탈 · `'사용 중'` · 수량 감소 (`P0`)
- **목적:** 정상 사용과 무단 방치/이탈/분실을 오탐 없이 구분할 수 있도록 후보 상태·지속 타이머·사유 유효 시간을 제공한다.
- **처리 규칙:**
  - **지속 부재 경고:** 일반 필수품 `FULL_ABSENCE` 지속 시간이 `allowed_absence_sec`(미설정 시 `[임시 프리셋] 30분`) 초과 시 담당자 확인 전까지 **`'확인 필요'`** 경고 유지.
  - **수량 감소 PoC(`Q3`):** `0 < detected_qty < expected_qty` → `LOW_QUANTITY`(`'주의'`/보충 필요); `detected_qty == 0` → `FULL_ABSENCE`(우선 품목=`'우선 확인'`, 일반 필수품=`'확인 필요'`).
  - **담당자 사유 선택:** `IN_USE`(사용 중), `MOVING_WORK`(이동 작업 중), `MISPLACED_VIOLATION`(정위치 이탈 확정), `FALSE_POSITIVE`(오탐 요청), `UNVERIFIABLE`(확인 불가).
  - **`IN_USE`/`MOVING_WORK` 유효 시간(`Q21`):** 기본 **`2시간`**(연장 가능). 만료 시 Celery 스케줄러가 자동 재점검 이벤트를 생성한다.
- **수용 기준:** `3→2→0→3` 시나리오에서 `LOW_QUANTITY(주의)→FULL_ABSENCE(우선 확인)→해소` 전환 및 `2시간` 만료 재확인 테스트 통과.

### F-09. `"안전 알림"` 3단계 · 다채널 · 재알림/승격 (`P0` / `P1`)
- **목적:** `'고위험 알람'`을 대체한 `"안전 알림"` 3단계(`주의`/`확인 필요`/`우선 확인`)로 담당자에게 지연 없이 알린다.
- **처리 규칙:**
  - 실시간 `'안전 알림'` 발송은 **결재 없이 즉시 수행**한다(`Q23`).
  - 운영 시간표(`zone_schedules`, `Q21`·`Q35`): 안전 구역 **24h 상시** / 일반 3정5S 구역 **월~토 `07:00~19:00 KST`만 알림**(비작업 시간은 점검 기록만 저장).
  - `P0`: 대시보드 SSE 실시간 푸시. `P1`: 외부 채널 플러그인(**`Slack` 웹훅 + `SMTP` 이메일**, `Q39`) + 미확인 재알림·상위 승격(우선 `5m/15m`, 확인 필요 `30m/2h`, `BACKUP→SAFETY_OFFICER→FIELD_MANAGER`).
  - 모든 발송 시도·실패·재시도를 `notification_deliveries`에 기록한다.
- **수용 기준:** 알림 채널 설정 변경 시 코드 수정 없이 반영, 외부 채널 실패가 이벤트 저장/SSE 푸시를 막지 않음.

### F-10. 보고서 (`P0`)
- **목적:** 주간·월간·**연간(달력연도 1~12월)** 준수/조치/재발 추이를 집계하고 공식 보고서를 결재 확정한다.
- **처리 규칙:**
  - **`내부 3정5S`(`INTERNAL_5S`)**와 **`법정 참고`(`LEGAL_REF`)** 데이터를 필터 및 집계에서 명확히 분리한다.
  - **`'걸침'`(`BOUNDARY`)**은 위반 건수에서 제외하고 별도 건수로 집계한다(`Q10`).
  - **`INSPECTION_UNAVAILABLE`**은 정상 건수에 합산하지 않는다.
  - **`당일 종결`** 탭·지표는 **`resolved_at`(KST `00:00~23:59`)** 기준 완료 건(`RESOLVED`/`FALSE_POSITIVE`)만 포함하고, **발생 추이·타임라인**은 **`captured_at`(KST)** 기준이다(`Q10`·`Q31`).
  - **핵심 지표 산식 (`Q31`):** `정상률 = 정상 / (총 점검 - 점검 불가 - 걸침)` *(분모 0 → `N/A`)*, **`평균 확인 시간`**(`opened_at → acknowledged_at`)과 **`평균 처리 시간`**(`opened_at → resolved_at`)을 분리 병기한다.
  - **공식 확정:** `F-15`(`REPORT_OFFICIAL`, `MANDATORY`) 승인 완료 시 **`approval_snapshots` JSON + SHA-256** 불변 스냅샷 + **PDF 변환 동시 저장(`is_pinned`, P1, `Q33`)**으로 잠그며, 수정은 개정판(`v2`) 신규 결재로만 허용한다(`Q28`).
  - CSV 내보내기 시 감사 로그(`REPORT_EXPORT`) 기록 + 법정 점검 미대체 문구 헤더/주석 포함.
- **수용 기준:** DB 원본 쿼리 합계와 보고서 화면·스냅샷 JSON·CSV 수치가 100% 일치.

### F-11. 교육 · 개선 관리 (`P1`)
- **목적:** 반복 위반 사례를 근거로 재교육 이력을 기록한다.
- **입력:** 연관 이벤트 ID(다중 선택), 대상 그룹, 교육 일자, 내용/자료, 참석자 목록, 확인자.
- **처리 규칙:** 등록·수정은 즉시 반영 + 결재선 **사후 통보(`NOTIFY_ONLY`)** (`Q23`). 모델이 직원 교육 효과를 자동 판정하지 않는다.
- **수용 기준:** 반복 위반 이벤트 상세 화면에서 관련 교육 이력을 역추적 가능.

### F-12. 내부(로컬) 소형 LLM 조회 & 설정 초안 (`P1` / `P2`)
- **목적:** 외부망 전송 없이 로컬 소형 LLM(**`Ollama` + `Gemma` 소형 모델**, P1 전 `MockLLMAdapter` 병행, `Q19`·`Q39`)으로 자연어 조회 및 설정 초안 작성을 지원한다.
- **처리 규칙:**
  - **`F-12a` 조회(`P1`):** 자연어 질문 + 허용 스키마 메타데이터만 로컬 LLM에 전달 → **JSON 조회 계획** 생성(스키마 검증 실패 시 최대 2회 재시도) → 서버 allowlist(테이블/컬럼/연산자/row limit/timeout) 검증 → **PostgreSQL 읽기 전용 계정(`SELECT` 단일 문장)** 실행.
  - **`F-12b` 설정 초안(`P2`):** 자연어 요청 → 섹터/구역/오브젝트 변경 diff JSON 초안 생성 → 미리보기 → **`F-15`(`LLM_CONFIG`, `MANDATORY`, `4-eyes`)** 상신.
  - 외부 LLM API 호출(인터넷 Egress)을 네트워크·코드 레벨에서 모두 차단한다.
- **수용 기준:** DDL/DML/allowlist 밖 컬럼/타 `site_id` 질의 100% 차단, 미승인 초안 DB 반영 0건, 외부 네트워크 패킷 0건.

### F-13. 맞춤 데이터셋 다각도 촬영 (`P2`)
- **목적:** 현장 특화 물체의 다각도 이미지를 수집·라벨링해 파인튜닝 데이터 버전으로 관리한다.
- **처리 규칙:** `split`(`train`/`val`/`test`) 명시 관리, `is_synthetic=true` 샘플의 `test` 저장을 DB/API에서 하드 차단(`Q7`).
- **수용 기준:** 합성/실촬영 혼입 시도 시 `400`/`422` 거부, 버전별 Export(YOLO/COCO 형식) 가능.

### F-14. RBAC · 감사 로그 · 보존 관리 (`P0` / `P1`)
- **목적:** 최소 권한 접근 제어, 변조 불가 감사 추적, 증거 이미지 보존·정리를 보장한다.
- **처리 규칙:**
  - **인증·RBAC·세션 (`Q36`):** 모든 엔드포인트 `role` + `site_id` 검증. JWT(`Access 30분` / `Refresh 7일`), 연속 **`5회` 로그인 실패 시 `15분` 잠금**, 업로드 상한 **이미지 `20MB` / 동영상 `200MB` / JSON `2MB`**.
  - **감사 로그:** DB 역할 수준에서 `UPDATE`/`DELETE` 권한을 제거해 **append-only** 보장.
  - **증거 서빙 & 보존 (`Q30`):** MinIO 외부 미노출 + **FastAPI 스트리밍 프록시 단일화**. 기본 보존 **`90일`**(`[임시 프리셋]`), 단 **공식 승인 보고서(`approval_snapshots`) 인용 증빙은 `is_pinned=true`로 파기 제외**. 일반 만료 이미지는 삭제 후 UI에 `보존 만료·파기됨` 플레이스홀더 표시.
  - 얼굴 블러 전처리: 파이프라인 훅만 두고 **MVP 기본 `OFF`**(`Q11`).
- **수용 기준:** `CC` 쓰기 `403`, `ZONE_ASSIGNEE` 오탐 확정 직접 호출 `403`, 만료 테스트 객체 정상 파기.

### F-15. 공통 전자결재 · 결재라인 (`P0` / `P1` / `P2`)
- **목적:** `오탐 확정`, `'우선 확인'` 종결, 공식 보고서, 섹터/구역/규칙/보정/핵심 오브젝트 변경, LLM 설정 초안을 **단일 결재 엔진**으로 통합 통제한다(`Q23`~`Q28`).
- **입력:** `doc_type`, `target_type`, `target_id`, `target_version`, `title`, `draft_payload_json`, 참조자(선택), 사유.
- **처리 규칙:**
  - 상신 시 `approval_templates`에서 `(site_id, doc_type, zone_id, importance)` 최적 매칭 후 **`approval_steps` 스냅샷 고정**(`Q24`).
  - **기본 결재선 매트릭스 (`Q34`, `[임시 프리셋]`):**
    - `ACTION_CLOSE` / `FALSE_POSITIVE`: `기안(담당)→검토(SAFETY)→최종(FIELD)` `[24h / 12h 리마인드 / 36h 승격]`
    - `REPORT_OFFICIAL`: `기안(FIELD)→합의(SAFETY)→최종(SITE_ADMIN)` `[48h / 24h / 72h]` *(P0 순차 처리)*
    - 설정 7종(`SECTOR`/`OBJECT`/`RULE_CALIB`/`SCHEDULE`/`POLICY`/`CAMERA`/`ASSIGNMENT`): `기안→검토(SAFETY)→최종(FIELD)` `[24h / 12h / 36h]`
    - `LLM_CONFIG`: `기안→검토(SAFETY)→최종(SITE_ADMIN)` `[24h / 12h / 36h]`
    - `FIELD_MANAGER` 기안 시 `4-eyes` 준수를 위해 `SITE_ADMIN` 폴백.
  - **단계 유형:** `SUBMIT` / `REVIEW`(순차, `P0`) / `FINAL_APPROVE`(`P0`) / `CC`(열람, `P0`) / `AGREE`(병렬·전원 동의, `P1`) / `DELEGATED_FINAL`(전결, **`eval` 금지 안전 JSON DSL**: `doc_type`/`alert_level`/`importance`/`is_priority_safety` + `eq`/`in`/`and`/`or`, `Q33`).
  - **`4-eyes` 강제(`Q27`):** `requester_id == actor_id`인 승인·전결·대결을 서버에서 무조건 `403` 차단.
  - **반려·회수·재상신(`Q26`):** 반려 시 사유 필수(빈 문자열 거부), 회수는 모든 결재 단계가 미처리(`WAITING`/`PENDING`)일 때만 가능, 재상신은 `previous_request_id`와 `revision_no + 1` 연결.
  - **대결·에스컬레이션(`P1`, `Q26`·`Q33`):** `approval_delegations` 기간 유효 검증 후 이중 기록. 미결 `due_at` 초과 시 원 행을 **`status='ESCALATED'`**로 보존하고 상위 결재자용 **새 행 추가**(**자동 승인 절대 금지**).
  - **낙관적 락 & 불변 스냅샷(`Q25`·`Q28`·`Q33`):** 최종 승인 시 `target_version` 일치 검증 후 트랜잭션 내에서 운영본 반영 + `approval_snapshots`(`JSON + SHA-256`, 공식 보고서는 PDF 동시 저장 P1) 생성. 충돌 시 `409 Conflict` 반환.
- **수용 기준:** `UC-11` 및 `mvp_spec_v1.md` §11 결재라인 테스트 전 항목 통과.

---

## 3. 비기능 요구사항 (NFR 초안)

| 항목 | 목표/원칙 | 비고 |
|---|---|---|
| **성능** | 1차 저해상도 추론·이벤트 처리 지연 및 SSE 알림 전달 지연은 실측 후 기준 확정 | `[검증 필요]` CPU/GPU 사양 확정 후 수치화 |
| **신뢰성** | Edge 단절 시 `edge_outbox` 로컬 영속화 + 복구 시 100% 무중복 재전송 | `idempotency_key` 유니크 제약 |
| **가용성/복구** | Docker Compose 헬스체크·자동 재시작, PostgreSQL 일일 백업(로컬/외부 정책 `[검증 필요]`) | RPO/RTO는 운영 배포 전 확정 |
| **보안** | HTTPS/TLS, 평문 비밀정보 0건, 내부 LLM 외부망 `DENY`, SQL 파라미터 바인딩 | OWASP 기본 점검 대상 |
| **관측성** | 구조화 JSON 로그(`request_id`/`site_id`/`event_id`), 카메라/큐/LLM 지연 메트릭 | §03 참고 |
| **국제화/시각** | UI 한국어 기본, DB/API `UTC ISO-8601`, 화면 `Asia/Seoul(KST)` | `captured_at` 기준 |
| **접근성** | 알림 3단계는 색상 외 **텍스트 배지 + 아이콘** 동시 표시(색각 이상 대비) | 현장 가독성 확보 |
