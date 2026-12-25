# Kaggle 학습 안내 (2026-12-22)

**Roboflow와 합성 사진은 Kaggle에서, AI-Hub 사진은 우리 PC에서 학습한다.**

## 1. AI-Hub 사진은 Kaggle에 올리지 않는다

2026-12-22에 정했다. Kaggle은 해외 서비스이고, AI-Hub 이용정책은 자료를 국외로 내보내려면 수행기관, 한국지능정보사회진흥원(NIA)과 따로 합의하라고 한다. **비공개 데이터셋, 크기를 줄인 사진, YOLO 형식으로 바꾼 사진도 모두 안 된다.** 묶는 프로그램이 막는다.

| 확인한 내용 | 출처 | 확인 정도 |
|---|---|---|
| 국외 반출은 수행기관·NIA와 별도 합의. 승인받지 않은 사람에게 제공하거나 보여 주는 것 금지 | [AI-Hub 이용정책](https://www.aihub.or.kr/intrcn/guid/usagepolicy.do?currMenu=151&topMenu=105) | **원문 확인함**(2026-12-25) |
| 자료로 학습해 만든 모델은 영리·비영리로 자유롭게 쓰고 **배포할 수 있음.** 데이터셋의 정식 이름과 AI 허브(aihub.or.kr)를 출처로 적어야 함. 원본과 단순 가공본은 공유 불가 | [AI-Hub FAQ](https://aihub.or.kr/aihubnews/faq/list.do)의 "영리적(상업적) 목적으로 사용할 수 있나요?" | **원문 확인함**(2026-12-25). 해외 서비스를 따로 말하지는 않음 |
| 클라우드별로 국외 반출을 따로 판정하거나 예외를 승인하는 절차는 운영하지 않음. 국내에서 저장·처리하고 인스턴스의 공인 IP도 국내여야 함. 팀원끼리도 받은 자료를 넘길 수 없고 각자 신청해야 함 | [다른 팀이 AI-Hub 답변을 옮긴 글](https://github.com/AI-X-16-1/AUTUNE/issues/390) | 공식 문서가 아님 |

| 자료 | Kaggle | 학습할 곳 |
|---|---|---|
| Roboflow 공개 자료 4종 (CC BY 4.0), 우리가 만든 합성 사진 | 가능 | Kaggle 또는 우리 PC |
| **AI-Hub 사진으로 학습한 모델 파일** | **가능. 비공개로 올리고 출처를 적는다:** AI 허브(aihub.or.kr)의 "물류창고 내 작업 안전 데이터", 한국지능정보사회진흥원의 사업 결과([이슈 100](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/100)) | Kaggle 또는 우리 PC |
| AI-Hub 510 | **불가** | RTX 4060 8GB PC ([7절](#7-ai-hub-사진은-우리-pc에서-학습한다)) |
| 현장 사진, 평가용으로 찍은 사진(Q40) | 불가 | 우리 PC. 평가 사진은 학습에 쓰지 않는다 |

## 2. 준비

1. Kaggle 계정에서 전화번호를 인증한다. GPU와 인터넷 사용에 필요하다고 알려져 있다.
2. 계정 설정에서 API 토큰을 만들고, 화면의 안내대로 PC에 저장한다. **토큰은 Git, 채팅, 노트북 코드에 넣지 않는다.**
3. 도구를 설치한다.

```bash
pip install kaggle pillow
```

한도는 바뀔 수 있으니 [Kaggle 문서](https://www.kaggle.com/docs/notebooks)에서 다시 확인한다. 2차 자료로 본 값은 GPU 주당 약 30시간, 세션당 12시간, 저장 공간 `/kaggle/working` 20GB다. 비공개 데이터셋의 용량 한도는 확인하지 못했다.

## 3. 보낼 자료 묶기

Roboflow와 합성 자료만 병합한다. AI-Hub 자료가 든 `data/raw`를 그대로 쓰지 않고 폴더를 나눈다.

```bash
python scripts/dataset/download_datasets.py --source all_roboflow --out-dir data/raw/open --version roboflow_fire_extinguisher_z5atr=<N> --version roboflow_cart_detection=<M> --execute --confirm-licenses
```

```bash
python scripts/dataset/remap_and_merge.py --raw-dir data/raw/open --out-dir data/processed/open
```

```bash
python scripts/dataset/validate_splits.py --dataset-dir data/processed/open
```

```bash
python scripts/training/kaggle/pack_for_kaggle.py data/processed/open --out data/kaggle/open --kaggle-id <캐글 사용자 이름>/safety-cv-train-pack
```

마지막 명령은 사진을 긴 변 640px로 줄이고 라벨, 학습 코드와 함께 묶는다. 아래 사진이 하나라도 있으면 아무것도 만들지 않고 멈춘다.

- 출처 기록이 없는 사진, 직접 찍은 사진, 평가용(test) 사진
- AI-Hub 표시가 있는 사진

## 4. 올리기

```bash
kaggle datasets create -p data/kaggle/open -r zip
```

기본이 비공개다. **`-u`(공개)를 붙이지 않는다.** 올린 뒤 데이터셋 화면에서 Private인지 확인한다. 내용을 바꿔 다시 올릴 때는 이렇게 한다.

```bash
kaggle datasets version -p data/kaggle/open -r zip -m "바꾼 내용"
```

## 5. 학습하기

`scripts/training/kaggle/kernel/kernel-metadata.json`에서 `KAGGLE_ID` 두 곳을 본인 사용자 이름으로 바꾼다.

**처음에는 짧게 시험한다.** `kaggle_train.py`의 `MAX_HOURS`를 `"11"`에서 `"0.5"`로 바꿔 올린다. 끝나면 로그에서 에폭 하나에 걸린 시간을 보고 전체 시간을 계산한 뒤 `"11"`로 되돌린다.

```bash
kaggle kernels push -p scripts/training/kaggle/kernel
```

```bash
kaggle kernels status <캐글 사용자 이름>/safety-cv-train
```

끝나면 결과를 받는다.

```bash
kaggle kernels output <캐글 사용자 이름>/safety-cv-train -p runs/kaggle
```

| 파일 (`run/` 아래) | 내용 |
|---|---|
| `train/weights/best.pt` | 학습 중 가장 좋았던 모델 |
| `train_manifest.json` | 설정, 가중치 해시, 끝까지 돌았는지(`finished`) |
| `resume.pt` | 시간이 다 되어 멈췄을 때만 생긴다. 이어서 할 때 쓴다 |

### 12시간 안에 끝나지 않을 때

11시간이 지나면 에폭이 끝날 때 스스로 멈춘다. 이어서 하려면 `kernel-metadata.json`을 고쳐 다시 올린다.

- `id`와 `title`을 새 이름으로 바꾼다. 예: `safety-cv-train-2`
- `kernel_sources`에 앞 실행을 넣는다. 예: `["<캐글 사용자 이름>/safety-cv-train"]`

앞 실행의 `resume.pt`를 찾아 이어서 학습한다. 에폭 수 등은 처음 설정을 따른다.

### GPU

기본은 T4다. T4 2개가 배정돼도 하나만 쓴다. 두 개를 쓰면 시간이 됐을 때 멈추는 기능이 동작하지 않는다. 메모리가 부족하면 `configs/train/baseline_6class.yaml`의 `batch`를 낮추고 3절부터 다시 한다.

## 6. 학습한 뒤

1. `train_manifest.json`의 해시와 받은 `best.pt`를 대조한다. 가중치는 Git에 올리지 않는다.
2. 우리 PC에서 [합성 평가 사진](synthetic_data_guide.md#구역-판정을-재는-사진)으로 비교한다. **평가 사진은 Kaggle에 올리지 않는다.**

   ```bash
   DETECTOR_BACKEND=yolov8 DETECTOR_WEIGHTS_PATH=models/best.pt python scripts/bench/eval_zone_judgment.py photos --manifest q40.jsonl --report-out runs/yolov8n.json
   ```

3. 좋아졌으면 결재를 거쳐 반영한다([운영 절차](external_execution_runbook.md)).
4. 다 쓴 Kaggle 데이터셋은 지운다. 모델 설명에 Roboflow 자료를 만든 사람과 CC BY 4.0을 적는다.

**알아 둘 점**

- 여러 자료를 합치면 클래스마다 라벨이 빠진 사진이 섞인다. 예를 들어 말통 자료에 찍힌 상자에는 상자 라벨이 없어서, 상자를 놓치도록 배울 수 있다. 표본을 눈으로 확인한다.
- `wood_crate`는 AI-Hub 선별본과 Roboflow 4종 모두에 확인된 사진이 없다. 따로 모은 공개 사진 78장([학습 결과 4-3](training_results_2026-12-23.md))이나 합성 사진을 더한다.
- Roboflow와 합성만으로는 AI-Hub를 쓴 것보다 사람과 상자의 사진이 적다. Kaggle 학습은 전체 흐름을 시험하는 것으로 보고, 비교에 쓸 모델은 AI-Hub를 넣어 우리 PC에서 학습한다.

## 7. AI-Hub 사진은 우리 PC에서 학습한다

> 2026-12-23에 첫 학습을 마쳤다([결과](training_results_2026-12-23.md)). 다시 학습할 때는 `configs/train/yolo26s_rtx4060.yaml`(배치 2)과 장소를 나눈 자료를 쓴다.

승인받은 본인의 PC에서만 한다. 받은 자료를 팀원에게 넘기지 않는다. 자료 받기와 변환은 [선별·학습 인수인계](training_handoff.md)의 2절을 따른다.

1. GPU용 PyTorch와 학습 도구를 설치한다([복구 안내](recovery.md)의 `-InstallGpu`). 메모리가 8GB라 배치를 2로 낮춘 설정 `configs/train/yolo26s_rtx4060.yaml`을 쓴다.
2. 30분만 시험해 에폭 하나에 걸린 시간을 본다.

   ```bash
   python scripts/training/train_yolo.py --config configs/train/local_8gb.yaml --data data/processed/aihub510_verified/dataset.yaml --output-dir runs/aihub --max-hours 0.5
   ```

3. 이어서 끝까지 학습한다. 밤에만 돌리려면 `--max-hours 8`을 붙이고, 다음 날 같은 명령을 다시 실행한다.

   ```bash
   python scripts/training/train_yolo.py --config configs/train/local_8gb.yaml --data data/processed/aihub510_verified/dataset.yaml --output-dir runs/aihub --resume runs/aihub/resume.pt
   ```

메모리가 부족하다는 오류가 나면 `batch`를 4로 낮추고 2번부터 다시 한다. 모델 설명에 AI-Hub 출처를 적는다.

## 8. 확인한 것과 못 한 것

- 확인: 컨테이너의 CPU에서 작은 합성 사진 32장으로 묶기 → 학습 → 시간이 되어 멈춤 → 이어서 끝까지 학습하는 흐름을 돌렸다. 자료가 폴더, zip, tar 어느 쪽으로 붙어도 읽는다.
- 못 함: 실제 Kaggle에 올려 보지 않았다. 배치 8이 8GB에 들어가는지도 확인하지 못했다. 우리 PC(RTX 4060 8GB)의 학습은 배치 2로 끝냈다.
- Kaggle 명령은 [공식 CLI 문서](https://github.com/Kaggle/kaggle-cli/tree/main/docs)를 읽고 적었다.
