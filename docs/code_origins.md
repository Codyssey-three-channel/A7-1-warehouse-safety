# 어느 부분을 어느 저장소에서 가져왔나

이 저장소의 코드와 규칙이 어디에서 왔는지 적는다. 2026-12-23의 코드(`59a0361`)를 기준으로 원본 저장소와 직접 대조했다. 가져오기 전에 세운 계획은 [차용 계획](adoption_plan_2026-12-22.md)에 있고, **실제로 된 것은 이 문서가 맞다.**

## 1. 한눈에 보기

| 출처 | 기준 커밋 | 무엇을 | 방식 |
|---|---|---|---|
| [A7-1-Kim_giyeop](https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop) (giyeop) | `12d669b` | 서버, 화면, 엣지, DB, 결재, 배포, 데이터·학습 도구 | **코드와 커밋 이력을 그대로** 이어받아 고쳤다 |
| [A7-1-cho](https://github.com/Codyssey-three-channel/A7-1-cho) (cho) | `108dc32` | 연속 관측 확정, 외부 LLM API, 일간 보고서 | **규칙과 생각만.** 코드는 새로 썼다 |
| [a7-1-cheol](https://github.com/Codyssey-three-channel/a7-1-cheol) (cheol) | `dd4f949` | 변화 감지, 판정기 틀, 재알림, 볼 수 없음, 채점 방식 | **규칙과 생각만.** 코드는 새로 썼다 |
| 학습 재현 자료 (팀 드라이브의 압축 파일) | 2026-12-23에 받음 | 학습 비교·캐시·복원 도구 | **코드를 가져왔다.** giyeop 코드 위에서 만든 것이다 |
| 통합 저장소에서 새로 만듦 | | 등록 화면, 알림 규칙, 평가 도구 등 | 팀 명세에 맞춰 AI(Claude)가 작성했다 |

코드 줄 수로 보면 약 25,600줄 중 **17,700줄(69%)이 giyeop 원본 그대로**이고, 7,800줄(31%)이 합친 뒤에 더하거나 고친 줄이다. 31%에는 학습 재현 자료에서 온 코드도 들어 있다.

> **cho와 cheol에서 복사한 코드는 없다.** 합친 뒤 더한 줄을 두 저장소와 비교했더니 겹치는 것은 `log = logging.getLogger(__name__)`처럼 흔한 한 줄짜리 6개뿐이었다(공백을 빼고 30자 이상인 줄만 비교). 복사한 코드가 없다고 기여가 없는 것은 아니다. 알림과 판정의 핵심 규칙이 두 저장소에서 왔다.

**더 자세히 보는 곳**

- 코드 파일의 맨 위에 "참고한 원본"을 적어 두었다. 원본의 파일, 줄, 커밋이 있다.
- 기능과 화면마다의 원본 링크는 [기능 명세](wiki/functional_spec.md)와 [화면 명세](wiki/screen_spec.md)에 있다.

## 2. giyeop에서 이어받은 것

"원본 비율"은 지금 코드 중 giyeop에서 온 줄의 비율이다.

| 부분 | 위치 | 원본 비율 | 합친 뒤 바꾼 것 |
|---|---|---|---|
| 로그인, 권한, 사업장 구분 | `backend/app/core/`, `api/deps.py` | 약 90% | 설정값 추가 |
| 전자결재, 본인 승인 금지 | `services/approval_service.py` | 79% | 담당자·운영 시간·기준 사진 변경도 승인하면 반영 |
| 구역 판정, cm 보정 | `services/geometry.py` | 75% | 아랫변 걸침, 물건별 안전 거리 |
| 점검 처리, 이벤트, 사진 삭제 | `services/inspection_service.py` | 53% | 연속 관측, 구역별 판정, 보관 기간 |
| 탐지·LLM·저장소 연결부 | `services/adapters.py` | 83% | YOLO26s, RF-DETR, 외부 API, 배우지 않은 물건 처리 |
| 질문 조회 안전장치 | `services/llm_query.py` | 88% | 이름을 별칭으로 바꾸기 |
| 보고서 PDF | `services/pdf_builder.py` | 92% | 얼굴을 가린 사진 넣기 |
| DB 표 | `models.py`, `backend/alembic/versions/0001`~`0004` | 93% (`models.py`) | `0005`~`0015` 추가 |
| 현장 장비 | `edge/edge_agent.py` | 86% | 원본 24시간 보관, 중앙이 정한 주기 따르기 |
| 화면 | `frontend/src/pages/` | 72% | 구역·카메라·사용자 등록 화면 |
| 데이터 준비 | `scripts/dataset/` | 85% | 촬영분별 나누기, 학습 재현 자료의 도구 |
| 배포, CI, DB 권한 | `docker-compose*.yml`, `infra/`, `.github/` | | 저장소 이미지를 SeaweedFS로 교체, 표 만들기 자동화 |
| 결정 로그와 설계 문서 | `docs/decisions_2026-12-20.md`, `docs/design/` 등 | | 통합 명세에 맞춰 일부 수정 |

## 3. cho에서 참고한 것

| 생각과 규칙 | cho의 위치 (`backend/app/`) | 우리 위치 (`backend/app/`) | 다르게 한 것 |
|---|---|---|---|
| 여러 번 이어서 보여야 확정한다 | `judgment.py`의 `next_consecutive_count`, `is_confirmed` | `services/alert_confirm.py` | 횟수가 구역마다 다르다(최소 2). 걸침과 이탈을 따로 센다 |
| 외부 LLM API를 쓴다 | `text_to_sql.py`의 `llm_settings`, `llm_generate` | `services/adapters.py`의 `_call_api` | LLM이 SQL을 쓰지 않고 정해진 조회 계획만 만든다. 이름은 별칭으로 보낸다 |
| 일간 보고서 | `routers/dashboard.py`의 `report` | `api/reports_admin.py` | 최근 24시간이 아니라 한국 시간의 하루로 센다 |
| 올린 영상에서 간격마다 사진을 뽑아 점검한다 | `routers/inspections.py`의 `inspect_video` | `services/video_check.py` | 길이와 크기 제한, 찍은 시각, 옛 영상은 기록만 하기를 더했다. 알림까지의 시간은 간격에 맞춰 센다 |
| 조치한 뒤 다시 생겼는지 본다 | `services.py`의 `follow_up` | `services/recurrence.py` | 표를 더하지 않고 조회로 잇는다. 종결한 뒤 30일 안에 다시 생긴 것만 재발로 본다 |
| YOLO26s를 후보로 쓴다 | `detector_yolo.py` | `services/adapters.py` | ONNX 대신 우리가 학습한 `.pt` 모델을 쓴다 |

## 4. cheol에서 참고한 것

| 생각과 규칙 | cheol의 위치 | 우리 위치 | 다르게 한 것 |
|---|---|---|---|
| 사진이 달라졌을 때만 자세히 본다 | `zonecheck/judge/aligned.py` | `backend/app/services/change_gate.py` | 정상 기준 사진이 아니라 **마지막으로 탐지한 사진**과, 구역 안이 아니라 **화면 전체**를 비교한다. 중요 구역에서는 쓰지 않는다 ([이유와 측정값](change_gate_and_zone_accuracy.md)) |
| 판정 방식을 바꿔 끼우는 틀 | `zonecheck/judge/base.py`의 `Inspector` | `services/zone_inspector.py` | 물건 목록과 바닥 위치를 함께 돌려준다 |
| 특징점 짝을 RANSAC으로 거르기 | `judge/aligned.py`의 `_align` | `services/registered_look.py` | 흔들린 사진 전체를 맞추는 대신 **등록한 물건 하나**를 찾는다. ORB 대신 SIFT를 쓴다 |
| 특징점으로 기준 사진과 얼마나 어긋났는지 보기 | `judge/aligned.py`의 `_align` | `services/camera_moved.py` | 사진을 맞추는 데 쓰지 않고, 카메라가 움직인 것을 관리자에게 알리는 데 쓴다 |
| 빈 바닥 기준 사진과 비교 | `judge/aligned.py`, `judge/floor.py` | `services/zone_inspector.py`의 `ReferenceInspector` | 탐지 모델에 **더해서** 쓴다. 기준 사진은 결재로 바꾸고, 빛이 다른 사진을 여러 장 둘 수 있다 |
| 다른 물건, 수량 다름 | `judge/detect.py` | `services/geometry.py`, `zone_inspector.py` | 물건마다 따로 센다 |
| 다시 알림 | `zonecheck/core/events.py`의 `EventTracker` | `services/reminders.py` | "우선 확인"은 상급자에게도 알린다 |
| 볼 수 없음, 사진 없음 | `zonecheck/core/events.py` | `services/unseen.py` | 중요 구역만 알리고 나머지는 기록만 한다 |
| 정답을 아는 합성 장면으로 채점 | `zonecheck/evalkit/` | `scripts/bench/zone_scenes.py`, `eval_zone_judgment.py` | 우리 판정 규칙에 맞춰 새로 만들었다 |
| 문서와 기록의 약속 | `AGENTS.md` | [컨벤션](conventions.md) | 팀 전체에 맞는 것만 골랐다 |

## 5. 학습 재현 자료에서 가져온 것

이 자료는 giyeop 코드를 바탕으로 학습 PC에서 쓴 것이다. 아래 코드는 받은 것과 같거나 거의 같다.

- `scripts/training/`: `compare_yolo.py`, `resized_image_cache.py`, `resource_guard.py`와 시험. `train_yolo.py`에는 학습 때 고친 부분을 합쳤다
- `scripts/dataset/`: `filter_train_near_duplicates.py`, `restore_selected_training_data.py`와 시험. `aihub_labels.py`, `prepare_selected.py`, `validate_splits.py`에는 고친 부분을 합쳤다
- `scripts/ops/`: `run_training_comparison.py`, `restore_demo.ps1`의 고친 부분
- `docs/training_evidence_2026-12-23/`: 학습 수치와 보고서

모델 파일과 사진은 Git에 없다. 얼굴 찾기 모델 하나만 예외다.

- `models/face_detection_yunet_2023mar.onnx`: [OpenCV가 배포하는 YuNet](https://huggingface.co/opencv/face_detection_yunet)을 고치지 않고 넣었다. MIT이고 라이선스는 옆의 `face_detection_yunet_LICENSE.txt`에 있다

## 6. 통합 저장소에서 새로 만든 것

- 처음 등록: `api/registration.py`, 화면 `ZoneEditors.tsx`, `PointPicker.tsx`, `ApprovalDiff.tsx`
- 사진 올리기와 관리 화면의 고치기: `services/photos.py`, 화면 `DatasetUpload.tsx`, `AdminEditors.tsx`
- 모델이 배운 물건 목록: `model_cards.json`과 `adapters.py`의 `TrainedClassesOnly`
- 사진 백업·복구: `storage_backup.py`
- 평가 사진 정답표 도구: `scripts/bench/q40_manifest.py`, `q40_boxes.py`
- 용어집, 새 평가 질문과 재는 도구: `scripts/bench/glossary_terms_v1.csv`, `llm_human_v1.jsonl`, `eval_glossary.py`. 용어와 질문은 cho 작성자가 새로 썼다
- 촬영분·장소로 다시 나누기: `scripts/dataset/clip_split.py`
- 공개 사진을 학습 목록에 더하기: `scripts/dataset/add_open_photos.py`
- 팔레트와 나무상자를 헷갈리는지 재기: `scripts/training/check_pallet_confusion.py`
- Kaggle 학습 묶음: `scripts/training/kaggle/`
- 무료 코랩에서 이어 가며 Qwen과 YOLO26s 학습하기: `scripts/training/colab/`
- 저장본을 GitHub 릴리스에 올리며 이어서 학습하기: `scripts/training/gh_train.py`, `gh_keeper.py`, `kaggle/qwen_v6_kaggle.ipynb`. 올리는 순서는 A7-1-models의 `restore_kit.zip`에 있는 `backup.py`를 따랐다
- AI-Hub 사진을 외장 디스크에 담고 검사하기, 팀 사진까지 한 번에 받아 합치기: `scripts/dataset/aihub_disk.py`, `get_all_photos.py`
- 저장소에 지금 있는 이미지 전부 한 번에 받기: `scripts/dataset/download_all_images.py`와 시험. 새로 만들었다
- 가상 NVR·CCTV 시연: `scripts/demo/virtual_nvr.py`, `services/virtual_cctv.py`, `virtual_cctv.json`
- 합성 사진과 그 구역 판정 정답: `scripts/dataset/synth/`, `scripts/dataset/sordi_to_yolo.py`. 물건은 Poly Haven(CC0)과 직접 그린 도형이다. 받아 쓰는 [SORDI.ai Industrial Scene 04](https://www.kaggle.com/datasets/sordi-ai/industrial-scene-04-dataset)는 MIT이고 Git에 없다 ([기준](synthetic_data_guide.md))
- 등록한 모습을 재는 실제 사진: `scripts/dataset/eval_registered_look_real.py`로 읽는다. [HOPE](https://huggingface.co/datasets/bop-benchmark/hope)와 [HANDAL](https://huggingface.co/datasets/bop-benchmark/handal)은 CC BY-SA 4.0, [HB](https://huggingface.co/datasets/bop-benchmark/hb)는 CC0다. 재는 데만 쓰고 사진은 Git에 없다
- 3D 평가 영상: `scripts/demo/render3d/`, `virtual_videos.json`. 물건은 Poly Haven(CC0), 작업자와 동작은 Microsoft Rocketbox(MIT) 자료다. 그린 영상과 사진은 `docs/assets/eval_videos/`에 있고 3D 자료 원본은 Git에 없다 ([출처](eval_videos_3d.md#5-자료의-출처))
- 평가 영상으로 만든 하루치 기록: `scripts/demo/demo_day.py`
- 실제 카메라 시험: `scripts/demo/live_cameras.py`, `live_cameras.json`
- 핸드폰 카메라 시험을 한 번에 켜기: `scripts/demo/phone_test.py`
- 메일과 메신저 시험 서버와 설정: `scripts/ops/notify_test_server.py`, `scripts/ops/setup_notify.py`
- 위키 만들기: `scripts/ops/build_wiki.py`
- 시연 카메라: `backend/app/services/demo_scenes.py`, `frontend/src/components/DemoCameras.tsx`, `scripts/demo/build_demo_scenes.py`. giyeop의 그림 카메라를 3D 영상으로 바꿨다
- 문서: 통합 명세, 결정이 필요한 것, 명세와 코드의 차이, 이 문서

## 7. 가져오려 했지만 아직 하지 않은 것

| 출처 | 내용 | 지금 |
|---|---|---|
| cho | 신뢰도 값을 바꿔 가며 재는 도구 (`samples/confidence_sweep.py`) | 합성 평가 사진이 생겼다. 신뢰도 맞추기는 이슈 32에 남아 있다 |
| cheol | 사진 재생기와 가상 시계 | cheol 코드는 쓰지 않았다. 사진을 RTSP로 트는 [가상 NVR](virtual_cctv.md)을 새로 만들었고, 가상 시계는 없다 |
| cheol | RF-DETR 학습 자료 변환 (`tools/train/`) | cheol 코드는 쓰지 않았다. 변환은 `scripts/dataset/to_coco.py`, 학습은 `scripts/training/train_rfdetr.py`로 한다 |

일부러 가져오지 않은 것과 이유는 [차용 계획 4절](adoption_plan_2026-12-22.md#4-가져오지-않을-것)에 있다.

## 8. 사용 동의

세 저장소 모두 라이선스 파일이 없어 작성자에게 직접 물었고, 2026-12-24에 **두 사람 모두 동의했다.**

| 작성자 | 동의한 것 | 답한 곳 |
|---|---|---|
| cho | 저장소의 아이디어와 코드를 이 프로젝트 안에서 교육·내부용으로 쓰는 것 | [이슈 53](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/53) |
| cheol | 저장소의 아이디어와 코드를 이 프로젝트 안에서 쓰는 것 | [이슈 54](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/54) |

앞으로 cho나 cheol의 코드를 직접 옮기면 이 문서에 파일과 커밋을 적는다. 이 프로젝트 밖에서 쓰거나 공개·판매하려면 다시 묻는다.

## 9. 커밋 기록

이 저장소로 옮길 때 과거 커밋이 하나로 합쳐졌다. 2026-12-24에 원본 저장소들의 실제 커밋을 `main`에 다시 이었다. **작성자와 날짜는 원본 그대로다.**

| 기록 | 커밋 | 만든 사람 | 원본과 다른 점 |
|---|---|---|---|
| cho 원본 | 5개 (12/19~12/20) | `0802222` | 없음. 커밋 번호도 같다 |
| cheol 원본 | 104개 (12/20~12/22) | `feelosophysics` | 없음. 커밋 번호도 같다 |
| giyeop 원본과 통합 저장소 | 96개 (12/20~12/24) | `giyeop-cody` 41, Claude 46, Codex 8, Arena 1 | 옛 문서의 사람 이름을 담당 이름으로, 개인 메일을 GitHub의 비공개 주소로 바꿨고 옛 PR 번호의 `#`을 뺐다. AI 커밋에는 공동 작성자를 더했다. 그래서 커밋 번호가 다르다 |

- 기록만 이었다. cho와 cheol의 파일이 지금 코드에 들어온 것은 아니다. 무엇을 참고했는지는 3절과 4절에 있다
- 통합한 뒤의 커밋은 대부분 AI(Claude)로 만들었고 작성자도 그렇게 남겼다
- **AI가 만든 커밋 55개에는 결정하고 지시한 사람을 `Co-authored-by`(공동 작성자)로 적었다.** 2026-12-24에 나중에 넣은 것이다. 각 영역을 그 담당이 결정하고 지시했다는 `giyeop-cody`의 설명을 따랐고, [역할](roles.md)의 영역별 담당으로 나눴다
  - `giyeop-cody`: 55개 모두. AI에게 지시한 계정이거나 원본 저장소의 주인이다
  - `0802222`: 19개. 연속 관측 뒤 알림, 질문 조회와 LLM, 일간 보고서, YOLO26s
  - `feelosophysics`: 12개. 판정기, 변화 감지, 재알림, 채점 도구, 컨벤션
  - 두 사람 본인의 확인은 이 기록을 올린 PR의 검토로 받는다. 틀린 것이 있으면 병합하기 전에 고친다
- 병합할 때 **Squash나 Rebase를 쓰면 기록이 다시 사라진다.** `Create a merge commit`을 쓴다

```bash
git shortlog -sn --no-merges
```

## 10. 다시 확인하는 법

이 저장소의 이력은 2026-12-24부터다. 어떤 줄이 giyeop에서 왔는지는 [A7-1-integrated](https://github.com/Codyssey-three-channel/A7-1-integrated)의 커밋 이력에 남아 있다. 아래 명령도 그 저장소에서 실행한다. `12d669b`와 그 앞의 커밋이면 giyeop 원본이다.

```bash
git blame -w backend/app/services/geometry.py
```

합친 뒤 바뀐 파일은 이렇게 본다.

```bash
git diff --stat 12d669b HEAD
```
