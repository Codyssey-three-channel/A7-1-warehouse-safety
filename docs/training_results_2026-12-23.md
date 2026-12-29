# 학습 결과 (2026-12-23)

AI-Hub 510 사진으로 우리 PC(RTX 4060 8GB)에서 YOLOv8n과 YOLO26s를 학습했다. 이 저장소에는 결과 수치, 설정, 코드만 둔다. **모델 파일과 학습 자료(사진, 라벨)는 Git에 올리지 않는다.**

## 1. 결론

- **지금은 YOLO26s 67번째 에폭(신뢰도 0.25)을 임시로 쓴다.** 2026-12-23 회의에서 모델은 다른 후보와 비교한 뒤 정하기로 했다. 세 모델 중 사람을 가장 적게 놓쳤다. RF-DETR과의 비교나 직접 찍은 평가 사진(Q40)에서 더 나은 모델이 나오면 바꾼다.
- **말통과 나무상자는 찾지 못한다.** 모델에 이름은 있지만 학습 사진이 0장이다. 이 물건의 구역은 "없음"이 아니라 **"점검 불가"**로 기록하고 화면에 경고를 보인다.
- **아래 점수는 현장 성능이 아니다.** 검증 사진의 81%가 학습 사진과 같은 촬영분에서 나왔다([3절](#3-점수를-그대로-믿으면-안-되는-이유)).
- **소화기 100%는 근거가 되지 않는다.** 소화기 사진은 학습용과 검증용이 모두 촬영분 하나에서 나왔다.

## 2. 결과

검증 사진 4,840장. 전체 mAP는 학습 때의 검증 방식으로 잰 값이다.

| 모델 | mAP50 | mAP50-95 | 사진 한 장(GPU) |
|---|---:|---:|---:|
| YOLOv8n (98번째 에폭) | 96.3% | 90.5% | 2.6ms |
| **YOLO26s (67번째 에폭)** | 96.5% | 91.6% | 2.9ms |

신뢰도를 0.25로 고정하고 놓친 것과 헛것을 셌다.

| 물건 | 정답 | YOLO26s 67번째: 놓침 / 헛것 | YOLO26s 87번째: 놓침 / 헛것 |
|---|---:|---:|---:|
| 사람 | 5,202 | **66** / 81 | 70 / 70 |
| 종이 상자 | 4,391 | 203 / 108 | **177** / 85 |
| 손수레 | 823 | **126** / 22 | 129 / 21 |
| 소화기 | 59 | 0 / 0 | 0 / 0 |
| 나무상자, 말통 | 0 | 재지 못함 | 재지 못함 |

상자가 더 중요하면 87번째 에폭이 낫다. 우리 서버 이미지의 CPU 4개에서는 YOLO26s가 사진 한 장에 약 0.12초, YOLOv8n이 0.05초 걸렸다. 30초 주기에는 GPU 없이도 충분하다.

## 3. 점수를 그대로 믿으면 안 되는 이유

학습 목록과 라벨을 직접 세어 확인했다. *촬영분*은 이름에서 장면 번호를 뗀 것이다(예: `L-211211_G18_C_UA-04_001`).

| 확인한 것 | 결과 |
|---|---|
| 검증 사진 중 학습과 같은 촬영분 | 4,840장 중 **3,931장(81%)**. 촬영분 91개 중 70개가 겹친다 |
| 검증에만 있는 장소 | **0곳.** 장소 18곳이 모두 학습에도 있다 |
| 소화기 | 거르기 전 학습 라벨 366개와 검증 59개가 **모두 같은 촬영분 하나**다. 학습에 쓴 21개도 여기서 나왔다 |
| 50장 다시 시험 | 50장 중 38장이 학습과 같은 촬영분이다 |
| 검증 사진의 쓰임 | 학습을 언제 멈출지도 이 사진으로 골랐다 |

AI-Hub가 나눠 준 학습·검증 구분을 그대로 썼고, 우리 검사는 "비슷한 사진"만 걸렀다. 같은 촬영분을 나눠 갖는 것은 확인하지 않았다. 이제 `validate_splits.py`가 경고하고 `clip_split.py`로 다시 나눌 수 있다.

## 4. 다음에 할 일

### 4-1. 지금 모델을 다시 채점한다 (학습한 PC, 몇 분)

학습에 없던 촬영분의 검증 사진 909장(촬영분 21개)만 골라 다시 잰다. 소화기는 0개라 잴 수 없다. 장소는 학습에도 있던 곳이다.

```powershell
python scripts/dataset/clip_split.py --dataset "<filtered_dataset 폴더>" --output "<새 폴더>"
```

```powershell
yolo detect val model="<yolo26s_best_epoch67_run87.pt>" data="<새 폴더>/dataset.yaml" imgsz=640 batch=2 workers=0
```

### 4-2. 장소를 나눠 다시 학습한다

**4-1의 채점과 4-2의 학습을 한 줄로 돌리는 도구가 있다.** 멈추면 같은 명령을 다시 실행한다. 끝난 단계는 건너뛰고 학습은 마지막 에폭부터 이어 간다. 채점에 `pycocotools`가 필요하므로 `scripts/training/requirements-compare.txt`를 설치한 환경에서 돌린다.

먼저 지금 모델을 처음 보는 909장으로 채점한다. 학습하지 않아 금방 끝난다.

```powershell
python scripts/training/run_place_split.py --filtered "<filtered_dataset 폴더>" --yolo models/yolo26s_best_epoch67_run87.pt
```

그다음 장소 세 곳을 빼고 다시 학습하고, 그 장소에서 채점한다. 밤에만 돌리려면 `--max-hours 8`을 붙인다.

```powershell
python scripts/training/run_place_split.py --full "<거르기 전 폴더>"
```

끝나면 나오는 파일 목록만 보내면 된다. 거른 폴더를 `--full`에 넣는 실수는 사진 수로 막는다. 아래는 단계를 하나씩 돌리는 방법이다.

장소를 통째로 검증으로 빼면 "비슷한 사진"을 버릴 필요가 없다. 지난번에 버린 학습 사진 22,175장을 되살릴 수 있다. **거르기 전 데이터**에 쓴다. `F02,G03,G05`를 빼면 사람, 상자, 손수레가 양쪽에 모두 남는다.

```powershell
python scripts/dataset/clip_split.py --dataset "<거르기 전 폴더>" --output "<새 폴더>" --holdout-places F02,G03,G05
```

```powershell
python scripts/training/train_yolo.py --config configs/train/yolo26s_rtx4060.yaml --data "<새 폴더>/dataset.yaml" --output-dir runs/yolo26s_place_split
```

RF-DETR도 같은 사진으로 학습해 비교한다. 순서는 [YOLO26s와 RF-DETR 비교](rfdetr_comparison.md)에 있다.

### 4-3. 없는 물건의 사진을 모은다

| 물건 | 지금 | 필요한 것 |
|---|---|---|
| 말통 | 창고 사진 0장, 공개 사진 41장 | **대부분 물을 긷는 야외 사진이다.** Roboflow `jerrycans`([받는 법](kaggle_training_guide.md))와 직접 찍은 학습용 사진 |
| 소화기 | 촬영분 하나, 공개 사진 67장 | 우리 창고와 비슷한 곳에서 직접 찍은 학습용 사진 |
| 나무상자 | 창고 사진 0장, 공개 사진 78장 | 점검하기로 정했다. 직접 찍은 학습용 사진을 더한다([이슈 44](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/44)) |
| 나무 팔레트 | 공개 사진 35장 | 찾을 물건이 아니다. **나무상자로 잘못 보지 않게** 가르치는 데만 쓴다 |
| 손수레 | 촬영분 12개 | 놓치는 비율이 15%로 가장 높다. 4-2로 사진을 되살린 뒤 다시 본다 |

학습용으로 찍은 사진은 평가 사진(Q40)과 **장소와 날짜를 다르게** 한다.

**공개 사진 218장을 모아 두었다(2026-12-24).** 비공개 저장소 `A7-1-models`의 [`photos-2026-12-24`](https://github.com/Codyssey-three-channel/A7-1-models/tree/main/photos-2026-12-24)(114장), [`photos-pallet-crate-2026-12-24`](https://github.com/Codyssey-three-channel/A7-1-models/tree/main/photos-pallet-crate-2026-12-24)(69장), [`photos-jerrycan-crate-2026-12-24`](https://github.com/Codyssey-three-channel/A7-1-models/tree/main/photos-jerrycan-crate-2026-12-24)(35장) 폴더에 라벨, 출처, 이용 조건(CC BY 2.0, CC BY-SA 2.0)과 함께 있다. 라벨은 AI가 그리고 고쳤고 사람은 아직 확인하지 않았다. 다음 학습에 넣는 순서는 이렇다.

1. 4-2의 `clip_split.py`로 장소를 나눈 목록을 만든다.
2. 사진 저장소를 받는다.

   ```powershell
   git clone https://github.com/Codyssey-three-channel/A7-1-models.git
   ```

3. 목록에 공개 사진을 더한다. 사진이 적어서 한 바퀴에 10번씩 보여 준다(`--repeat`).

   ```powershell
   python scripts/dataset/add_open_photos.py --base "<1의 새 폴더>" --photos "<A7-1-models 폴더>/photos-2026-12-24" "<A7-1-models 폴더>/photos-pallet-crate-2026-12-24" "<A7-1-models 폴더>/photos-jerrycan-crate-2026-12-24" --output "<또 다른 새 폴더>"
   ```

4. 새 폴더의 `dataset.yaml`로 학습한다. 창고 검증 사진은 그대로라서 지금 모델과 점수를 견줄 수 있다. 말통, 소화기, 나무상자는 `open_val.yaml`(51장)로 따로 잰다. 장수가 적으니 참고로만 본다.
5. 팔레트와 나무상자를 헷갈리는지 잰다. 통과하지 못하면 그 모델을 쓰지 않는다.

   ```powershell
   python scripts/training/check_pallet_confusion.py --weights "<새 모델>.pt" --photos "<A7-1-models 폴더>/photos-2026-12-24" "<A7-1-models 폴더>/photos-pallet-crate-2026-12-24"
   ```

**팔레트는 모델의 새 물건으로 넣지 않는다.** 지금 창고 학습 사진에는 팔레트가 표시돼 있지 않다. 새 물건으로 넣으면 창고 사진은 "팔레트가 없다", 공개 사진은 "있다"고 서로 다르게 가르친다. 대신 팔레트 사진을 나무상자 라벨 없이 보여 준다. 팔레트 자리는 `pallets.jsonl`에 남겨 두어, 나중에 창고 사진에도 팔레트를 표시하면 새 물건으로 넣을 수 있다.

통과 기준은 팔레트를 상자로 본 비율 5% 이하, 나무상자를 놓친 비율 30% 이하다. **임시값이다.** 검증용 팔레트가 16개뿐이라 하나만 틀려도 통과하지 못한다. 지금 모델(YOLO26s 67번째)은 팔레트 16개를 나무상자나 종이상자로 본 것이 0개지만, 나무상자를 배우지 않아 40개를 모두 놓친다. 그래서 구분할 줄 안다고 말할 수는 없고, 다시 학습한 뒤에 재야 한다.

RF-DETR과 견주는 학습에는 넣지 않는다. 두 모델이 같은 자료로 배워야 하기 때문이다. 부엌이나 거리 사진이 많아 **우리 창고 사진을 대신하지 못한다.** 가르친 뒤 실제 카메라에서 다시 재기 전까지 "점검 불가"로 적는 기준은 그대로 둔다.

## 5. 모델 넣는 법

**2026-12-30부터 RF-DETR만 쓴다**([이슈 44](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/44)).

1. 비공개 저장소의 [릴리스](https://github.com/Codyssey-three-channel/A7-1-models/releases/tag/training-rfdetr-all-photos)에서 `00096_model__checkpoint_best_total.pth`(128MB)를 받는다. 이름을 `rfdetr_small_best_2026-12-29.pth`로 바꿔 이 저장소의 `models/` 폴더에 넣는다. 이 폴더는 Git에 올라가지 않는다.
2. `.env.prod`를 확인한다. 예시 파일에 이미 적혀 있다.

   ```
   DETECTOR_BACKEND=rfdetr
   DETECTOR_WEIGHTS_PATH=/models/rfdetr_small_best_2026-12-29.pth
   MODELS_DIR=./models
   ```

3. `preflight_check.py`를 돌리면 파일이 있는지, 해시가 맞는지 확인한다.

| 파일 | SHA-256 |
|---|---|
| `rfdetr_small_best_2026-12-29.pth` | `700d43c94e04d1ae974962f626ca3dff2c4ef9799aa1ccde52721970b0e8b120` |
| `yolo26s_best_epoch67_run87.pt` (전에 쓰던 것) | `7115bb4eb363e7ef41aaaa997ff1d31f0461b971fa74e26db73a0dae865dd391` |
| `yolo26s_last_epoch87_run87.pt` | `53a49964d1e72d035e776850931b95edef37372d6ce495fa89620524dbbb8958` |
| `yolov8n_best_epoch98_run100.pt` | `bf480493a0623109872c7e7e2b4ccfdaa3c2ed84c735689ea74c35940c0b6045` |

**윤곽 찾기 모델(MobileSAM)**은 물체를 등록할 때 쓴다. [Ultralytics 배포 파일](https://github.com/ultralytics/assets/releases/download/v8.4.0/mobile_sam.pt)(약 41MB)을 받아 같은 `models/` 폴더에 넣는다. SHA-256은 `6dbb90523a35330fedd7f1d3dfc66f995213d81b29a5ca8108dbcdd4e37d6c2f`이고 `preflight_check.py`가 확인한다.

합성 영상의 사진으로 시험했다. 말통은 맞게 나왔지만 **소화기와 드럼통은 윗부분만 나왔다.** 이럴 때는 화면에서 흰 점을 끌어 고친다. 한 번 찾는 데 CPU로 약 1초 걸린다.

**얼굴 찾기 모델(YuNet)**은 보고서에 넣는 사진의 얼굴을 가릴 때 쓴다. 저장소의 `models/` 폴더에 들어 있어 따로 받지 않는다. [넣는 법과 확인 방법](face_blur_check.md#3-넣는-법)

**새 모델을 만들면** `A7-1-models`에 새 폴더로 올리고 `backend/app/model_cards.json`에 파일 이름, 해시, 물건별 학습 개수를 더한다. 개수가 0인 물건은 모델이 모르는 것으로 처리한다. 기록이 없는 모델은 이름이 있는 물건을 모두 배웠다고 보므로 주의한다.

## 6. 근거와 확인한 것

- 원본 보고서와 수치: [`training_evidence_2026-12-23/`](training_evidence_2026-12-23/) (보고서, 비교 결과, 에폭별 기록, 전체 설정)
- 학습에 쓴 코드: `scripts/training/compare_yolo.py`, `resized_image_cache.py`, `resource_guard.py`, `scripts/dataset/filter_train_near_duplicates.py`, `restore_selected_training_data.py`, `scripts/ops/run_training_comparison.py`
- 받은 두 압축 파일의 해시가 보고서와 같고, 모델 세 개가 우리 탐지기에서 열리는 것을 확인했다. 2절의 수치는 보고서와 근거 파일의 값이다. 사진이 없어 다시 재지 않았다.
- 모델 설명에는 AI-Hub 출처를 적는다. YOLO는 AGPL-3.0이라 공개하거나 판매하게 되면 조건을 다시 본다.
