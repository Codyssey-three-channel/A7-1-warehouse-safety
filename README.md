# A7-1-Kim_giyeop — 현장 안전선 CV 점검 시스템 (MVP v1.4)

현장 3정5S 및 안전선(비상구·통로·소화기·말통 등)을 스냅샷 기반으로 점검하고, **3단계 `"안전 알림"`**과 **`F-15` 공통 전자결재(`4-eyes`, SHA-256 불변 스냅샷)**, **로컬 소형 LLM(`allowlist` 읽기 전용 + 설정 초안 결재)**을 제공하는 온프레미스 지원 시스템입니다.

> **중요 고지:** 본 시스템의 자동 스냅샷 점검은 **법정 안전 점검 및 사람의 현장 확인을 대체하지 않습니다.**

## Demo vs 실제 운영(Production) 완전 분리

| 구분 | `DEMO` (시연/모의 시뮬레이션) | `PRODUCTION` (실제 운영) |
|---|---|---|
| 환경변수 예시 | `.env.demo.example` (`APP_MODE=demo`) | `.env.prod.example` (`APP_MODE=production`) |
| Docker Compose | `docker compose --profile central --profile edge up -d` | `docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile central --profile edge up -d` |
| 시드 계정 | `ensure_demo_seed()` 자동 생성 (5계정) | **비활성화** (`POST /api/v1/system/bootstrap-admin` 최초 1회) |
| `/api/v1/demo/*` 라우터 | 마운트됨 (`accounts`, `run/{uc}`) | **미마운트 (`404`, OpenAPI 미노출)** |
| `/api/v1/edge/ingest` | 모의 `scene`/`hint_detections` 허용 | **`image_base64` 필수, 모의 필드 `403` 차단** |
| 보안 가드 | 로컬 편의 기본값 | **`validate_runtime_safety()` fail-fast** (시크릿/SQLite/Mock 폴백 차단) |
| 프론트엔드 UI | `[DEMO]` 배지 + 시연 빠른 로그인 + `DemoControlBar` | **`[LIVE · 운영 환경]` 배지, 데모 요소·비밀번호 힌트 0건** |

## 주요 문서

- **TDD 테스트 계획·추적성 매트릭스:** [`docs/test_plan_tdd.md`](./docs/test_plan_tdd.md)
- **외부 환경 단계별 실행 런북(데이터 → 파인튜닝 → 배포 → 추가 학습):** [`docs/external_execution_runbook.md`](./docs/external_execution_runbook.md)
- **데모 실행 가이드:** [`docs/demo_runbook.md`](./docs/demo_runbook.md)
- **참고 법령 및 `cm` 기준표 초안:** [`docs/legal_reference_table.md`](./docs/legal_reference_table.md)
- **2026-12-22 팀 회의 준비 자료:** [`docs/meeting_2026-12-22_pack.md`](./docs/meeting_2026-12-22_pack.md)
- **`Q40` 실촬영 `test` 평가셋 촬영 가이드:** [`docs/q40_test_capture_guide.md`](./docs/q40_test_capture_guide.md)
- **통합 명세·결정 로그:** [`docs/mvp_spec_v1.md`](./docs/mvp_spec_v1.md), [`docs/decisions_2026-12-20.md`](./docs/decisions_2026-12-20.md), [`docs/design/README.md`](./docs/design/README.md), [`docs/production_readiness_recommendations.md`](./docs/production_readiness_recommendations.md), [`docs/fine_tuning_and_continual_learning_plan.md`](./docs/fine_tuning_and_continual_learning_plan.md)
- **초기 인수인계 아카이브(`main` 보존본):** `01_product_brief.md`, `02_functional_spec.md`, `03_architecture_pipeline.md`, `04_project_plan.md`, `05_decisions_open_questions.md`, `06_handover.md`

## 빠른 실행 및 전체 테스트 (총 112건 자동 검증)

```bash
# 1) Backend / Edge / Mock 드라이브 / Alembic / 운영 하드닝 / Wave 3 TDD 테스트 (85건)
.venv/bin/pytest backend/tests -v

# 2) Frontend TDD 테스트 (13건) + 타입체크 + 빌드
cd frontend && npm test && npx tsc --noEmit && npm run build

# 3) Dataset 파이프라인 테스트 (10건) + 학습/평가/Replay Buffer 테스트 (4건)
python3 -m unittest scripts/dataset/test_dataset_pipeline.py -v
python3 -m unittest scripts/training/test_training_pipeline.py -v

# 4) DB 마이그레이션 (Alembic 0004_revoked_tokens head)
DATABASE_URL="sqlite:///./data/demo.db" .venv/bin/alembic -c backend/alembic.ini upgrade head

# 5) 운영 배포 사전 검증 (+ docker-compose :latest 금지 검사)
.venv/bin/python scripts/ops/preflight_check.py --env-file .env.prod --check-compose docker-compose.yml

# 6) 일일 백업 / 무결성 검증 / 복구 리허설
DRY_RUN=1 BACKUP_ROOT=./backups bash scripts/ops/backup_restore.sh backup

# 7) 전용 서버 추론·Ollama 벤치마크
PYTHONPATH=backend .venv/bin/python scripts/bench/benchmark_inference.py --runs 20
```

## 외부 환경이 필요한 잔여 실작업

- **AI-Hub `dataSetSn=510` (522.61 GB):** 승인 완료 및 국내 IP PC에서 `bash scripts/dataset/run_aihub_510_pipeline.sh list` → `run "KEY1,KEY2" "UA-02,UA-04,UC-18,UC-19,UC-20" 5000` 실행 (`UC-04` 미존재 → `UA-02`/`UA-04` 및 `UC-18`/`19`/`20` 반영)
- **Roboflow 4종:** `2026-12-20` 라이선스(CC BY 4.0) 및 `projet-3a` v3 / `jerrycans` v2 확인 완료 (`z5atr`/`cart-detection`은 Export UI에서 버전 번호 확인 후 `--version` 지정)
- **현장 실측:** `Q40` 직접 촬영 `test` 평가셋, 전용 서버 GPU/Ollama 실기 벤치마크, `SAFETY_OFFICER` 법령 최종 검증, 실제 NVR 연동
