# 07. 파이프라인 설계 (Pipelines: P-1 ~ P-8)

- **문서 버전:** v1.4 (`Q1`~`Q42` 반영)
- **상위 문서:** [`./README.md`](./README.md) · [`./04_sub_architectures.md`](./04_sub_architectures.md)

---

## P-1. 프레임 수집 & 전처리 파이프라인 (`F-02`, `Q13`)

```text
[UPLOAD / VIDEO / MOCK_RTSP / (P2) NVR]
  │ 1) 프레임 획득 + UTC captured_at 스탬프 + frame_sha256
  │ 2) 실패/타임아웃 → device_health(OFFLINE) + INSPECTION_UNAVAILABLE 기록
  │ 3) AMBIGUOUS 판정 시에만 원본(1080p+) 동봉 플래그 세팅 (Q29, Edge 인바운드 0)
  │ 4) 1차 추론용 리사이즈(640px) + CLAHE 조도 보정 + [옵션] 얼굴 블러(기본 OFF)
  ▼
[P-2 입력 큐]
```
- **영상 파일(`F-17`):** 임시 파일로 받아 `interval_sec`마다 한 장씩 뽑고, 카메라 사진과 같은 함수로 차례로 판정한다. 끝나면 파일을 지운다.
- **입력:** 카메라 설정, 주기(`30s` 우선 / `300s` 일반 `[임시 프리셋]`).
- **실패 정책:** 스트림 단절 시 지수 백오프 재연결; 점검 불가 프레임을 절대 정상 처리하지 않음.
- **메트릭:** 프레임 취득 지연, 드롭률, `clock_skew_ms`.

---

## P-2. CV 1차 탐지 팬아웃 → 3상태 분류 → 비동기 2단계 재확인 (`F-05`, `F-06`, `Q1`, `Q15`, `Q16`, `Q18`)

```text
[640px 프레임 (Edge)]
  │ 0) 변화 감지(통합 명세 A15, 중앙 서버에서 한다): 마지막으로 탐지한 사진과 같으면 그 결과를 다시 쓴다. 중요 구역 카메라는 늘 탐지
  │ 1) DetectorAdapter.detect() — 카메라 프레임당 **1회 추론** (기본 YOLOv8n conf 0.40, Q38)
  │ 2) 스냅샷 기반(Q16: 트래킹 미사용) 3상태 분류:
  │      - DETECTED / NOT_DETECTED / AMBIGUOUS
  │      - 조건: 0.20~0.60 구간(Q35), 최소 박스 400px, 블러/저조도, 급작 소실
  │ 3) edge_outbox(상한 2GB/10,000건, Q36) 저장 → POST /api/v1/edge/ingest
  │      (AMBIGUOUS 시에만 원본 1080p+ 선업로드 · 단절 시 버퍼·복구 재전송, Q29)
  ▼
[중앙 서버]
  ├─ 즉시 inspections(1차) + detections 저장 (quality_features_json 포함)
  ├─ 명확(DETECTED/NOT_DETECTED) → [P-3 구역 기하·수량 판정]
  └─ 의심(AMBIGUOUS) → 원본 MinIO 적재 + Redis/Celery 비동기 큐 `cv.recheck` 발행
          │
          ▼ (worker-cv)
      MinIO에서 선업로드된 원본(1080p+) 로드 (P2 실제 NVR 병행 검토)
          ├─ 성공 → 원본 1080p+ 재추론 → [P-3 판정] (is_rechecked=true)
          └─ 타임아웃/실패/모호 → UNVERIFIABLE 또는 NEEDS_REVIEW ('확인 필요')
```
- **재확인 큐 정책:** 우선 구역(`is_priority_safety=true`) 우선 처리; `time_limit=30s` `[임시 프리셋]`.
- **P2 확장:** 누적된 `detections.quality_features_json` + 정답/오탐 라벨로 경량 ML 의심 점수 모델을 학습해 규칙 조건 대체.

---

## P-3. 구역 기하(`4점 Homography` · 접지점 우선 · `'걸침'`) & 수량 판정 (`F-03`, `F-05`, `F-08`, `Q4`, `Q17`)

1. 카메라 보정 로드 (`camera_calibrations`, `mode=HOMOGRAPHY`이면 행렬 `H` 로드; `NONE`이면 `calibration_missing=true` 경고 + 픽셀 fallback).
2. 해당 카메라의 모든 활성 `Zone`으로 **1차 탐지 결과를 팬아웃**(`Q15`).
3. **접지점 추출(`Q17`):** 마스크 있으면 바닥 접지 영역, 없으면 `bbox` 하단 중앙 `((x1+x2)/2, y2)`.
4. `H`로 평면 실측 좌표(`cm`) 변환 → 다각형 내부/외부 및 경계 최단 거리 `d(cm)` 산출.
5. **규칙별 판정:**
   - **`KEEP_IN`:** `내부 && d >= safety_margin_cm` → `NORMAL` / `-tolerance_cm <= d < safety_margin_cm` → **`BOUNDARY` (`'걸침'`, `주의`, 위반 제외)** / 외부 → `VIOLATION_CANDIDATE`.
   - **`KEEP_OUT`:** `내부 || d < safety_margin_cm` → `VIOLATION_CANDIDATE` (안전 우선 구역 → 즉시 **`우선 확인`** 잠정 알림).
   - **`ABSENCE_WATCH` (`expected_qty > 0`):**
     - `detected_qty >= expected_qty` → `NORMAL`
     - `0 < detected_qty < expected_qty` → `ABSENCE_CANDIDATE`(`LOW_QUANTITY`, **`주의`**)
     - `detected_qty == 0` → `ABSENCE_CANDIDATE`(`FULL_ABSENCE`, 우선 품목=`우선 확인`, 일반 필수품=`확인 필요` + `30분` 타이머)
6. **출력:** 판정 결과를 **이벤트 엔진(`W-1`~`W-3`)**으로 전달.

---

## P-4. 클릭 자동 세그멘테이션 & 수동 보정 파이프라인 (`F-04`, `Q5`, `Q18`)

```text
[관리자 기준 이미지 클릭 (x, y)]
  │ 1) POST /api/v1/objects/segment-preview
  │ 2) worker-cv: **`MobileSAM`** SegmenterAdapter.segment_from_point() (Q39)
  │ 3) 폴리곤 단순화(Douglas-Peucker) + 면적/경계 유효성 체크
  ▼
[프론트 오버레이] "이게 맞나요?"
  ├─ [확인·사용] → 폼에 seg_mask_json 채움 → F-15 결재 상신(OBJECT_CHANGE)
  │     └─ 윤곽 안쪽을 OBJECT_LOOK으로 저장 → 승인 뒤 점검마다 같은 면 찾기(F-16: SIFT + RANSAC)
  ├─ [다시 클릭] → 추가 점(포함/제외) 또는 재시도
  └─ [수동 보정 / 실패·타임아웃] → 직접 bbox/폴리곤 그리기 → F-15 결재 상신
```
- 모델 추론이 실패하거나 기준 시간 초과 시 자동으로 수동 그리기 모드를 안내하며 흐름이 막히지 않게 한다.
- **메모리 관리 (`Q41`):** `worker-cv` 동시성 `1`, `MobileSAM` **온디맨드 로드 → 유휴 `60s` 언로드**(`[임시 프리셋]`).

---

## P-5. 데이터셋 구축 · 맞춤 다각도 촬영 · 파인튜닝 · 평가 파이프라인 (`F-13`, `Q7`)

```text
[공개 데이터셋 (5종: cardboard_box/wood_crate/fire_extinguisher/jerrycan/hand_cart, Q37)]
  + [부족분 합성 데이터 (배경합성/증강)] (※ 수량 PoC: jerrycan 3개 · fire_extinguisher 2개)
                                │ (is_synthetic 플래그 보존)
                                ▼
                    train / val (튜닝·학습 전용)
                                                      [팀 직접 촬영 실촬영 데이터 — Q40 연구소 겸 소형 창고]
                                                      (장소·시간 완전 분리, is_synthetic=false)
                                                                │
                                                                ▼
                                                           test (평가 전용)
                                                                │
[F-13 맞춤 다각도 촬영] ──► 라벨 검수 ──► 버전 태깅 ──► 파인튜닝 ──► 평가 리포트
(※ DB CHECK 제약으로 is_synthetic=true → test 혼입 하드 차단)
```
- **오탐 피드백 루프:** `FALSE_POSITIVE` 확정 완료 건은 비식별 검토 후 별도 `retrain_pool`로 적재하고 차기 버전 학습에 반영한다.
- **평가 산출물:** 클래스별 Precision/Recall/mAP, `AMBIGUOUS` 비율, 재확인 성공률, CPU/GPU 추론 지연(`ms/frame`). 검증 전 목표 KPI 보장 금지.

### P-5.1 공개 데이터셋 후보 레지스트리 (`train`/`val` 전용, `Q42`)

> **상세 기획서:** 파인튜닝 0~4단계(베이스라인 → 도메인 학습 → 합성 보강 → Hard-Negative/Replay Buffer 추가 학습 → `F-15` 승격 게이트·롤백)는 [`../fine_tuning_and_continual_learning_plan.md`](../fine_tuning_and_continual_learning_plan.md)를 기준으로 합니다.

| 대상 클래스 (`Q37`) | 데이터셋 후보 · 출처 | 규모 · 라벨 | 라이선스 · 주의 |
|---|---|---|---|
| 창고 전반·대차·통로 사람·적재 불량 | **AI-Hub 「물류창고 내 작업 안전」** (`dataSetSn=510`) | 576,908장(14개+ 창고), `bbox`+`polygon` JSON | **받아서 골라 학습했다** ([학습 과정](../wiki/training.md)) (`UA-02/04`·`UC-18/19/20`, `UC-18` 빈 라벨 보존, `SO-22` 수동 선별; `UC-04` 미존재) |
| `fire_extinguisher` | Roboflow `FireExtinguisher` (`fireextinguisher-z5atr`) | 3,262장, 8클래스(`Fire_Exit` 등) | **CC BY 4.0 확인 (2026-12-20)** · Export UI 버전 확인 필요 |
| `fire_extinguisher` | Roboflow `Projet 3A` (`fire-extinguisher-detection`) | 580장 | **CC BY 4.0 확인 (2026-12-20)** · `version=3` |
| `jerrycan` | Roboflow `Jerrycans` (`ansfer/jerrycans-uaog4`) | 원본 36장 / 증강 86장 (소량) | **CC BY 4.0 확인 (2026-12-20)** · `version=2` · **합성 보강(`train` 전용) + 직접 촬영 필수** |
| `hand_cart` | Roboflow `Cart Detection` (`smart-factory/cart-detection`) | 102장 (`Person`, `Cart`) | **CC BY 4.0 확인 (2026-12-20)** · Export UI 버전 확인 필요 · 대차 추가 촬영 권장 |
| `cardboard_box` / `wood_crate` | Roboflow `Warehouse` / `wooden crate` 검색군(팔레트는 다른 물건이라 쓰지 않는다) | 다수 (수백~수천 장) | 프로젝트별 CC BY 4.0 확인 후 사용 |

- **3정5S/3정5행 시각 참고 기준 (`Q42`):** 황색 안전선/통로선(`10~15cm`), 이동 물품(대차·소화기·보관대) 정위치 코너선, 최소(황색)/최대(적색) 재고 표시; 대표 위반 사례는 대차 구획 이탈, 출입문 입구 적치, 공박스 대기장소 무질서.
- **저작권·분리 원칙:** 웹 검색 참고 이미지(예: `image-search/`)는 **Git 커밋 및 학습/평가 사용 금지**. 평가셋(`test`)은 반드시 **`Q40` 연구소 겸 소형 창고** 직접 촬영본만 사용. 2026-12-25부터 모델 비교는 합성 평가 사진(`synthetic_eval`)으로 한다.

---

## P-6. 알림 발송 · 재알림 · 승격 & SSE 실시간 푸시 파이프라인 (`F-09`, `F-15`, `Q2`, `Q8`, `Q14`)

```text
[이벤트 생성/갱신 또는 결재 상태 변경]
  ├─ 즉시: SSE 브로커 전파 (`--workers 1` 현행: 인메모리 브로커 / 워커 2+ 확장 시 Redis Pub/Sub `site:{site_id}:events` 전환)
  │           └─ FastAPI SSE(/events/stream) → 브라우저 실시간 갱신
  ├─ 비동기(P1): Celery `notify.dispatch`
  │     └─ notification_policies 조회 → NotifierAdapter (**`Slack` 웹훅 / `SMTP` 이메일**, Q39)
  │           └─ notification_deliveries 기록 (실패하면 `FAILED`로 적는다. 다시 보내지 않고 다음 재알림 때 새로 보낸다)
  └─ 주기(Beat):
        ├─ 미확인 이벤트: remind_interval_sec 도달 시 재알림
        ├─ 장기 미확인: escalate_after_sec 도달 시 BACKUP→SAFETY→FIELD 승격
        └─ 결재 미결(F-15): due_at 초과 시 리마인드·상위 승격 (자동 승인 금지)
```

---

## P-7. 내부(로컬) 소형 LLM 조회 & 설정 초안 파이프라인 (`F-12`, `Q19`, `Q27`)

```text
[자연어 입력]
  │ 1) 스키마 메타데이터 + 사용자 역할/site_id 컨텍스트 구성 (이미지/원본행 미포함)
  │ 2) **`Ollama` 소형 모델** 호출 (기본값 `qwen3:4b`, `num_ctx=4096`, `KEEP_ALIVE=2m`, 외부 Egress 차단, Q39·Q41 · Mock 병행)
  │ 3) JSON Schema 엄격 검증 (실패 시 오류 피드백 포함 최대 2회 재시도)
  ├─ [F-12a 조회 (P1)]
  │     4) allowlist 검증 (허용 테이블·컬럼·연산자·집계만)
  │     5) 서버가 파라미터화 SELECT SQL 조립 (`site_id` 강제, `LIMIT 100`)
  │     6) PostgreSQL `llm_ro` 실행 → 표 + 적용 조건 투명 반환
  └─ [F-12b 설정 초안 (P2)]
        4) 허용 엔티티 diff 검증 → llm_drafts 저장
        5) 직접 저장 금지 → F-15 결재(LLM_CONFIG, 4-eyes) 상신
```

---

## P-8. 증거 90일 보존 · MinIO 정리 & 백업 파이프라인 (`F-14`, `Q11`, `Q14`)

- **매일 1회 (Celery Beat, 새벽 `[임시 프리셋]`):**
  1. `evidence_assets` 중 `kind IN ('RAW','OVERLAY','RECHECK')` AND **`is_pinned = false`**(`Q30`) AND `expires_at <= now()` AND `deleted_at IS NULL` 조회.
  2. MinIO 객체 존재 확인 후 삭제(MinIO ILM 90일 규칙과 이중 안전장치) → `deleted_at = now()` 갱신. (공식 승인 보고서 인용 증빙 `is_pinned=true`는 파기 제외!)
  3. 통계/이벤트 메타·`approval_snapshots`·`audit_logs`는 삭제하지 않음.
  4. 정리 결과 건수·실패 건수를 `audit_logs`(`RETENTION_RUN`)에 기록.
- **백업 & 디스크 예산 (`Q41`, `[검증 필요]` 보관 위치·주기 확정):** `pg_dump` 일일 스냅샷 + MinIO `ref`/`custom_sample`/`reports-pdf` 버킷 백업. 90일 스냅샷 저장량은 카메라 4대 기준 수~수십 GB 수준(NVMe `256GB+` 권장 `[임시 프리셋]`, 상시 녹화는 별도 NVR 책임).
