# 외부 환경 실행 런북 (데이터 확보 → 파인튜닝 → 운영 배포 → 추가 학습)

- **작성일:** `2026-12-20`
- **기준 버전:** `MVP v1.4` (작성할 때 기준. 지금 Alembic은 `0014_reference_by_light`)
- **목적:** 샌드박스 외부의 **국내 IP PC / GPU 서버 / 실제 현장 창고**에서 이어서 실행할 모든 작업을 **실행 순서대로 복사-붙여넣기 가능하게** 정리한 단계별 가이드입니다.
- **포함 범위:** 데이터셋 확보, `Q40` 평가셋 동결, **파인튜닝(Stage 0~2)**, **승격 게이트·ONNX 변환(Stage 4)**, 운영 서버 배포/백업/TLS, 현장 NVR·Edge 연동, 그리고 운영 중 **추가 학습/재학습 루프(Stage 3)**까지 전 과정 포함.

> **절대 원칙 (착수 전 숙지)**
> 1. **평가셋 분리 (`Q7`):** AI-Hub/Roboflow 공개 데이터 및 합성 데이터는 **`train`/`val` 전용**입니다. `test` 분할에는 `Q40` 현장 직접 촬영본만 넣습니다. 그 전까지는 합성 평가 사진(`synthetic_eval`)으로 견주고, 고른 모델은 "임시"로만 씁니다.
> 2. **고객/현장 영상 반출 금지 (`Q41`):** Colab·Kaggle 같은 해외 GPU에는 Roboflow·합성 데이터만 올립니다. **AI-Hub 원본과 가공본은 국외 반출 제한이 있어 올리지 않습니다**([Kaggle 안내](kaggle_training_guide.md)). 현장 실촬영 사진은 온프레미스 내부에서만 다룹니다.
> 3. **자동 배포 금지 (`F-15`):** 파인튜닝·추가 학습 모델은 `eval_on_q40.py` 통과 및 **4-eyes 결재 승인** 후에만 운영에 반영합니다.

---

## 전체 실행 순서 한눈에 보기

```text
Step 0  환경·계정·디스크 사전 준비
   │
   ├─ Step 1  공개 데이터셋 확보 (AI-Hub 510 선택 + Roboflow 4종)     [국내 IP PC]
   ├─ Step 2  Q40 현장 직접 촬영 test 평가셋 구축 · 동결(v1.0)         [현장 창고]
   │              │  (Step 1·2는 병렬 진행 가능)
   │              ▼
   ├─ Step 3  Stage 0 사전학습 베이스라인 측정 (YOLOv8n vs YOLO26s)   [GPU 서버]
   ├─ Step 4  Stage 1 도메인 1차 파인튜닝                              [GPU 서버]
   ├─ Step 5  Stage 2 희소 클래스 합성 보강 실험 (train 전용)          [GPU 서버]
   ├─ Step 6  Stage 4 승격 게이트 판정 & ONNX 변환 (weights_sha256)   [GPU 서버]
   │              ▼
   ├─ Step 7  운영 서버 배포 (PG·MinIO·TLS·한글 PDF·백업 cron·법령)   [현장 전용 서버]
   ├─ Step 8  현장 NVR / Edge RTSP 연동 · 4점 보정 · Shadow 검증       [현장 창고]
   │              ▼
   └─ Step 9  (운영 중 반복) Stage 3 추가 학습 / Hard-Negative 루프    [격주~월간 / 오탐 50건+]
```

---

## Step 0. 사전 준비물 체크리스트

| 항목 | 최소 권장 사양 / 준비물 | 필요 단계 |
|---|---|---|
| 저장소 체크아웃 | `git clone ...` → Python `3.11+` `.venv` 활성화 | 전체 |
| 국내 IP + 디스크 | AI-Hub 승인 완료(3개월 유효), `AIHUB_API_KEY`, 선택 다운로드 시 **여유 100~300GB+**(전체 522.61GB 수신 시 `1.5TB+`) | Step 1 |
| Roboflow API 키 | `ROBOFLOW_API_KEY` (무료 계정, 4종 모두 `CC BY 4.0` 확인 완료) | Step 1 |
| GPU 서버 (`Q41` Tier 1) | `RTX 3060 12GB` / `4060 8GB+`, `32GB RAM`, CUDA + `pip install ultralytics onnx onnxruntime` | Step 3~6, 9 |
| 운영 서버 추가 패키지 | `backend`: `reportlab` + 한글 TTF(`NotoSansKR`/`NanumGothic`), `edge`: `opencv-python-headless` | Step 7~8 |
| 모델 파일 (`models/` 폴더) | [판정 모델과 윤곽 모델](training_results_2026-12-23.md#5-모델-넣는-법), **[얼굴 찾기 모델](face_blur_check.md#3-넣는-법)**(저장소에 들어 있다). 얼굴 모델이 없으면 30일이 지난 미결 사진을 가리지 못해 **지운다.** `preflight_check.py`가 0 오류인지 본다 | Step 7 |
| 현장 정보 | 사내 도메인/TLS 인증서(`fullchain.pem`, `privkey.pem`), NVR/CCTV 읽기 전용 RTSP URL, NTP 서버 주소, 줄자(바닥 `cm` 실측) | Step 7~8 |

```bash
# 기본 저장소 및 환경 점검 (한 번만 실행)
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
.venv/bin/pytest backend/tests -q                         # 521 passed 확인
python3 -m unittest scripts/dataset/test_dataset_pipeline.py -q   # 13 OK
python3 -m unittest scripts/training/test_training_pipeline.py -q # 4 OK
```

---

## Step 1. 공개 데이터셋 확보 및 리매핑 (`train`/`val` 전용)

### 1-1. AI-Hub `dataSetSn=510` 선택 다운로드 (국내 IP 필수)
전체 용량이 **522.61 GB**이므로 `filekey` 목록을 먼저 조회해 **필요한 분할만 선택 다운로드**합니다.

```bash
# aihubshell 설치 (최초 1회)
curl -o aihubshell https://api.aihub.or.kr/api/aihubshell.do && chmod +x aihubshell
sudo mv aihubshell /usr/local/bin/

export AIHUB_API_KEY="<YOUR_AIHUB_API_KEY>"

# 1) 파일키 목록 확인
bash scripts/dataset/run_aihub_510_pipeline.sh list

# 2) 선택한 filekey로 다운로드 → 리매핑(UA-02/04, UC-18/19/20, UC-18 빈 라벨 보존) → 검증
#    (필요 시 UC-02 포함 가능: "UA-02,UA-04,UC-18,UC-19,UC-20,UC-02")
bash scripts/dataset/run_aihub_510_pipeline.sh run "<KEY1>,<KEY2>" "UA-02,UA-04,UC-18,UC-19,UC-20" 5000
```

> **참고:** 공식 통계표 기준 `UC-04`는 미존재합니다. `SO-22`(가연물·인화물)는 `jerrycan`으로 자동 매핑하지 않고 `data/processed/review_candidates_so22.jsonl`에 출력되므로, 눈으로 확인해 실제 말통만 선별 편입하세요.

### 1-2. Roboflow 4종 다운로드 (Export UI 버전 확인 후 실행)
- `projet-3a` (`version=3`)와 `jerrycans` (`version=2`)는 확정 완료.
- `fireextinguisher-z5atr`, `cart-detection`은 Roboflow Universe Export UI에서 버전 번호를 확인해 `--version`에 지정합니다.

```bash
export ROBOFLOW_API_KEY="<YOUR_ROBOFLOW_API_KEY>"

# 먼저 dry-run 으로 계획 확인
python3 scripts/dataset/download_datasets.py --source all_roboflow

# 실제 다운로드 (버전 번호는 UI에서 확인한 N, M으로 치환)
python3 scripts/dataset/download_datasets.py \
  --source all_roboflow \
  --version roboflow_fire_extinguisher_z5atr=<N> \
  --version roboflow_cart_detection=<M> \
  --execute --confirm-licenses

# AI-Hub + Roboflow 통합 리매핑 및 병합
python3 scripts/dataset/remap_and_merge.py \
  --raw-dir data/raw \
  --out-dir data/processed \
  --aihub-situations "UA-02,UA-04,UC-18,UC-19,UC-20" \
  --keep-empty-for-situations "UC-18" \
  --max-aihub-images 5000
```

---

## Step 2. `Q40` 현장 직접 촬영 `test` 평가셋 구축 · 동결 (`v1.0`)

> **2026-12-25 변경:** 이번에는 직접 찍지 않고 [합성 평가 사진](synthetic_data_guide.md#구역-판정을-재는-사진)으로 대신한다. 아래는 현장에서 찍을 때의 순서다.

상세 촬영 수량과 다양성 체크리스트는 [`./q40_test_capture_guide.md`](./q40_test_capture_guide.md)를 따릅니다.

1. 기준 창고(`Q40` 연구소 겸 소형 창고)에서 **주간/야간/역광/가림/경계 걸침** 조건으로 촬영:
   - `KEEP_OUT` 막힘 (`cardboard_box`, `wood_crate`, `hand_cart`). 사람은 찍지 않는다
   - `jerrycan` **3개(정상) / 2개(`LOW`) / 0개(`FULL`)**, `fire_extinguisher` **2개 / 1개 / 0개**
   - 오탐 음성 샘플(노란 안전선·그림자·적색 박스 등)
   - 구역별 바닥 4점 **실측 `cm` 거리** 동시 메모
2. `data/raw/q40_field_test/`에 저장 (`source_meta.json`: `"origin": "field_capture"`, `"is_synthetic": false`, `"allowed_splits": ["test"]`).
3. 병합 후 **필수 혼입·누수 검증 게이트** 실행 (exit `0` 필수):

```bash
python3 scripts/dataset/validate_splits.py \
  --dataset-dir data/processed \
  --require-test-non-empty \
  --report-out data/processed/validation_report.json
```

4. 검증 통과본을 **`test v1.0`으로 동결**(체크섬 백업 보관)합니다. 이후 추가 학습 평가 시에도 **동일 `test v1.0`**으로 비교합니다.

---

## Step 3. Stage 0 — 사전학습 베이스라인 측정 (`Q1` 모델 확정)

파인튜닝 전에 사전학습 모델(`yolov8n` vs `yolo26s`) 성능을 동일 `Q40` `test v1.0`에서 측정해 기준선을 남깁니다.

```bash
# GPU/LLM 서버 추론 지연 벤치마크 (Ollama 구동 중이면 --llm-mode ollama)
PYTHONPATH=backend .venv/bin/python scripts/bench/benchmark_inference.py \
  --runs 20 --llm-mode ollama --ollama-url http://127.0.0.1:11434 --ollama-model qwen3:4b

# 한국어 LLM 골드 평가셋 100건 비교 (Tier 1 기본 qwen3:4b vs 비교군 gemma3:4b)
PYTHONPATH=backend .venv/bin/python scripts/bench/eval_llm_json.py \
  --mode ollama --model qwen3:4b --no-think --report-out runs/eval_qwen3_4b.json
PYTHONPATH=backend .venv/bin/python scripts/bench/eval_llm_json.py \
  --mode ollama --model gemma3:4b --report-out runs/eval_gemma3_4b.json
```

- 측정 결과를 `runs/eval_stage0_yolov8n.json` (및 `yolo26s` 비교 시 `eval_stage0_yolo26s.json`) 형식으로 저장:
  ```json
  {
    "model_id": "yolov8n-pretrained",
    "weights_sha256": "<sha256>",
    "map50_95": 0.0,
    "per_class_recall": {"person": 0.0, "fire_extinguisher": 0.0},
    "synthetic_in_test_count": 0
  }
  ```

---

## Step 4. Stage 1 — 도메인 1차 파인튜닝 (`GPU`)

> 2026-12-23에 첫 학습을 마쳤다. [학습 결과](training_results_2026-12-23.md)를 먼저 본다.

[`../configs/train/baseline_6class.yaml`](../configs/train/baseline_6class.yaml)은 황색 안전선·적색 소화기 색상 단서를 보존하도록 `hsv_h: 0.01`, `flipud: 0.0`으로 보수 설정되어 있습니다.

```bash
pip install -r scripts/training/requirements.txt  # GPU 학습 PC에만 설치

# 1) 설정 드라이런 확인
python3 scripts/training/train_yolo.py \
  --config configs/train/baseline_6class.yaml \
  --dry-run

# 2) 실제 학습 (내부에서 validate_splits.py --dataset-dir 검증 자동 실행)
python3 scripts/training/train_yolo.py \
  --config configs/train/baseline_6class.yaml \
  --data data/processed/dataset.yaml \
  --output-dir runs/stage1_v1_0
```

- 산출물: `runs/stage1_v1_0/train/weights/best.pt` 및 `runs/stage1_v1_0/train_manifest.json` (`weights_sha256` 포함).
- 소형 `fire_extinguisher` 미탐이 높다면 `configs/train/`에 `imgsz: 960` 실험 설정을 복사해 2단계 재확인 전용으로 별도 비교하세요.
- **백본 동결 / 단일 모델 배포 전략:** `YOLOv8n` 같은 CNN 소형 모델(`~3.2M`)은 Stage 1에서 `freeze: 0`(전체), Stage 3 소량 현장 보강에서 `freeze: 10`(백본 동결)을 기본으로 쓰며, **배포는 항상 단일 `.pt` → `.onnx` 파일로 통일**합니다. (상세: [`./fine_tuning_and_continual_learning_plan.md`](./fine_tuning_and_continual_learning_plan.md) §3.5)

---

## Step 5. Stage 2 — 희소 클래스 합성 보강 실험 (`train` 전용)

공개 데이터가 적은 `jerrycan`(원본 36장)·`hand_cart`(102장)을 보강할 때는 반드시 **실촬영 `Q40` `test`가 아닌 별도 배경**에 합성하고 `is_synthetic: true`를 부여합니다.

- **비교 실험(Ablation):** `train` 내 합성 비중 **`0% → 15% → 30%`** 3회 실험을 동일 `Q40` `test v1.0`으로 평가합니다.
- **채택 기준:** 합성 `0%` 대비 실촬영 `test` `mAP50-95`와 `jerrycan`/`hand_cart` Recall이 실제로 상승한 비중만 채택합니다 (`max_synthetic_ratio: 0.30`).

---

## Step 6. Stage 4 — 승격 게이트 판정 & ONNX 변환 (1차 운영 모델 확정)

```bash
# 1) 직전 기준선(Stage 0) 대비 후보 모델(Stage 1/2) 승격 게이트 판정
python3 scripts/training/eval_on_q40.py \
  --baseline-report runs/eval_stage0_yolov8n.json \
  --candidate-report runs/eval_stage1_v1_0.json \
  --max-safety-recall-drop 0.01 \
  --min-map50-95-delta 0.0

# 2) 통과 시 CPU/Edge 최적화용 ONNX 변환 + SHA-256 매니페스트 생성
python3 scripts/training/export_onnx.py \
  --weights runs/stage1_v1_0/train/weights/best.pt \
  --imgsz 640 --opset 17
```

- `eval_on_q40.py` 출력은 항상 `"requires_f15_approval": true, "auto_deploy_allowed": false`입니다.
- **보관 규칙:** 가중치(`.pt`/`.onnx`)와 `.manifest.json`, 평가 리포트 JSON을 `MinIO`(`assets-persistent`) 또는 서버 `/models/`에 최소 **직전 2버전** 보관해 즉시 롤백 가능하게 합니다.

---

## Step 7. 운영 서버 배포 및 초기 보안 설정

```bash
# 1) 모델 파일을 models/ 폴더에 넣는다 (training_results_2026-12-23.md 5절)

# 2) 운영 환경변수 작성 (비밀키는 openssl rand -hex 24 로 생성)
cp .env.prod.example .env.prod
vi .env.prod   # REPLACE_로 시작하는 값, CORS_ALLOW_ORIGINS, LLM_API_KEY

# 3) 사전 검증 (0 오류 통과 필수)
.venv/bin/python scripts/ops/preflight_check.py \
  --env-file .env.prod \
  --check-compose docker-compose.yml

# 4) 기동. 표 만들기와 DB 권한 설정까지 자동으로 끝난 뒤 api/worker가 켜진다
#    로컬 LLM을 쓰면 --profile llm, 이 서버에서 카메라를 읽으면 --profile edge를 더한다
docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod --profile central up -d --build

# 5) 로컬 LLM을 쓸 때만: Ollama 모델 반입 (Tier 1 기본 qwen3:4b; 폐쇄망은 사전 다운로드 볼륨 마운트 또는 반입 직후 pull)
docker compose exec local-llm ollama pull qwen3:4b
```

### 7-1. 최초 최고 관리자 1회 부트스트랩 (이후 토큰 즉시 제거!)
```bash
curl -X POST https://safety.your-company.internal/api/v1/system/bootstrap-admin \
  -H "Content-Type: application/json" \
  -H "X-Bootstrap-Token: <BOOTSTRAP_ADMIN_TOKEN>" \
  -d '{"site_name":"제1사업장","email":"admin@company.internal","name":"시스템관리자","password":"<12자이상강력비밀번호>"}'
```
- **주의:** 201 응답 확인 후 `.env.prod`에서 `BOOTSTRAP_ADMIN_TOKEN` 값을 비우고 `api` 컨테이너를 재기동하세요 (재호출 시 `409` 차단).

### 7-2. TLS 443 · 한글 PDF · 백업 cron · 법령 서명
- **TLS 443:** [`../infra/nginx/nginx.tls.conf.example`](../infra/nginx/nginx.tls.conf.example)을 참고해 사내 인증서(`fullchain.pem`, `privkey.pem`) 마운트 → `HSTS` 및 HTTP→HTTPS `301` 활성화 확인.
- **한글 공식 보고서 PDF:** `reportlab`과 나눔 글꼴은 백엔드 이미지에 들어 있다. 다른 글꼴을 쓸 때만 `.env.prod`에 `PDF_FONT_PATH`를 지정.
- **백업 & 복구 리허설:** [`../scripts/ops/README.md`](../scripts/ops/README.md)의 명령으로 일일 cron 등록 + 월 1회 빈 서버에서 복구 리허설. 사진 저장소의 버전 기록은 켜지 않는다(지운 사진이 보관 기간 뒤에 남는다).
- **첫 설치 뒤 등록:** `bootstrap-admin`으로 관리자를 만든 다음, 관리 화면에서 현장 관리자와 안전 담당자를 등록합니다. 본인 결재가 금지되어 있어 **두 사람 이상 등록해야** 카메라와 구역을 승인할 수 있습니다. 그다음 카메라 등록 → 사진 한 장 점검 → 바닥 거리 보정 → 구역 등록 순서로 진행합니다.
- **사진 저장소:** `minio/minio` 이미지를 Docker Hub에서 받을 수 없어 SeaweedFS로 바꿨다. S3 규격이 같아 코드와 `MINIO_` 변수 이름은 그대로다.
- **법령 서명:** [`./legal_reference_table.md`](./legal_reference_table.md) 초안을 도입하는 회사의 `SAFETY_OFFICER`/안전 담당자가 최종 검토·서명 후 운영 기준 `cm` 값 확정. **사진을 지운 기록에 무엇을 남기고 얼마나 자주 확인하는지**(3절)도 함께 확인한다. 개발팀이 원문을 읽고 적은 것이라 전문가의 확인을 받지 않았다.

---

## Step 8. 현장 NVR / Edge 연동 · 4점 보정 · Shadow 운영

1. Edge PC에 `opencv-python-headless` 설치 및 `/etc/safety-cv/edge.env` 작성 (`RTSP_URL`, `CAMERA_ID`, `CENTRAL_INGEST_URL=https://.../api/v1/edge/ingest`, `EDGE_API_TOKEN`).
2. `systemd` 등록 ([`../edge/safety-cv-edge.service`](../edge/safety-cv-edge.service)):
   ```bash
   sudo cp edge/safety-cv-edge.service /etc/systemd/system/
   sudo systemctl daemon-reload && sudo systemctl enable --now safety-cv-edge
   sudo journalctl -u safety-cv-edge -f
   ```
3. **NTP 시각 동기화:** Edge·중앙 서버 간 `clock_skew_warn_sec=30` 이내 확인 (`chronyc tracking` 또는 `timedatectl status`).
4. **카메라 4점 바닥 Homography 보정:** 웹 UI `카메라·바닥 거리 보정` 화면에서 구역별 바닥 사각형 4점 + 줄자 실측 `cm` 입력(재투영 오차 `≤ 5cm` 권장) → `F-15` 결재 승인.
5. **Shadow 운영(3~7일):** 기존 운영 방식과 병행해 오탐·미탐·`AMBIGUOUS`/`UNVERIFIABLE` 비율을 점검한 뒤 정식 알림 활성화.

---

## Step 9. 운영 중 Stage 3 — 추가 학습(Continual Learning) 반복 루프

**트리거(권장):** 클래스별 `FALSE_POSITIVE` 최종 승인 누적 **≥ 50건**, 신규 물체/카메라 추가, 계절·조명 대폭 변경 시 **월간/격주 배치** 실행 (실시간 자동 재학습 금지).

```bash
# 1) F-15 승인 완료된 FALSE_POSITIVE 건만 train 전용 retrain_pool 데이터셋으로 추출
curl -X POST https://safety.your-company.internal/api/v1/custom-datasets/from-false-positives \
  -H "Authorization: Bearer <SAFETY_OR_ADMIN_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"name":"retrain_pool_2027_01","version":"v1.1","limit":500}'

# 2) Q7 검증 포함 내보내기 (dataset_id는 위 응답값)
curl -H "Authorization: Bearer <SAFETY_OR_ADMIN_TOKEN>" \
  "https://safety.your-company.internal/api/v1/custom-datasets/<DATASET_ID>/export" \
  > data/processed/fp_export_v1_1.json

# 3) 라벨 검수·개인정보/얼굴 블러 확인 후 Replay Buffer 25% + 합성 상한 30% 로 병합
python3 scripts/training/build_retrain_pool.py \
  --prior-jsonl data/processed/manifest_records.jsonl \
  --fp-json data/processed/fp_export_v1_1.json \
  --out data/processed/retrain_v1_1.json \
  --replay-ratio 0.25 \
  --max-synthetic-ratio 0.30

# 4) 기존 best.pt 기반 warm-start 재학습 (소량 현장 데이터: freeze: 10 + 낮은 lr0 0.0003~0.0005 권장)
#    configs/train/baseline_6class.yaml 복사 -> configs/train/retrain_v1_1.yaml 수정 후:
#    ※ 배포 시에는 반드시 단일 .pt/.onnx 파일로 export!
python3 scripts/training/train_yolo.py \
  --config configs/train/retrain_v1_1.yaml \
  --data data/processed/dataset_v1_1.yaml \
  --output-dir runs/stage3_v1_1

# 5) 동결 test v1.0 회귀 점검 -> 통과 시 ONNX 변환 -> F-15(4-eyes) 결재 상신 후 수동 교체
python3 scripts/training/eval_on_q40.py \
  --baseline-report runs/eval_stage1_v1_0.json \
  --candidate-report runs/eval_stage3_v1_1.json
```

> **롤백 절차:** 운영 반영 후 오탐 급증·미탐 발생 시 `.env.prod`의 `DETECTOR_WEIGHTS_PATH`를 직전 보관 버전(최소 2버전 유지)으로 되돌리고 `api`/`worker-cv`만 재기동하면 즉시 복구됩니다.

---

## 자주 겪는 문제 빠른 점검 (트러블슈팅)

| 증상 | 원인 | 해결 |
|---|---|---|
| `aihubshell` 명령 없음 / 403 | 해외 IP 또는 승인 만료(3개월) | 국내 IP PC 확인 및 AI-Hub 승인 상태 갱신 |
| `SO-22` 가연물이 학습셋에 안 들어감 | 의도된 안전 차단 | `data/processed/review_candidates_so22.jsonl` 수동 선별 후 편입 |
| `llm_query` `permission denied` | `post_migrate_hardening.sql` 미실행 | `0003_llm_views` 적용 후 `post_migrate_hardening.sql` 실행 |
| `bootstrap-admin` `409 Conflict` | 이미 초기 관리자 생성 완료 | 정상 보호 동작 (DB에 사용자 1명 이상 존재) |
| Edge `--stream` `RuntimeError: opencv` | `opencv-python-headless` 미설치 | Edge 환경에 설치 (fail-closed 정상 동작) |
| `eval_on_q40.py` `exit 1` | 안전 클래스 Recall 하락 / `mAP50-95` 하락 / `test` 합성 혼입 | 배포 중단 후 데이터·하이퍼파라미터·증강 원인 분석 |
