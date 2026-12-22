# 세 저장소 차용 계획 (2026-12-22)

[통합 명세](team_spec_2026-12-22.md)를 구현할 때 어느 저장소에서 무엇을 어떻게 가져올지 적는다. 항목 번호(A1, B4 등)는 통합 명세의 것이다.

- **상태: 회의 전 임시안(AI 권장).** 최종 결정은 다음 팀 회의에서 한다. giyeop을 바탕으로 삼는 것도 팀이 정하지 않았다(Q1). cho와 cheol에서 옮긴 코드는 아직 없다.
- **확인한 범위:** 2026-12-22의 각 저장소 코드를 읽고 정했다(cho `108dc32`, cheol `dd4f949`). 옮겨서 돌려 본 것은 아니다.
- **먼저 할 일:** 세 저장소 모두 라이선스 파일이 없다. 코드를 옮기기 전에 작성자의 사용 동의를 남긴다.

## 1. 바탕: giyeop

엣지+중앙 구조, React, PostgreSQL, 결재, 권한이 확정 명세와 맞고, 나중에 붙이기 가장 어려운 부분이라 바탕으로 제안한다.

| 유지할 부분 | 위치 | 고칠 것 |
|---|---|---|
| 엣지 전송·재전송 | `edge/edge_agent.py` | 원본 24시간 임시 보관 추가 (5.8절) |
| 결재, 본인 승인 금지 | `backend/app/services/approval_service.py` | 결재 대상을 C2 범위에 맞추기 |
| cm 보정, 발점 | `backend/app/services/geometry.py` | 아랫변 걸침, 금지 구역 걸침 추가 (A2, A3). **구현함** |
| 물체 클릭 등록, 얼굴 블러 | `adapters.py`, `inspection_service.py` | 외부로 나갈 때 블러 기본 켜짐 (B2) |
| 조회 안전장치 | `backend/app/services/llm_query.py` | 유지. 사업장 제한이 이미 있다 |
| "사용 중" 만료 | `inspection_service.py`의 `expire_in_use_holds` | 일반 2시간 유지, 중요 구역 30분 추가 (A5) |
| 증거 사진 삭제 | `inspection_service.py`의 `run_retention_sweep` | 90일 → 30일, 고정된 사진 최대 1년 (B3) |

## 2. cho에서 가져올 것

| 가져올 부분 | 위치 (`backend/app/`) | 쓰는 곳 | 어떻게 |
|---|---|---|---|
| 연속 횟수 계산 | `judgment.py`의 `next_consecutive_count`, `is_confirmed` | A1, A4 | 규칙만 옮기고 구역별 N으로 바꾼다. 걸침도 세고, 볼 수 없음은 세지 않는다 |
| 외부 API 호출 | `text_to_sql.py`의 `llm_settings`, `llm_generate` | C1 | 호출 부분만 가져와 giyeop의 LLM 선택지로 추가. 구역 이름을 보내는 `_data_hint`는 별칭으로 바꾼다 |
| 일간 집계 | `routers/dashboard.py`의 `report` | A8 | giyeop 보고서에 "일" 추가. 날짜 경계는 한국 시간으로 한다 |
| 조치 후 개선·재발 | `services.py`의 `follow_up` | A8, A9 | 이벤트에 결과 칸을 추가 |
| YOLO26s 실행 | `detector_yolo.py` | A10 ① | 공통 판정기 틀에 넣을 후보로 감싼다 |
| 신뢰도 실험 | `samples/confidence_sweep.py` (저장소 루트) | A10 | 조정용으로 따로 찍은 사진으로 모델별 기준값을 다시 잰다 |

## 3. cheol에서 가져올 것

| 가져올 부분 | 위치 (`zonecheck/`) | 쓰는 곳 | 어떻게 |
|---|---|---|---|
| 판정기 틀 | `judge/base.py`의 `Inspector`, `judge/inspector.py` | A10 | 세 모델을 바꿔 끼우는 공통 틀로 쓴다. 결과에 발점, 아랫변, 물건 목록을 넣을 자리를 더한다 |
| 기준 사진 비교 | `judge/aligned.py`, `judge/floor.py`, `judge/params.py` | A10 ③ | 거의 그대로 옮기고 좌표를 맞춘다 |
| 종류·개수 판정 | `judge/detect.py` | B7, C4 | 규칙을 쓴다. 지금은 저장된 탐지 결과만 읽으므로 **RF-DETR을 실행하는 부품은 새로 만든다** |
| RF-DETR 학습 준비 | `tools/train/` (저장소 루트) | A11 | 학습 자료 변환에 쓴다 |
| 재알림, 볼 수 없음, 사진 없음 | `core/events.py`의 `EventTracker` | B4, B9 | 시간 규칙만 옮긴다. 자동 해소는 "주의"에만 적용한다 |
| 사진 저장 시점 | `service/evidence.py`, `service/runner.py` | 5.8절 | 열림, 알림, 닫힘 때 저장하는 방식을 쓴다 |
| 채점, 합성 장면 | `evalkit/` | A11 | 채점기로 세 모델을 비교한다. 합성 장면은 학습용이다 |
| 사진 재생기, 가상 시계 | `service/ingest.py`, `service/clock.py` | 시연, 시험 | 30분짜리 규칙을 빠르게 재생해 확인한다 |

## 4. 가져오지 않을 것

| 저장소 | 부분 | 이유 |
|---|---|---|
| cho | 첫 감지 잠정 알람 | A4 |
| cho | LLM이 SQL을 직접 만드는 방식 | giyeop의 제한된 조회 계획이 사업장 구분을 강제한다 (C1, C3) |
| cho, cheol | SQLite 중심 저장 | A12 |
| cheol | 모든 사건의 자동 해소 | A9 |
| cheol | 빌드 없는 화면 | A12 |
| giyeop | 첫 감지 즉시 알림 | A1, A4 |
| giyeop | 비상구 규칙의 사람 진입 | B1 |

## 5. 작업 순서

1. A1~A4 판정·알림 규칙: **임시값으로 구현함**. cho 코드를 옮기지 않고 새로 썼다
2. 공통 판정기 틀과 세 모델 연결
3. 재알림, 볼 수 없음, 원본 저장
4. 직접 찍은 사진으로 비교해 모델 선택
5. 수량·정품, 외부 API 조회, 일간 보고서

평가 사진 촬영은 1번과 동시에 시작한다. 4번이 여기에 걸려 있다.

모델을 고를 때는 라이선스도 본다. YOLO26s와 YOLOv8n(Ultralytics)은 AGPL, RF-DETR은 cheol 문서에 Apache-2.0으로 적혀 있다.
