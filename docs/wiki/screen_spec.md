# 화면 명세

이 페이지는 [통합 명세](../team_spec_2026-12-22.md)를 지금 코드에 맞춰 풀어 쓴 것이다. 둘이 다르면 통합 명세를 따른다.

| 상태 | 뜻 |
|---|---|
| 됨 | 코드와 자동 시험이 있다 |
| 확인 필요 | 코드와 자동 시험은 있지만 실제 장비, 서비스, 사진으로 확인하지 못했다 |
| 구현 남음 | 설계에 있는 것 중 아직 만들지 않은 것이 있다 |

사진은 2026-12-24에 시연 모드로 찍었다. 합성 장면이고 이름과 계정은 시연용이다.

| 번호 | 화면 | 주소 | 상태 | 이슈 |
|---|---|---|---|---|
| SCR-01 | 로그인 | `/login` | 됨 | [이슈 17](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/17) |
| SCR-02 | 대시보드 | `/` | 됨 | [이슈 18](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/18) |
| SCR-03 | 섹터 상세 | `/sectors/:zoneId` | 됨 | [이슈 19](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/19) |
| SCR-04 | 카메라와 바닥 거리 보정 | `/cameras/:cameraId/calibration` | 됨 | [이슈 20](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/20) |
| SCR-05 | 물체 등록 | `/zones/:zoneId/register` | 됨 | [이슈 21](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/21) |
| SCR-06 | 알림 목록 | `/alerts` | 됨 | [이슈 22](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/22) |
| SCR-07 | 알림 상세 | `/alerts/:eventId` | 됨 | [이슈 23](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/23) |
| SCR-08 | 보고서 | `/reports` | 됨 | [이슈 24](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/24) |
| SCR-09 | 교육과 개선 | `/training` | 됨 | [이슈 25](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/25) |
| SCR-10 | 질문 조회 | `/assistant` | 됨 | [이슈 26](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/26) |
| SCR-11 | 전자결재함 | `/approvals` | 됨 | [이슈 27](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/27) |
| SCR-12 | 결재선과 대리 결재 | `/approvals/admin` | 됨 | [이슈 28](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/28) |
| SCR-13 | 관리와 감사 기록 | `/admin` | 됨 | [이슈 29](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/29) |

구역 등록 화면(`/zones/new`)은 통합하면서 더했고 번호가 없다. 섹터 상세의 [구역 등록]으로 들어간다.

## SCR-01 로그인

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **주소:** `/login` · **기능:** F-14

![로그인 화면](../assets/screens/scr-01.jpg)

**보이는 것**

- 이메일과 비밀번호
- 시연 모드에서만 빠른 로그인 5개

**할 수 있는 것**

- 5번 틀리면 15분 잠근다
- 계정이 있는지는 알려 주지 않는다

**구현한 곳:** [`LoginPage.tsx`](../../frontend/src/pages/LoginPage.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `LoginPage.tsx 14행부터`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/frontend/src/pages/LoginPage.tsx#L14) | 화면의 바탕 | 이어받아 고쳤다 |

## SCR-02 대시보드

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **주소:** `/` · **기능:** F-01, F-07, F-09

![대시보드 화면](../assets/screens/scr-02.jpg)

**보이는 것**

- 우선 확인, 확인 필요, 주의, 점검 불가 카메라, 결재 대기 개수
- 구역 카드와 실시간 알림
- 끊긴 카메라와 움직인 카메라 안내
- 시연 모드: 카메라 3대의 3D 영상

**할 수 있는 것**

- 구역을 누르면 섹터 상세, 알림을 누르면 알림 상세로 간다
- 시연 모드: 버튼을 누르면 영상이 사건 장면까지 재생된 뒤 판정한다

**구현한 곳:** [`DashboardPage.tsx`](../../frontend/src/pages/DashboardPage.tsx), [`DemoCameras.tsx`](../../frontend/src/components/DemoCameras.tsx), [`Layout.tsx`](../../frontend/src/components/Layout.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `DashboardPage.tsx 7행부터`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/frontend/src/pages/DashboardPage.tsx#L7) | 화면의 틀 | 이어받아 고쳤다 |

**가져오지는 않았지만 비슷한 일을 하는 곳:** [A7-1-cho: `Dashboard.jsx`](https://github.com/Codyssey-three-channel/A7-1-cho/blob/108dc327bb5a2182c2c91a900fe5dd17833394a1/frontend/src/pages/Dashboard.jsx)

## SCR-03 섹터 상세

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **주소:** `/sectors/:zoneId` · **기능:** F-01, F-03, F-04, F-08

![섹터 상세 화면](../assets/screens/scr-03.jpg)

**보이는 것**

- 최근 사진 위에 구역과 찾은 물건
- 구역 규칙과 점검 주기, 담당자, 운영 시간, 등록한 물체
- 결재를 기다리는 변경이 있으면 위에 안내

**할 수 있는 것**

- 규칙, 점검 주기, 담당자, 운영 시간, 물체를 바꿔 결재에 올린다
- 안전 거리는 사진에서 빨간 점선을 끌어 정한다
- 사용 중과 고장 수리 중을 미리 입력한다

**구현한 곳:** [`SectorPages.tsx`](../../frontend/src/pages/SectorPages.tsx), [`ZoneEditors.tsx`](../../frontend/src/pages/ZoneEditors.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `SectorPages.tsx 6~180행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/frontend/src/pages/SectorPages.tsx#L6-L180) | 화면의 틀 | 바꾸기 화면과 미리 입력을 더했다 |

## SCR-04 카메라와 바닥 거리 보정

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **주소:** `/cameras/:cameraId/calibration` · **기능:** F-02, F-03, F-17

![카메라와 바닥 거리 보정 화면](../assets/screens/scr-04.jpg)

**보이는 것**

- 사진 위의 바닥 4점
- 오차 미리보기
- 기준 사진, 카메라 등록

**할 수 있는 것**

- 네 점과 실제 길이를 넣고 결재에 올린다
- 사진이나 영상을 직접 올려 점검한다. 영상은 사진마다 판정과 알림을 보여 준다

**설계와 다른 것**

- 설계에는 모의 RTSP 시작 단추가 있다. 지금은 화면 대신 `scripts/demo/virtual_nvr.py`로 한다

**구현한 곳:** [`SectorPages.tsx`](../../frontend/src/pages/SectorPages.tsx), [`ZoneEditors.tsx`](../../frontend/src/pages/ZoneEditors.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `SectorPages.tsx 181~315행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/frontend/src/pages/SectorPages.tsx#L181-L315) | 보정 화면 | 끌어서 고치기, 기준 사진, 카메라 등록을 더했다 |

## SCR-05 물체 등록

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **주소:** `/zones/:zoneId/register` · **기능:** F-04, F-13, F-16

![물체 등록 화면](../assets/screens/scr-05.jpg)

**보이는 것**

- 직접 입력, 사진에서 고르기, 학습 자료의 세 탭
- 종류에서 '목록에 없음'을 고르면 등록한 면이 보일 때만 찾는다는 안내

**할 수 있는 것**

- 사진에서 물건을 누르면 윤곽이 나온다. 점을 끌어 고친다
- 수량을 넣으면 수량 규칙도 함께 만든다
- 모델이 배우지 않은 물건은 이름을 직접 정한다. 윤곽을 골라야 결재를 올릴 수 있다
- 이미 등록한 물체에 다른 면의 모습을 더한다. 무늬가 적어 찾기 어려운 모습이면 알려 준다
- 학습 사진을 한 번에 20장까지 올린다. 사람이 보이거나 이미 올린 사진은 빼고 이유를 알려 준다

**구현한 곳:** [`SectorPages.tsx`](../../frontend/src/pages/SectorPages.tsx), [`PointPicker.tsx`](../../frontend/src/components/PointPicker.tsx), [`DatasetUpload.tsx`](../../frontend/src/components/DatasetUpload.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `SectorPages.tsx 316행부터`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/frontend/src/pages/SectorPages.tsx#L316) | 세 탭의 틀 | 윤곽을 점으로 고칠 수 있게 했다 |

## SCR-06 알림 목록

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **주소:** `/alerts` · **기능:** F-07, F-08

![알림 목록 화면](../assets/screens/scr-06.jpg)

**보이는 것**

- 조치 필요와 당일 종결 탭
- 단계, 제목, 구역, 상태, 처리한 사람, 담당자, 발생 시각

**할 수 있는 것**

- 단계, 구역, 주 담당자, 발생일로 거른다
- 여러 건을 골라 '사용 중'으로 처리한다. '우선 확인'과 맡지 않은 구역의 알림은 고를 수 없다

**구현한 곳:** [`AlertPages.tsx`](../../frontend/src/pages/AlertPages.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `AlertPages.tsx 6~94행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/frontend/src/pages/AlertPages.tsx#L6-L94) | 두 탭과 표 | 일괄 처리와 처리한 사람을 더했다 |

**가져오지는 않았지만 비슷한 일을 하는 곳:** [A7-1-cho: `Alarms.jsx`](https://github.com/Codyssey-three-channel/A7-1-cho/blob/108dc327bb5a2182c2c91a900fe5dd17833394a1/frontend/src/pages/Alarms.jsx)

## SCR-07 알림 상세

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **주소:** `/alerts/:eventId` · **기능:** F-06, F-07, F-08

![알림 상세 화면](../assets/screens/scr-07.jpg)

**보이는 것**

- 표시한 사진, 원본, 다시 본 사진
- 상태가 바뀐 기록, 보낸 알림
- 조치 기록과 조치한 뒤의 사진

**할 수 있는 것**

- 확인, 사유 저장, 조치 기록과 사진 붙이기, 다시 보기, 종결 결재
- 구역 담당자가 맡지 않은 구역의 알림은 보기만 한다

**구현한 곳:** [`AlertPages.tsx`](../../frontend/src/pages/AlertPages.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `AlertPages.tsx 95행부터`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/frontend/src/pages/AlertPages.tsx#L95) | 화면의 틀 | 유효 시간을 구역에 따라 나눴다 |

**가져오지는 않았지만 비슷한 일을 하는 곳:** [a7-1-cheol: `events.html`](https://github.com/Codyssey-three-channel/a7-1-cheol/blob/dd4f94984e19050f06909c2c58d987a5357236e1/zonecheck/service/web/events.html)

## SCR-08 보고서

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **주소:** `/reports` · **기능:** F-10

![보고서 화면](../assets/screens/scr-08.jpg)

**보이는 것**

- 일, 주, 월, 년
- 정상률, 걸침, 점검 불가, 사용 중·수리 중을 따로 표시
- 끝나지 않은 알림, 날짜별 추이

**할 수 있는 것**

- 구역으로 거르고 CSV로 받는다
- 사진을 골라(최대 6장) 공식 보고서를 결재에 올린다
- 자동으로 못 가린 얼굴을 직접 가린다

**얼굴 직접 가리기**

1. **사진 고르기**를 누르고 알림을 고르면 얼굴을 자동으로 가린 사본이 보인다. 원본은 보이지 않는다
2. 얼굴이 보이면 사진 아래의 **얼굴 직접 가리기**를 누르고 얼굴 위를 끌어 네모를 그린다. 손을 떼면 그 자리를 가린 사진이 다시 뜬다. 살짝 누른 것은 네모로 보지 않는다
3. 잘못 그렸으면 **마지막 것 취소**, 다 그렸으면 **가리기 마침**을 누른다. 직접 가린 곳의 수가 옆에 나온다. 한 장에 20곳까지다
4. **"모든 사진에서 얼굴이 보이지 않는 것을 확인했습니다"**에 체크하면 결재에 올릴 수 있다. 그 뒤에 새로 가리거나 취소하면 체크가 풀린다

결재하는 사람은 [전자결재함](#scr-11-전자결재함)에서 PDF에 들어갈 사진을 다시 본다. 얼굴이 보이면 반려한다.

**구현한 곳:** [`ReportsTrainingLlm.tsx`](../../frontend/src/pages/ReportsTrainingLlm.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `ReportsTrainingLlm.tsx 6~166행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/frontend/src/pages/ReportsTrainingLlm.tsx#L6-L166) | 화면의 틀 | 이어받아 고쳤다 |

**가져오지는 않았지만 비슷한 일을 하는 곳:** [A7-1-cho: `Reports.jsx`](https://github.com/Codyssey-three-channel/A7-1-cho/blob/108dc327bb5a2182c2c91a900fe5dd17833394a1/frontend/src/pages/Reports.jsx), [a7-1-cheol: `report.html`](https://github.com/Codyssey-three-channel/a7-1-cheol/blob/dd4f94984e19050f06909c2c58d987a5357236e1/zonecheck/service/web/report.html)

## SCR-09 교육과 개선

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **주소:** `/training` · **기능:** F-11

![교육과 개선 화면](../assets/screens/scr-09.jpg)

**보이는 것**

- 교육한 날, 대상, 내용, 관련 알림, 참석자

**할 수 있는 것**

- 교육한 날과 관련 알림(최근 100건)을 골라 등록하면 바로 반영된다

**구현한 곳:** [`ReportsTrainingLlm.tsx`](../../frontend/src/pages/ReportsTrainingLlm.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `ReportsTrainingLlm.tsx 167~231행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/frontend/src/pages/ReportsTrainingLlm.tsx#L167-L231) | 화면의 바탕 | 이어받아 고쳤다 |

## SCR-10 질문 조회

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **주소:** `/assistant` · **기능:** F-12

![질문 조회 화면](../assets/screens/scr-10.jpg)

**보이는 것**

- LLM이 이해한 조건과 기간, 결과 표
- 외부로 나가는지 알리는 표시
- 용어 사전과 사전에 없는 말

**할 수 있는 것**

- 모르는 말의 뜻을 넣으면 같은 질문을 다시 한다
- 말로 적은 설정 변경을 초안으로 만들어 결재에 올린다

**구현한 곳:** [`ReportsTrainingLlm.tsx`](../../frontend/src/pages/ReportsTrainingLlm.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `ReportsTrainingLlm.tsx 232행부터`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/frontend/src/pages/ReportsTrainingLlm.tsx#L232) | 조회와 설정 초안 탭 | 용어 사전을 더했다 |

**가져오지는 않았지만 비슷한 일을 하는 곳:** [A7-1-cho: `QueryPanel.jsx`](https://github.com/Codyssey-three-channel/A7-1-cho/blob/108dc327bb5a2182c2c91a900fe5dd17833394a1/frontend/src/pages/QueryPanel.jsx)

## SCR-11 전자결재함

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **주소:** `/approvals` · **기능:** F-15

![전자결재함 화면](../assets/screens/scr-11.jpg)

**보이는 것**

- 대기, 올린 것, 완료, 반려, 참조, 전체
- 바꾸기 전과 뒤, 결재 순서
- 공식 보고서면 PDF에 들어갈 사진. 얼굴이 보이면 반려한다

**할 수 있는 것**

- 승인, 반려(사유 필수), 회수, 다시 올리기

**구현한 곳:** [`ApprovalAdminPages.tsx`](../../frontend/src/pages/ApprovalAdminPages.tsx), [`ApprovalDiff.tsx`](../../frontend/src/components/ApprovalDiff.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `ApprovalAdminPages.tsx 6~170행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/frontend/src/pages/ApprovalAdminPages.tsx#L6-L170) | 화면의 틀 | 사진으로 전후를 비교한다 |

## SCR-12 결재선과 대리 결재

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **주소:** `/approvals/admin` · **기능:** F-15

![결재선과 대리 결재 화면](../assets/screens/scr-12.jpg)

**보이는 것**

- 문서 11가지의 결재 순서
- 대리인과 기간, 문서 종류, 적용 중인지

**할 수 있는 것**

- 결재선의 단계, 역할, 기한을 고쳐 결재로 올린다 (사업장 관리자, 현장 관리자). 이미 올린 문서는 올릴 때의 결재선을 쓴다
- 기간과 문서 종류를 골라 대리인을 등록하고 일찍 끝낸다

**구현한 곳:** [`ApprovalAdminPages.tsx`](../../frontend/src/pages/ApprovalAdminPages.tsx), [`AdminEditors.tsx`](../../frontend/src/pages/AdminEditors.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `ApprovalAdminPages.tsx 171~253행`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/frontend/src/pages/ApprovalAdminPages.tsx#L171-L253) | 화면의 바탕 | 이어받아 고쳤다 |

## SCR-13 관리와 감사 기록

**담당:** giyeop 작성자 · **상태:** 됨 (코드와 자동 시험이 있다) · **주소:** `/admin` · **기능:** F-14

![관리와 감사 기록 화면](../assets/screens/scr-13.jpg)

**보이는 것**

- 사용자, 알림 정책, 지금 적용되는 설정, 감사 기록 100건

**할 수 있는 것**

- 사용자와 사업장을 추가하고 사용자를 정지한다
- 기한이 지난 자료를 지금 정리한다
- 사진 파기 담당자를 사업장 관리자 가운데 한 사람으로 정한다
- 알림 정책의 채널, 간격, 상급자를 고쳐 결재로 올린다. 화면 알림과 '우선 확인'은 끌 수 없다
- 감사 기록을 기간과 사람으로 거르고 바뀌기 전과 뒤의 값을 본다

**구현한 곳:** [`ApprovalAdminPages.tsx`](../../frontend/src/pages/ApprovalAdminPages.tsx), [`AdminEditors.tsx`](../../frontend/src/pages/AdminEditors.tsx)

**원본에서 참고한 곳**

| 참고한 곳 | 가져온 것 | 다르게 한 것 |
|---|---|---|
| [A7-1-Kim_giyeop: `ApprovalAdminPages.tsx 254행부터`](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop/blob/12d669b14ca8a6c09e9cff65bfa661b28afc4489/frontend/src/pages/ApprovalAdminPages.tsx#L254) | 화면의 틀 | 사용자와 사업장 추가를 더했다 |

역할마다 보이는 메뉴는 [역할 4절](../roles.md#4-프로그램-안의-역할)에, 처음 설계는 [화면 명세서 v1.4](../design/02_screen_spec.md)에 있다.
