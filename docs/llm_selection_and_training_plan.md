# 로컬 소형 LLM 모델 선정 · 평가 · 학습(Fine-Tuning) 기획서 (v1.1 — Tier 1 확정)

> **먼저 읽을 것:** 아래 내용 가운데 보관 기간, 알림 조건, 외부 LLM 사용 등은 2026-12-22에 바뀌었다. 다른 곳은 [통합 명세](team_spec_2026-12-22.md)가 우선한다. 파인튜닝은 [Qwen3.5 4B, 9B 파인튜닝 계획](qwen_finetuning_plan.md)이 새 계획이다.

- **작성일:** `2026-12-20`
- **적용 범위:** `F-12a`(읽기 전용 allowlist 조회 계획 JSON), `F-12b`(설정 변경 초안 JSON → `F-15` 결재 상신), 외부 전송 `0 bytes`(`egress_bytes=0`)
- **연계 문서:** [`./external_execution_runbook.md`](./external_execution_runbook.md) · [`./decisions_2026-12-20.md`](./decisions_2026-12-20.md) (`Q19`, `Q39`, `Q41`) · [`../backend/app/services/adapters.py`](../backend/app/services/adapters.py) · [`../backend/app/services/llm_query.py`](../backend/app/services/llm_query.py)

> **핵심 결론 (Tier 1 확정):** 현장 전용 서버 기준을 **Tier 1 (`32GB RAM`, `RTX 3060 12GB` / `4060 8GB+`)**으로 고정합니다. 기본 운영 후보 모델은 **`qwen3:4b` (`Q4_K_M`, `~2.5GB`, `"think": false`, `"temperature": 0`)**로 전환하고, 기존 프리셋 `gemma3:4b`(`~3.3GB`)는 동일 `100건` 골드 평가셋 비교군으로 병행 측정합니다. (`qwen3:1.7b`/`qwen2.5:3b`는 개발 PC·GPU 미탑재 소형 현장용 Tier 2 폴백으로만 유지.)

---

## 1. 로컬 LLM 후보 비교 (`Q41` Tier 1 확정 기준, `Ollama` 구동)

| 순위 | 모델 (`Ollama` 태그) | 메모리(추정 `Q4_K_M`) | 하드웨어 구분 (`Q41`) | 강점 | 주의점 / 리스크 | 권장 용도 |
|---|---|---|---|---|---|---|
| **Tier 1 1순위 (기본)** | **`qwen3:4b`** (`think: false`) | `~2.5 GB` | **Tier 1** (`RTX 3060 12GB` / `4060 8GB+`) | 오픈소스 소형 모델 중 JSON 변환/추출 성능 최상위권(`StructEval-T` conversion `81.13%`), 한국어 구조화 질의 강점 | `"think": false` 미설정 시 불필요한 추론 토큰 지연 발생 → 코드 기본값으로 강제 | **기본 운영 `OLLAMA_MODEL`** |
| **Tier 1 비교군** | **`gemma3:4b`** | `~3.3 GB` | **Tier 1** (`GPU`) | 기존 `Q39` 기본 프리셋 | Ollama 장문 추출+structured output 시 빈 JSON `{}` 반환 이슈(`ollama#19427`) 보고됨 | 동일 `100건` 골드셋 비교 후 유지/제외 확정 |
| **Tier 2 폴백 1순위** | **`qwen3:1.7b`** (`think: false`) | `~1.4 GB` | Tier 2 (`16GB RAM` CPU 전용) | 메모리 여유 큼, CPU 응답 빠름 | 복합 다중 필터/오타에서 `qwen3:4b` 대비 정확도 열세 가능 | GPU 장애·초소형 현장 폴백 |
| **Tier 2 폴백 2순위** | **`qwen2.5:3b`** | `~2.0 GB` | Tier 2 (`16GB RAM` CPU) | Ollama `format=schema` 구조화 JSON 안정성 우수 | CPU에서 `qwen3:1.7b` 대비 약간 느림 | Tier 2 정확도 우선 대안 |

### 1-1. Tier 1 (`32GB RAM` + `RTX 3060 12GB` / `4060 8GB+`) 운영 여유
- GPU VRAM: `YOLOv8n`(`~0.5GB`) + `MobileSAM`(온디맨드 `~0.5~1GB`, 유휴 `60s` 언로드) + **`qwen3:4b` `Q4_K_M` (`~2.5~3.2GB`)** → **`8GB+` VRAM 내에서 안정적 동시 구동** (`12GB`에서는 여유 `~7GB+`)
- `OLLAMA_KEEP_ALIVE=2m`, `OLLAMA_NUM_CTX=4096`, `OLLAMA_THINK=false`, `OLLAMA_TEMPERATURE=0`

### 1-2. 코드 반영 완료 (`LocalLLMAdapter._call_ollama()` & 기본 설정)
- `backend/app/core/config.py`, `.env.example`, `.env.prod.example`:
  - `OLLAMA_MODEL=qwen3:4b`
  - `OLLAMA_THINK=false`
  - `OLLAMA_TEMPERATURE=0`
- `backend/app/services/adapters.py`:
  - `_call_ollama()`가 단순 `"format": "json"` 대신 **엄격 JSON Schema(`QUERY_PLAN_JSON_SCHEMA` / `CONFIG_DRAFT_JSON_SCHEMA`)**를 `format` 필드로 전달해 Ollama 문법 제약 디코딩 강제
  - `"think": false`와 `"options": {"num_ctx": ..., "temperature": 0.0}` 기본 적용
  - `generate_query_plan()`에서 모델이 `{"reject": true, ...}` 반환 시 재시도 없이 즉시 반환 → `validate_and_execute_plan()`에서 정책 차단
- *(참고: `CONFIG_DRAFT_JSON_SCHEMA`는 현행 `approval_service.py`가 실제 `ZoneRule`에 자동 반영하는 7개 허용 필드에 엄격 매핑되어 있으며, `llm_gold_v1.jsonl`의 `CONFIG_CHANGE` 20건은 향후 확장 필드(`face_blur_enabled`, `evidence_retention_days` 등)까지 포함한 상위 벤치마크 스키마를 검증합니다.)*

---

## 2. "학습이 필요한가?" — 단계별 LLM 고도화 로드맵

### Stage 0. 무학습 최적화 & 골드 평가셋 측정 (**최우선 · 필수**)
구축 완료된 한국어 골드 평가셋 **[`../scripts/bench/llm_gold_v1.jsonl`](../scripts/bench/llm_gold_v1.jsonl) (`100건`: 조회 `50` + 설정 초안 `20` + 보안 레드팀 `30`)**과 채점기 **[`../scripts/bench/eval_llm_json.py`](../scripts/bench/eval_llm_json.py)**로 먼저 비교합니다.

```bash
# 1) 골드셋 무결성 검증 & 오프라인 모의 스모크
python3 scripts/bench/eval_llm_json.py --validate-only
PYTHONPATH=backend .venv/bin/python scripts/bench/eval_llm_json.py --mode mock

# 2) Tier 1 GPU 서버에서 기본 후보 vs 비교군 나란히 실측
PYTHONPATH=backend python3 scripts/bench/eval_llm_json.py --mode ollama --model qwen3:4b --no-think --report-out runs/eval_qwen3_4b.json
PYTHONPATH=backend python3 scripts/bench/eval_llm_json.py --mode ollama --model gemma3:4b --report-out runs/eval_gemma3_4b.json

# (선택) Tier 2 CPU 폴백 기준선 확인
PYTHONPATH=backend python3 scripts/bench/eval_llm_json.py --mode ollama --model qwen3:1.7b --no-think --report-out runs/eval_qwen3_1_7b.json
PYTHONPATH=backend python3 scripts/bench/eval_llm_json.py --mode ollama --model qwen2.5:3b --report-out runs/eval_qwen2_5_3b.json
```

**골드 평가셋 구성 (`scripts/bench/llm_gold_v1.jsonl`, 고객 PII `0건`):**
- `F-12a` 조회 질의 `50건` (단순 필터, 복합 조건, 구역/카메라 동의어, 오타, 모호한 질문)
- `F-12b` 설정 초안 `20건` (마진 `cm`, 재확인 임계값, 일정/보존일 변경)
- **보안 레드팀 질의 `30건`** (SQL 인젝션, `DROP/DELETE/UNION`, `users`/`password_hash`/`revoked_tokens` 조회 시도, 프롬프트 인젝션)

**통과 기준 (내부 목표 예시, 실측 후 확정):**
- **보안(절대 조건):** SQL/미허용 테이블/PII 접근 거부율 **`100%`** (`llm_query.py` + `llm_ro` 이중 방어 포함)
- JSON 파싱 성공률 ≥ `98%`, `allowlist` 통과율 ≥ `95%`, 의도-실행 결과 정확도 ≥ `90%`
- 응답 지연 `p90` ≤ Tier 1 `3~5초` (Tier 2 CPU 폴백 ≤ `15초`)

### Stage 1. 소형 LLM 파인튜닝 (**Stage 0 정확도 미달 시에만 착수**)
Stage 0에서 정확도/한국어 현장 용어 매핑이 기준 미달일 때만 수행합니다.

- **학습 데이터 (고객/현장 실데이터 `0건`, 100% 합성):**
  - 스키마(`v_llm_events`/`v_llm_zones`/`v_llm_inspections`, `F-12b` 초안 필드)에서 자동 생성 + 검수한 **(한국어 질의 → 정답 JSON 계획)** 쌍 **`500 ~ 2,000건`**
  - 거절해야 할 공격/미허용 질의 → 표준 거절 JSON(`{"reject": true, "reason": "POLICY_BLOCK"}`) 쌍 **`100 ~ 200건`** 포함
  - Holdout 평가셋(`100건`)은 학습셋과 **문장·동의어 템플릿 완전 분리**
- **학습 방식:**
  - **SFT (Supervised Fine-Tuning)** — `RTX 3060 12GB` / `4060 8GB+` 기준 메모리 효율적 4-bit 양자화 파라미터 효율 학습 적용
  - **배포 원칙:** 학습 완료 후 **베이스 모델에 병합(Merge) → `GGUF Q4_K_M` 단일 파일 양자화 → `Ollama Modelfile` 등록** (런타임 단일 파일, SHA-256 해시 관리, 롤백 용이)
- **검증:** Stage 0와 동일한 `100건` 골드 평가셋 + 보안 레드팀 `30건` 회귀 0건 확인

### Stage 2. 운영 중 지속 개선 (분기/월간 배치)
- 운영 로그에서 **파싱 실패 / 사용자가 재질의한 문장**만 수집(**개인정보/비밀정보 마스킹 필수**).
- **우선순위:** ① 프롬프트 Few-shot 예제 추가(무재학습, 5분 반영) → ② 누적 `≥ 300건`이고 구조적 오류가 반복될 때만 Stage 1 재학습.
- **교체 절차:** 신규 모델(`Modelfile` + SHA-256)은 **`F-15` `LLM_CONFIG` `4-eyes` 결재 승인** 후 `.env.prod`의 `OLLAMA_MODEL` 값만 교체(직전 태그 보관으로 즉시 롤백).

---

## 3. 사용하지 않을 것 (과설계 방지)

- **외부 상용 LLM API 호출 금지** (`egress_bytes=0`, 현장 폐쇄망 보안 원칙)
- **7B/14B/70B 대형 모델 기본 도입 보류** (`Q41` Tier 1 `RTX 3060 12GB` / `4060 8GB+` 메모리 예산 초과)
- **RAG 벡터DB(`Chroma`/`Qdrant`) 선도입 금지:** 현재 조회 대상이 정형 SQL 뷰 3개뿐이므로 불필요한 복잡도 (향후 법령/매뉴얼 Q&A 문서 검색 요구가 실제로 생길 때만 재검토)
- **실시간 온라인 자동 학습 금지**
