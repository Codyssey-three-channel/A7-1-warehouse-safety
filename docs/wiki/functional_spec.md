# 기능 명세

이 페이지는 [통합 명세](../team_spec_2026-12-22.md)를 지금 코드에 맞춰 풀어 쓴 것이다. 둘이 다르면 통합 명세를 따른다.

| 상태 | 뜻 |
|---|---|
| 됨 | 코드와 자동 시험이 있다 |
| 확인 필요 | 코드와 자동 시험은 있지만 실제 장비, 서비스, 사진으로 확인하지 못했다 |
| 구현 남음 | 설계에 있는 것 중 아직 만들지 않은 것이 있다 |

| 번호 | 기능 | 담당 | 상태 | 이슈 |
|---|---|---|---|---|
| F-01 | 구역과 섹터 관리 | giyeop | 됨 | [이슈 2](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/2) |
| F-02 | 카메라와 사진 입력 | giyeop | 됨 | [이슈 3](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/3) |
| F-03 | 구역 규칙과 바닥 거리 보정 | giyeop | 됨 | [이슈 4](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/4) |
| F-04 | 물체 등록과 윤곽 찾기 | giyeop | 됨 | [이슈 5](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/5) |
| F-05 | 물건 찾기와 구역 판정 | cho, giyeop | 확인 필요 | [이슈 6](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/6) |
| F-06 | 애매한 사진을 원본으로 다시 보기 | giyeop | 됨 | [이슈 7](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/7) |
| F-07 | 알림의 상태와 종결 | giyeop | 됨 | [이슈 8](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/8) |
| F-08 | 이탈, 사용 중, 수량 | giyeop | 확인 필요 | [이슈 9](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/9) |
| F-09 | 안전 알림, 재알림, 상급자 알림 | giyeop | 됨 | [이슈 10](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/10) |
| F-10 | 보고서 | cho | 됨 | [이슈 11](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/11) |
| F-11 | 교육과 개선 기록 | giyeop | 됨 | [이슈 12](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/12) |
| F-12 | 질문 조회와 용어 사전 | cho | 됨 | [이슈 13](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/13) |
| F-13 | 학습용 사진 모으기 | giyeop | 됨 | [이슈 14](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/14) |
| F-14 | 로그인, 권한, 기록 보관 | giyeop | 됨 | [이슈 15](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/15) |
| F-15 | 전자결재 | giyeop | 됨 | [이슈 16](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/16) |
| F-16 | 등록한 모습으로 물건 찾기 | giyeop | 됨 | [이슈 89](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/89) |
| F-17 | 영상 파일로 점검하기 | giyeop | 됨 | [이슈 93](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/93) |

## F-01 구역과 섹터 관리

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **통합 명세:** 1절 3번, A13, C3

사업장 → 건물 → 라인 → 구역의 순서로 등록하고, 구역마다 담당자와 운영 시간을 정한다.

**규칙**

- 바닥 선을 자동으로 찾지 않는다. 사용자가 사진 위에 점 4개를 찍어 구역을 정한다
- 등록과 변경은 결재가 끝나야 반영된다. 그 전까지는 이전 값으로 점검한다
- 다른 사업장의 자료는 보이지 않는다
- 담당자는 주 담당자, 부 담당자, 참조로 나눈다. 메일은 주 담당자에게 간다

**끝난 기준**

- [x] 다른 사업장의 구역을 열면 거부된다
- [x] 결재를 기다리는 변경은 점검에 쓰이지 않는다

**구현한 곳:** [`registration.py`](../../backend/app/api/registration.py), [`auth_hierarchy.py`](../../backend/app/api/auth_hierarchy.py), [`ZoneEditors.tsx`](../../frontend/src/pages/ZoneEditors.tsx), [`SectorPages.tsx`](../../frontend/src/pages/SectorPages.tsx)

**시험:** [`test_gap_plan.py`](../../backend/tests/test_gap_plan.py), [`registration.test.tsx`](../../frontend/src/__tests__/registration.test.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `auth_hierarchy.py 190~243행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/api/auth_hierarchy.py#L190-L243) | 사업장, 건물, 구역 조회와 사업장 구분 | 이어받아 고쳤다 |
| 새로 만듦 | 처음 등록하는 API와 화면(`registration.py`, `ZoneEditors.tsx`) | |

**가져오지는 않았지만 비슷한 일을 하는 곳:** [A7-1-cho: `ZoneSetup.jsx`](https://github.com/Codyssey-three-channel/A7-1-cho/blob/108dc327bb5a2182c2c91a900fe5dd17833394a1/frontend/src/pages/ZoneSetup.jsx)

## F-02 카메라와 사진 입력

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있고 핸드폰 카메라로 확인했다. 실제 NVR은 도입할 때 본다) · **통합 명세:** A12, A14, A15, B4

카메라를 등록하고 30초마다 사진을 받는다. 끊기면 '점검 불가'로 남긴다.

**규칙**

- 기본은 30초에 1번이고 구역별로 바꿀 수 있다. '실시간 감지'라고 하지 않는다
- 현장 장비가 끊기면 사진을 모아 두었다가 다시 이어지면 보낸다. 같은 사진은 한 번만 저장한다
- 카메라 주소와 비밀번호는 DB와 Git에 적지 않는다. 환경 변수의 이름만 적는다
- 받지 못한 사진을 정상으로 세지 않는다
- 카메라가 움직여 화면이 기준 사진과 어긋난 상태가 10분 이어지면 관리자에게 한 번 알린다

**끝난 기준**

- [x] 모의 카메라를 끊으면 '점검 불가'가 남고 다시 이어지면 중복 없이 들어온다
- [x] 카메라를 옮기거나 돌린 사진은 알아채고, 사람이 지나가거나 어두워진 것은 움직임으로 보지 않는다
- [x] **핸드폰 카메라**의 사진이 정한 간격마다 들어온다(2026-12-26, [이슈 34](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/34)). 실제 NVR은 현장에 도입할 때 본다

**남은 것**

- 실제 카메라 하루치에서 모델을 건너뛴 비율은 현장에 설치할 때 `GET /api/v1/inspections/detection-reuse`로 본다. 지금은 3D 영상으로만 쟀다 ([이슈 92](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/92))

**구현한 곳:** [`edge_agent.py`](../../edge/edge_agent.py), [`events_approvals.py`](../../backend/app/api/events_approvals.py), [`camera_moved.py`](../../backend/app/services/camera_moved.py), [`virtual_nvr.py`](../../scripts/demo/virtual_nvr.py)

**시험:** [`test_video_and_camera_moved.py`](../../backend/tests/test_video_and_camera_moved.py), [`test_edge_agent.py`](../../backend/tests/test_edge_agent.py), [`test_virtual_nvr.py`](../../scripts/demo/test_virtual_nvr.py)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `edge_agent.py 40~317행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/edge/edge_agent.py#L40-L317) | 보내지 못한 사진을 모아 두는 상자와 RTSP 수집 | 원본을 24시간 보관하고 중앙이 정한 주기를 따른다 |
| [A7-1-Kim_giyeop: `events_approvals.py 76~157행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/api/events_approvals.py#L76-L157) | 사진 받기와 직접 올리기 | 이어받아 고쳤다 |
| 새로 만듦 | 사진과 영상을 RTSP로 트는 가상 NVR(`scripts/demo/virtual_nvr.py`) | |

## F-03 구역 규칙과 바닥 거리 보정

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **통합 명세:** B5, B6, 5.2절

바닥의 네 점과 실제 길이를 넣어 화면의 점을 cm로 바꾸고, 구역마다 안전 거리와 알림 시간을 정한다.

**규칙**

- 바닥 4점은 '바닥 거리 보정', 구역의 4점은 '구역 점 4개'라고 부른다
- 안전 거리는 구역과 물건별로 따로 두고, 겹치면 더 큰 값을 쓴다
- 안전 거리는 사진 위에 선을 그려서 정하거나 cm로 적는다. 그리려면 바닥 거리 보정이 있어야 한다
- 선이 서로 꼬인 구역은 저장하지 않는다
- 보정하지 않은 카메라는 경고를 보인다

**끝난 기준**

- [x] 네 꼭짓점을 바꾼 결과의 오차가 0.5cm보다 작다
- [x] 꼬인 다각형은 거부한다
- [x] 사진에 그린 안전 거리 선과 cm 값이 1cm 안에서 맞는다

**구현한 곳:** [`geometry.py`](../../backend/app/services/geometry.py), [`SectorPages.tsx`](../../frontend/src/pages/SectorPages.tsx), [`ZoneEditors.tsx`](../../frontend/src/pages/ZoneEditors.tsx), [`SafetyLine.tsx`](../../frontend/src/components/SafetyLine.tsx), [`floor.ts`](../../frontend/src/lib/floor.ts)

**시험:** [`test_geometry.py`](../../backend/tests/test_geometry.py), [`safety_line_and_video.test.tsx`](../../frontend/src/__tests__/safety_line_and_video.test.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `geometry.py 16~86행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/services/geometry.py#L16-L86) | 화면 좌표를 cm로 바꾸기, 다각형 검사 | 물건별 안전 거리를 더했다 |

**가져오지는 않았지만 비슷한 일을 하는 곳:** [A7-1-cho: `judgment.py 92~118행`](https://github.com/Codyssey-three-channel/A7-1-cho/blob/108dc327bb5a2182c2c91a900fe5dd17833394a1/backend/app/judgment.py#L92-L118)

## F-04 물체 등록과 윤곽 찾기

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **통합 명세:** A13, B7, B8

사진에서 물건을 누르면 모델이 윤곽을 찾고, 사람이 점을 끌어 고친 뒤 결재에 올린다.

**규칙**

- 모델이 찾은 윤곽을 그대로 저장하지 않는다. 사람이 확인한다
- 이름, 중요도, 최소·최대 수량, 위험물 여부, 물건별 안전 거리를 넣는다
- 물체와 구역의 중요도가 다르면 높은 쪽을 쓴다
- 메모만 고치는 것은 결재 없이 바로 저장한다

**끝난 기준**

- [x] 윤곽을 찾지 못해도 직접 입력으로 등록할 수 있다
- [x] 결재 전에는 운영 값이 바뀌지 않는다

**구현한 곳:** [`adapters.py`](../../backend/app/services/adapters.py), [`PointPicker.tsx`](../../frontend/src/components/PointPicker.tsx), [`SectorPages.tsx`](../../frontend/src/pages/SectorPages.tsx)

**시험:** [`test_remaining_features.py`](../../backend/tests/test_remaining_features.py), [`registration.test.tsx`](../../frontend/src/__tests__/registration.test.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `adapters.py 331~406행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/services/adapters.py#L331-L406) | 윤곽 찾기 모델을 바꿔 끼우는 틀 | MobileSAM을 실제로 연결하고 점을 끌어 고친다 |
| [A7-1-Kim_giyeop: `auth_hierarchy.py 389~463행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/api/auth_hierarchy.py#L389-L463) | 물체 등록과 윤곽 미리보기 API | 이어받아 고쳤다 |

## F-05 물건 찾기와 구역 판정

**담당:** cho 작성자. 위치 판정과 걸침(A2, A3)은 giyeop 작성자 · **상태:** 확인 필요 (코드와 자동 시험은 있지만 실제 장비, 서비스, 사진으로 확인하지 못했다) · **통합 명세:** A2, A3, A10, A15, C4

사진 한 장에서 물건을 한 번만 찾고, 그 카메라의 모든 구역에 대해 정상, 걸침, 이탈, 없음, 볼 수 없음을 판정한다.

**규칙**

- 사진이 달라졌을 때만 모델을 돌린다. 중요 구역을 보는 카메라는 사진마다 돌린다
- 안팎은 **발점**(네모 아랫변의 가운데)으로, 걸침은 **아랫변 전체**로 본다
- 일반 구역의 걸침은 아랫변이 선을 10cm 이상 넘은 때다. 중요 구역은 0cm다
- 모델이 배우지 않은 물건은 '없음'이 아니라 '점검 불가'다
- 판정 모델은 바꿔 끼울 수 있게 둔다. 지금은 YOLO26s 67번째 에폭, 신뢰도 0.25를 **임시로** 쓴다
- 지정석에 다른 종류의 물건이 있는지 본다

**끝난 기준**

- [x] 한 사진에 구역이 여러 개여도 물건 찾기는 1번만 한다
- [x] **합성 평가 사진**으로 잰 표가 있다 ([결과](../change_gate_and_zone_accuracy.md)). 현장 성능은 나중에 직접 찍은 사진으로 잰다

**남은 것**

- 모델과 신뢰도는 다섯 물건을 다시 학습한 모델을 평가 사진으로 재고 정한다 ([이슈 44](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/44)). 걸침 기준은 그대로 둔다

**구현한 곳:** [`zone_inspector.py`](../../backend/app/services/zone_inspector.py), [`geometry.py`](../../backend/app/services/geometry.py), [`adapters.py`](../../backend/app/services/adapters.py), [`model_cards.json`](../../backend/app/model_cards.json)

**시험:** [`test_zone_inspector.py`](../../backend/tests/test_zone_inspector.py), [`test_geometry.py`](../../backend/tests/test_geometry.py)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [a7-1-cheol: `base.py 74~79행`](https://github.com/Codyssey-three-channel/a7-1-cheol/blob/dd4f94984e19050f06909c2c58d987a5357236e1/zonecheck/judge/base.py#L74-L79) | 판정 방식을 통째로 바꿔 끼우는 틀(`Inspector`) | 물건 목록과 바닥 위치도 함께 돌려준다 |
| [a7-1-cheol: `floor.py 353~413행`](https://github.com/Codyssey-three-channel/a7-1-cheol/blob/dd4f94984e19050f06909c2c58d987a5357236e1/zonecheck/judge/floor.py#L353-L413) | 빈 바닥 기준 사진과 비교해 판정하기 | 탐지 모델에 더해서 쓴다 |
| [a7-1-cheol: `detect.py 120~162행`](https://github.com/Codyssey-three-channel/a7-1-cheol/blob/dd4f94984e19050f06909c2c58d987a5357236e1/zonecheck/judge/detect.py#L120-L162) | 다른 물건과 수량 다름을 가리기 | 물건마다 따로 센다 |
| [A7-1-cho: `detector_yolo.py 88~124행`](https://github.com/Codyssey-three-channel/A7-1-cho/blob/108dc327bb5a2182c2c91a900fe5dd17833394a1/backend/app/detector_yolo.py#L88-L124) | YOLO26s를 후보로 쓰기 | ONNX 대신 우리가 학습한 `.pt`를 쓴다 |
| [A7-1-Kim_giyeop: `geometry.py 158~217행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/services/geometry.py#L158-L217) | 발점 뽑기와 구역 안팎 판정 | 걸침을 아랫변 전체로 보게 바꿨다 |

**가져오지는 않았지만 비슷한 일을 하는 곳:** [A7-1-cho: `judgment.py 55~59행`](https://github.com/Codyssey-three-channel/A7-1-cho/blob/108dc327bb5a2182c2c91a900fe5dd17833394a1/backend/app/judgment.py#L55-L59)

## F-06 애매한 사진을 원본으로 다시 보기

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **통합 명세:** 1절 5번, 5.8절

작은 사진으로 애매하면 원본으로 한 번 더 본다. 그래도 모르면 '확인 필요'로 남긴다.

**규칙**

- 다시 보기에 실패해도 정상으로 바꾸지 않는다
- 원본은 처음 감지, 알림, 정상 복귀 때의 것만 남긴다
- 중앙은 모든 사진을 60분, 현장 장비는 원본을 24시간 둔다

**끝난 기준**

- [x] 다시 보기가 실패한 알림이 사라지지 않고 '확인 불가'로 남는다

**구현한 곳:** [`inspection_service.py`](../../backend/app/services/inspection_service.py), [`worker_entry.py`](../../backend/app/workers/worker_entry.py)

**시험:** [`test_inspection_events.py`](../../backend/tests/test_inspection_events.py)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `inspection_service.py 184~458행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/services/inspection_service.py#L184-L458) | 관측을 셋으로 나누고 다시 보기를 거는 흐름 | 연속 관측과 원본 보관 규칙을 더했다 |
| [A7-1-Kim_giyeop: `events_approvals.py 473~506행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/api/events_approvals.py#L473-L506) | 사람이 다시 보기를 누르는 API | 이어받아 고쳤다 |

## F-07 알림의 상태와 종결

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **통합 명세:** A9

알림이 열리고, 확인하고, 조치하고, 끝나는 과정을 모두 기록한다.

**규칙**

- '주의'만 정상으로 돌아오면 자동으로 끝난다. 나머지는 사람이 사유를 적는다
- 물건이 먼저 정상으로 돌아오면 '정상 복귀, 사유 입력 대기'로 두고 재알림을 멈춘다
- 같은 구역의 같은 문제는 새로 만들지 않고 횟수를 더한다
- 누가 언제 확인하고 끝냈는지 보인다
- 오탐 확정과 '우선 확인'의 종결은 결재가 필요하다

**끝난 기준**

- [x] 끝나지 않은 알림이 '당일 종결' 탭에 섞이지 않는다

**구현한 곳:** [`inspection_service.py`](../../backend/app/services/inspection_service.py), [`events_approvals.py`](../../backend/app/api/events_approvals.py)

**시험:** [`test_alert_lifecycle.py`](../../backend/tests/test_alert_lifecycle.py), [`test_inspection_events.py`](../../backend/tests/test_inspection_events.py)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `inspection_service.py 482~625행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/services/inspection_service.py#L482-L625) | 알림을 열거나 합치고 정상 복귀를 처리하기 | 이어받아 고쳤다 |
| [A7-1-Kim_giyeop: `events_approvals.py 330~471행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/api/events_approvals.py#L330-L471) | 확인, 사유, 조치, 종결 API | 이어받아 고쳤다 |

**가져오지는 않았지만 비슷한 일을 하는 곳:** [a7-1-cheol: `events.py 281~308행`](https://github.com/Codyssey-three-channel/a7-1-cheol/blob/dd4f94984e19050f06909c2c58d987a5357236e1/zonecheck/core/events.py#L281-L308)

## F-08 이탈, 사용 중, 수량

**담당:** giyeop 작성자 · **상태:** 확인 필요 (코드와 자동 시험은 있지만 실제 장비, 서비스, 사진으로 확인하지 못했다) · **통합 명세:** A5, B7, 5.1절, 5.3절

물건이 잠깐 나간 것인지 오래 비운 것인지 가리고, 개수를 센다.

**규칙**

- 일반 지정석이 비면 수량을 정하지 않았어도 30분 뒤에 알린다. 통로 같은 곳은 1분이다
- '사용 중'은 일반 구역 2시간, 중요 구역과 '우선 확인' 알림은 30분까지다. 중요 구역과 중요한 물건이 있는 구역은 미리 입력할 수 없다
- '고장 수리 중'은 한 번에 7일까지다. 중요 구역은 대신 둔 물건을 적고 결재를 받는다
- 일부 부족과 너무 많음은 '주의', 위험물이면 '확인 필요', 0개는 '우선 확인'이다

**끝난 기준**

- [x] 3개 → 2개 → 0개 → 3개로 바뀔 때 단계가 맞게 바뀐다
- [ ] **실제 사진**에서 개수를 맞게 센다

**남은 것**

- 실제 사진의 개수 확인은 [할 일] B7·C4 이슈에서 한다

**구현한 곳:** [`geometry.py`](../../backend/app/services/geometry.py), [`inspection_service.py`](../../backend/app/services/inspection_service.py), [`auth_hierarchy.py`](../../backend/app/api/auth_hierarchy.py)

**시험:** [`test_geometry.py`](../../backend/tests/test_geometry.py), [`test_team_decisions.py`](../../backend/tests/test_team_decisions.py)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `geometry.py 199~216행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/services/geometry.py#L199-L216) | 개수로 판정하기 | 최댓값과 위험물 규칙을 더했다 |
| [A7-1-Kim_giyeop: `inspection_service.py 715~757행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/services/inspection_service.py#L715-L757) | '사용 중'의 기한이 끝나면 다시 알리기 | 이어받아 고쳤다 |
| [a7-1-cheol: `detect.py 135~162행`](https://github.com/Codyssey-three-channel/a7-1-cheol/blob/dd4f94984e19050f06909c2c58d987a5357236e1/zonecheck/judge/detect.py#L135-L162) | 수량 다름을 따로 보기 | 생각만 참고했다 |

## F-09 안전 알림, 재알림, 상급자 알림

**담당:** giyeop 작성자 · **상태:** 됨 (실제 디스코드로 시험 글을 받았다) · **통합 명세:** A1, A4, A6, A7, B4, B9

주의, 확인 필요, 우선 확인의 세 단계로 알리고, 처리되지 않으면 다시 알린다.

**규칙**

- 한 장만 보고 알리지 않는다. 중요 구역은 2번, 일반 구역은 1분(30초 주기면 3번) 이어져야 알린다
- '우선 확인'은 확인할 때까지 5분마다, 나머지는 30분마다 3번까지 다시 알린다
- '우선 확인'을 3번 다시 알려도 그대로면 상급자에게 알리고, 그 뒤 30분마다 다시 알린다
- 확인만 하고 1시간 동안 조치가 없으면 다시 연다
- 중요 구역이 10분 가려지거나 90초 끊기면 '확인 필요'로 알린다. 가려짐과 끊김은 다른 알림이다
- 렌즈가 일부만 가려져 화면이 거의 보이지 않아도 볼 수 없음으로 본다
- 메신저와 메일은 글자만 보낸다
- 구역 담당자는 맡은 구역의 알림만 처리한다. 담당자가 없는 구역은 모든 구역 담당자가 처리한다

**끝난 기준**

- [x] 정한 횟수를 채우기 전에는 알림이 없다
- [x] **메신저**로 받는다. 디스코드로 시험 글을 받았다(2026-12-26). 메일은 시험 서버로 확인했고, 회사 메일은 도입할 때 연결한다

**남은 것**

- 알림 횟수가 맞는지는 [이슈 39](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/39)에서 본다

**구현한 곳:** [`alert_confirm.py`](../../backend/app/services/alert_confirm.py), [`reminders.py`](../../backend/app/services/reminders.py), [`unseen.py`](../../backend/app/services/unseen.py), [`adapters.py`](../../backend/app/services/adapters.py)

**시험:** [`test_alert_confirm.py`](../../backend/tests/test_alert_confirm.py), [`test_team_decisions.py`](../../backend/tests/test_team_decisions.py), [`test_zone_permission.py`](../../backend/tests/test_zone_permission.py)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-cho: `judgment.py 197~222행`](https://github.com/Codyssey-three-channel/A7-1-cho/blob/108dc327bb5a2182c2c91a900fe5dd17833394a1/backend/app/judgment.py#L197-L222) | 이어서 본 횟수를 세고, 채우면 확정하기 | 횟수가 구역마다 다르고 걸침과 이탈을 따로 센다 |
| [a7-1-cheol: `events.py 309~321행`](https://github.com/Codyssey-three-channel/a7-1-cheol/blob/dd4f94984e19050f06909c2c58d987a5357236e1/zonecheck/core/events.py#L309-L321) | 조건을 채운 때 처음 알리기(`_maybe_notify`) | 재알림과 상급자 알림의 간격을 회의 값으로 정했다 |
| [a7-1-cheol: `events.py 341~359행`](https://github.com/Codyssey-three-channel/a7-1-cheol/blob/dd4f94984e19050f06909c2c58d987a5357236e1/zonecheck/core/events.py#L341-L359) | 중요 구역만 '볼 수 없음'을 알리기(`_on_unseen`) | 10분, 90초로 정했다 |
| [A7-1-Kim_giyeop: `inspection_service.py 135~182행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/services/inspection_service.py#L135-L182) | 운영 시간 확인과 채널별 발송 | 이어받아 고쳤다 |
| [A7-1-Kim_giyeop: `adapters.py 407~456행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/services/adapters.py#L407-L456) | Slack과 메일 보내기 | 이어받아 고쳤다 |

## F-10 보고서

**담당:** cho 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **통합 명세:** A8, B2

일, 주, 월, 년 단위로 점검과 조치를 모으고 공식본은 결재를 거쳐 PDF로 남긴다.

**규칙**

- 걸침은 위반으로 세지 않고 따로 적는다
- 정상률은 점검 불가, 걸침, 미리 입력한 사용 중·수리 중을 빼고 계산한다
- 끝나지 않은 알림은 재알림 횟수와 함께 남긴다
- 사진은 공식 PDF에만, 얼굴을 가린 사본으로 넣는다. 최대 6장이다
- 자동으로 못 가린 얼굴은 보고서를 올리는 사람이 **얼굴 위를 끌어 네모를 그려** 직접 가린다. 한 장에 20곳까지다. 원본 사진은 바꾸지 않는다
- "얼굴이 보이지 않는 것을 확인했습니다"에 체크해야 결재에 올릴 수 있다. 새로 가리면 체크가 풀려 다시 확인한다
- 결재하는 사람도 PDF에 들어갈 사진을 보고, 얼굴이 보이면 반려한다
- 매일 아침 8시에 미처리 목록을 현장 관리자에게 메일로 보낸다

**끝난 기준**

- [x] 화면, CSV, 공식본의 숫자가 같다
- [x] 실제 사진 400장으로 얼굴이 가려지는 비율을 쟀다 ([94.6%](../face_blur_check.md))
- [x] 공개 사진과 합성 영상이 들어간 PDF에서 얼굴이 가려진다. 현장 사진은 따로 재지 않고 통과로 정했다(2026-12-24)
- [x] 직접 그린 네모가 PDF에 들어가는 사진에도 가려진다. 네모가 잘못됐거나 확인에 체크하지 않으면 올릴 수 없다

**구현한 곳:** [`reports_admin.py`](../../backend/app/api/reports_admin.py), [`pdf_builder.py`](../../backend/app/services/pdf_builder.py), [`inspection_service.py`](../../backend/app/services/inspection_service.py)

**시험:** [`test_api_llm_and_daily_report.py`](../../backend/tests/test_api_llm_and_daily_report.py), [`test_llm_reports_admin.py`](../../backend/tests/test_llm_reports_admin.py), [`test_faces.py`](../../backend/tests/test_faces.py), [`test_team_decisions.py`](../../backend/tests/test_team_decisions.py), [`admin_screens.test.tsx`](../../frontend/src/__tests__/admin_screens.test.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-cho: `dashboard.py 170~200행`](https://github.com/Codyssey-three-channel/A7-1-cho/blob/108dc327bb5a2182c2c91a900fe5dd17833394a1/backend/app/routers/dashboard.py#L170-L200) | 일간 보고서 | 최근 24시간이 아니라 한국 시간의 하루로 센다 |
| [A7-1-Kim_giyeop: `inspection_service.py 626~713행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/services/inspection_service.py#L626-L713) | 집계와 정상률 계산 | 이어받아 고쳤다 |
| [A7-1-Kim_giyeop: `pdf_builder.py 45~211행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/services/pdf_builder.py#L45-L211) | 한글 PDF 만들기 | 얼굴을 가린 사진을 넣는다 |

## F-11 교육과 개선 기록

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **통합 명세:** C3

반복되는 위반을 근거로 한 교육을 기록한다.

**규칙**

- 저장하면 바로 반영하고 감사 기록을 남긴다
- 교육한 날과 관련 알림을 고른다. 앞으로 할 교육은 등록하지 않는다
- 교육의 효과를 모델이 판단하지 않는다

**끝난 기준**

- [x] 교육을 등록하면 목록에 보인다
- [x] 화면에서 관련 알림을 골라 붙일 수 있다

**구현한 곳:** [`reports_admin.py`](../../backend/app/api/reports_admin.py), [`ReportsTrainingLlm.tsx`](../../frontend/src/pages/ReportsTrainingLlm.tsx)

**시험:** [`test_llm_reports_admin.py`](../../backend/tests/test_llm_reports_admin.py), [`test_admin_screens.py`](../../backend/tests/test_admin_screens.py)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `reports_admin.py 219~270행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/api/reports_admin.py#L219-L270) | 교육 기록 조회와 등록 | 이어받아 고쳤다 |

## F-12 질문 조회와 용어 사전

**담당:** cho 작성자 · **상태:** 됨 (실제 GPT와 현장에서 쓰는 질문으로 쟀다) · **통합 명세:** C1, 5.6절, 5.9절

'지난주 비상구 알림 보여줘'처럼 물으면 기록을 찾아 표로 보여 준다.

**규칙**

- 외부 API(GPT)가 기본이고 로컬 LLM으로 바꿀 수 있다
- **LLM은 SQL을 쓰지 않는다.** 조회 조건만 고르고 SQL은 서버가 만든다
- 이름은 '구역1' 같은 별칭으로 바꿔 보낸다. 사진과 조회 결과는 보내지 않는다
- 날짜는 LLM이 아니라 서버가 읽는다
- 사전에 없는 말이 있으면 멈추고 뜻을 물어본다

**끝난 기준**

- [x] 다른 사업장의 자료를 묻는 질문과 바꾸라는 요청을 모두 막는다
- [x] **현장에서 쓰는 질문 20개 이상**으로 잰 점수가 있다

**남은 것**

- 로컬 LLM을 학습하고 쓸지 정한다 ([이슈 65](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/65))

**구현한 곳:** [`llm_query.py`](../../backend/app/services/llm_query.py), [`date_range.py`](../../backend/app/services/date_range.py), [`glossary.py`](../../backend/app/services/glossary.py), [`adapters.py`](../../backend/app/services/adapters.py)

**시험:** [`test_date_range.py`](../../backend/tests/test_date_range.py), [`test_glossary.py`](../../backend/tests/test_glossary.py), [`eval_llm_json.py`](../../scripts/bench/eval_llm_json.py)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-cho: `text_to_sql.py 264~325행`](https://github.com/Codyssey-three-channel/A7-1-cho/blob/108dc327bb5a2182c2c91a900fe5dd17833394a1/backend/app/text_to_sql.py#L264-L325) | 외부 LLM의 설정과 호출 | LLM이 SQL 대신 조회 계획을 만들고 이름을 별칭으로 바꾼다 |
| [A7-1-Kim_giyeop: `llm_query.py 82행부터`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/services/llm_query.py#L82) | 허용한 표와 조건만 실행하기 | 이어받아 고쳤다 |
| [A7-1-Kim_giyeop: `adapters.py 553~708행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/services/adapters.py#L553-L708) | LLM을 바꿔 끼우는 틀과 로컬 LLM | 이어받아 고쳤다 |
| 새로 만듦 | 용어 사전(`glossary.py`)과 날짜 읽기(`date_range.py`) | |

## F-13 학습용 사진 모으기

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **통합 명세:** A11

현장 물건의 사진을 모아 다음 학습 자료로 쓴다.

**규칙**

- 합성 사진은 평가용(`test`)에 넣지 못한다
- 평가 사진은 학습에 쓰지 않는다. 이미 올린 사진은 다른 쪽에 다시 넣을 수 없다
- 기한 없이 두므로 사람이 보이는 사진은 저장하지 않는다. 촬영 정보는 지운다

**끝난 기준**

- [x] 합성 사진을 평가용으로 넣으면 거부한다
- [x] 화면에서 사진 여러 장을 올릴 수 있다

**구현한 곳:** [`auth_hierarchy.py`](../../backend/app/api/auth_hierarchy.py), [`SectorPages.tsx`](../../frontend/src/pages/SectorPages.tsx), [`build_retrain_pool.py`](../../scripts/training/build_retrain_pool.py)

**시험:** [`test_improvements_wave2.py`](../../backend/tests/test_improvements_wave2.py), [`test_wave3_hardening.py`](../../backend/tests/test_wave3_hardening.py), [`test_admin_screens.py`](../../backend/tests/test_admin_screens.py)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `auth_hierarchy.py 587~740행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/api/auth_hierarchy.py#L587-L740) | 자료 묶음 만들기, 내보내기, 오탐 사진 모으기 | 이어받아 고쳤다 |

## F-14 로그인, 권한, 기록 보관

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다. 법령 해석은 도입하는 회사가 운영 전에 확인한다) · **통합 명세:** B3, C3, 5.5절

역할에 따라 할 수 있는 일을 나누고, 누가 무엇을 했는지 남기고, 기한이 지난 자료를 지운다.

**규칙**

- 5번 틀리면 15분 동안 잠근다
- 감사 기록은 고치거나 지울 수 없다
- 일반 사진 30일, 보고서에 쓴 사진 1년, PDF와 점검 기록 3년, 유해화학물질 기록 5년
- 끝나지 않은 알림, 결재 문서, 교육 기록은 지우지 않는다

**끝난 기준**

- [x] 보기만 하는 사용자의 저장 요청을 거부한다
- [x] 기한이 지난 사진과 기록이 지워진다
- [x] 보관 기간의 **법령 원문**을 확인했다

**남은 것**

- 도입하는 회사의 안전 담당자가 운영을 시작하기 전에 보관 기간과 사진을 지운 기록의 법령 해석을 확인한다 ([법령 참고표](../legal_reference_table.md#3-보관-기간의-근거-b3)). 자동 삭제는 월 1회 확인하고, 사업장이 다르게 정할 수 있다

**구현한 곳:** [`deps.py`](../../backend/app/api/deps.py), [`security.py`](../../backend/app/core/security.py), [`record_retention.py`](../../backend/app/services/record_retention.py), [`sites.py`](../../backend/app/services/sites.py)

**시험:** [`test_auth_rbac.py`](../../backend/tests/test_auth_rbac.py), [`test_remaining_features.py`](../../backend/tests/test_remaining_features.py)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `deps.py 18~58행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/api/deps.py#L18-L58) | 로그인 확인과 역할 검사 | 이어받아 고쳤다 |
| [A7-1-Kim_giyeop: `security.py 18~69행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/core/security.py#L18-L69) | 비밀번호와 토큰 | 이어받아 고쳤다 |
| [A7-1-Kim_giyeop: `inspection_service.py 759행부터`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/services/inspection_service.py#L759) | 기한이 지난 사진 지우기 | 기간을 회의 값으로 바꾸고 점검 기록 삭제를 더했다 |

## F-15 전자결재

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **통합 명세:** C2

설정 변경, 오탐, '우선 확인' 종결, 공식 보고서를 한 가지 방식으로 결재한다.

**규칙**

- 올린 사람은 자기 문서를 승인하지 못한다
- 자동 승인은 없다. 기한이 지나면 상급자에게 넘긴다
- 바꾸기 전과 뒤의 값을 함께 보여 준다
- 끝난 문서는 해시를 남겨 바뀌지 않았는지 확인한다
- 반려할 때는 사유를 적는다
- 결재선을 바꾸는 것도 결재를 받는다. 맡은 사용자가 없는 역할은 넣을 수 없다

**끝난 기준**

- [x] 본인 승인은 서버에서 막힌다
- [x] 결재 사이에 값이 바뀌었으면 반영하지 않고 알린다

**구현한 곳:** [`approval_service.py`](../../backend/app/services/approval_service.py), [`events_approvals.py`](../../backend/app/api/events_approvals.py), [`ApprovalDiff.tsx`](../../frontend/src/components/ApprovalDiff.tsx)

**시험:** [`test_approvals_f15.py`](../../backend/tests/test_approvals_f15.py), [`test_admin_screens.py`](../../backend/tests/test_admin_screens.py)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `approval_service.py 65행부터`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/backend/app/services/approval_service.py#L65) | 결재 엔진 전체 | 담당자, 운영 시간, 기준 사진, 수리 중도 결재로 반영한다 |

## F-16 등록한 모습으로 물건 찾기

**담당:** giyeop 작성자 · **상태:** 됨 (창고 카메라로는 재지 않았다) · **통합 명세:** B10, [5.11절](../team_spec_2026-12-22.md#511-등록한-모습으로-찾기-b10)

사진에서 물건을 눌러 이름을 정해 등록하면, 모델이 배우지 않은 물건도 같은 면이 보일 때 찾는다.

**규칙**

- 목록에 없는 물건은 이름을 직접 정하고, 사진에서 윤곽을 골라야 등록할 수 있다
- 윤곽 안쪽만 저장한다. 사람이 있으면 저장하지 않는다
- 모델이 찾은 것에 더한다. 같은 물건을 두 번 세지 않는다
- 보이지 않는다고 없다고 하지 않는다. 배우지 않은 물건의 수량 규칙은 점검 불가가 된다
- 센 수는 "적어도 이만큼"이다. 최대 수량을 넘으면 알리고, 넘지 않으면 점검 불가다
- 한 물건에 다른 면을 5개까지 등록한다. 등록, 더하기, 지우기 모두 결재를 받는다

**끝난 기준**

- [x] 배우지 않은 물건이 비워 둘 자리에 있으면 그 이름으로 알린다
- [x] 다른 면이 보이거나 치웠을 때 "없음"으로 알리지 않는다
- [x] 모습을 새로 등록하면 화면이 그대로여도 다시 찾는다
- [x] 질문 조회(F-12)에서 직접 정한 이름으로 물을 수 있다
- [x] 똑같은 물건이 여러 개면 보이는 만큼 세고, 실제보다 많이 세지 않는다
- [x] 실제 사진으로 찾는 비율을 잰다. 글자와 그림이 있는 물건은 빛만 다르면 219/266, 다른 장소에서 같은 면이면 37/60이다. 무늬 없는 공구는 찾지 못한다

**구현한 곳:** [`registered_look.py`](../../backend/app/services/registered_look.py), [`inspection_service.py`](../../backend/app/services/inspection_service.py), [`registration.py`](../../backend/app/api/registration.py), [`Looks.tsx`](../../frontend/src/components/Looks.tsx), [`SectorPages.tsx`](../../frontend/src/pages/SectorPages.tsx)

**시험:** [`test_registered_look.py`](../../backend/tests/test_registered_look.py), [`test_eval_registered_look_real.py`](../../scripts/dataset/test_eval_registered_look_real.py), [`registration.test.tsx`](../../frontend/src/__tests__/registration.test.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [a7-1-cheol: `aligned.py 163~184행`](https://github.com/Codyssey-three-channel/a7-1-cheol/blob/dd4f94984e19050f06909c2c58d987a5357236e1/zonecheck/judge/aligned.py#L163-L184) | 특징점 짝을 RANSAC으로 거르기 | 사진 전체가 아니라 등록한 물건 하나를 찾는다 |

## F-17 영상 파일로 점검하기

**담당:** giyeop 작성자 · **상태:** 됨 (3D 영상과 핸드폰 원본 영상으로 확인했다) · **통합 명세:** A14, [5.13절](../team_spec_2026-12-22.md#513-영상-파일로-점검하기-a14)

영상을 올리면 일정한 간격으로 사진을 뽑아 카메라 사진과 똑같이 점검하고 알린다.

**규칙**

- 200MB, 10분, 사진 120장까지. 간격을 비우면 그 카메라의 점검 주기를 쓴다
- "1분 동안 이어지면"은 뽑은 장수가 아니라 영상의 시간으로 센다
- 이미 더 나중 사진을 점검한 카메라에 옛 영상을 올리면 기록만 하고 알리지 않는다
- 영상 파일은 점검이 끝나면 지운다

**끝난 기준**

- [x] 상자를 놓는 영상에서 놓은 뒤의 사진부터 막힘으로 나오고 알림이 한 건 난다
- [x] 같은 영상을 같은 시각으로 다시 올려도 두 번 세지 않는다
- [x] 핸드폰으로 찍은 영상으로 확인한다. 인터넷에 공개된 iPhone 17 원본 영상(CC0)을 화면에서 올려 확인했다(2026-12-26)

**구현한 곳:** [`video_check.py`](../../backend/app/services/video_check.py), [`events_approvals.py`](../../backend/app/api/events_approvals.py), [`VideoCheck.tsx`](../../frontend/src/components/VideoCheck.tsx)

**시험:** [`test_video_and_camera_moved.py`](../../backend/tests/test_video_and_camera_moved.py), [`safety_line_and_video.test.tsx`](../../frontend/src/__tests__/safety_line_and_video.test.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-cho: `inspections.py 78~148행`](https://github.com/Codyssey-three-channel/A7-1-cho/blob/108dc327bb5a2182c2c91a900fe5dd17833394a1/backend/app/routers/inspections.py#L78-L148) | 영상에서 간격마다 사진을 뽑아 이어서 점검하기 | 길이 제한, 옛 영상은 기록만 하기를 더했다. 알림까지의 시간은 간격에 맞춰 센다 |

처음 설계(2026-12-20)는 [기능 명세서 v1.4](../design/01_functional_spec.md)에 있다.
