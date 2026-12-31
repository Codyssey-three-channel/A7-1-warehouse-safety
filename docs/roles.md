# 역할

두 가지를 나눠 적는다. **1~3절은 팀에서 누가 무엇을 맡는지**, **4절은 프로그램 안에서 사용자가 무엇을 할 수 있는지**다.

> **상태: 정함(2026-12-23).** 영역별 담당은 "각 부분을 가져온 원본 저장소의 작성자가 맡는다"는 기준으로 정했다. 그 기준으로 나뉘지 않는 일은 맡은 양과 만들어 본 경험을 보고 나눴다. cho와 cheol 작성자 모두 2026-12-24에 맡은 역할을 확인했다([이슈 53](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/53), [이슈 54](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/54)). 일부 담당은 그 뒤인 2026-12-25에 바뀌었다. 어렵다고 하면 이 문서를 고친다.

## 1. 정해진 것

| 할 일 | 맡은 사람 | 기한 | 상태 |
|---|---|---|---|
| 평가 사진 만들기 | giyeop 작성자 | 12/28 | 정함. 직접 찍지 않고 [합성](synthetic_data_guide.md#구역-판정을-재는-사진)으로 대신한다(2026-12-25) |
| 평가 사진 정답 확인 | cho 작성자 | 12/30 | 확인용 30장을 보는 일이 남았다 |

정답은 프로그램이 3D 위치로 계산하고, 만들지 않은 사람이 30장을 골라 맞는지 본다.

## 2. 영역별 담당

**기준:** 그 부분의 코드나 규칙을 가져온 원본 저장소의 작성자가 맡는다. 무엇이 어디에서 왔는지는 [코드 출처](code_origins.md)를 따른다.

| 담당 | 맡는 부분 | 주로 보는 곳 |
|---|---|---|
| **giyeop 작성자** | 서버와 DB, 로그인·권한, 전자결재, 보고서 PDF | `backend/app/`, `backend/alembic/` |
| | 화면 | `frontend/src/` |
| | 현장 장비, 배포, 백업, 보안 | `edge/`, `infra/`, `docker-compose*.yml`, `scripts/ops/` |
| | 데이터 준비와 학습 도구 (학습은 아래 "팀 전체의 일"에서 모델별로 나눈다) | `scripts/dataset/`, `scripts/training/`, `configs/` |
| | 결정 로그와 설계 문서 | `docs/` |
| **cho 작성자** | 연속 관측 뒤 알림 | `backend/app/services/alert_confirm.py` |
| | 질문 조회와 외부 LLM API | `backend/app/services/llm_query.py`, `backend/app/services/adapters.py`의 LLM 부분 |
| | 일간 보고서 | `backend/app/api/reports_admin.py` |
| | 탐지기 연결부 (처음에는 YOLO26s, 2026-12-30부터 RF-DETR) | `backend/app/services/adapters.py`의 탐지 부분, `backend/app/model_cards.json` |
| **cho 작성자** (cheol에서 가져온 부분) | 구역 판정기의 틀, 기준 사진 비교, 다른 물건과 수량 | `backend/app/services/zone_inspector.py`, `backend/app/services/geometry.py`의 수량·다른 물건 부분 |
| **giyeop 작성자** (cheol에서 가져온 부분) | 재알림, 볼 수 없음 | `backend/app/services/reminders.py`, `backend/app/services/unseen.py` |
| **giyeop 작성자** | 위치 판정과 걸침(A2, A3) (2026-12-27에 정함) | `backend/app/services/geometry.py`의 위치·걸침 부분 |
| **giyeop 작성자** (cheol에서 가져온 부분) | 변화 감지와 카메라 이동 (2026-12-25에 cho 작성자에게서 옮겼다) | `backend/app/services/change_gate.py`, `backend/app/services/camera_moved.py` |
| **cheol 작성자** | RF-DETR 학습, 학습 사진과 라벨, 모델 채점 도구 | `scripts/training/`의 RF-DETR 부분, `scripts/bench/` |
| **giyeop 작성자** | 작업 규칙 | [컨벤션](conventions.md) |

- 한 파일에 여러 출처가 섞이면 **표에 적힌 부분만** 그 사람이 맡고, 나머지는 giyeop 작성자가 맡는다.
- 통합하면서 새로 만든 것은 그것이 붙는 부분의 담당이 맡는다. 예를 들어 구역 등록 화면은 화면 담당, 모델 비교 도구는 학습 담당이다.

**담당이 자리를 비울 때 대신 볼 사람**

| 부분 | 담당 | 대신 볼 사람 | 이유 |
|---|---|---|---|
| 서버, 화면, 배포 | giyeop 작성자 | cho 작성자 | 자기 저장소에서 FastAPI와 React로 만들어 봤다 |
| 데이터 준비와 학습 | giyeop 작성자 | cheol 작성자 | 자기 저장소에 RF-DETR 학습 도구를 만들었다 |
| 알림 확정, 질문 조회, 일간 보고서, YOLO26s | cho 작성자 | giyeop 작성자 | 붙어 있는 서버 코드를 맡고 있다 |
| RF-DETR 학습, 채점 도구 | cheol 작성자 | giyeop 작성자 | AI-Hub 사진으로 하는 학습을 맡아 왔다 |
| 구역 판정기 | cho 작성자 | giyeop 작성자 | 붙어 있는 서버 코드를 맡고 있다 |
| 재알림, 볼 수 없음, 변화 감지 | giyeop 작성자 | cho 작성자 | 이어지는 알림 확정을 맡고 있다 |

**팀 전체의 일**

| 할 일 | 담당 |
|---|---|
| 회의와 일정, 명세 관리 | giyeop 작성자 |
| 법령 원문 확인([참고표](legal_reference_table.md), 보관 기간) | cho 작성자. 최종 검토는 안전 담당자나 멘토에게 부탁한다 |
| YOLO26s와 RF-DETR 비교([이슈 44](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/44)) | giyeop 작성자. 2026-12-25에 cho 작성자에게서 옮겼다 |
| 개수(B7), 다른 물건(C4), Qwen 점수 재기 | cheol 작성자. 어느 모델을 쓸지는 팀이 정한다 |
| 걸침 기준 | 다시 쟀다. 지금 기준을 그대로 둔다. giyeop 작성자가 맡고, 다른 의견은 cho 작성자가 [이슈 6](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/6)에 적는다 |
| 합성 사진과 라벨 만들기 | 세 사람 모두. 물건을 나눠 맡고 [기준](synthetic_data_guide.md)을 따르고, 학습용과 평가용은 서로 바꿔 만든다([이슈 81](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/81), [82](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/82)). 평가용 말통과 소화기([이슈 83](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/83))는 만들지 않기로 했다 |
| YOLO26s에 새 물건 가르치기([이슈 44](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/44)) | 하지 않는다 (2026-12-30에 RF-DETR만 쓰기로 함) |
| YOLO26s를 장소로 나눠 다시 학습하기([이슈 44](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/44)의 5절, 시연 뒤) | 하지 않는다. RF-DETR로 할지는 다시 정한다 |
| RF-DETR 학습([이슈 44](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/44)) | cheol 작성자. AI-Hub 사진으로 하던 학습은 giyeop 작성자가 했고 10번째 에폭의 중간에서 멈췄다(2026-12-27, [이어 가는 법](colab_training_guide.md#2-rf-detr은-어떻게-하나)) |
| Qwen 학습([이슈 65](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/65)) | giyeop 작성자 |
| LLM(COPA) 키를 서버에 넣고 관리 | giyeop 작성자 |
| 말통, 소화기 사진 더하기([이슈 44](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/44)) | giyeop 작성자 |
| 나무상자, 나무 팔레트 사진 모으기([이슈 82](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/82)) | cheol 작성자 |

바탕이 giyeop 저장소라 giyeop 작성자의 몫이 가장 크다. 일이 밀리면 화면부터 cho 작성자와 나눈다.

## 3. 일할 때의 역할

| 역할 | 하는 일 |
|---|---|
| 만드는 사람 | 브랜치에서 작업하고 시험을 돌린 뒤 PR을 올린다. 무엇을 확인했고 무엇을 못 했는지 적는다 |
| 검토하는 사람 | 만든 사람이 아닌 **팀원 한 명**. 명세와 맞는지, 시험이 있는지 보고 승인한다. 승인을 받으면 올린 사람이 병합해도 된다 |
| 영역 담당 | 자기 영역의 PR을 먼저 보고, 영역을 넘는 변경은 상대 담당에게 알린다 |
| 결정하는 사람 | 명세를 바꾸는 일은 **팀 회의**에서 정한다. 혼자 정하지 않는다 |
| AI 도구 | 코드와 문서의 초안을 만들고 제안한다. **결정, 승인, 병합은 하지 않는다.** AI가 만든 PR은 요청한 사람이 책임지고 확인한다 |

누가 어떤 명세를 구현하는지는 [역할별로 구현할 명세](role_tasks.md)에, 작업 순서와 규칙은 [컨벤션](conventions.md)에 있다.

## 4. 프로그램 안의 역할

지금 코드에 있는 그대로다. 역할은 다섯이고 한 사람이 여러 개를 가질 수 있다. 모든 역할은 **자기 사업장의 자료만** 본다.

| 역할 | 코드 | 한 줄 설명 |
|---|---|---|
| 사업장 관리자 | `SITE_ADMIN` | 사용자를 등록하고 공식 보고서를 마지막으로 승인한다 |
| 현장 관리자 | `FIELD_MANAGER` | 주 사용자. 설정 변경, 오탐, 조치 종결을 마지막으로 승인한다 |
| 안전 담당자 | `SAFETY_OFFICER` | 결재의 첫 단계에서 검토한다 |
| 구역 담당자 | `ZONE_ASSIGNEE` | 알림을 확인하고 조치한다 |
| 열람 전용 | `VIEWER` | 보기만 한다 |

| 할 수 있는 일 | 사업장 관리자 | 현장 관리자 | 안전 담당자 | 구역 담당자 | 열람 전용 |
|---|:-:|:-:|:-:|:-:|:-:|
| 대시보드, 알림, 보고서 보기 | O | O | O | O | O |
| 알림 확인, 사유 입력, 조치 기록 | O | O | O | 맡은 구역만 | |
| 물체 등록·수정, 중요도 바꾸기 (결재) | O | O | O | 맡은 구역만 | |
| 카메라·구역 등록, 담당자·운영 시간 변경 (결재) | O | O | O | | |
| "사용 중" 미리 입력 | O | O | O | | |
| 공식 보고서 상신, 감사 기록 보기 | O | O | O | | |
| 사용자 등록·정지 | O | | | | |

**결재 순서**

| 문서 | 1단계 | 마지막 |
|---|---|---|
| 설정 변경, 오탐 확정, "우선 확인" 종결 | 안전 담당자 | 현장 관리자 |
| 공식 보고서, LLM 설정 | 안전 담당자 | 사업장 관리자 |

- 올린 사람은 자기 문서를 승인할 수 없다. 그 역할을 가진 사람이 본인뿐이면 사업장 관리자에게 넘어간다. 사업장 관리자가 한 명뿐인데 그 사람이 공식 보고서를 올리면 마지막 승인을 할 사람이 없으므로 **사업장 관리자는 두 명 이상** 등록한다.
- 구역마다 주 담당자, 부 담당자, 참조를 따로 정한다. 메일은 주 담당자에게 간다.

- 구역 담당자는 **맡은 구역의 알림만** 처리한다(주·부 담당자와 참조 모두). 다른 구역의 알림은 보기만 한다. 담당자가 아무도 없는 구역은 알림이 방치되지 않게 모든 구역 담당자가 처리할 수 있다. **2026-12-24에 정했다**([이슈 51](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/51)).
