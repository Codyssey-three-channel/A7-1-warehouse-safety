# 현장 안전선 CV 점검 시스템 — 데모 실행 가이드 (Runbook v1.4)

> **먼저 읽을 것:** 아래 내용 가운데 보관 기간, 알림 조건, 외부 LLM 사용 등은 2026-12-22에 바뀌었다. 다른 곳은 [통합 명세](team_spec_2026-12-22.md)가 우선한다.

- **작성일:** 2026-12-20
- **기준 브랜치:** `main`
- **기준 시나리오:** `연구소 겸 소형 창고` (`Q40`) · 보수적 임시 프리셋(`Q35`/`Q36`)
- **고지:** 본 시스템의 자동 스냅샷 점검은 **법정 안전 점검 및 사람의 현장 확인을 대체하지 않습니다.** 질문 조회는 `LLM_BACKEND=api`일 때만 질문 문장을 외부로 보내며(사진과 조회 결과는 보내지 않음), 실촬영 분리 평가셋(`Q40`) 검증 전 모델 성능 수치를 보장하지 않습니다.

---

## 1. 로컬 데모 실행 (Docker 없이 바로 실행 가능)

> **참고:** 운영 배포(`production`)는 `.env.prod.example` + `docker-compose.prod.yml` + `scripts/ops/preflight_check.py`를 사용하며, 데모 시드·`/api/v1/demo/*`·모의 필드·빠른 로그인 UI가 완전히 비활성화됩니다.

### 0) 환경변수 (`.env`)
```bash
cp -n .env.demo.example .env
```
- 질문 조회를 GPT로 시연하려면 `.env`의 `LLM_API_KEY`에 키를 적는다. 주소, 모델, 추가 헤더도 이 파일에서 바꾼다([LLM 연결](llm_connection.md)). `.env`는 Git에 올라가지 않는다.
- 키가 없으면 `LLM_BACKEND=mock`으로 바꾼다. 다른 시연은 키와 상관없이 된다.
- 연결 확인: `PYTHONPATH=backend .venv/bin/python scripts/ops/check_llm.py`

### 1) 백엔드 API (`0.0.0.0:8000`, `APP_MODE=demo`)
```bash
APP_MODE=demo ENABLE_DEMO_SEED=true ENABLE_DEMO_ENDPOINTS=true \
  PYTHONPATH=backend .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
```
- 첫 기동 시 `data/demo.db` 및 `data/storage/`가 자동 생성되며 `ensure_demo_seed()`가 idempotent하게 시드 데이터를 적재합니다. (운영 환경 또는 마이그레이션 검증 시: `DATABASE_URL="sqlite:///./data/demo.db" .venv/bin/alembic -c backend/alembic.ini upgrade head`)
- 헬스 체크: `GET /healthz`, `GET /readyz` (실제 DB `SELECT 1` 프로브 포함; `:8000` 직접 또는 운영 Nginx 경유)
- OpenAPI 문서: `/docs` (개발 환경)

### 2) 프론트엔드 웹 (`0.0.0.0:5173`)
```bash
cd frontend
npm run dev -- --host 0.0.0.0 --port 5173
```
- **개발 서버 프록시:** Vite 개발 서버가 `/api`, `/healthz`, `/readyz`를 `http://127.0.0.1:8000`으로 프록시합니다 (`allowedHosts: true`).
- 브라우저에서 상대 경로(`/api/v1`)만 사용하므로 원격 프리뷰 환경에서도 동일하게 동작합니다.

### 3) Docker Compose 배포 (Docker 설치 현장 전용 서버)
```bash
cp .env.example .env
docker compose --profile central --profile edge up -d
```
- 로컬 LLM(`Ollama` + `Qwen`) 포함 시 `--profile llm` 추가 (`Tier 1`: `qwen3:4b`, `Tier 2`: `qwen3:1.7b`·`qwen2.5:3b` 또는 `Mock`).

---

## 2. 시연 계정 (비밀번호 공통: `Safety2026!`)

| 이메일 | 이름 | 역할 | 시연 포인트 |
|---|---|---|---|
| `assignee@local` | 김구역 | `ZONE_ASSIGNEE` | 알림 확인(ACK)·조치·원인(`IN_USE` 2h TTL)·기안 상신·본인 결재 `4-eyes` 차단 |
| `safety@local` | 박안전 | `SAFETY_OFFICER` | 결재 1차 검토(`REVIEW`)/합의(`AGREE`), 오탐 확정·우선 확인 종결 검토 |
| `manager@local` | 이현장 | `FIELD_MANAGER` | 결재 최종 승인(`FINAL_APPROVE`), 구역·규칙·보정 관리 |
| `admin@local` | 최시스템 | `SITE_ADMIN` | 공식 보고서 최종 승인, `LLM_CONFIG` 최종 승인, 감사 로그, 기한이 지난 사진 정리 |
| `viewer@local` | 정열람 | `VIEWER` | 조회 전용 (`POST`/`PATCH`/`DELETE` `403` 차단) |

> **로그인 화면(`SCR-01`)**에서 5개 계정 원클릭 버튼을 눌러 즉시 전환할 수 있습니다.

---

## 3. 시연 순서 (`UC-01` ~ `UC-11` 라이브 워크스루)

**카메라 3대가 3D 창고 영상을 튼다.** 대시보드의 버튼을 누르면 사건 직전부터 영상이 재생되고, 약 12초 뒤 사건이 일어난 장면에서 멈춰 판정한다. 기다리지 않으려면 영상 아래의 **바로 판정 장면으로**를 누른다. 알림 목록에 있는 같은 버튼은 영상 없이 바로 판정한다.

| 카메라 | 구역 | 버튼 |
|---|---|---|
| CAM-01 | 비상구-통로-01 | UC-01, UC-03, 해소 검증, UC-07 |
| CAM-02 | 말통존-02, 소화기존-03 | UC-04, UC-05, UC-08, 정상 복구 |
| CAM-03 | 자재정위치-04 | UC-06 |

모의 탐지기는 사진을 보지 못해 **영상의 정답 위치**를 쓴다. 정확도를 보여 주는 시연이 아니다. 학습한 모델이 영상을 직접 보게 하려면 [3D 평가 영상 2절](eval_videos_3d.md)을 따른다.

**전에 만든 `data/demo.db`가 있으면 4절대로 지우고 다시 켠다.** 지우지 않으면 예전 카메라 2대가 그대로 나온다.

1. **`UC-01` 비상구 막힘 (`PRIORITY` 알림 + SSE 푸시)**
   - `safety@local` 로그인 → 대시보드(`SCR-02`) 상단 **[UC-01 비상구 막힘]** 클릭
   - 알림은 연속 관측을 채워야 나간다(중요 구역 2회). 버튼은 같은 장면을 알림이 나갈 때까지 이어서 넣어, 30초 간격 관측을 압축해 보여 준다
   - 우하단 SSE 토스트, 우선 확인 카운터 증가, 알림 목록(`SCR-06`) `조치 필요` 탭 노출 확인
2. **`UC-02` 사람 진입**: 확장안이라 시연하지 않는다 (통합 명세 B1)
3. **`UC-03` 현장 해소 → 자동 종결 금지 (`POST_ACTION_PENDING`) & `UC-03-HAZMAT`**
   - **[UC-03 해소(사후대기)]** 클릭 → `PRIORITY` 이벤트가 자동 `RESOLVED` 되지 않고 **`POST_ACTION_PENDING`**(정상 복귀, 사유 입력 대기) 상태로 유지됨을 확인
   - `UC-03-HAZMAT` (`POST /api/v1/demo/run/UC-03-HAZMAT`): 금지 구역 내 위험물(`jerrycan`) 침범 시나리오 확인
   - 알림 상세(`SCR-07`)에서 **[우선 확인 종결 결재 상신 (F-15)]** → `safety@local`(1차) → `manager@local`(최종) 승인 후에만 `RESOLVED` 전환 + SHA-256 스냅샷 생성
4. **`UC-04` 소화기 부재 (`FULL_ABSENCE`, 우선 안전/법정 참고 구역)**
   - **[UC-04 소화기 부재]** 클릭 → `CAM-02 소화기존-03` (`is_priority_safety=True`) 부재 감지 및 **`PRIORITY` (`우선 확인`)** 경고 생성 확인 (일반 비우선 필수품은 `NEEDS_REVIEW`)
5. **`UC-05` 말통 수량 감소 (`3 → 2 → 0`) & `CLEAR-CAM2` 정상 복구**
   - **[UC-05 말통 2/3]** → `LOW_QUANTITY` / `확인 필요`(말통은 위험물이라 `주의`보다 한 단계 높다)
   - **[CAM-02 정상 복구]** → `정상 복귀, 사유 입력 대기`(`POST_ACTION_PENDING`)로 전환. 자동 종결은 `주의` 등급만 된다
   - **[UC-05 말통 0/3]** → `FULL_ABSENCE` / `우선 확인` (결재 종결 필수)
6. **`UC-06` 경계 걸침 (`BOUNDARY`)**
   - **[UC-06 경계 걸침]** → `주의` 표시 + **`걸침(위반 제외)`** 태그, 보고서(`SCR-08`) 위반 건수 제외 확인
7. **`UC-07` 애매함 비동기 2단계 재확인 실패 (`UNVERIFIABLE`)**
   - **[UC-07 재확인 불가]** → 정상이 아닌 **`확인 필요` / `UNVERIFIABLE`** 유지 확인
8. **`UC-08` Edge/카메라 장애 (`INSPECTION_UNAVAILABLE`) + `edge_outbox` 재전송**
   - **[UC-08 카메라 장애]** → 대시보드 상단 장애 배너 노출, 보고서 정상률 분모에서 제외 확인
   - CLI 검증: `edge/edge_agent.py --db /tmp/edge_demo.db --status` / `--flush` (`idempotency_key` 중복 `0건`)
9. **`UC-09` `'사용 중'` / `'이동 작업'` 2시간 TTL 억제 & `NOTIFY_ONLY` 메모**
   - 알림 상세(`SCR-07`)에서 원인 `IN_USE` 저장 (2시간 억제)
   - 섹터 상세(`SCR-03`)에서 물체 메모 저장 → `version` 미증가(결재 충돌 없음) 확인
10. **`UC-10` 질문 조회 (`F-12`, GPT 또는 로컬 LLM)**
    - 질문 조회(`SCR-10`) → **`우선 확인 미완료 알림 보여줘`** 실행 → "LLM이 이해한 질문"과 결과 표 확인
    - **용어 사전:** **`뒷문 쪽 우선 확인 알림 보여줘`** 실행 → 뜻을 모르는 말이라고 멈춤 → 뜻에 **`비상구-통로-01 구역을 부르는 말`** 입력 → **[사전에 추가하고 다시 조회]** → 그 구역의 알림이 나옴 (GPT나 로컬 LLM에서만 된다. `mock`은 모르는 말을 가려내지 못한다)
    - **`F-12b 설정 초안`** 탭 (`LLM_BACKEND=ollama`나 `mock`에서만. 설정 변경 초안은 외부 API로 보내지 않아 `api`에서는 거절된다) → 초안 생성 → 직접 저장 버튼 없음 → **[F-15 결재라인으로 상신]** 확인
11. **`UC-11` 공통 전자결재 (`F-15`, `4-eyes` · 반려/재상신 · 스냅샷)**
    - 초기 시드된 **`비상구-통로-01 안전 마진 상향 (50cm → 65cm)`** 결재 문서(`SCR-11`) 확인
    - 기안자(`assignee@local`) 로그인 시 승인/반려 버튼 비활성화(`4-eyes` 차단) 확인
    - `safety@local` 승인 → `manager@local` 최종 승인 → `SHA-256` 불변 스냅샷 잠금 & 규칙 `v2` 반영 확인
    - 보고서(`SCR-08`) → `LEGAL_REF` 법정 참고 면책 문구, CSV 다운로드, 공식 보고서 결재 상신 → 최종 승인 후 **`GET /api/v1/reports/{id}/pdf`** (`%PDF-1.4`, `assets-persistent`, `is_pinned=true`) 다운로드 버튼 활성화 확인
    - 구역 다각형 검증 API: `POST /api/v1/zones/validate-polygon` (면적·bbox·자기교차·프레임 범위 초과 검사)
    - 관리(`SCR-13`) → `기한이 지난 사진 정리` 및 `append-only` 감사 로그 확인

---

## 4. 데모 상태 초기화 (리셋)

```bash
rm -rf data/demo.db data/demo.db-shm data/demo.db-wal data/storage
DATABASE_URL="sqlite:///./data/demo.db" .venv/bin/alembic -c backend/alembic.ini upgrade head
# 백엔드 재기동 시 ensure_demo_seed()가 초기 시연 상태로 자동 복구
```

---

## 5. 향후 진행 예정 항목 (외부 환경 필요)

- **AI-Hub (`dataSetSn=510`) 다운로드·리매핑·검증**: 2026-12-23에 [학습](training_results_2026-12-23.md)까지 마쳤다. 다시 받을 때 (승인 및 국내 IP 환경 필요): `bash scripts/dataset/run_aihub_510_pipeline.sh list` → `run "<KEY1>,<KEY2>" "UA-02,UA-04,UC-18,UC-19,UC-20" 5000` (`UC-04` 미존재 → `UA-02/04` 반영, `UC-18` 빈 라벨 보존, `SO-22` 수동 선별 jsonl)
- **Roboflow 공개 데이터셋 4종 최신 `version`/라이선스 재확인**: `fireextinguisher-z5atr`, `fire-extinguisher-detection`, `cart-detection` (`--version`)
- **열린 팀 안건 (`docs/decisions_2026-12-20.md` §5):** 전용 서버 실기/Ollama 벤치마크, `Q40` 직접 촬영 `test` 평가셋 구축(이번에는 합성 평가 사진으로 대신함), 법정 `cm` 기준표, 실제 NVR/배포
