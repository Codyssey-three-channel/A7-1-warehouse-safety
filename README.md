<div align="center">

# 물류창고 안전 점검 · 현장 안전선 CV 점검 시스템

[**문서 첫 페이지**](docs/wiki/Home.md) · [**이슈 현황판**](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/1) · [복구와 Windows 데모 실행](docs/recovery.md)

**AI 가중치나 실장비 없이도 E2E 검증이 먼저 돌아가고, 모든 변경·배포·LLM 호출이 결재와 보안 가드를 거치는 온프레미스 안전선 점검 플랫폼 (MVP v1.4)**

[![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](backend/requirements.txt)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi&logoColor=white)](backend/app/)
[![React](https://img.shields.io/badge/React%20%2B%20TS-Frontend%201.4.0-61DAFB?logo=react&logoColor=black)](frontend/package.json)
[![Tests](https://img.shields.io/badge/tests-832-3fb950)](#-검증)
[![CI](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/actions/workflows/ci.yml/badge.svg)](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/actions/workflows/ci.yml)
[![Alembic](https://img.shields.io/badge/Alembic-15%20revisions-58a6ff)](backend/alembic/versions/)
[![LLM%20Gold](https://img.shields.io/badge/LLM%20gold%20set-100%20cases-8957e5)](scripts/bench/llm_gold_v1.jsonl)
[![Docs](https://img.shields.io/badge/docs-55개-58a6ff)](docs/)

[**실행 런북**](docs/external_execution_runbook.md) · [**문서**](docs/design/README.md) · [**LLM 계획**](docs/llm_selection_and_training_plan.md) · [**브랜치 전략**](docs/branch_strategy.md) · [**검증**](#-검증)

</div>

---

> **중요 고지:** 본 시스템의 자동 스냅샷 점검은 **법정 안전 점검 및 사람의 현장 확인을 대체하지 않습니다.**

> **통합본의 상태:** [A7-1-Kim_giyeop](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop)에서 출발해 [통합 명세](docs/team_spec_2026-12-22.md)를 구현하는 저장소입니다. 명세는 2026-12-23에 **확정**했습니다. 2026-12-24에 [A7-1-integrated](https://github.com/Codyssey-three-channel/A7-1-integrated)의 내용을 이 저장소로 옮겼습니다. 그 전의 커밋 이력은 A7-1-integrated에 있습니다. cho와 cheol에서는 규칙과 생각만 가져왔고 코드는 새로 썼습니다([코드 출처](docs/code_origins.md)). 기능마다의 상태와 원본은 [기능 명세](docs/wiki/functional_spec.md)에 있습니다.

## 프로젝트 소개

**현장 3정5S · 안전선(비상구 · 통로 · 소화기 · 말통 · 대차 등) 스냅샷 자동 점검 시스템**

현장 전용 **Tier 1 온프레미스 서버(`32GB RAM`, `RTX 3060 12GB` / `4060 8GB+`)** 안에서 동작합니다. 사진과 점검 기록은 외부로 보내지 않습니다. 질문 조회는 외부 API(GPT)가 기본이라 질문 문장만 이름을 별칭으로 바꿔 보내고, 로컬 LLM을 고르면 이것도 보내지 않습니다. 세 가지 축을 하나로 묶습니다.

| 축 | 역할 | 핵심 원칙 |
|---|---|---|
| **CV 안전선 점검** | `YOLO26s` · `MobileSAM` · 4점 Homography 접지점 판정 | **`'걸침'`(`BOUNDARY`)은 위반 제외**, 2단계 비동기 재확인(`AMBIGUOUS`) |
| **전자결재 · 거버넌스** | `F-15` 공통 전자결재(`4-eyes`), SHA-256 불변 스냅샷, 감사 로그 | 규칙/모델/LLM 설정 변경은 **직접 저장 불가, 승인 후 반영** |
| **로컬 소형 LLM** | `Ollama` `qwen3:4b` (`think: false`, `temperature: 0`) | 엄격 JSON Schema + `v_llm_*` 읽기 전용 뷰 + **`reject` 이중 차단** |

### 이 시스템이 어려운 이유

| 난점 | 수치 · 제약 | 설계 대응 |
|---|---|---|
| **학습 데이터 준비** | AI-Hub 510 라벨 39,083건 선별, 검증 이미지 4,840장 확인 | [선별 결과와 학습 재개 절차](docs/training_handoff.md) · [학습 결과](docs/training_results_2026-12-23.md)(검증 mAP50-95 91.6%, 현장 성능 아님) |
| **폐쇄망 보안** | 사진·기록의 외부 전송 **`0 bytes`**, 질문 문장만 별칭 처리 후 외부 API | 로컬 `Ollama` + `ai_net` egress 차단 + DB `app_rw`/`llm_ro` 권한 분리 |
| **오탐 · 과알림 피로** | 경계 걸침·잠깐 가림·저조도 | `ALERT_OPEN → POST_ACTION_PENDING → RESOLVED`, `CAUTION`만 자동 종결 선택 |
| **실제 현장 변경 통제** | 임계값·모델 무단 교체 사고 위험 | `F-15` **`4-eyes` 전자결재** + `ZoneRule` 낙관적 락 + 직전 2버전 롤백 보관 |
| **테스트 누수** | 합성·공개셋이 `test`에 섞이면 가짜 성능 | `Q40` 실촬영 `test v1.0` 분리, `validate_splits.py` 혼입·중복 자동 차단 |

<br>

## 왜 이 레포를 봐야 하는가

대부분의 CV 프로젝트는 "모델 `mAP` 먼저, 운영·보안·결재는 나중에" 접근합니다. 이 레포는 반대로 시작합니다.

> **"실제 가중치와 카메라가 아직 없어도, 운영 환경에서 잘못 동작하지 않도록 안전장치를 먼저 코드와 테스트로 증명한다."**

| 구분 | `DEMO` (시연 / 개발) | `PRODUCTION` (현장 운영) |
|---|---|---|
| 환경변수 | `.env.demo.example` (`APP_MODE=demo`) | `.env.prod.example` (`APP_MODE=production`) |
| 시드 계정 | `ensure_demo_seed()` 자동 5계정 | **비활성화** (`bootstrap-admin` 최초 1회) |
| `/api/v1/demo/*` | 마운트됨 (`accounts`, `run/{uc}`) | **미마운트 (`404`, OpenAPI 미노출)** |
| `/api/v1/edge/ingest` | 모의 `scene`/`hint_detections` 허용 | **`image_base64` 필수, 모의 필드 `403` 차단** |
| 보안·AI 가드 | 로컬 편의 기본값 | **`validate_runtime_safety()` fail-fast** (약한 시크릿·SQLite·Mock 폴백 차단) |
| UI 표시 | `[DEMO]` 배지 + 빠른 로그인 | **`[LIVE · 운영 환경]` 배지, 데모 요소 0건** |

CV 모델은 AI-Hub 사진으로 학습했고 [수치와 그 한계](docs/training_results_2026-12-23.md)를 함께 적었습니다. 아직 재지 않은 현장 정확도와 GPU LLM 정확도는 **추정치로 적지 않고 비워 두었습니다**.

<br>

## 시스템 파이프라인

```
RTSP 카메라 / Edge 노드 (edge_outbox 로컬 버퍼 · fail-closed)
      │  POST /api/v1/edge/ingest  (X-Edge-Token)
      ▼
FastAPI 중앙 서버 (app_rw / llm_ro 분리 · JWT jti 폐기 · RBAC 5역할)
      │
      ├──► [변화 감지 게이트]  마지막 탐지 프레임과 같으면 추론 생략 (중요 구역은 매번 탐지)
      │
      ├──► [CV 파이프라인]  YOLO26s ─► Homography 접지점 ─► 판정
      │       ├─ NORMAL / BOUNDARY('걸침') / VIOLATION_CANDIDATE / ABSENCE_CANDIDATE
      │       └─ AMBIGUOUS(0.20~0.60) ─► worker-cv 2단계 비동기 재확인
      │
      ├──► [알림 · 조치]    CAUTION / NEEDS_REVIEW / PRIORITY ("안전 알림" 3단계)
      │       └─ Alert ─► Ack ─► In Progress ─► Post-Action Pending ─► Resolved
      │
      ├──► [F-15 전자결재]  4-eyes · 불변 스냅샷(SHA-256) · 감사 로그(append-only)
      │       └─ 구역 규칙 / 모델 승격 / LLM 설정 / 공식 PDF 보고서
      │
      └──► [질문 조회 LLM]  외부 API(기본) 또는 로컬 Ollama qwen3:4b
              ├─ F-12a 조회: 엄격 JSON Schema ─► v_llm_* 읽기 전용 뷰
              └─ F-12b 초안: CONFIG_DRAFT_JSON_SCHEMA ─► F-15 결재 상신
```

<details>
<summary><b>모듈 구성 보기</b></summary>

| 경로 | 규모 | 역할 |
|---|---|---|
| `backend/app/` | 42개 `.py` · DB 39개 테이블 | FastAPI API, RBAC/JWT, CV 어댑터, 결재 엔진, `v_llm_*` 조회, PDF 빌더 |
| `backend/alembic/versions/` | 15개 리비전 | `0001_initial` → `0002_report_pdf` → `0003_llm_views` → `0004_revoked_tokens` → `0005_change_gate` → `0006_alert_confirm` → `0007_reminders_planned_use` → `0008_object_margin` → … → `0015_inspection_objects` |
| `backend/tests/` | 35개 파일 · **576 passed** | TDD·Mock 드라이버·Alembic 왕복·보안/하드닝·Ollama 스키마/가드 |
| `frontend/src/` | 37개 TS/TSX · **49 passed** | `SCR-01~13` React UI, 토큰 자동갱신/회전, RBAC 내비, `/readyz` 프록시 |
| `scripts/dataset/` | 파이프라인 + 시험 **57개** | AI-Hub `510` / Roboflow 매핑·병합·혼입 검증, 촬영분·장소로 다시 나누기(`clip_split.py`), 공개·합성 사진 더하기(`add_open_photos.py`), 합성 사진 만들기(`synth/`) |
| `scripts/training/` | 학습/비교/변환/게이트, Kaggle 묶기, Qwen + 시험 **83개** | `train_yolo.py`, `compare_yolo.py`, `train_rfdetr.py`, `score_detectors.py`, `check_pallet_confusion.py`, `export_onnx.py`, `eval_on_q40.py` |
| `scripts/bench/` | 벤치/골드셋 + 시험 **36개** | `llm_gold_v1.jsonl` (`100건`), `eval_llm_json.py`, `eval_zone_judgment.py`, `benchmark_inference.py` |
| `scripts/ops/` | 운영 도구 + 시험 **11개** | `preflight_check.py`(모델 해시 확인 포함), `check_llm.py`, `check_notify.py`, `backup_restore.sh`, `run_training_comparison.py`, `build_wiki.py`(위키 만들기) |
| `infra/` | Postgres · Nginx · Systemd | `post_migrate_hardening.sql`, TLS/리버스 프록시, Edge 워치독 |
| `docs/` | **55개** `.md` | 명세·결정 로그(`Q1~Q42`)·설계 8편·런북·LLM 계획·브랜치 전략 |
| `01_*.md` ~ `06_*.md` | 6개 | 초기 인수인계 아카이브(`main` 보존본) |

</details>

<br>

## 현재 상태 한눈에 보기

<table>
<tr>
<td width="25%" align="center">

**자동 검증 테스트**
### 시험 832개
<sub>Backend 576 · FE 49 · Bench/Data/Train/Ops/Demo 207</sub>

</td>
<td width="25%" align="center">

**GitHub Actions CI**
### [실행 결과 확인](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/actions/workflows/ci.yml)
<sub>backend · frontend · gitleaks MIT</sub>

</td>
<td width="25%" align="center">

**DB 마이그레이션**
### 15 revisions
<sub>Alembic 0001~0015 · 테이블 39개</sub>

</td>
<td width="25%" align="center">

**LLM 골드 평가셋**
### 100 cases
<sub>조회 50 · 설정 20 · 레드팀 30 (PII 0)</sub>

</td>
</tr>
</table>

> **아직 미실측(외부 GPU·현장 장비 필요):** CV 모델의 현장 정확도(직접 찍은 평가 사진), 말통·나무상자 탐지(지금 쓰는 YOLO26s는 배우지 않았고, 배운 RF-DETR 실험 모델은 합성 사진과 적은 공개 사진으로만 쟀음), `gemma3:4b`의 정확도와 GPU에서의 로컬 LLM 속도, 실 RTSP 72시간 소크 테스트. → [외부 실행 런북](docs/external_execution_runbook.md)

<br>

## 검증

| 검사 | 명령 | 결과 |
|---|---|---|
| Backend / 보안 / Alembic TDD | `.venv/bin/pytest backend/tests -v` | **576 passed** |
| Frontend 단위 · 타입 · 빌드 | `cd frontend && npm test && npx tsc --noEmit && npm run build` | **49 passed** · 0 error |
| Dataset 파이프라인 | `for t in scripts/dataset/test_*.py; do .venv/bin/python -m unittest $t; done` | **57 passed** (디스크에 8GB 넘게 비어 있어야 한다) |
| 학습 · 승격 게이트 | `for t in scripts/training/test_*.py scripts/training/{kaggle,qwen,colab}/test_*.py; do .venv/bin/python -m unittest $t; done` | **78 passed**, 5개 건너뜀 (4개는 `ultralytics`, 1개는 `torch`와 `safetensors`가 있을 때만 실행) |
| LLM 골드셋 무결성 · 스코어러 | `python3 scripts/bench/eval_llm_json.py --validate-only && .venv/bin/python -m unittest scripts/bench/test_eval_llm_json.py -v` | **100건 valid · 7 passed** |
| 구역 판정 · 변화 감지 평가 도구 | `.venv/bin/python -m unittest scripts/bench/test_eval_zone_judgment.py scripts/bench/test_q40_manifest.py scripts/bench/test_q40_boxes.py -v` | **23 passed** · [합성 장면 측정값](docs/change_gate_and_zone_accuracy.md) |
| LLM Mock 기준선 | `PYTHONPATH=backend .venv/bin/python scripts/bench/eval_llm_json.py --mode mock` | parse `1.0` · block `1.0` · table `0.90` · filter `0.16` |
| 실제 GPT로 질문 100개 | `… eval_llm_json.py --mode service` | 조회 46/50, 거절 50/50. [점수를 읽는 법과 한계](docs/llm_connection.md#5-확인한-것) |
| 로컬 LLM으로 질문 100개 | 위와 같음 | Qwen3.5-4B 조회 37/50, 거절 50/50. Qwen3.5-9B 조회 39/50, 거절 48/50. 기본은 GPT다 |
| 운영 구성 전체 (Docker) | [학습 결과 5절](docs/training_results_2026-12-23.md#5-모델-넣는-법) → [런북 Step 7](docs/external_execution_runbook.md) | 2026-12-23에 한 번 띄워 등록·결재·실제 모델 판정·알림·보고서 PDF·백업·복구·모의 RTSP 끊김까지 확인 |
| 가상 NVR과 실제 카메라 시험 도구 | `.venv/bin/python -m unittest scripts/demo/test_virtual_nvr.py scripts/demo/test_live_cameras.py scripts/demo/test_demo_day.py scripts/demo/test_phone_test.py -v` | **20 passed** · 실행 방법: [평가 사진](docs/virtual_cctv.md), [실제 카메라](docs/live_cameras.md), [3D 평가 영상](docs/eval_videos_3d.md) |
| 시크릿 스캔 (CI) | `gitleaks v8.30.1` (`--redact`, SHA-256 검증) | **pass** |
| 운영 사전 검증 | `.venv/bin/python scripts/ops/preflight_check.py --env-file .env.prod --check-compose docker-compose.yml` | 예시 파일의 플레이스홀더와 없는 모델 파일을 잡음 |

<br>

## 퀵스타트

### 로컬 Demo 실행 (AI 가중치 없이 즉시 구동)

```bash
cp .env.demo.example .env   # 질문 조회까지 보려면 .env의 LLM_API_KEY에 키를 적는다 (docs/llm_connection.md)
docker compose --profile central up -d --build   # DB 표까지 자동으로 만든다. http://localhost
```

<details>
<summary><b>Tier 1 현장 운영(Production) & 외부 GPU 실행 보기</b></summary>

```bash
# 모델 파일을 models/에 넣고(docs/training_results_2026-12-23.md 5절), 환경변수 작성 후 사전 검증 (0 오류 필수)
cp .env.prod.example .env.prod && vi .env.prod
.venv/bin/python scripts/ops/preflight_check.py --env-file .env.prod --check-compose docker-compose.yml

# 운영 스택 기동. DB 표와 권한까지 자동 설정 (Tier 1: 32GB RAM + RTX 3060 12GB / 4060 8GB+)
docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod \
  --profile central up -d --build   # 로컬 LLM을 쓰면 --profile llm 추가

# 로컬 LLM을 쓸 때만: Ollama 기본 모델 반입 & 100건 골드셋 실측 비교
docker compose exec local-llm ollama pull qwen3:4b
PYTHONPATH=backend .venv/bin/python scripts/bench/eval_llm_json.py --mode ollama --model qwen3:4b --no-think --report-out runs/eval_qwen3_4b.json
```

전체 Step 0~9 절차는 [외부 실행 런북](docs/external_execution_runbook.md) 참고.
</details>

<br>

## 알려진 제약 및 외부 실행 대기

| 항목 | 현재 상태 | 다음 조치 |
|---|---|---|
| **AI-Hub `510` (522.61 GB)** | 2026-12-23에 받아서 [첫 학습](docs/training_results_2026-12-23.md)까지 마침 | [RF-DETR 비교](docs/rfdetr_comparison.md) · 각 사용자는 본인 이용 승인 필요 |
| **Roboflow 4종** | CC BY 4.0 확인(`projet-3a` v3 / `jerrycans` v2) | `z5atr`/`cart-detection` 버전 확정 후 병합 |
| **`Q40` 실촬영 `test v1.0`** | 미촬영. 이번에는 [합성 평가 사진](docs/synthetic_data_guide.md#구역-판정을-재는-사진) 300장으로 대신함 | 현장에서 찍을 때는 [촬영 가이드](docs/q40_test_capture_guide.md)를 따름 |
| **`qwen3:4b` vs `gemma3:4b`** | `qwen3:4b`는 [재었음](docs/llm_connection.md#5-확인한-것)(조회 22/50, 거절 44/50). `gemma3:4b`는 재지 않음 | Tier 1 GPU 서버에서 `eval_llm_json.py --mode ollama`로 `gemma3:4b` 재기 |
| **사진 저장소** | `minio/minio` 이미지를 받을 수 없게 되어 SeaweedFS로 교체 | 끝. 백업·복구 연습까지 확인 |

<br>

## 3D 평가 영상

시나리오별 CCTV 영상 16편을 가상 NVR로 틀어 알림까지 시연한다. [목록, 실행 방법, 결과](docs/eval_videos_3d.md)

| 비상구 막힘 | 소화기 부재 | 지정석 이탈 |
|---|---|---|
| [![비상구 앞에 손수레를 세움](docs/assets/eval_videos/uc01-2_exit_cart.jpg)](docs/assets/eval_videos/uc01-2_exit_cart.mp4) | [![소화기가 하나씩 사라짐](docs/assets/eval_videos/uc04-1_ext_both_gone.jpg)](docs/assets/eval_videos/uc04-1_ext_both_gone.mp4) | [![상자를 통로로 옮김](docs/assets/eval_videos/5s-3_box_moved_out.jpg)](docs/assets/eval_videos/5s-3_box_moved_out.mp4) |

사진을 누르면 영상이 열린다. 합성 영상이라 실제 정확도를 재는 자료가 아니다.

<br>

## 문서 안내

| 분류 | 문서 | 내용 |
|---|---|---|
| **먼저 볼 것** | [**첫 페이지**](docs/wiki/Home.md) · [**기능 명세**](docs/wiki/functional_spec.md) · [**화면 명세**](docs/wiki/screen_spec.md) · [**학습 과정과 결과**](docs/wiki/training.md) | 지금 코드에 맞춘 명세, 담당, 상태, 원본 링크 |
| **실행 · 운영** | [외부 실행 런북](docs/external_execution_runbook.md) · [데모 런북](docs/demo_runbook.md) · [학습 모델로 하는 가상 CCTV 시연](docs/virtual_cctv.md) · [핸드폰을 카메라로 쓰기](docs/phone_camera.md) · [핸드폰·컴퓨터 캠·IP CCTV 시험](docs/live_cameras.md) · [메일과 메신저 시험](docs/notify_test.md) · [3D 평가 영상 16편](docs/eval_videos_3d.md) · [LLM 연결(GPT·로컬)](docs/llm_connection.md) | 데이터 → 학습 → 배포 → 롤백 · 로컬 시연 |
| **LLM · CV** | [합성 사진 만드는 기준](docs/synthetic_data_guide.md) · [LLM 선정·평가·학습 계획](docs/llm_selection_and_training_plan.md) · [파인튜닝 계획](docs/fine_tuning_and_continual_learning_plan.md) · [**YOLO26s와 RF-DETR 비교**](docs/rfdetr_comparison.md) · [**윈도우에서 Qwen3.5 학습하고 평가하기**](docs/qwen_windows_guide.md) · [**Kaggle 학습 안내**](docs/kaggle_training_guide.md) · [변화 감지 게이트와 구역 판정 정확도](docs/change_gate_and_zone_accuracy.md) · [Q40 촬영 가이드](docs/q40_test_capture_guide.md) | Tier 1 `qwen3:4b` 기준선, `freeze`/단일 파일 배포, 평가셋 규칙 |
| **기획 · 설계** | [**통합 명세**](docs/team_spec_2026-12-22.md) · [**결정 목록**](docs/open_questions_2026-12-22.md) · [차용 계획과 앞으로 할 일](docs/adoption_plan_2026-12-22.md) · [결정 로그(`Q1~Q42`)](docs/decisions_2026-12-20.md) · [MVP 명세 v1.4](docs/mvp_spec_v1.md) · [설계 문서 8편](docs/design/README.md) | 기능·화면·시스템·네트워크·DB·파이프라인·워크플로우 |
| **검증 · 감사** | [TDD 테스트 계획](docs/test_plan_tdd.md) · [운영 권장안 감사](docs/production_readiness_recommendations.md) · [법령 참고표](docs/legal_reference_table.md) | 추적성 매트릭스, 16건 감사, 법령 참고 고지 |
| **협업 · 브랜치** | [**역할**](docs/roles.md) · [**역할별로 구현할 명세**](docs/role_tasks.md) · [**컨벤션**](docs/conventions.md) · [**코드 출처**](docs/code_origins.md) · [브랜치 전략](docs/branch_strategy.md) · [회의 준비 자료](docs/meeting_2026-12-22_pack.md) | 누가 무엇을 맡는지, 작업 규칙, 어느 저장소에서 가져왔는지, 브랜치 운영안 |
| **초기 아카이브** | `01_product_brief.md` ~ `06_handover.md` | 초기 인수인계 문서 보존본 |

<br>

## 브랜치 운영

본 저장소의 **권장 3브랜치 전략(`main` / `release` / `development`)**과 각 브랜치용 README 템플릿은 [브랜치 전략](docs/branch_strategy.md)에 정리되어 있습니다.

- `main` *(현재 기본 브랜치)* — 검증 완료·발표/기준 스냅샷 ([`README.md`](README.md))
- `release` — 현장 Tier 1 배포·릴리즈 체크리스트 ([`docs/readme_templates/README.release.md`](docs/readme_templates/README.release.md))
- `development` — 일상 기능 통합·CI 검증 ([`docs/readme_templates/README.development.md`](docs/readme_templates/README.development.md))

<br>

<div align="center">
<sub>자동 스냅샷 점검은 법정 안전 점검을 대체하지 않습니다 · 모든 수치는 실제 테스트·CI·코드에서 확인된 값만 기재했습니다</sub>
</div>
