# 세 저장소 차용 계획 (2026-12-22)

> **이전 기록이다.** 5절의 상태와 앞으로 할 일은 지금과 다르다. 지금 할 일은 [역할별로 구현할 명세](role_tasks.md)에 있다.

[통합 명세](team_spec_2026-12-22.md)를 구현할 때 어느 저장소에서 무엇을 어떻게 가져올지 적는다. 항목 번호(A1, B4 등)는 통합 명세의 것이다. 이 문서는 **계획**이고, 실제로 어디에서 무엇을 가져왔는지는 [코드 출처](code_origins.md)에 있다.

- **상태: 확정(2026-12-23).** giyeop을 바탕으로 삼는다(Q1). cho, cheol 작성자의 사용 동의는 2026-12-24에 받았다([기록](code_origins.md#8-사용-동의)). cho와 cheol에서 옮긴 코드는 없다.
- **확인한 범위:** 2026-12-22의 각 저장소 코드를 읽고 정했다(cho `108dc32`, cheol `dd4f949`). 옮겨서 돌려 본 것은 아니다.
- **옮길 때 할 일:** 세 저장소 모두 라이선스 파일이 없다. 코드를 옮기면 [코드 출처](code_origins.md)에 파일과 커밋을 적는다.

## 1. 바탕: giyeop

엣지+중앙 구조, React, PostgreSQL, 결재, 권한이 확정 명세와 맞고, 나중에 붙이기 가장 어려운 부분이라 바탕으로 제안한다.

| 유지할 부분 | 위치 | 고칠 것 |
|---|---|---|
| 엣지 전송·재전송 | `edge/edge_agent.py` | 원본 24시간 임시 보관 추가 (5.8절). **구현함** |
| 결재, 본인 승인 금지 | `backend/app/services/approval_service.py` | 결재 대상을 C2 범위에 맞춤 (반영함) |
| cm 보정, 발점 | `backend/app/services/geometry.py` | 아랫변 걸침, 금지 구역 걸침 추가 (A2, A3). **구현함** |
| 물체 클릭 등록, 얼굴 블러 | `adapters.py`, `inspection_service.py` | 외부로 나갈 때 블러 기본 켜짐 (B2, 반영함) |
| 조회 안전장치 | `backend/app/services/llm_query.py` | 유지. 사업장 제한이 이미 있다 |
| "사용 중" 만료 | `inspection_service.py`의 `expire_in_use_holds` | 일반 2시간 유지, 중요 구역 30분 추가 (A5). **구현함** |
| 증거 사진 삭제 | `inspection_service.py`의 `run_retention_sweep` | 90일 → 30일, 고정된 사진 최대 1년 (B3). **구현함** |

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

| # | 작업 | 상태 |
|---|---|---|
| 1 | A1~A4 판정·알림 규칙 | 구현함 |
| 2 | 공통 판정기 틀과 세 모델 연결 | 구현함. YOLOv8n과 YOLO26s는 공개 가중치로 실행했고, RF-DETR은 학습되지 않은 가중치로 연결만 확인했다. **우리 자료로 학습한 YOLO 두 모델을 연결했다**([학습 결과](training_results_2026-12-23.md)) |
| 3 | 재알림, 볼 수 없음, 원본 저장 | 구현함. 남은 차이는 [통합 명세 6절](team_spec_2026-12-22.md#6-현재-코드와-다른-곳) |
| 4 | 합성 평가 사진으로 비교해 모델 선택 | **사진을 기다린다.** 채점과 모델 비교 도구는 준비됐다([사용법](change_gate_and_zone_accuracy.md#5-다시-재기)) |
| 5 | 수량·정품, 외부 API 조회, 일간 보고서 | 구현함. 외부 API는 가짜 서버로만 시험했다 |

cho와 cheol의 코드를 옮기지 않고 규칙만 참고해 새로 썼다.

### 앞으로 할 일

| 순서 | 할 일 | 누가 | 앞서 필요한 것 |
|---|---|---|---|
| 1 | [남은 결정](open_questions_2026-12-22.md#1-남은-것) 확인 | 팀 | |
| 1 | 합성 평가 사진 만들기 (12/28까지) | giyeop 작성자 | [기준](synthetic_data_guide.md#구역-판정을-재는-사진) |
| 2 | 정답 확인 (12/30까지) | cho 작성자 | 찍은 사진 |
| 2 | **Kaggle에서 Roboflow·합성 사진으로 시험 학습** | giyeop 작성자 | Kaggle 계정, Roboflow 자료의 버전 번호. [안내](kaggle_training_guide.md) |
| 3 | AI-Hub 사진을 넣은 학습 | AI-Hub 승인 계정이 있는 사람 | RTX 3060 Ti PC. **Kaggle에는 올리지 않기로 했다** ([명령](kaggle_training_guide.md#7-ai-hub-사진은-우리-pc에서-학습한다)) |
| 4 | 모델 세 가지 비교와 선택 | 팀 | 평가 사진, 학습한 모델 |
| 5 | 현장 카메라 연결, 4점 보정, 알림 없이 병행 점검 | 현장 담당 | 고른 모델, 현장 접속 정보 |

모델을 고를 때는 라이선스도 본다. YOLO26s와 YOLOv8n(Ultralytics)은 AGPL-3.0, RF-DETR은 Nano~Large가 Apache-2.0이다(XL 이상은 별도 라이선스).
