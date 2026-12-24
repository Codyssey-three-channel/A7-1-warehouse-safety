# 2026-12-22 팀 싱크 · 멘토링 회의 준비 자료

> **먼저 읽을 것:** 아래 내용 가운데 보관 기간, 알림 조건, 외부 LLM 사용 등은 2026-12-22에 바뀌었다. 다른 곳은 [통합 명세](team_spec_2026-12-22.md)가 우선한다.

- **기준 브랜치:** `arena/e8cfbc49-a7-1-kim-giyeop` (`MVP v1.4`)
- **목적:** `Q1`(기준 저장소·CV 모델), 서버 사양(`Q41`), 실장비/배포, `Q40` 평가셋 및 15일 일정 내 우선순위 확정.

---

## 1. 베이스라인 구현 현황 (`A7-1-Kim_giyeop`)

| 항목 | 상태 | 비고 |
|---|---|---|
| 명세·상세 설계 (`docs/`) | 완료 (v1.4) | `Q1`~`Q42`, `00`~`08`, `test_plan_tdd.md`, `legal_reference_table.md`, `demo_runbook.md`, `production_readiness_recommendations.md`, `fine_tuning_and_continual_learning_plan.md` |
| Backend (FastAPI + SQLAlchemy 2.0 + Alembic) | 완료 | Demo / Production 완전 분리(`validate_runtime_safety()`), JWT `jti` 폐기·Refresh Rotation(`0004_revoked_tokens`), `F-15` 결재, 4점 Homography, PDF(`reportlab`+한글 TTF 우선/`%PDF-1.4` 폴백), `custom-datasets` `asset_id`/Export/FP `retrain_pool`, `POST /zones/validate-polygon`, `weights_sha256`/`outside_ratio`/Pillow `face_blur`, `/readyz` DB 프로브, Alembic `0001`~`0004` |
| Frontend (React 19 + Vite + TS + TW v4) | 완료 | `SCR-01`~`SCR-13`, Demo/Prod UI 자동 분기(`RuntimeProvider`), `/auth/refresh` 자동 재시도, RBAC 네비 필터, PDF 다운로드 버튼, `tsc` & 빌드 통과 |
| Infra / Hardening | 완료 (Phase A 핵심) | 비루트 Dockerfile(`backend`/`edge`), `frontend` SPA `try_files`, `docker-compose.prod.yml` `migrator`, `post_migrate_hardening.sql`, Nginx `limit_req`/`CSP`/`X-Request-ID` |
| Edge (`edge/edge_agent.py`) | 완료 | SQLite `edge_outbox` `2GB/10,000건` 우선순위 FIFO, 지수 백오프, 라이브 flush 검증 |
| TDD 자동 테스트 | 통과 (**112/112**) | Backend `85/85` (`pytest`), Frontend `13/13` (`vitest`), Dataset `10/10` + Training `4/4` (`unittest`) |
| Roboflow 4종 라이선스·버전 | 확인 완료 (2026-12-20) | 모두 CC BY 4.0 확인 (`projet-3a` v3, `jerrycans` v2; `z5atr`/`cart`는 UI export 버전 확인) |
| AI-Hub `510` (522.61 GB) 파이프라인 | 대기 (국내 IP·승인 필요) | `manifest.json` v1.2 (`UA-02/04`·`UC-18/19/20`·`UC-18` 빈 라벨 보존·`SO-22` 수동 선별 jsonl) & `run_aihub_510_pipeline.sh` 플래그 수정 완료 |

## 2. 팀 의사결정 안건 체크리스트 (`Q1` · §5)

1. **기준 저장소 선정 (`Q1`):** `A7-1-Kim_giyeop` (YOLOv8n PyTorch `conf 0.40` + Demo/Prod 분리 + F-15 결재 + Alembic `0004` + 운영 하드닝 + 학습 툴킷 + TDD 112건) vs 타 팀원 베이스라인 비교 → 어댑터 구조로 `YOLO26s ONNX` 교체 가능.
2. **명세·구현 충돌 해소 완료 (2026-12-20 확정):**
   - `UC-04`(소화기 부재): 소방설비 우선 구역(`is_priority_safety=True`)은 **`PRIORITY` (`우선 확인`)** 유지(일반 필수품은 `NEEDS_REVIEW`), `mvp_spec_v1.md:370` 및 `T-INSP-05` 동기화 완료
   - `llm_ro` 조회 경로: **`v_llm_*` 최소 노출 뷰** 통일 완료 (`0003_llm_views` + `post_migrate_hardening.sql` + `llm_query.py`)
   - Phase A 완료: `docker-compose.yml` 이미지 태그 고정(`minio`/`ollama`/`mediamtx`) + MinIO 버킷 명시, `preflight_check.py` `LLM_RO_DATABASE_URL` 검증, `vite.config.ts` `/readyz` 프록시, `.github/workflows/ci.yml` 등록
3. **현장 전용 서버 조달 (`Q41`):**
   - Tier 1 (`32GB RAM + RTX 3060 12GB / 4060 8GB+`): `gemma3:4b` Q4_K_M + 전체 스택 안정 구동 (권장).
   - Tier 2 (`16GB RAM` CPU): `YOLOv8n` ONNX + `MobileSAM` lazy unload `60s` + `gemma3:1b` 또는 LLM OFF.
   - Tier 3 (`8GB RAM` 사무 PC): 브라우저 클라이언트 전용.
3. **실장비 NVR & 배포 인프라:** 제조사 API / 읽기 전용 계정 / NTP 동기화(`clock_skew_warn_sec=30`) / 도메인·HTTPS SSL / 백업 정책 확정.
4. **`Q40` 평가셋 구축 & 파인튜닝/추가 학습 일정:** `docs/q40_test_capture_guide.md` 및 `docs/fine_tuning_and_continual_learning_plan.md` 기준 촬영 장소·GPU 위치·승격 게이트·배치 재학습 주기 확정.
5. **법정 `cm` 기준표 검토:** `docs/legal_reference_table.md` 안전 담당자/멘토 최종 확인.
6. **평가 마감일 & 실사용자 피드백 방식:** 현장 경험자 시연 피드백 / 재신청 규정 확인.

## 3. 회의 라이브 시연 순서 (5분 요약)

1. `DEMO` 모드 로그인(`LoginPage`) → 시연 버튼으로 `UC-01`, `UC-03-CLEAR`(`POST_ACTION_PENDING`), `UC-06`(`BOUNDARY` 위반 제외), `UC-08`(`INSPECTION_UNAVAILABLE`) 시연.
2. `SCR-11` 전자결재함(`assignee@local` `4-eyes` 차단 → `safety@local` 검토 → `manager@local` 승인 → SHA-256 스냅샷).
3. `SCR-10` 로컬 LLM 자연어 조회(`egress: 0 bytes`) & 설정 초안 → 결재 상신.
4. `APP_MODE=production` 기동 시 `/api/v1/demo/*` `404` + UI 데모 요소 완전 제거 시연(`scripts/ops/preflight_check.py`).
