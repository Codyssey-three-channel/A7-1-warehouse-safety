<div align="center">

# A7-1 · 현장 안전선 CV 점검 시스템 — `development`

**일상 기능 개발 · 리팩터링 · 평가셋 · 테스트가 통합되는 개발 브랜치**

[![Branch](https://img.shields.io/badge/branch-development-d29922)](../branch_strategy.md)
[![CI](https://img.shields.io/badge/CI-3%2F3%20pass-3fb950)](../../.github/workflows/ci.yml)
[![Tests](https://img.shields.io/badge/tests-117%20passed-3fb950)](#-pr-전-필수-체크)

[**`main` 기준선**](../../README.md) · [**브랜치 전략**](../branch_strategy.md) · [**TDD 계획**](../test_plan_tdd.md) · [**LLM 계획**](../llm_selection_and_training_plan.md)

</div>

---

> **이 브랜치의 역할:** `feat/*`, `fix/*`, `docs/*` PR이 모이는 **통합 개발 브랜치**입니다. 배포 안정화 코드는 `release`, 발표·기준 스냅샷은 `main`에 둡니다.

## 개발 환경 빠른 세팅 (Mock 모드 — AI 가중치 불필요)

```bash
# Backend venv & 마이그레이션
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt pytest httpx
DATABASE_URL="sqlite:///./data/demo.db" .venv/bin/alembic -c backend/alembic.ini upgrade head

# Frontend
cd frontend && npm ci && cd ..

# Demo 스택 실행 (또는 로컬 uvicorn + vite)
cp .env.demo.example .env
docker compose --profile central --profile edge up -d
```

## PR 전 필수 체크 (CI `3/3` 동일 명령)

| 검사 | 명령 | 기대 결과 |
|---|---|---|
| Alembic 왕복 + Backend TDD | `.venv/bin/pytest backend/tests -v` | 전체 pass (`86+`) |
| Frontend 타입 · 테스트 · 빌드 | `cd frontend && npx tsc --noEmit && npm test && npm run build` | 0 error (`13+`) |
| Dataset 파이프라인 | `.venv/bin/python -m unittest scripts/dataset/test_dataset_pipeline.py -v` | `10/10 OK` |
| 학습 · 승격 게이트 | `.venv/bin/python -m unittest scripts/training/test_training_pipeline.py -v` | `4/4 OK` |
| LLM 골드 평가셋 | `python3 scripts/bench/eval_llm_json.py --validate-only && .venv/bin/python -m unittest scripts/bench/test_eval_llm_json.py -v` | `100건 valid · 4/4 OK` |
| 시크릿 스캔 | `gitleaks git --no-banner --redact --verbose .` | 0 leak |

## 개발 규칙

전체 규칙은 [컨벤션](../conventions.md)에 있다. 아래는 요약이다.

1. **브랜치 네이밍:** `feat/<영역>-<요약>`, `fix/<이슈>-<요약>`, `docs/<주제>` → **`development`로 PR** (직접 push 금지)
2. **커밋 경계:** 하나의 논리 목적당 1커밋 (`feat(backend)`, `feat(frontend)`, `feat(bench)`, `fix(ci)`, `docs,config`), 관련 이슈 `Closes #N` 연결
3. **금지 항목:** 실제 고객 사진·PII, `.env.prod`, 가중치(`.pt`/`.onnx`/`.engine`), `ALLOW_MOCK_FALLBACK=true`를 `production` 기본값으로 넣는 변경
4. **`development` → `release` 컷:** 미해결 P0 버그 0건, CI `3/3 pass`, 신규 Alembic 마이그레이션 `upgrade/check/downgrade/upgrade` 확인 후 진행

## 현재 개발 백로그

- [ ] `docs/design/`·`demo_runbook.md`·`meeting_2026-12-22_pack.md` 내 구 `gemma3` 표기를 `qwen3:4b`(기본)·Tier 2 폴백으로 일괄 동기화
- [ ] `approval_service.py`·`CONFIG_DRAFT_JSON_SCHEMA`에 `ZoneRule` 6개 외 설정 필드 확장 검토
- [ ] GitHub Actions `Node.js 20` deprecation 경고 대응 (`actions/checkout`, `setup-python`, `setup-node`)
- [x] `minio/minio` 아카이브(`2026-04-25`) → SeaweedFS로 교체

<br>

<div align="center">
<sub>이 파일은 `development` 브랜치용 README 템플릿입니다 · 원문: <code>docs/readme_templates/README.development.md</code></sub>
</div>
