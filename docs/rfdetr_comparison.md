# YOLO26s와 RF-DETR 비교

- **지금 상태:** **RF-DETR 학습이 10번째 에폭의 중간에서 멈췄고 학습 PC를 더 쓸 수 없다**(2026-12-27). 저장본으로 [어떻게 이어 가는지](colab_training_guide.md#2-rf-detr은-어떻게-하나)를 적었다. 학습에 없던 909장으로 채점했다: 사람은 두 모델 모두 거의 다 찾고, 손수레는 RF-DETR이 덜 놓친다. 새 물건을 더 가르친 RF-DETR은 초록색 상자를 거의 찾지 못하게 됐다. 표는 이슈에 있다([이슈 44](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/44)).
- **2026-12-30에 RF-DETR만 쓰기로 했다**(giyeop 작성자). YOLO26s는 더 학습하지 않는다. 직접 찍은 핸드폰 사진 39장의 물건 134개 가운데 RF-DETR은 40개, YOLO26s는 0개를 찾았다([이슈 44](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/44)). **현장에서 충분하다는 뜻은 아니다.** 셋 중 둘은 놓친다. 아래 글은 비교할 때 쓴 것이라 그대로 둔다.

## 1. 구조가 다른데 비교해도 되나

된다. 비교에서 맞춰야 하는 것은 구조가 아니라 **하는 일과 시험 조건**이다. 두 모델 모두 사진에서 물건을 찾아 **네모, 이름, 신뢰도**를 내놓는다. 우리 구역 판정은 이 결과만 쓰므로 어느 쪽을 끼워도 같은 자리에 들어간다.

| | YOLO26s | RF-DETR Small |
|---|---|---|
| 하는 일 | 물건 찾기 | 물건 찾기 |
| 구조 | 합성곱(CNN) 중심 | 트랜스포머. 사진 전체를 함께 본다 |
| 강점 | 작고 빠르다 | 공개 시험 점수가 높다 |
| 크기 (파라미터) | 940만 개 | 3,210만 개 |
| 기본 입력 | 640 | 512 |
| 라이선스 | AGPL-3.0 | Apache-2.0 |
| COCO mAP50-95 ([RF-DETR 공식 표](https://github.com/roboflow/rf-detr#readme)) | 47.7 | 53.0 |

공개 점수는 우리 물건과 우리 카메라에서 잰 것이 아니다. 참고만 한다.

## 2. 공정하게 비교하는 방법

| 맞추는 것 | 방법 |
|---|---|
| 학습 사진 | 같은 `dataset.yaml`을 쓴다. RF-DETR용으로는 정답의 형식만 바꾼다 |
| 가장 좋은 에폭 고르기 | 둘 다 같은 검증 사진 4,840장으로 고른다 |
| 채점 사진 | 둘 다 학습하지 않은 촬영분의 909장 |
| 채점 계산 | `score_detectors.py` 하나로 둘 다 센다 |
| 신뢰도 | 모델마다 0.5의 뜻이 다르다. **헛것 수를 똑같이 맞춘 뒤 놓친 수를 비교한다** |
| 우연 | 촬영분 단위로 다시 뽑아 차이의 95% 범위를 낸다 |

학습 설정(학습률, 사진 바꾸기, 입력 크기)은 똑같이 맞추지 않는다. 구조가 달라 맞는 값이 다르므로 각 모델의 권장값에 가깝게 쓴다. 그래서 이 비교는 "구조의 우열"이 아니라 **"우리가 실제로 쓸 두 모델 중 무엇이 덜 놓치나"**를 본다.

## 3. 학습 PC에서 할 일

**짧게 하는 법:** ①로 환경을 만든 뒤 아래 한 줄이 ②~⑥을 차례로 한다. 멈추면 같은 명령을 다시 실행한다. 끝난 단계는 건너뛰고 학습은 끝난 에폭부터 이어서 한다. 사진 수가 지난번과 다르면 학습 전에 멈춘다. 시간을 미리 알고 싶으면 ③을 먼저 한다.

```powershell
.venv-compare\Scripts\python scripts/training/run_rfdetr_comparison.py --dataset "<filtered_dataset>" --yolo models/yolo26s_best_epoch67_run87.pt
```

GPU 메모리가 모자라면 `--batch 2`, 그래도 모자라면 `--save-memory`를 더한다. 결과는 `runs/rfdetr_comparison/`에 생긴다.

저장소 폴더의 PowerShell에서 차례로 실행한다. `<filtered_dataset>`은 지난번 학습에 쓴 `filtered_dataset` 폴더다.

**① 환경 만들기.** 지난번 환경을 건드리지 않게 새로 만든다.

```powershell
py -3.12 -m venv .venv-compare
```

```powershell
.venv-compare\Scripts\python -m pip install torch==2.8.0 torchvision==0.23.0 --index-url https://download.pytorch.org/whl/cu126
```

```powershell
.venv-compare\Scripts\python -m pip install -r scripts/training/requirements-compare.txt
```

**② 자료 바꾸기.** 사진은 복사하지 않는다.

```powershell
.venv-compare\Scripts\python scripts/dataset/to_coco.py --data "<filtered_dataset>\dataset.yaml" --output runs/coco
```

사진 수가 학습 12,040장, 검증 4,840장이어야 한다.

**③ 1에폭만 돌려 시간과 메모리를 잰다.** 처음에 미리 학습된 가중치(약 390MB)를 받는다.

```powershell
.venv-compare\Scripts\python scripts/training/train_rfdetr.py --data runs/coco --output runs/rfdetr_try --epochs 1
```

끝에 나오는 `minutes`에 50을 곱하면 가장 오래 걸릴 때의 시간이다. 10에폭 동안 나아지지 않으면 먼저 멈춘다. 메모리 오류가 나면 `--batch 2`를 붙이고, 그래도 나면 `--save-memory`를 더한다.

**④ 학습.** ③에서 붙인 옵션을 똑같이 붙인다. 디스크를 3GB쯤 쓴다.

```powershell
.venv-compare\Scripts\python scripts/training/train_rfdetr.py --data runs/coco --output runs/rfdetr
```

중간에 멈췄으면 끝난 에폭부터 이어서 한다.

```powershell
.venv-compare\Scripts\python scripts/training/train_rfdetr.py --data runs/coco --output runs/rfdetr --resume
```

**⑤ 채점할 사진 고르기.** 학습에 없던 촬영분만 고른다. 909장이 나와야 한다.

```powershell
.venv-compare\Scripts\python scripts/dataset/clip_split.py --dataset "<filtered_dataset>" --output runs/unseen
```

**⑥ 채점**

```powershell
.venv-compare\Scripts\python scripts/training/score_detectors.py --data runs/unseen/dataset.yaml --output runs/score --model "yolo26s=models/yolo26s_best_epoch67_run87.pt@0.25" --model "rfdetr=runs/rfdetr/checkpoint_best_total.pth@0.50"
```

**⑦ 보내 줄 파일:** `runs/score/scores.md`, `runs/score/scores.json`, `runs/rfdetr/train_manifest.json`, `runs/rfdetr/metrics.csv`. 사진과 모델 파일은 Git에 올리지 않는다.

## 4. 결과를 읽고 고르는 법

결과를 보기 전에 정해 둔 기준이다.

| "헛것 수를 맞췄을 때의 놓침" | 판단 |
|---|---|
| RF-DETR이 덜 놓치고, 사람의 95% 범위도 모두 0보다 작다 | RF-DETR을 후보 1순위로 올린다 |
| 95% 범위가 0을 사이에 둔다 | 차이를 말할 수 없다. **YOLO26s를 유지한다** |
| RF-DETR이 더 놓친다 | YOLO26s를 유지한다 |

**이 채점만으로 최종 모델을 정하지 않는다.** 마지막 선택은 [합성 평가 사진](synthetic_data_guide.md#구역-판정을-재는-사진)으로 구역 판정까지 해 보고 한다([방법](change_gate_and_zone_accuracy.md#5-다시-재기)). 그때의 신뢰도는 Q40을 보기 전에 정한 값을 쓴다.

이 채점으로 알 수 없는 것:

- **말통, 나무상자:** 학습 사진이 0장이라 어느 모델도 찾지 못한다.
- **소화기:** 학습에 없던 촬영분에 한 개도 없다.
- **새 장소:** 909장도 학습에 있던 장소에서 찍혔다. 장소까지 나누려면 두 모델을 모두 다시 학습해야 한다([4-2절](training_results_2026-12-23.md#4-2-장소를-나눠-다시-학습한다)). ⑥에서 차이가 뚜렷하지 않으면 이 방법으로 한 번 더 본다.

2026-12-30에 RF-DETR로 바꾸면서 `backend/app/model_cards.json`에 학습 기록을 더하고 서버 이미지에 `rfdetr`를 넣었다. `ultralytics`는 물건을 등록할 때 윤곽을 찾는 MobileSAM 때문에 남겨 두었다.

## 5. 확인한 것과 못 한 것

| 확인한 것 (2026-12-23, GPU 없는 Linux, 합성 사진 36장) | 결과 |
|---|---|
| 형식 바꾸기 → 학습 → 이어서 하기 → 채점 | 끝까지 돌았다 |
| `requirements-compare.txt`와 PyTorch 2.8.0(CPU판)으로 새 환경을 만들어 같은 과정 반복 | 끝까지 돌았다 |
| 채점 도구의 mAP50-95와 각 라이브러리의 자체 점수 | RF-DETR 92.3% / 92.6%, YOLO 99.0% / 99.2%로 비슷하다 |
| 학습한 RF-DETR을 서비스의 탐지기(`RFDETRDetector`)로 열기 | 열리고 물건을 찾는다 |
| 한 장에 걸리는 시간 (CPU 4개, 1920×1080) | YOLO26s 약 0.06초, RF-DETR Small 약 0.17초 |

합성 사진은 색칠한 네모라서 **이 점수로 두 모델의 우열을 말할 수 없다.** 이 시험을 할 때는 Windows와 RTX 4060 8GB에서 도는지, 얼마나 걸리는지 확인하지 못했다. 그래서 ③을 먼저 한다.
