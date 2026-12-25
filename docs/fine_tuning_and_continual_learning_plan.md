# 파인튜닝 · 추가 학습(Continual Learning) 기획서 (v1.0)

- **작성일:** `2026-12-20`
- **기준 버전:** `MVP v1.4` (`Q1`, `Q7`, `Q18`, `Q37`, `Q38`, `Q40`, `Q41`, `Q42`)
- **연계 문서:** [`./external_execution_runbook.md`](./external_execution_runbook.md) · [`./q40_test_capture_guide.md`](./q40_test_capture_guide.md) · [`../scripts/dataset/README.md`](../scripts/dataset/README.md) · [`./design/07_pipelines.md`](./design/07_pipelines.md) · [`./production_readiness_recommendations.md`](./production_readiness_recommendations.md)

> **원칙:** 본 문서는 **검증 전 성능 수치(mAP/Recall)를 약속하지 않습니다.** 모든 KPI는 `Q40` 연구소 겸 소형 창고 **직접 촬영 분리 평가셋(`test`)**에서만 측정하며, 합성/공개 데이터는 `test` 분할에 절대 혼입하지 않습니다(`Q7`). **2026-12-25 변경:** 직접 찍기 전까지는 [합성 평가 사진](synthetic_data_guide.md#구역-판정을-재는-사진)(`synthetic_eval`)으로 모델을 견주고, 고른 모델은 "임시"로만 씁니다. 학습된 가중치의 운영 반영은 **자동 배포 금지** — `F-15` 전자결재(`4-eyes`) 및 섀도우 검증 통과 후에만 수동 승격합니다.

---

## 1. 현 구현 상태 vs 추가 구축 필요 사항

| 구분 | 현재 코드/스크립트 상태 | 구현 여부 | 비고 |
|---|---|---|---|
| 표준 클래스 정의 (`Q37`) | `scripts/dataset/manifest.json` v1.2 (`6클래스`: `person` + 파인튜닝 5종) | ✅ 완료 | 수량 PoC: `jerrycan: 3`, `fire_extinguisher: 2` |
| AI-Hub `510`·Roboflow 파이프라인 | `download_datasets.py`, `remap_and_merge.py`, `validate_splits.py`, `run_aihub_510_pipeline.sh` | ✅ 완료 (2026-12-23에 받아서 학습) | `UA-02/04`·`UC-18/19/20`, `UC-18` 빈 라벨 보존, `SO-22` 수동 선별 jsonl, `13/13` 단위 테스트 |
| `Q7` 합성/`test` 혼입 하드 차단 | DB `CHECK (NOT (is_synthetic AND split='test'))`, API `422`, `remap_and_merge.py`, `validate_splits.py` | ✅ 완료 | 4중 가드 |
| 가중치 무결성·추적 | `inspections`에 `model_id`, `model_version`, `weights_sha256`, `conf_threshold` 기록 | ✅ 완료 | `adapters.py` SHA-256 계산 및 fail-closed 로더 |
| `custom-datasets` API (`F-13`) | `GET/POST /custom-datasets`, `POST /samples`(`asset_id` 연동), `GET /export`, `POST /from-false-positives` (`auth_hierarchy.py`) | ✅ 완료 | `Q7` 검증 내장, `FALSE_POSITIVE` 승인 건 `retrain_pool` 추출 완료 |
| `custom-datasets` UI (`SCR-05`) | `DatasetUpload.tsx`에서 사진 여러 장 올리기 | 🟡 부분 구현 | 박스 검수·버전 비교 UI는 P2 현장 연동 시 확장 |
| 추론 벤치마크 CLI | `scripts/bench/benchmark_inference.py` | ✅ 완료 | 실서버 GPU/Ollama 실행 대기 |
| **학습·평가·ONNX 변환 스크립트** | `scripts/training/{train_yolo,eval_on_q40,export_onnx,build_retrain_pool}.py` + `configs/train/baseline_6class.yaml` | ✅ 골격·검증 완료 | `4/4` 단위 테스트 통과 ([첫 학습](training_results_2026-12-23.md)은 2026-12-23에 마침) |

---

## 2. 목표 클래스 및 데이터 소스 전략 (`Q37`, `Q42`)

### 2.1 표준 6클래스 (`manifest.json` v1.2)

| ID | 클래스명 | 학습 전략 | 수량 PoC | 주요 데이터 출처 (`train`/`val` 전용) |
|---:|---|---|---:|---|
| `0` | `person` | 사전학습 활용 + 도메인 보정 | — | AI-Hub `510` (`WO-01`/`WO-02`) |
| `1` | `cardboard_box` | 파인튜닝 | — | AI-Hub `510` (`SO-03`) + 현장 `train` 보강 |
| `2` | `wood_crate` | 파인튜닝 | — | AI-Hub `510` 선별본에는 없음. 공개 사진 78장, 합성 사진, Roboflow `wooden crate` 검색군(CC BY 4.0. 팔레트는 다른 물건이라 쓰지 않는다) |
| `3` | `fire_extinguisher` | 파인튜닝 (소형 객체 주의) | **`2`** | AI-Hub `510` (`SO-12`, `UC-18` 빈 라벨) + Roboflow `z5atr`(3,262장) + `projet-3a` v3(580장) |
| `4` | `jerrycan` | **집중 보강** (공개셋 희소) | **`3`** | Roboflow `jerrycans` v2(원본 36/증강 86장) + **합성(`train` 전용)** + 현장 `train` 촬영 + `SO-22` 수동 선별 |
| `5` | `hand_cart` | **집중 보강** (공개셋 희소) | — | AI-Hub `510` 대차/파렛트트럭 + Roboflow `cart-detection`(102장) + 현장 `train` 촬영 |

- **AI-Hub `510` 위험 상황 필터:** 공식 통계표 기준 `UC-04` 미존재 확인 → **`UA-02,UA-04,UC-18,UC-19,UC-20`** 사용. `UC-18`(소화기 미비치)은 **`--keep-empty-for-situations UC-18`**로 음성 배경(hard negative) 보존.
- **`SO-22`(가연물·인화물):** 목재·섬유·석유통 혼재 → `jerrycan` 자동 매핑 금지, `review_candidates_so22.jsonl` 수동 선별 후에만 편입.
- **Roboflow 4종:** `2026-12-20` 기준 전부 `CC BY 4.0` 확인 완료 (`z5atr`/`cart-detection`은 Export UI에서 버전 번호 확정).
- **저작권 차단:** `image-search/` 웹 참고 이미지는 Git 커밋·학습·평가 전면 금지 (`remap_and_merge.py`에서 차단).

### 2.2 분할 · 누수 방지 · 평가셋 동결 (`Q7`, `Q40`)

```text
[train]  공개셋 train + 합성 데이터(is_synthetic=true, 상한 제어) + 승인된 현장 retrain_pool(is_synthetic=false)
[val]    공개셋 val (location_ID 단위 결정론적 분리 — 동일 창고·프레임 중복 차단)  ※ 하이퍼파라미터/early-stop 전용
[test]   Q40 연구소 겸 소형 창고 직접 촬영본 ONLY (is_synthetic=false, frozen v1.0)  ※ 버전 간 동일 비교 기준선
```

- **평가셋 동결 원칙:** `Q40` `test` 세트는 최초 확정 후 `v1.0`으로 동결하고, 신규 현장 데이터는 `test_v2`(장소/날짜 분리)로 별도 버전 관리한다. `test`에서 오탐을 발견해 수정한 이미지를 그대로 `test`에 둔 채 재학습·재평가하지 않는다.
- **필수 검증 게이트:** 학습 실행 전 `python3 scripts/dataset/validate_splits.py --dataset-dir data/processed --require-test-non-empty` exit `0` 필수 (중복 SHA-256·합성 혼입·그룹 누수 `0건`).

---

## 3. 단계별 파인튜닝 · 추가 학습 로드맵 (Stage 0 → 4)

### Stage 0. 사전학습 베이스라인 측정 (`Q1` 비교용)
- **목적:** 파인튜닝 전 사전학습 모델의 실제 한계 파악 및 `YOLOv8n` vs `YOLO26s`(지금 임시로 쓰는 것) 어댑터 비교 근거 확보.
- **실행:** 동일 `Q40` `test` 세트에 대해 `mAP50`, `mAP50-95`, 클래스별 `Precision`/`Recall`, `AMBIGUOUS` 구간 비율(`0.20~0.60`), 추론 지연(`ms/frame`, Tier 1 GPU / Tier 2 CPU) 기록.
- **산출물:** `reports/eval_stage0_baseline_<model>.json` (`weights_sha256` 포함).

### Stage 1. 도메인 1차 파인튜닝 (공개 데이터 중심)
- **초기 실험값 (예시, 검증으로 조정):**
  - 입력 해상도: `imgsz=640` (1차 Edge 탐지와 동일) + 소형 `fire_extinguisher` 미탐이 높을 경우 `imgsz=960`/`1080` 재확인 전용 모델 별도 실험
  - 최적화: `AdamW` 또는 `SGD`, `cos_lr=True`, `epochs=80~120`, `patience=20` (early stopping on `val`)
  - **증강 주의:** `mosaic`/`scale`/`translate`/`brightness-contrast` 허용, **과도한 `HSV-Hue` 변조 금지**(황색 안전선·적색 소화기·말통 색상 단서 훼손 방지), 좌우반전(`fliplr`) 허용·상하반전(`flipud=0.0`) 금지
  - **클래스 불균형 대응:** `jerrycan`/`hand_cart` 리샘플링(1~3x) 또는 희소 클래스 우선 수집 (`box`보다 오탐/미탐 비용이 큰 `fire_extinguisher` 가중 모니터링)
- **목표:** `person`/`cardboard_box`/`fire_extinguisher` 기본 Recall 확보 및 Stage 0 대비 개선 여부 객관 측정.

### Stage 2. 부족 클래스 합성 데이터 보강 (`train` 전용)
- **대상:** `jerrycan`(3개 세트), `hand_cart`, 가림(occlusion)/역광/야간 조도 시나리오.
- **방법:** 실제 `Q40` 배경이 아닌 별도 공개/배경 프레임에 `cut-paste`/블렌딩·그림자·원근 변환·약한 블러 적용.
- **비율 제어(Ablation 필수):** `train` 내 합성 비중을 `0% → 15% → 30%`로 비교 실험해 **실촬영 `Q40` `test` 성능이 실제 상승할 때만 채택** (도메인 갭으로 하락 시 비중 축소/제거).
- **강제 플래그:** 모든 합성 샘플은 `is_synthetic=true`, `origin=synthetic` 메타데이터 필수 기록.

### Stage 3. 현장 피드백 기반 추가 학습 (Continual Learning · Hard-Negative 루프)
운영 중 오탐/미탐을 주기적으로(예: **격주~월간 배치**, 자동 실시간 학습 금지) 흡수하는 단계.

```text
운영 이벤트(FALSE_POSITIVE 최종 승인 / ACTION_CLOSE / UNVERIFIABLE 수동 라벨)
   │  ※ F-15 결재 승인 건만 후보화 + 얼굴 블러/개인정보 비식별 확인
   ▼
[retrain_pool (site_id, camera_id, captured_at, is_synthetic=false)]
   │  ※ 라벨 검수(오라벨 제거) + test 세트와 해시/장소/시간 비중복 검증
   ▼
[학습셋 버전 빌드: v1.x = 신규 현장 샘플 + 기존 대표 학습셋 20~30% Replay Buffer]
   │  ※ Catastrophic Forgetting 방지 (기존 창고·조명 조건 망각 차단)
   ▼
[Fine-tune (낮은 learning rate, 기존 best.pt 기반 warm-start) + 동결 test v1.0 & 회귀 슬라이스 평가]
```

- **리플레이 버퍼(Replay Buffer):** 신규 현장 데이터만 단독 재학습하면 기존 환경·다른 카메라에서 Recall이 급락(Catastrophic Forgetting)하므로, 기존 `train` 대표 샘플 **20~30%**를 반드시 혼합한다.
- **Hard Negative 추가:** 소화기/말통과 혼동되는 사물(예: 적색 박스, 플라스틱 통, 의자)에서 발생한 `FALSE_POSITIVE` 프레임을 **빈 라벨(또는 정확한 타 클래스 라벨)**로 편입해 오탐률을 낮춘다.
- **추가 학습 주기 판단:**
  - *권장 트리거:* 클래스별 수동 오탐 확정 누적 `≥ 50건`, 신규 카메라/구역/물체(`F-04`) 추가, 계절·조명 대폭 변경 시 배치 학습.
  - *비권장:* 매일/실시간 자동 재학습(품질 회귀·감사 추적 불가·GPU 낭비).

### 3.5 백본 동결(`freeze`) 추가 학습 & 단일 모델 병합 배포 원칙

운영 런타임에서는 가중치를 분리 로딩하지 않고 **항상 단일 병합 모델(`.pt` → `.onnx`)로 배포**하는 것을 원칙으로 합니다.

| 방식 | 적합 대상 | 장점 | 본 프로젝트 판정 |
|---|---|---|---|
| **전체(Full) 파인튜닝 (`freeze: 0`)** + Replay Buffer | `YOLOv8n` / `YOLO26s` **Stage 1** (공개셋 대량 학습) | `3.2M`급(~6~12MB)이라 메모리 부담 작음, 도메인 적응 최대 | **기본 채택 (Stage 1)** |
| **백본 동결 부분 파인튜닝 (`freeze: 10`)** + Replay Buffer `25%` | `YOLOv8n` / `YOLO26s` **Stage 3** (현장 소량 `50~200장` 추가 학습) | 기본 지원(커스텀 코드 0줄), 기존 시각 특징 보존, 소량 과적합 억제, 결과물이 곧 단일 배포 모델 | **기본 채택 (Stage 3)** |

- **배포 불변 원칙:** 단일 `.pt` → `.onnx` 파일로 내보낸 뒤 **`weights_sha256` 단일 해시**로 `ModelRegistry`·`approval_snapshots`에 등록합니다. (`ONNX Runtime` 오버헤드 `0`, 버전 짝 불일치 차단, 직전 2버전 파일 교체로 즉시 롤백)

### Stage 4. 평가 · 승격 게이트 · 안전한 롤백
운영 배포는 **자동 승격 금지**, 아래 체크리스트를 모두 통과한 뒤 `F-15` 전자결재(`RULE_CALIB_CHANGE` 또는 `POLICY_CHANGE`, `4-eyes`)로 반영한다.

1. **동결 `Q40` `test` 회귀 금지:** 직전 운영 모델 대비 **안전 우선 클래스(`person`, `fire_extinguisher`) Recall 하락 `0` 허용 범위(예: `-1.0%p` 이내)** 및 전체 `mAP50-95` 개선.
2. **오탐률/애매함 점검:** `AMBIGUOUS` 비율 폭증 여부 및 `UNVERIFIABLE` 건수 확인.
3. **추론 지연/메모리 확인:** `benchmark_inference.py`로 현장 서버 사양(`Q41` Tier 1/2) 내 목표 지연·RAM 만족 검증.
4. **ONNX 양자화 정합성(선택):** CPU/Edge 배포용 `ONNX FP32/INT8` export 시 PyTorch 원본 대비 정확도 드리프트 확인 (`INT8`는 캘리브레이션 데이터도 `val`에서만 사용).
5. **섀도우(Shadow) 검증:** 가능하면 3~7일간 기존 운영 모델과 병행 추론(알림 미발송, 로그만 비교) → 문제 없으면 승격.
6. **롤백 보장:** 이전 가중치 파일과 `weights_sha256`·임계값(`conf_threshold`, `ambiguous_low`, `ambiguous_high`)을 최소 직전 2버전 보관해 환경변수 변경만으로 즉시 복구.

---

## 4. 연산 자원 · 보안 · 개인정보 원칙 (`Q41`)

| 실행 환경 | 권장 용도 | 데이터 보안 규칙 |
|---|---|---|
| **Tier 1 현장 전용 서버 (`RTX 3060 12GB` / `4060 8GB+`, `32GB RAM`)** | Stage 1~3 파인튜닝 + 운영 추론 + `qwen3:4b`(로컬 LLM을 쓸 때) | 모든 현장 사진이 온프레미스 폐쇄망 내부에 유지 (**권장**) |
| **Tier 2 CPU 전용 서버 (`16GB RAM`)** | 운영 추론 전용 (`ONNX` + `MobileSAM` lazy unload) | 학습은 별도 GPU PC에서 수행 후 `weights` + `sha256` 반입 |
| **외부 GPU (Kaggle, Colab 등 해외 서비스)** | **`Roboflow` + 합성 데이터 Stage 1~2 실험 전용** ([Kaggle 안내](kaggle_training_guide.md)) | **고객/현장 실촬영 사진 외부 반출 금지** (별도 비식별·서면 승인 없는 한 금지; AI-Hub 데이터는 국외 반출 제한이 있어 금지) |

- 현장 인물 포함 프레임은 `retrain_pool` 반입 전 `face_blur_enabled=true` 검토 또는 비식별 처리 권장.
- `model_version` · `weights_sha256` · `dataset_version` · `eval_report_sha256` 4종을 매 승격 결재 스냅샷(`approval_snapshots`)에 기록해 감사 추적성을 유지한다.

---

## 5. 과설계 배제 (사용하지 않을 도구)

- **기각:** Kubeflow, 분산 멀티-GPU 오케스트레이터, 실시간 자동 재학습/자동 배포(CD for ML), 대규모 MLflow 클러스터.
- **적합 대안 (1~3개 사업장 규모):**
  - 실험 설정: Git 관리 YAML (`configs/train/*.yaml`)
  - 가중치/평가 보관: 버전 폴더 + `weights_sha256` JSON + SeaweedFS(`assets-persistent` 또는 별도 `models` 버킷)
  - 데이터 버전: `manifest_records.jsonl` + `remap_report.json` + `custom_datasets.version`

---

## 6. 다음 구현 백로그 (데이터·GPU 확보 시 순차 착수)

| 우선순위 | 작업 항목 | 예상 산출물 |
|---|---|---|
| **P1** | ✅ 학습·평가·ONNX 변환 CLI 구축 | `scripts/training/{train_yolo.py,eval_on_q40.py,export_onnx.py}` (`weights_sha256`·JSON 리포트 자동 출력) |
| **P1** | `custom-datasets` 이미지 업로드(`asset_id`) & YOLO Export API | `backend/app/api/auth_hierarchy.py` 확장 + `T-DS-03` 테스트 |
| **P1** | ✅ `FALSE_POSITIVE` 승인 건 → `retrain_pool` 후보 추출 CLI | `scripts/training/build_retrain_pool.py` (Replay Buffer 20~30% 혼합 + `validate_splits.py` 호출) |
| **P2** | `SCR-05` 다각도 촬영·라벨 검수·버전 비교 UI 보강 | `frontend/src/pages/` 확장 |
| **P2** | `2단계 재확인` 경량 점수 모델 실험 (`quality_features_json`) | `AMBIGUOUS` 성공/실패 사례 축적 후 착수 (`mvp_spec_v1.md` P2) |

---

## 7. 착수 전 확정할 팀 의사결정

1. **초기 기준 모델(`Q1`):** Stage 0에서 `YOLOv8n` vs `YOLO26s` 비교 후 1차 학습 백본 확정
2. **학습 GPU 확보 위치:** 현장 `RTX 3060/4060` vs 별도 연구실 GPU PC vs 공개셋 한정 외부 GPU
3. **승격 게이트 수치:** `person`/`fire_extinguisher` Recall 허용 하락폭(예: `-1.0%p`) 및 `mAP50-95` 최소 개선 기준, Shadow 기간(예: 3~7일)
4. **배치 재학습 주기:** 월 1회 정기 vs 오탐 누적 50건 트리거
