# 실제 서비스(Production) 전환 고려사항 · 적합성 재판단 · 권장안

> **먼저 읽을 것:** 2026-12-20에 쓴 기록이다. 시험 수와 "미적용" 같은 상태는 그때의 것이다. 지금 기준은 [통합 명세](team_spec_2026-12-22.md)가 우선한다.

작성일: `2026-12-20` · 기준: `MVP v1.4` (`112/112` 자동 검증 통과: Backend `85` + Frontend `13` + Dataset `10` + Training `4`)

현장 안전선 CV 점검 시스템을 **온프레미스 시범/상용 실제 서비스** 수준으로 끌어올리기 위해 떠오르는 모든 항목을 나열한 뒤, 각 항목이 **현재 규모(단일~소수 공장, 카메라 수~수십 대, 온프레미스 폐쇄망)**에 실제로 적합한지 다시 판단하고 **즉시 적용 / 조건부 채택 / 보류 / 과설계 기각**으로 분류했습니다.

> **판단 기준:** ① 장애·보안 리스크 대비 복잡도 ② 온프레미스 폐쇄망 제약 ③ 1~3개 사업장(카메라 4~32대) 규모 ④ 현재 코드베이스에서 이미 구현된 자산(`Alembic`, `4-eyes`, `scrypt`, `MinIO 2버킷`, `EdgeOutbox`, `Mock/Live` 분리).

---

## 1. 적합성 재판단 요약 매트릭스

| # | 고려 사항 | 1차 검토(일반 베스트 프랙티스) | **적합성 재판단** | 판정 | 본 턴 적용 상태 |
|---|---|---|---|---|---|
| 1 | Alembic 마이그레이션 + `app_migrator`/`app_rw`/`llm_ro` 3권한 분리 | 운영 DDL 분리 필수 | 스키마 변경 추적·감사성·LLM 최소권한 모두 필수, 복잡도 낮음 | **채택 (필수)** | **적용 완료** (`0001_initial`, `0002_report_pdf`, `0003_llm_views`, `docker-compose.prod.yml` `migrator`, `post_migrate_hardening.sql`, `llm_query.py` 뷰 통일) |
| 2 | DB 연결 풀(`pool_pre_ping`, `pool_size`, `pool_recycle`) | PostgreSQL 끊김 방지 | 유휴 커넥션 드롭/네트워크 순단 시 필수, 3줄 변경 | **채택 (필수)** | **적용 완료** (`database.py`) |
| 3 | 실제 `/readyz` DB 프로브 + `X-Request-ID` + 보안 헤더 + `production` 예외 마스킹 | 관측·보안 기본기 | 오케스트레이션 헬스체크·장애 추적·정보노출 차단에 필수 | **채택 (필수)** | **적용 완료** (`main.py`, `CORS="*"` 차단 포함) |
| 4 | 비루트 컨테이너(`USER`), `alembic/` 포함, `HEALTHCHECK`, SPA `try_files` | 컨테이너 보안·가용성 | 현재 `backend/Dockerfile`에 `alembic/` 누락·루트 실행·`frontend` 새로고침 404 버그 실존 | **채택 (필수)** | **적용 완료** (`backend/`, `frontend/`, `edge/` Dockerfile) |
| 5 | Nginx 로그인 속도 제한(`limit_req`), `X-Frame-Options`, `CSP`, `X-Request-ID`, SSE 무버퍼링 | 엣지 프록시 강화 | DB 5회 잠금과 이중 방어, 헤더 일원화, 비용 0 | **채택 (필수)** | **적용 완료** (`infra/nginx/nginx.conf`, TLS 443은 현장 인증서 주입 필요) |
| 6 | Kubernetes / MSA 분해 / Kafka 이벤트 버스 | 대규모 트래픽 표준 | **과설계:** 1~3개 공장, 카메라 4~32대 규모에서 클러스터·메시·디버깅 비용만 폭증. Docker Compose 단일 스택이 장애면·유지비 모두 압도적 우위 | **기각 (과설계)** | 미적용 (현행 Compose 유지; 10개 사업장+ 시 재검토) |
| 7 | Redis Pub/Sub SSE 전환 & 멀티 워커 확장 | 수평 확장 기본 | 단일 `uvicorn --workers 1`에서는 인메모리로 누락 없음. 단, 워커 2개 이상 확장 시 이벤트 누락 발생 | **조건부 채택** | `Dockerfile`에 `--workers 1` 명시 완료. 다중 워커 필요 시 Redis Pub/Sub 교체 |
| 8 | JWT 로그아웃 블랙리스트(`jti`) & Refresh Rotation | 세션 즉시 회수 | 현재 `/auth/logout` 후에도 Access 토큰이 30분간 유효. 내부망 초기 운영엔 허용 가능하나 퇴사/단말 분실 대응 필요 | **조건부 채택 (P1)** | 미적용 — 상용 오픈 전 Redis `jti` 또는 짧은 Access TTL(15분) + Rotation 권장 |
| 9 | 비밀번호 해시 `scrypt` → `Argon2id` 교체 | 최신 권고 해시 | 이미 표준 라이브러리 `scrypt`(솔트+메모리 하드해시) 적용 중. 추가 C 네이티브 의존성 실익이 낮음 | **보류 (현행 유지)** | 현행 `scrypt` 유지 (보안인증 ISMS/외부 감사 요구 시 전환) |
| 10 | Prometheus + Grafana + ELK 풀 스택 | 가시성 플랫폼 | 초기 현장에선 리소스·운영 부담 과다. 구조화 로그 + `X-Request-ID` + `/readyz` + `DeviceHealth` + Slack/SMTP 경보로 충분 | **축소 채택** | 경량 지표(`readyz`, `DeviceHealth`, 감사로그) 유지; 카메라 50대+ 시 Prometheus/Grafana 추가 |
| 11 | PostgreSQL Row-Level Security (RLS) | 테넌트 격리 강화 | 현재 단일~소수 사업장 앱 계층 `site_id` 필터 + `T-SEC-05` 통과. B2B SaaS 다고객 판매 시점까지는 복잡도 대비 이득 작음 | **보류** | 앱 레벨 격리 + `llm_ro` 뷰 격리 유지 (멀티테넌트 SaaS 전환 시 활성화) |
| 12 | 백업·복구 자동화 (`pg_dump` + 월 1회 복구 훈련) | 데이터 유실 방지 | 감사 스냅샷·보고서 PDF·승인 증빙 유실은 치명적. 단순 cron 스크립트만으로 고효율 확보 | **채택 (필수)** | 외부 운영 서버 배포 시 필수 설정 (아래 2절 절차 참고) |
| 13 | 공식 PDF 한글 서체 임베딩 (`reportlab` + Noto Sans KR TTF) | 한글 리포트 가독성 | 현재 순수 Python `%PDF-1.4`로 무결성·뷰어 호환 확보. 단, 대외 제출·경영진 열람에는 한글 글리프 필수 | **조건부 채택 (P1)** | 현재 ASCII 요약+JSON 다이제스트. 대외 배포 전 TTF 임베딩 전환 권장 |
| 14 | 실모델·실데이터·현장 연동 (`AI-Hub 510`, `Q40`, `ONNX/TensorRT`, `Ollama`, `NVR`, `법령 검증`) | 핵심 도메인 품질 | 코드 완성도보다 오탐률/미탐률(Recall/Precision)과 현장 캘리브레이션이 실제 서비스 성패를 좌우 | **채택 (최우선)** | 파이프라인/어댑터/가이드 준비 완료, 국내 IP/GPU/현장 실측 대기 |
| 15 | 공급망 보안 (`pip-audit`, `npm audit`, 이미지 태그 고정, 시크릿 스캔) | 보안 기본기 | 저비용·자동화 가능. `minio` 저장소 아카이브(2026-04-25) 주의 | **채택 (필수)** | **적용 완료** (`docker-compose.yml` 고정 태그 + `.github/workflows/ci.yml` `pip-audit`/`npm audit`; MinIO 장기 대안 검토 병행) |
| 16 | Edge 에이전트 실스트림 루프 (`RTSP` 캡처 + `systemd` 워치독 + 디스크 풀 경보) | 현장 내장애성 | 핵심 `EdgeOutbox`(우선순위 보존/백오프/base64 flush)는 검증 완료. 실제 NVR/카메라 연결 데몬·자동 재시작만 추가 필요 | **채택 (현장 연동 시)** | `edge_agent.py` + 비루트 `edge/Dockerfile` 완료, RTSP 데몬은 NVR 확정 후 연동 |

---

## 2. 실제 서비스 출시 전 단계별 권장 로드맵

### Phase A. 즉시 ~ 배포 직전 (외부 장비 없이 가능 / 완료분 포함)
- [x] Alembic 마이그레이션(`0001_initial`, `0002_report_pdf`, `0003_llm_views`) + `migrator` 원샷 서비스 분리
- [x] `infra/postgres/post_migrate_hardening.sql` (append-only `REVOKE`, 중복 대기 결재 부분 유니크 인덱스, `v_llm_*` 최소 노출 뷰)
- [x] `/readyz` 실제 DB `SELECT 1` 프로브 + `X-Request-ID` + 보안 헤더 + `production` 예외 마스킹 + `CORS="*"` 차단
- [x] `backend/Dockerfile`(비루트 + `alembic/` + `HEALTHCHECK`), `frontend/Dockerfile`(SPA fallback), `edge/Dockerfile`(비루트)
- [x] Nginx 로그인 `limit_req` (`10r/m`, `burst=5`), `CSP`/`X-Frame-Options`/`server_tokens off`, SSE 무버퍼링
- [x] `worker_entry.py` `cv` 큐 `bucket=asset.bucket` 누락 수정 + 운영 모드 `create_all()` 생략
- [x] **[충돌 해소 완료]** `infra/postgres/post_migrate_hardening.sql` + `0003_llm_views` (`v_llm_events` `absence_subtype`/`occurrence_count`, `v_llm_inspections` `error_code`) + `backend/app/services/llm_query.py` `v_llm_*` 뷰 전용 조회 통일
> **2026-12-23:** `minio/minio` 이미지를 Docker Hub에서 받을 수 없게 되어 저장소를 SeaweedFS(`chrislusf/seaweedfs:4.59`)로 바꿨다. 아래의 MinIO 설명은 지난 기록이다.

- [x] `docker-compose.yml` 내 `:latest` 이미지 태그 고정 (`minio:RELEASE.2025-09-07T16-13-09Z`, `ollama:0.40.24`, `mediamtx:1.22.1`) + `api`/`worker-*` `MINIO_BUCKET_EVIDENCE`/`MINIO_BUCKET_PERSISTENT` 명시 *(MinIO 공식 저장소 2026-04-25 아카이브됨 — 보안 패치 `RELEASE.2025-10-15T17-29-55Z` 소스 빌드 또는 Garage/SeaweedFS 장기 전환 검토)*
- [x] `scripts/ops/preflight_check.py`에 `LLM_RO_DATABASE_URL` 플레이스홀더·계정 분리 검증 추가 + `frontend/vite.config.ts` `/readyz` 프록시 추가
- [x] GitHub Actions CI (`.github/workflows/ci.yml`) 등록 (`alembic upgrade/check/downgrade/upgrade`, `pytest`, `vitest`, `tsc`, `vite build`, `dataset unittest`, `bash -n`, `preflight_check`, `pip-audit`, `npm audit`)

### Phase B. 현장 PoC 서버 투입 (국내 PC + GPU + 실제 카메라) — 실행 절차: [`./external_execution_runbook.md`](./external_execution_runbook.md)
1. **데이터·모델 (최우선 병목):**
   - 국내 IP 승인 PC에서 `run_aihub_510_pipeline.sh run "<KEY1>,<KEY2>" "UA-02,UA-04,UC-18,UC-19,UC-20" 5000` 실행
   - `review_candidates_so22.jsonl` 수동 선별 + `Q40` 직접 촬영 `test` 평가셋 구축(`docs/q40_test_capture_guide.md`)
   - YOLOv8/ONNX export 후 `scripts/bench/benchmark_inference.py --runs 20`으로 실제 추론 지연·메모리·Ollama 응답시간 측정
   - `weights_sha256`, mAP50-95, 클래스별 Precision/Recall(특히 `fire_extinguisher`, `jerrycan` 오탐·미탐) 기준선 확정
2. **인프라·보안·백업:**
   - TLS 1.2/1.3 사내 CA 인증서 적용 + 443 리다이렉트 + `Strict-Transport-Security` 헤더 활성화
   - `.env.prod`에 무작위 시크릿 주입 후 `preflight_check.py --env-file .env.prod` 통과(`exit 0`)
   - `alembic upgrade head` 직후 `infra/postgres/post_migrate_hardening.sql` 실행 및 `POST /api/v1/system/bootstrap-admin` 1회 호출 후 `BOOTSTRAP_ADMIN_TOKEN` 제거
   - 일일 `pg_dump` 암호화 백업(오프사이트/별도 볼륨) + 사진 저장소 백업(버전 기록은 **켜지 않는다.** 켜면 기간이 지나 지운 사진이 남는다. [통합 명세 5.5절](team_spec_2026-12-22.md#55-보관-기간-b3)) + **월 1회 복구 리허설**
3. **업무·법무:**
   - `SAFETY_OFFICER`가 `docs/legal_reference_table.md` 최신 법령 조항·보존기간 최종 서명
   - 실제 구역 4점 바닥 Homography 보정(재투영 오차 `≤ 5cm` 권장) 및 오탐/미탐 임계치 현장 튜닝

### Phase C. 다사업장/상용 확장 시점 (트래픽·보안 요구 증가 시)
- **Redis Pub/Sub SSE 브로커 전환:** API 컨테이너 2개 이상 또는 `uvicorn --workers >= 2` 확장 시 필수
- **Refresh Token Rotation + Redis `jti` 로그아웃 블랙리스트:** 외부망 접근·보안 감사 요구 시 도입
- **PDF 한글 TTF 임베딩 (`reportlab` + Noto Sans KR) & Celery 실제 태스크 큐:** 동시 보고서·영상 재확인 부하 증가 시
- **Prometheus/Grafana + PostgreSQL RLS + 중앙 로그 수집:** 5개 사업장 / 카메라 50대 이상 시 도입

---

## 3. 지금 당장 피해야 할 것 (과설계 경고)
1. **초기 단계 Kubernetes / MSA 분리 / Kafka 도입:** 소규모 온프레미스 현장에서 MTTR(복구 시간)만 늘어납니다.
2. **모델 평가셋 없이 `test` 세트에 공개/합성 데이터 혼입:** 실제 현장 재현율 착시 발생 (`validate_splits.py` 게이트 필수 유지 — 파인튜닝·추가 학습 상세 기획: [`./fine_tuning_and_continual_learning_plan.md`](./fine_tuning_and_continual_learning_plan.md)).
3. **고정된 `docker-compose` 태그라도 외부 저장소 아카이브 가능:** MinIO 공식 저장소가 `2026-04-25` 아카이브되었으므로 운영 전환 시 `RELEASE.2025-10-15T17-29-55Z` 직접 빌드 또는 Garage/SeaweedFS 검토 권장.

---

## 4. 권장안 코드 반영 확인 감사 (`2026-12-20` Wave 3 반영 후 실측)

| 권장안 항목 | 코드 반영 판정 | 실측 근거 |
|---|---|---|
| `#1` Alembic + 3권한 분리 + `post_migrate_hardening` + `v_llm_*` | ✅ **완전 반영** | `backend/alembic/versions/{0001..0004}*.py`, `docker-compose.prod.yml` `migrator`, `infra/postgres/post_migrate_hardening.sql`, `backend/app/services/llm_query.py` |
| `#2` DB `pool_pre_ping`/풀 사이징/`pool_recycle` | ✅ **완전 반영** | `backend/app/core/database.py:25,27` |
| `#3` `/readyz` `SELECT 1` + `X-Request-ID` + 보안 헤더 + 예외 마스킹 + `CORS="*"` 차단 | ✅ **완전 반영** | `backend/app/main.py:61-85`, `backend/app/core/config.py:123` |
| `#4` 비루트 Dockerfile + `alembic/` + `HEALTHCHECK` + `--workers 1` + SPA `try_files` | ✅ **완전 반영** | `backend/Dockerfile:10-22`, `frontend/Dockerfile:17`, `edge/Dockerfile:6` |
| `#5` Nginx `limit_req`/`CSP`/`X-Frame-Options`/SSE 무버퍼링 + TLS 443 템플릿 | ✅ **코드/템플릿 완료** *(인증서 발급만 현장)* | `infra/nginx/nginx.conf` + `infra/nginx/nginx.tls.conf.example` (`TLSv1.2/1.3`, `HSTS`) |
| `#6` K8s / MSA / Kafka | ➖ **의도적 기각** | Docker Compose 단일 스택 유지 |
| `#7` Redis Pub/Sub SSE | ➖ **조건부 보류** | 현행 인메모리 SSE + `backend/Dockerfile` `--workers 1` 고정 (확장 시 전환) |
| `#8` JWT `jti` 블랙리스트 / Refresh Rotation | ✅ **완전 반영** | `0004_revoked_tokens`, `security.py`, `deps.py`, `/auth/logout`·`/auth/refresh` Rotation, `frontend/src/lib/api.ts`·`Layout.tsx` |
| `#9` `Argon2id` 교체 | ➖ **보류** | 현행 stdlib `scrypt` 유지 |
| `#10` Prometheus/Grafana/ELK 풀 스택 | ➖ **축소 유지** | `/readyz` + `DeviceHealth` + 구조화 로그 사용 |
| `#11` PostgreSQL RLS | ➖ **보류** | 앱 계층 `site_id` 필터 + `v_llm_*` 뷰 유지 |
| `#12` 일일 `pg_dump` + MinIO 백업 + 복구 리허설 CLI | ✅ **스크립트 완료** *(cron/실DB 등록만 현장)* | `scripts/ops/backup_restore.sh` (`backup`/`verify`/`restore`/`SHA256SUMS`/30일 정리) + `scripts/ops/README.md` |
| `#13` PDF 한글 TTF 임베딩 (`reportlab` + 폴백) | ✅ **코드 완료** *(운영 이미지 `reportlab`+폰트 주입 시 한글 렌더링)* | `backend/app/services/pdf_builder.py` (`find_korean_ttf` + `reportlab` + `%PDF-1.4` 폴백), `requirements.txt` 선택 의존성 안내 |
| `#14` 실모델·실데이터·파인튜닝 툴킷·`custom-datasets` 확장 | ✅ **코드/기획 완료** *(실데이터·GPU·NVR·법령 서명만 외부)* | `scripts/training/{train_yolo,eval_on_q40,export_onnx,build_retrain_pool}.py` + `configs/train/baseline_6class.yaml` + `custom-datasets` `asset_id`/`export`/`from-false-positives` API |
| `#15` 공급망 보안 (이미지 고정, `gitleaks`, `npm audit --critical`, `--check-compose`) | ✅ **완전 반영** | `docker-compose.yml` 6종 고정, `preflight_check.py --check-compose`, `.github/workflows/ci.yml` `gitleaks` + `npm audit --audit-level=critical` (`pip-audit` advisory) |
| `#16` Edge `RTSP` 캡처 루프 + 디스크 경고 + `systemd` 워치독 | ✅ **코드/유닛 완료** *(실 NVR URL·`opencv` 설치만 현장)* | `edge/edge_agent.py` `--stream` (`capture_rtsp_loop` fail-closed) + `edge/safety-cv-edge.service` (`WatchdogSec=60`) |
| *추가 보정* | ✅ **완전 반영** | `worker_entry.py` `bucket=asset.bucket`, `preflight_check.py` `LLM_RO_DATABASE_URL`, `frontend/vite.config.ts` `/readyz`, `docker-compose.yml` `MINIO_BUCKET_*` |
3. **`ALLOW_MOCK_FALLBACK=true` 상태로 운영 투입:** 카메라/가중치/LLM 장애를 정상처럼 덮어 현장 안전 사각지대를 만듭니다.
4. **백업 없는 `audit_logs` / `approval_snapshots` 운영:** append-only 권한(`REVOKE`)과 별개로 물리 디스크 장애 대비 백업이 없으면 감사 증빙이 유실됩니다.
