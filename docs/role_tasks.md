# 역할별로 구현할 명세

[통합 명세](team_spec_2026-12-22.md)의 29개 항목(A1~A15, B1~B10, C1~C4)을 [역할](roles.md)에 맞춰 나눴다. 항목마다 **주담당은 한 명**이다. 할 일은 담당자에게 배정한 이슈에도 있다([현황판](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/1)). 2026-12-23의 코드를 기준으로 적었다.

| 상태 | 뜻 |
|---|---|
| **됨** | 코드와 자동 시험이 있다. 담당은 고장 나면 고치고, 값이나 규칙을 바꿀 때 책임진다 |
| **확인 필요** | 코드는 있지만 실제 장비, 서비스, 사진으로 확인하지 못했다 |
| **구현 필요** | 코드를 새로 쓰거나 고쳐야 한다 |
| **나중** | 지금은 하지 않기로 했다 |

> cho와 cheol 작성자 모두 맡은 역할을 확인했다(2026-12-24, [이슈 53](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/53), [이슈 54](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/54)). 어렵다고 하면 이 문서와 역할 문서를 함께 고친다.

## 1. 먼저 할 일

**1/4(월) 마감, 1/5(화) 시연과 평가**에 맞춘다(2026-12-27). 날짜별 일정은 [현황판](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/1)에 있다.

| 순서 | 할 일 | 명세 | 담당 | 앞서 필요한 것 |
|---|---|---|---|---|
| 1 | 합성 평가 사진 만들기 (12/28까지). **됨**(2026-12-25) | A11 | giyeop | 없음 |
| 1 | RF-DETR 학습. AI-Hub 사진으로 하던 학습은 **10번째 에폭의 중간에서 멈췄다**(2026-12-27) | A10 | cheol, giyeop | [이어 가는 법](colab_training_guide.md#2-rf-detr은-어떻게-하나) |
| 2 | 평가 사진의 정답 확인 (12/30까지) | A11 | cho | 합성 평가 사진 |
| 3 | 평가 사진으로 모델 비교 (1/2까지) | A10 | giyeop | 정답표 |
| 4 | 평가 사진으로 걸침 기준 재기. **됨**(2026-12-25). 지금 기준을 그대로 둔다 | A3 | giyeop | 정답표 |
| 5 | 판정 모델과 신뢰도 정하기 (1/3까지) | A10 | giyeop, cho | 모델 비교 |
| 6 | 핸드폰을 카메라로 연결. **됨**(2026-12-26) | A14 | giyeop | 핸드폰의 RTSP 앱 |

1번 일들은 서로 기다리지 않고 동시에 시작할 수 있다.

학습은 모델별로 나눈다. RF-DETR은 cheol, Qwen은 giyeop이 맡는다. **2026-12-30에 RF-DETR만 쓰기로 해서** YOLO26s에 새 물건을 가르치는 일과 장소를 나눠 다시 학습하는 일은 하지 않는다.

합성 사진과 라벨은 세 사람이 모두 만든다. [기준](synthetic_data_guide.md)에 장소, 카메라, 배치의 최소 수가 있다. 학습용과 평가용의 물건을 서로 바꿔 맡는다([이슈 81](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/81), [82](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/82)). 평가용 말통과 소화기([이슈 83](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/83))는 만들지 않기로 했다. 합성 평가용은 직접 찍은 `test`에 섞지 않는다.

## 2. giyeop 작성자

서버, 화면, 배포, 데이터와 학습을 맡는다.

### 앞으로 할 것

| 명세 | 할 일 | 상태 | 끝난 기준 |
|---|---|---|---|
| **A11** 학습 자료 | 말통, 소화기 학습 사진 더하기. 합성 사진은 만들었다. **실제 말통 사진이 41장뿐이다**. RF-DETR에 가르쳤다 | 자료 필요 | 말통이 "점검 불가"가 아니라 개수로 나온다 |
| **A10** 판정 모델 | 평가 사진으로 YOLO26s, YOLOv8n, 기준 사진 비교 + RF-DETR을 구역 판정까지 비교한다. 신뢰도는 **평가 사진과 다른 사진**으로 맞춘다. YOLO 두 모델과 RF-DETR 실험 모델은 쟀다([이슈 44](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/44)) | **RF-DETR로 정함** (2026-12-30) | 같은 사진으로 잰 비교표가 있다 |
| **A14** 카메라 입력 | [핸드폰](phone_camera.md)을 카메라로 연결하고, 끊겼다가 다시 이어지는지 확인. 현장 NVR 대신이다(2026-12-25) | 됨 (2026-12-26) | 핸드폰 사진이 10초마다 들어오고, 앱을 껐다 켜도 이어진다 |
| **A7** 알림 채널 | 메신저로 한 번 보내 보기([순서](notify_test.md), `scripts/ops/check_notify.py`). 메일은 시험 서버로 확인했고, 회사 메일 서버는 도입할 때 연결한다 | 됨 (2026-12-26, 디스코드) | 메신저 방에 글자만 온다 |
| **B2** 얼굴 가리기 | 공개 사진으로 재고 고쳤다([결과](face_blur_check.md)). **현장 사진으로는 따로 재지 않고 통과로 정했다**(2026-12-24, giyeop 작성자) | 됨 | 사람이 있는 사진 여러 장에서 보이는 얼굴이 없다 |
| **B4** 볼 수 없음 | 핸드폰 카메라를 가리고 끄면서 10분, 90초에 알림이 오는지 봤다. 끊김은 97초, 가림은 10분 4초 뒤에 왔다([이슈 42](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/42)) | 됨 (2026-12-26) | 핸드폰 카메라에서 두 경우 모두 확인한 기록이 있다 |
| **A15** 변화 감지 | 3D 영상 16편에서 70%를 건너뛰고 놓친 변화가 없어 켰다. 중요 구역을 보는 카메라는 사진마다 모델을 돌린다([잰 결과](change_gate_and_zone_accuracy.md#3-게이트-측정)). 실제 카메라에서는 도입할 때 다시 본다 | 됨 | 실제 카메라 하루치에서 줄어든 탐지 횟수와 놓친 변화 수가 [문서](change_gate_and_zone_accuracy.md)에 있다 |

### 이미 된 것

| 명세 | 내용 | 주로 보는 곳 |
|---|---|---|
| A2 | 발점과 아랫변으로 위치 판정 | `backend/app/services/geometry.py` |
| A3 | 걸침은 "주의", 위반 건수에서 제외. 걸침 폭은 다시 쟀다 | `backend/app/services/geometry.py`, `backend/app/services/inspection_service.py` |
| B4 | 중요 구역을 볼 수 없으면 "확인 필요" | `backend/app/services/unseen.py` |
| B9 | "우선 확인"은 5분마다 계속, 나머지는 30분마다 3회까지. 3회 뒤 상급자, 그 뒤 30분마다. 확인 뒤 1시간 조치가 없으면 다시 알림 | `backend/app/services/reminders.py` |
| A5 | "사용 중"·"고장 수리 중" 미리 입력, 일괄 처리, 유효 시간 | `backend/app/api/events_approvals.py`, `frontend/src/pages/AlertPages.tsx` |
| A6 | 안전 알림 3단계 | `backend/app/services/alert_confirm.py`, `frontend/src/lib/labels.ts` |
| A9 | "주의"만 자동 종결, 정상 복귀 뒤 사유 입력 대기, 누가 처리했는지 표시 | `backend/app/services/inspection_service.py` |
| A12 | 엣지와 중앙 분리, React, PostgreSQL | `edge/`, `docker-compose*.yml` |
| A13 | 물체·구역 중요도 등록과 결재 | `backend/app/api/registration.py`, `frontend/src/pages/SectorPages.tsx` |
| B3 | 끝난 알림과 점검 기록 삭제 (3년, 유해화학물질 구역 5년) | `backend/app/services/record_retention.py` |
| B3 | 사진 30일, 보고서 인용 사진 1년, PDF 3년. 법령 원문은 cho가 확인했다 | `backend/app/services/inspection_service.py`, `backend/app/core/config.py` |
| B5 | 구역별·물건별 안전 거리, 더 큰 값 적용 | `backend/app/services/geometry.py` |
| B6 | 바닥 4점과 실제 길이로 cm 환산 | `backend/app/services/geometry.py`, `frontend/src/pages/ZoneEditors.tsx` |
| C2 | 전자결재, 본인 승인 금지 | `backend/app/services/approval_service.py` |
| B8 | 사진에서 물건을 누르면 윤곽을 찾고, 점을 끌어 고쳐 결재에 올린다 | `backend/app/services/adapters.py`, `frontend/src/components/PointPicker.tsx` |
| B10 | 이름을 정해 등록한 물건을 등록한 모습으로 찾는다 | `backend/app/services/registered_look.py`, `frontend/src/components/Looks.tsx` |
| C3 | 로그인, 역할별 권한, 교육 관리, 사업장 추가 | `backend/app/api/deps.py`, `backend/app/api/reports_admin.py` |

**B1(사람 진입)**은 확장안이라 만들지 않는다. 하기로 하면 giyeop이 맡는다.

## 3. cho 작성자

연속 관측 알림, 질문 조회, 보고서를 맡는다.

### 앞으로 할 것

| 명세 | 할 일 | 상태 | 끝난 기준 |
|---|---|---|---|
| **A11** 정답 확인 | 합성 평가 사진 30장을 골라 계산한 정답이 맞는지 본다. 사진은 올라왔다 | 확인 필요 | 다른 것이 있으면 고쳤다 |
| **A1·A4** 알림 횟수 | 현장 사진에서 1분, 2회, 30분이 너무 잦거나 늦지 않은지 본다 | 확인 필요 | 하루치 기록에서 헛알림 수를 세고 값을 유지할지 정한다 |
| **A3** 걸침 의견 | 걸친 물건의 57%를 이탈로 보는 지금 기준을 **그대로 두기로 했다**(2026-12-25, giyeop 작성자). 다르게 볼 것이 있으면 [이슈 6](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/6)에 적고 회의에 올린다 | 확인 필요 | 다른 의견이 있는지 이슈에 남아 있다 |

### 이미 된 것

| 명세 | 내용 | 주로 보는 곳 |
|---|---|---|
| A10 | 판정기를 바꿔 끼우는 틀, 기준 사진 비교 | `backend/app/services/zone_inspector.py` |
| B7 | 최소·최대·정해진 수량, 물건마다 따로 셈 | `backend/app/services/geometry.py`, `backend/app/services/zone_inspector.py` |
| C4 | 지정석의 다른 종류 물건 | `backend/app/services/zone_inspector.py` |
| A1, A4 | 연속 N회 뒤 알림. 중요 구역은 2회 | `backend/app/services/alert_confirm.py` |
| A8 | 일·주·월·년 보고서, 구역별 집계, 미결 표시. 공식본의 PDF와 결재 부분은 giyeop이 돕는다 | `backend/app/api/reports_admin.py`, `backend/app/services/pdf_builder.py` |
| A8 | 종결한 뒤 30일 안에 다시 생긴 알림을 "조치 뒤 재발"로 표시 | `backend/app/services/recurrence.py` |
| B3 | 사진 30일과 유해화학물질 기록 5년의 법령 원문 확인 (2026-12-24) | [법령 참고표](legal_reference_table.md) |
| C1 | 읽기 전용 조회, 자기 사업장만, 날짜로 거르기, 이름을 별칭으로 바꿔 전송. 현장 질문 99개를 실제 GPT로 쟀다([LLM 연결 5절](llm_connection.md#5-확인한-것)) | `backend/app/services/llm_query.py`, `backend/app/services/date_range.py`, `backend/app/services/adapters.py` |
| C1 | 용어 사전. 현장 용어 481개로 쟀다([LLM 연결 5절](llm_connection.md#5-확인한-것)) | `backend/app/services/glossary.py` |

## 4. cheol 작성자

RF-DETR 학습, 학습 사진과 라벨, 모델 채점을 맡는다.

### 앞으로 할 것

| 명세 | 할 일 | 상태 | 끝난 기준 |
|---|---|---|---|
| **A10** 학습 | RF-DETR을 학습한다. AI-Hub 사진으로 하던 학습은 giyeop이 하다가 멈췄다. 공개·합성 사진을 더 가르친 실험 모델은 있다 | 진행 중 | 학습 기록과 모델이 비공개 저장소에 있다 |
| **A11** 학습 자료 | 나무 틀을 얹은 상자의 합성 사진을 더한다([이슈 82](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/82)). 나무상자, 팔레트, 손수레, 자키의 합성 사진은 만들었다 | 자료 필요 | 나무상자가 "점검 불가"가 아니라 개수로 나온다 |
| **B7** 수량, **C4** 정품 | 개수와 다른 물건을 맞게 보는지 확인한다. 합성 평가 사진으로 쟀다([결과](change_gate_and_zone_accuracy.md)). 말통은 학습한 뒤에 잰다 | 확인 필요 | 놓침과 헛것 수가 문서에 있다 |

만들어 둔 판정기의 틀, 수량, 다른 물건 부분은 cho, 위치 판정, 걸침, 재알림과 볼 수 없음은 giyeop이 이어서 맡는다([역할 2절](roles.md#2-영역별-담당)).

## 5. 셋이 이어지는 곳

| 넘겨주는 것 | 누가 → 누구에게 | 약속한 형식 |
|---|---|---|
| 평가 사진 | giyeop → cho(정답 확인) → giyeop(비교) | [합성 사진 기준](synthetic_data_guide.md#구역-판정을-재는-사진)의 `q40.jsonl` |
| 학습한 모델 | YOLO26s giyeop, RF-DETR cheol → giyeop(비교) | 모델 파일은 비공개 저장소 [`A7-1-models`](https://github.com/Codyssey-three-channel/A7-1-models), 해시와 학습 개수는 `backend/app/model_cards.json` |
| 구역 판정 결과 | cho → giyeop | `backend/app/services/zone_inspector.py`의 `ZoneResult`. 바꿀 때는 먼저 알린다 |
| 알릴 이벤트 | cho → giyeop | `backend/app/services/alert_confirm.py`가 횟수를 채운 것만 이벤트가 된다 |

## 6. 명세에 없어서 먼저 정해야 하는 것

판정 모델과 신뢰도(3·23번)가 남았다([결정 목록 1절](open_questions_2026-12-22.md#1-남은-것)). giyeop과 cho가 함께 정하고 반영한다.

작업할 때의 브랜치, 커밋, 시험 규칙은 [컨벤션](conventions.md)을 따른다. 끝나면 이 문서의 상태를 고친다.
