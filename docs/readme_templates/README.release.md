<div align="center">

# A7-1 · 현장 안전선 CV 점검 시스템 — `release`

**현장 Tier 1 온프레미스 서버 배포 · 검증 · 롤백을 관리하는 릴리즈 브랜치**

[![Branch](https://img.shields.io/badge/branch-release-1f6feb)](../branch_strategy.md)
[![Target](https://img.shields.io/badge/target-Tier%201%20GPU%20(32GB%20RAM)-8957e5)](../llm_selection_and_training_plan.md)
[![LLM](https://img.shields.io/badge/Ollama-qwen3%3A4b%20(think%3Dfalse)-009688)](../llm_selection_and_training_plan.md)
[![CI](https://img.shields.io/badge/CI-3%2F3%20pass-3fb950)](../../.github/workflows/ci.yml)

[**`main` 기준선**](../../README.md) · [**외부 실행 런북**](../external_execution_runbook.md) · [**브랜치 전략**](../branch_strategy.md) · [**운영 권장안**](../production_readiness_recommendations.md)

</div>

---

> **이 브랜치의 역할:** 현장 Tier 1 서버에 올라갈 **배포 후보 안정화·릴리즈 체크리스트·긴급 핫픽스**만 관리합니다. 신규 기능 개발은 `development`에서 진행하세요.
>
> **중요 고지:** 자동 스냅샷 점검은 **법정 안전 점검 및 사람의 현장 확인을 대체하지 않습니다.**

## 배포 대상 기준 (`Q41` Tier 1 고정)

| 구성 | 최소 / 권장 사양 |
|---|---|
| 서버 | **`32GB RAM` + `RTX 3060 12GB` / `4060 8GB+`**, NVMe SSD |
| CV 모델 | `YOLOv8n`(`.onnx` / `.pt` 단일 파일) + `MobileSAM`(온디맨드 언로드 `60s`) |
| 로컬 LLM | `Ollama` `0.40.24` + **`qwen3:4b`** (`OLLAMA_THINK=false`, `OLLAMA_TEMPERATURE=0`, `OLLAMA_KEEP_ALIVE=2m`) |
| 네트워크 | 외부 AI API egress **`0 bytes`**, `ai_net` 차단, `5432`/`6379`/`9000` 외부 미노출 |

## 릴리즈 배포 절차 (Step-by-Step)

```bash
# 1) 운영 환경변수 작성 & 사전 검증 (0 오류 통과 필수)
cp .env.prod.example .env.prod && vi .env.prod
.venv/bin/python scripts/ops/preflight_check.py \
  --env-file .env.prod --check-compose docker-compose.yml

# 2) 기동 (migrator 원샷 Alembic 0001~0004 후 api/worker 시작)
docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod \
  --profile central --profile llm up -d --build

# 3) PostgreSQL 권한 강화 (append-only, v_llm_* 뷰, llm_ro 분리)
psql "$MIGRATOR_DATABASE_URL" -v ON_ERROR_STOP=1 -f infra/postgres/post_migrate_hardening.sql

# 4) Ollama 모델 반입 & 100건 골드셋 실측 게이트
docker compose exec local-llm ollama pull qwen3:4b
PYTHONPATH=backend .venv/bin/python scripts/bench/eval_llm_json.py \
  --mode ollama --model qwen3:4b --no-think --report-out runs/eval_qwen3_4b.json
```

### 최초 1회 부트스트랩 (이후 즉시 토큰 제거)
```bash
curl -X POST https://safety.your-company.internal/api/v1/system/bootstrap-admin \
  -H "Content-Type: application/json" \
  -H "X-Bootstrap-Token: <BOOTSTRAP_ADMIN_TOKEN>" \
  -d '{"site_name":"제1사업장","email":"admin@company.internal","name":"시스템관리자","password":"<12자이상>"}'
```
201 응답 후 `.env.prod`에서 `BOOTSTRAP_ADMIN_TOKEN`을 비우고 `api` 컨테이너를 재기동하세요.

## 릴리즈 게이트 체크리스트 (Go / No-Go)

- [ ] GitHub Actions CI `3/3 pass` (`backend-and-migrations`, `frontend`, `secret-scan`)
- [ ] `preflight_check.py --env-file .env.prod --check-compose docker-compose.yml` **0 오류**
- [ ] 얼굴 찾기 모델 파일이 `MODELS_DIR` 폴더에 있고 `FACE_MODEL_PATH`를 넣었다. 없으면 보고서에 사진을 넣지 못하고 30일이 지난 미결 사진이 지워진다 ([넣는 법](../face_blur_check.md#3-넣는-법))
- [ ] `Q40` 실촬영 `test v1.0` 기준 `eval_on_q40.py` 승격 게이트 통과 + **`F-15` 결재 승인**
- [ ] `eval_llm_json.py --mode ollama` 보안 거부율 **`100%`**, JSON 파싱 ≥ `98%`, `p90` ≤ `3~5초`
- [ ] `TLS` 인증서·방화벽(`ai_net` 차단)·`backup_restore.sh` 실제 복구 리허설 완료
- [ ] 실 RTSP / NVR / NTP 연동 및 `72시간` 연속 구동 소크 테스트 완료
- [ ] 배포 완료 후 `v1.x.y` 태그 발행 → **`main` 머지 + `development` 역머지**

## 롤백 원칙

- **앱 이미지:** 직전 릴리즈 태그로 재기동 (`docker compose up -d`)
- **CV 모델:** `/models/` 또는 MinIO `assets-persistent`의 **직전 2버전**으로 `DETECTOR_WEIGHTS_PATH` 복원 + `F-15` 기록
- **로컬 LLM:** 직전 Ollama 태그로 `.env.prod` `OLLAMA_MODEL` 복원 (`api` 재기동)
- **DB:** `scripts/ops/backup_restore.sh` 사전 백업본으로 복구 (`downgrade` 직접 실행 전 백업 필수)

<br>

<div align="center">
<sub>이 파일은 `release` 브랜치용 README 템플릿입니다 · 원문: <code>docs/readme_templates/README.release.md</code></sub>
</div>
