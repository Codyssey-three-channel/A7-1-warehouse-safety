# 학습 PC 없이 이어 가기: 코랩과 외장 SSD

2026-12-27부터 윈도우 학습 PC를 쓸 수 없다. **Qwen은 무료 코랩으로 옮기고, AI-Hub 사진은 외장 SSD에 한 번만 담아 둔다.**

| | 어디서 | 까닭 |
|---|---|---|
| Qwen v6 학습 | 무료 코랩 | 학습 자료가 모두 지어낸 질문이라 밖에 올려도 된다 |
| AI-Hub 사진을 쓰는 학습과 채점 | 외장 SSD를 꽂은 **국내 컴퓨터** | AI-Hub 사진은 국외로 내보낼 수 없다. **코랩과 Kaggle에 올리지 않는다**([까닭](kaggle_training_guide.md#1-ai-hub-사진은-kaggle에-올리지-않는다)). 구글 드라이브도 같다 |
| 공개 사진과 합성 사진을 쓰는 학습 | 코랩이나 Kaggle | 지금처럼 한다([Kaggle 안내](kaggle_training_guide.md)) |

## 1. Qwen을 코랩에서 학습하기

**[노트북 열기](https://colab.research.google.com/github/Codyssey-three-channel/A7-1-warehouse-safety/blob/main/scripts/training/colab/qwen_v6.ipynb)**

1. 런타임 → 런타임 유형 변경 → **T4 GPU**
2. 런타임 → **모두 실행**. 드라이브 연결을 허용한다. 드라이브에 10GB쯤 비워 둔다
3. 4번 칸에 전체 시간이 나온다. 탭을 열어 둔다
4. **끊기면 1번과 2번을 똑같이 다시 한다.** 드라이브에 저장한 곳부터 이어서 한다
5. 끝나면 드라이브의 `a7-qwen-v6/qwen4b_v6_result.zip`을 내려받아 비공개 저장소 `A7-1-models`의 릴리스에 올린다. Ollama용으로 바꾸고 채점하는 일은 [윈도우 안내 5절](qwen_windows_guide.md#5-평가)과 같고, GPU 없는 컴퓨터에서도 된다(느리다)

- 처음에 30단계를 돌려 되는 설정을 고른다. 16비트, 4비트 차례로 해 본다. 고른 설정은 드라이브에 남아 다음에도 같다.
- 이어서 할 파일은 40분쯤마다 드라이브의 두 자리에 번갈아 적는다. 갑자기 끊기면 마지막 저장 뒤 한 시간쯤이 사라질 수 있다.
- 무료 코랩은 GPU와 쓸 수 있는 시간을 약속하지 않는다. GPU를 못 고르면 몇 시간 뒤에 다시 한다. 계속 안 되면 [Kaggle로 옮긴다](#qwen을-kaggle에서).
- **걸리는 시간:** T4에서 한 단계에 45초쯤 걸렸다(2026-12-27, 16비트, GPU 메모리 9.2GB). 처음 모델에서 시작하면 1,197단계에 15시간, `v3`에서 시작하면(4절) 798단계에 10시간쯤이다.

| 증상 | 할 일 |
|---|---|
| `GPU가 없습니다` | 런타임 유형을 T4로 바꾼다. 고를 수 없으면 무료 사용량을 다 쓴 것이다 |
| `드라이브에 저장하지 못했다` | 드라이브의 여유 공간을 늘리고 **휴지통을 비운다**. 학습은 멈추지 않는다 |
| `다른 설정이나 자료로 학습한 것이다` | T4가 아닌 GPU를 받았을 수 있다. 런타임을 끊고 T4로 다시 한다 |
| `정해 둔 v6 자료와 다르다` | 학습하지 말고 이슈 65에 글을 남긴다 |

## 2. RF-DETR은 어떻게 하나

AI-Hub 사진으로 하던 원래 학습은 10번째 에폭의 중간에서 멈췄다. 9번까지의 저장본과 기록이 비공개 저장소의 `checkpoints-2026-12-25`에 있다.

| 에폭 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 검증 mAP50 | 82.6 | 96.7 | 97.1 | 97.1 | 97.1 | 97.1 | 97.0 | 96.9 | 96.9 |
| 검증 mAP50-95 | 73.2 | 84.4 | 87.0 | 85.2 | 87.5 | **89.7** | 88.7 | 88.7 | 84.8 |

- **권장: 원래 학습은 여기서 끝내고 6번째 에폭의 모델(`1226-0239_rfdetr-checkpoint_best_ema.pth`)을 쓴다.** 물건을 찾는 점수(mAP50)는 3번째부터 그대로다. 지금 모자란 것은 AI-Hub에 없는 물건(말통, 나무상자, 손수레)과 우리 카메라의 각도라서, 같은 사진으로 더 돌려도 채워지지 않는다. 네모를 더 꼭 맞게 그리는 점수(mAP50-95)는 더 오를 수 있다.
- **합성 사진은 빼지 않는다.** 가까이서 찍은 실제 손수레 39개에서 놓친 수가 21개에서 14개와 9개로, 통째로 나무인 상자 55개에서는 32개에서 26개와 3개로 줄었다. 다만 물류 창고의 손수레와 자키는 25개 중 24개에서 22개로 거의 그대로였다. **합성만 더 만들기보다 실제 사진을 더하는 것이 먼저다**([이슈 44](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/44)).
- 그래도 이어서 학습하려면 NVIDIA GPU가 있는 국내 PC에 SSD를 꽂고 3절의 마지막 차례를 한다.

### 말통과 소화기를 두 모델에 가르치기

| 모델 | 말통과 소화기를 배웠나 |
|---|---|
| RF-DETR (실험 모델) | **배웠다.** 실제 공개 사진 51장에서 말통 20개 중 4개, 소화기 16개 중 2개를 놓쳤다(신뢰도 0.5, "나" 모델). 이 51장으로 에폭도 골라서 점수가 후하다 |
| YOLO26s | 말통은 배운 적이 없고 소화기는 촬영분 하나뿐이다. **아래 노트북으로 가르친다** |

**[YOLO26s 노트북 열기](https://colab.research.google.com/github/Codyssey-three-channel/A7-1-warehouse-safety/blob/main/scripts/training/colab/yolo26s_new_items.ipynb)**

**2,494장**(공개 사진 167장을 3번씩, 합성 1,993장)을 지금 쓰는 YOLO26s에 더 가르치고, 전과 후를 같은 사진 네 묶음으로 잰다. RF-DETR이 배운 2,134장에 [나무 틀을 얹은 상자 360장](https://github.com/Codyssey-three-channel/A7-1-models/tree/main/synthetic-crate-frame-train-2026-12-28)을 더한 것이다(2026-12-29). **노트북을 모두 실행하고 GitHub 코드만 넣으면 된다.** 사진은 노트북이 비공개 저장소에서 받아 `pack_new_items.py`로 묶고, 모델과 점수는 릴리스 `training-yolo26s-new-items`에 올린다. 끊기면 똑같이 다시 해서 이어 간다.

- 합성이 79.9%라 "합성은 30%까지"라는 규칙의 예외인 **실험**이다. RF-DETR은 나무 틀 360장을 배우지 않아, 나무상자 점수로 두 모델의 우열을 말하지 않는다. 서비스에 넣기 전에 AI-Hub 사진 909장으로 사람과 상자를 잊지 않았는지 잰다(3절).
- **실제 말통 사진이 41장뿐인 것은 그대로다.** 대부분 물을 긷는 야외 사진이다. 핸드폰으로 위에서 내려다본 말통과 소화기 사진을 더하는 것이 가장 도움이 된다.

## 3. AI-Hub 사진을 외장 SSD에 담기

**명령 하나로 학습에 썼거나 쓰려고 모은 사진을 모두 받고, 학습에 쓰기로 한 것은 자료 하나로 합친다.** 디스크는 **exFAT**으로 만들면 윈도우와 맥에서 모두 쓴다.

| 받는 것 | 장수 | 어디서 |
|---|---:|---|
| 말통, 소화기, 나무상자, 팔레트 공개 사진 | 218 | 비공개 저장소 `A7-1-models` |
| 학습용 합성 사진 (SORDI 553장 포함) | 1,993 | 같은 저장소 |
| 평가용 합성 사진. **학습 목록에는 넣지 않는다** | 540 | 같은 저장소 |
| AI-Hub 창고 사진. 지난 학습과 같은 사진만 고른다 | 16,880 | AI-Hub |
| **받아만 두는 것:** 나무상자·말통·소화기 합성(`synthetic-3class-2026-12-30`). 학습에 쓸지 정하지 않았다 | 1,500 | `A7-1-models` |
| **받아만 두는 것:** SORDI Scene04 전체(MIT, 9.6GB). 위의 합성 30% 규칙 때문에 다 넣지 않는다 | 48,501 | Kaggle 공개 자료 |
| **받아만 두는 것:** Roboflow 공개 자료 6개(CC BY 4.0). 이슈 116에서 4,246장을 고르기 **전의 원본**이라 더 많고, 물건 번호도 자료마다 다르다 | 받아 봐야 안다 | Roboflow |
| **받아만 두는 것:** 직접 찍은 사진. `--add`로 더한다 | - | 아래 |

받아만 두는 것은 `<디스크>/extra_photos`에 담고 학습 목록에는 넣지 않는다.

**준비**

- 국내 인터넷, AI-Hub 이용 승인(3개월)과 API 키, 디스크 여유 230GB(120GB쯤 받는다), 파이썬 3.11 이상
- 학습 재현 자료 zip (팀 드라이브). 지난 학습과 같은 사진을 고르는 데 쓴다. 처음 한 번만 적는다
- Roboflow 계정(무료)의 API 키. 없으면 물을 때 엔터를 눌러 건너뛰고, 나중에 다시 하거나 브라우저로 받아도 된다
- 비공개 저장소: [GitHub CLI](https://cli.github.com)를 깔아 둔다(윈도우 `winget install GitHub.cli`, 맥 `brew install gh`). 로그인하지 않았으면 스크립트가 8글자 코드를 보여 준다. 아니면 [저장소](https://github.com/Codyssey-three-channel/A7-1-models)의 **Code → Download ZIP**과 [SORDI zip](https://github.com/Codyssey-three-channel/A7-1-models/releases/tag/synthetic-sordi-extinguisher-cart-2026-12-25)을 받아 다운로드 폴더에 둔다

**맥** (저장소 폴더에서. `caffeinate`는 받는 동안 잠들지 않게 한다)

```bash
python3 -m venv .venv-photos
```

```bash
.venv-photos/bin/python -m pip install pillow pyyaml
```

```bash
caffeinate -i .venv-photos/bin/python scripts/dataset/get_all_photos.py --disk /Volumes/A7 --selection ~/Downloads/<재현 자료>.zip
```

**윈도우** (절전을 끈다)

```powershell
python -m pip install pillow pyyaml
```

```powershell
python -X utf8 scripts/dataset/get_all_photos.py --disk E:\ --selection "$HOME\Downloads\<재현 자료>.zip"
```

- AI-Hub와 Roboflow의 API 키는 물을 때 붙여 넣는다. 화면과 파일에 남지 않는다.
- **멈추면 같은 명령을 다시 한다.** 다 받은 것은 건너뛴다. AI-Hub는 묶음 4개로 오는데, 받다가 끊긴 묶음은 처음부터 다시 받는다.
- **다른 컴퓨터에 꽂았을 때도 같은 명령을 한 번 한다.** 사진을 확인하고 바뀐 경로를 고친다. 새로 받지 않는다.
- AI-Hub를 빼고 먼저 받으려면 `--skip-aihub`, Scene04나 Roboflow를 빼려면 `--skip-scene04`, `--skip-roboflow`, 저장소에 사진이 늘었으면 `--refresh`를 붙인다.
- **다른 사진도 함께 담으려면** `--add 이름=어디`를 붙인다. 폴더, zip, `kaggle:계정/자료`를 쓸 수 있고 여러 번 적어도 된다. 예: `--add my-photos=~/Pictures/warehouse`. 비공개 Kaggle 자료는 [Kaggle CLI](https://github.com/Kaggle/kaggle-api)에 로그인해 두거나 zip으로 받아 적는다. 다시 담으려면 `extra_photos` 안의 그 폴더를 지운다.
- 현장에서 직접 찍은 사진은 이 디스크에만 둔다. GitHub, Kaggle, 코랩에 올리지 않는다.
- 전에 쓰던 윈도우 PC를 켤 수 있으면 `--old C:\A7-1\data\filtered_dataset`을 붙인다. AI-Hub에서 다시 받지 않는다.
- 끝난 뒤 자리가 모자라면 `aihub510_index`와 `aihub510_full`을 지워도 된다. 학습에는 쓰지 않는다.

**결과는 `<디스크>/all_photos/dataset.yaml` 하나다.** 사진을 또 복사하지 않고 목록으로 합친다.

| | 학습 | 검증 |
|---|---:|---:|
| AI-Hub 창고 | 12,040장 | 4,840장 |
| 공개 사진 | 167장을 10번씩 | 51장 (`open_val.yaml`로 따로 잰다) |
| 합성 | 1,993장 (**13%**. 30%까지라는 규칙 안이다) | 없음 |

YOLO는 `train_yolo.py --data`에 이 파일을 준다. RF-DETR은 먼저 바꾼다.

```bash
python scripts/dataset/to_coco.py --data <디스크>/all_photos/dataset.yaml --output <디스크>/all_photos_coco
```

**꽂은 뒤에 할 수 있는 일**

- **채점은 GPU 없는 맥에서도 된다.** 학습에 없던 909장으로 재는 명령은 [비교 문서 3절](rfdetr_comparison.md#3-학습-pc에서-할-일)의 ⑤와 ⑥이고, ⑥에 `--device cpu`를 붙인다.
- **원래 학습을 이어서 할 때:** 비공개 저장소에서 `1226-0311_rfdetr-last.ckpt`를 받아 이름을 `last.ckpt`로 바꾸고 `runs/rfdetr_comparison/rfdetr/`에 넣는다. 그다음 [비교 문서 3절](rfdetr_comparison.md#3-학습-pc에서-할-일)의 한 줄 명령을 `--dataset "<SSD>/filtered_dataset"`으로 돌리면 이어서 한다.

**지킬 것:** SSD의 사진을 다른 사람에게 넘기지 않는다. AI-Hub는 받은 사람만 쓰게 하므로, 다른 팀원이 쓰려면 각자 신청해서 받는다([까닭](kaggle_training_guide.md#1-ai-hub-사진은-kaggle에-올리지-않는다)).

## 4. GitHub에 저장하며 이어서 학습하기

**GPU가 있는 아무 컴퓨터에서나 같은 명령으로 이어서 한다.** GitHub CLI(`gh`)로 비공개 저장소 `A7-1-models`에서 저장본을 받고, 학습하는 동안 40분마다 새 저장본을 올린다. 멈추거나 컴퓨터를 옮기면 같은 명령을 다시 한다.

| | Qwen | RF-DETR |
|---|---|---|
| 시작하는 모델 | 전에 학습한 `v3` ([이슈 65](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/65)에서 정함). `--start base`를 붙이면 처음 모델 | 창고 사진으로 배운 6번째 에폭 |
| 학습 자료 | v6 질문 3,187개. 저장소의 프로그램이 만든다 | 3절의 `all_photos`. 창고 사진에 말통, 소화기, 나무상자, 손수레를 섞은 것 |
| 돌릴 곳 | 코랩, Kaggle, 또는 어떤 GPU든 | SSD를 꽂은 GPU PC나 **국내** GPU 서버. **코랩은 안 된다** (AI-Hub 사진) |
| 저장본이 있는 릴리스 | `training-qwen4b-v6-from-v3` (`--start base`면 `training-qwen4b-v6`) | `training-rfdetr-all-photos` |

**Qwen을 코랩에서: [노트북 열기](https://colab.research.google.com/github/Codyssey-three-channel/A7-1-warehouse-safety/blob/main/scripts/training/colab/qwen_v6_github.ipynb)**. 구글 드라이브 대신 GitHub에 저장한다. `v3`에서 시작해 학습률을 반으로 낮추고 자료를 두 번만 돈다. 1절의 노트북은 처음 모델에서 시작해 세 번 돈다. **둘 중 하나만 쓴다.** 1절의 것으로 이미 시작했으면 그대로 끝낸다.

토큰을 만들 필요가 없다. 노트북을 돌리면 1번 칸에 **여덟 글자 코드와 주소**가 나온다(`gh auth login`의 기기 코드). 주소를 열어 코드를 넣고, `A7-1-models`에 쓸 수 있는 GitHub 계정으로 15분 안에 허용한다. 코랩이 새 컴퓨터를 주면 코드를 다시 넣는다.

이 로그인은 **그 계정이 볼 수 있는 저장소 모두에** 권한이 있다. 코랩 화면을 남과 함께 쓰지 않는다. 다 끝나면 GitHub의 [연결된 앱](https://github.com/settings/applications)에서 GitHub CLI를 끊을 수 있다. 다른 컴퓨터의 `gh` 로그인도 함께 풀린다.

### Qwen을 Kaggle에서

코랩의 무료 시간을 다 썼을 때 쓴다. **[노트북 파일](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/blob/main/scripts/training/kaggle/qwen_v6_kaggle.ipynb)**을 내려받아 Kaggle의 **File → Import Notebook**으로 올린다. 로그인과 저장하는 곳은 코랩 것과 같아서, 코랩에서 하던 곳부터 이어진다. 저장본이 여러 곳에 있으면 **가장 많이 배운 것부터** 한다. GPU 두 개에 질문을 나눠 계산해 한 단계가 23초쯤이다(하나로는 45초).

1. 전화번호를 인증한 Kaggle 계정이 있어야 한다. **Settings**에서 Accelerator를 **GPU T4 x2**, Internet을 **On**으로 한다
2. **Save Version → Save & Run All (Commit)**. 화면을 닫아도 돈다
3. 돌고 있는 버전의 **Logs**에 나온 코드로 GitHub에 로그인한다. `단계부터 이어서 한다`가 나오면 탭을 닫아도 된다
4. 시간이 다 되어 끊기면 2번부터 다시 한다

**채점한 때의 모델은 지우지 않고 남긴다.** 200, 399(1에폭), 599, 798단계(2에폭)에서 확인용 점수를 재고, 그때의 모델을 릴리스에 `step00399_adapter_model.safetensors`처럼 올린다. 점수는 `step00399_score.json`에 있다. 이어서 할 저장본은 20단계마다 만들고, 새것이 올라가면 옛것을 지운다.

**GPU PC나 서버에서** (저장소 폴더, 파이썬 3.11 이상. 먼저 `gh auth login`)

```bash
python -m pip install torch==2.8.0 torchvision==0.23.0 --index-url https://download.pytorch.org/whl/cu126
```

```bash
python -m pip install -r scripts/training/requirements-compare.txt
```

```bash
python scripts/training/gh_train.py rfdetr --disk <SSD>
```

- GPU 메모리가 모자라면 `--batch 2`를 붙인다. 이어서 할 때도 똑같이 붙인다.
- 최대 12에폭이고 4번 동안 나아지지 않으면 먼저 멈춘다. 에폭은 창고 검증 4,840장과 공개 검증 51장을 함께 써서 고른다. 창고 검증에는 말통이 없어, 그것만 쓰면 새 물건을 배우기 전의 모델이 뽑힌다.
- 끝나면 전과 후를 다섯 묶음으로 잰다. **`runs/rfdetr_all/scores/warehouse/scores.md`에서 사람과 상자를 전보다 많이 놓치면 바꾸지 않는다.** 이 909장은 학습에 없던 촬영분이다.
- Qwen을 코랩이 아닌 곳에서 하려면 `backend/requirements.txt`와 `scripts/training/qwen/requirements.txt`를 설치하고 `gh_train.py qwen`을 한다. RF-DETR과는 다른 가상 환경을 쓴다.

**지킬 것**

- **한 번에 한 컴퓨터에서만 돌린다.** 둘이 함께 돌리면 저장본이 서로 섞인다.
- 올리는 것은 모델과 학습 기록뿐이다. 사진과 라벨은 올리지 않는다. 저장소가 비공개가 아니면 시작하지 않는다.
- 남이 주인인 해외 서버(vast.ai 등)에는 `gh`로 로그인하지 않는다. 그런 곳에서는 1절처럼 GitHub 없이 한다.

## 5. 확인한 것과 못 한 것

| 확인한 것 (2026-12-27, GPU 없는 리눅스) | 결과 |
|---|---|
| 채점한 때의 모델을 올리다가 끊긴 뒤 다시 올리기, 옛 저장본을 지울 때 남아 있는지 | 다시 올라갔고, 지워지지 않았다 (가짜 `gh`) |
| 아주 작은 모델로 실제 학습 코드를 돌리다가 강제로 끄고, 학습 폴더를 지운 뒤 다시 실행 | 저장한 20단계부터 이어졌다 |
| 파이썬 3.13(지금 코랩의 버전)에서 필요한 패키지의 버전이 서로 맞는지 | 맞는다 |
| 지금 받은 v6 자료가 PR 107, 110을 합친 뒤의 자료와 같은지 | 글자까지 같다 |
| 사진 모두 받기: 팀 사진은 진짜 저장소에서, AI-Hub는 장수가 같은 가짜 자료(39,083장)로. 바꾸기와 고르기 중에 한 번씩 강제로 끔 | 같은 명령으로 이어져 끝까지 갔고 RF-DETR용으로도 바뀌었다 |
| GitHub에 저장하며 이어서 학습하기: 작은 자료와 가짜 GitHub로 두 학습을 돌리다가, 올린 직후 강제로 끄고 폴더를 지운 뒤 다시 실행. RF-DETR은 진짜 시작 모델, Qwen은 아주 작은 모델 | 올린 저장본부터 이어져 끝까지 갔다 |

진짜 코랩의 T4에서 Qwen 학습과 GitHub 백업은 100단계까지 됐다(2026-12-27). 그 저장본을 이어받아 **진짜 Kaggle의 T4 두 장에서 798단계까지 끝냈다**(2026-12-28). RF-DETR은 외장 SSD의 사진으로 맥(CPU)에서 학습하고 있다. NVIDIA GPU에서는 아직 해 보지 못했다.
