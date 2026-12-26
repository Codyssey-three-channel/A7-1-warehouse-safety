# 합성 사진 만드는 기준

세 사람이 같은 기준으로 합성 사진과 라벨을 만들기 위한 문서다(2026-12-25, giyeop 작성자가 정하고 맡김). 담당은 이슈 [81](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/81), [82](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/82), [83](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/83)에 있다.

> **숫자는 시작값이다.** 실험으로 얻은 값이 아니라 우리 카메라 높이와 만들 수 있는 양을 보고 정했다. 시험분을 만들어 본 뒤와, 평가 사진으로 효과를 잰 뒤에 고친다.

## 1. 찾을 물건

클래스는 지금의 6개를 그대로 쓴다. 합성은 실제 사진이 모자란 네 가지에 집중한다.

| 물건 | 합성으로 만드나 | 라벨 |
|---|---|---|
| 말통 | **예** | `jerrycan`. 플라스틱 말통, 제리캔, 네모난 금속 캔 |
| 소화기 | **예** | `fire_extinguisher` |
| 나무상자 | **예** | `wood_crate` |
| 대차 | **예** | `hand_cart`. 손수레, 운반수레, 롤테이너, **자키(핸드 파렛트 트럭)** |
| 종이상자, 사람 | 따로 만들지 않는다. 실제 사진이 많다 | 사진에 나오면 `cardboard_box`, `person`으로 **꼭 라벨을 단다** |

**자키는 사진에서 대차로 라벨을 단다.** 비상구를 막은 자키를 놓치지 않기 위해서다. 질문 조회에서는 다른 물건으로 다룬다([이슈 48](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/48)). AI-Hub 자료도 핸드파레트카를 대차로 넣었으므로, 합성만 빼면 라벨이 서로 어긋난다.

**헷갈리는 물건도 함께 놓고, 라벨은 달지 않는다.**

| 찾을 물건 | 함께 놓을 물건 |
|---|---|
| 말통 | 드럼통, 플라스틱 상자, 양동이 |
| 소화기 | 빨간 통, 빨간 배관, 소화전함 |
| 나무상자 | **나무 팔레트**, 나무 판자 |
| 대차 | 나무 팔레트, 선반, 사다리, 바퀴 달린 의자 |

## 2. 얼마나 만드나

한 사람이 만드는 최소량이다.

| 기준 | 학습용 | 평가용 |
|---|---:|---:|
| 장소 | **6곳** | **3곳** (학습용과 다른 곳) |
| 장소마다 카메라 방향 | **4방향** | **4방향** |
| 장소마다 물건 배치 | **15번** | **10번** |
| 물건 종류마다 3D 모양 | **4개** | **2개** (학습용과 다른 것) |
| **사진 수** | 6 × 15 × 4 = **360장** | 3 × 10 × 4 = **120장** |

세 사람을 합치면 학습용 1,080장, 평가용 360장이다. **같은 배치를 네 방향에서 찍은 사진은 서로 비슷하므로**, 다양성은 사진 수가 아니라 배치 수(학습용 270번)로 센다.

## 3. 장소

- 장소가 다르다는 것은 **방의 크기나 모양, 바닥, 벽, 둘레의 물건이 모두 다르다**는 뜻이다. 벽 색만 바꾼 것은 같은 장소다.
- 6곳에 **통로, 비상구 앞, 선반 앞, 넓은 바닥**이 하나씩은 들어간다.
- 조명은 **낮, 밤 형광등, 역광이나 짙은 그림자** 세 가지다. 저마다 사진의 20% 이상이다.

## 4. 카메라

| 항목 | 기준 |
|---|---|
| 방향 | 한 장소에서 4방향. 서로 **45도 이상** 떨어진다 |
| 높이 | 2.2~3.5m. 한 장소에서 두 가지 이상 |
| 가로 화각 | 60도, 75도, 90도 근처의 **3가지**. 한 장소에서 두 가지 이상, 전체로는 저마다 20% 이상 |
| 거리 | 가까이(3m 안), 중간(3~6m), 멀리(6m 넘게)가 저마다 20% 이상 |
| 크기 | 1280 × 720 이상 |

카메라 방향과 별개로 **물건도 돌려 놓는다.** 물건 종류마다 8방향(45도 간격)에서 본 모습이 저마다 5% 이상 나와야 한다. 앞모습만 배우면 뒤나 옆을 놓친다.

## 5. 배치

한 장소에서 배치를 바꿀 때마다 아래 중 **두 가지 이상**을 바꾼다.

- 찾을 물건을 **50cm 이상** 옮긴다
- 30도 이상 돌린다
- 개수를 바꾼다
- 다른 3D 모양이나 색으로 바꾼다
- 가리는 물건을 바꾼다

한 장소의 배치 전체에서 지킬 것은 다음과 같다.

| 항목 | 학습용 15번 가운데 | 평가용 10번 가운데 |
|---|---:|---:|
| 찾을 물건이 하나도 없고 헷갈리는 물건만 있음 | 2번 | 2번 |
| 물건이 일부 가려짐 (20~60%) | 4번 이상 | 3번 이상 |
| 구역 선에 걸침 | 3번 이상 | 2번 이상 |
| 여러 개가 붙어 있거나 쌓임 | 3번 이상 | 2번 이상 |

한 배치가 여러 항목에 들어가도 된다. 맡은 두 물건은 비슷한 횟수로 나오게 한다. 물건이 공중에 뜨거나 서로 파고들지 않게 한다.

## 6. 라벨

- 네모는 물건의 **보이는 부분만** 꼭 맞게 그린다. [평가 사진](q40_test_capture_guide.md)과 같은 규칙이다.
- **사진에 나온 6가지 물건을 모두 라벨링한다.** 내가 맡지 않은 물건도 포함한다. 빠뜨리면 모델이 그 물건을 배경으로 배운다.
- 80% 넘게 가려지거나 네모의 짧은 변이 12픽셀보다 작으면 라벨을 빼지 말고 **배치를 고쳐 다시 뽑는다.**
- 3D 프로그램이 낸 위치를 쓰면 손으로 그리지 않아도 된다. 그래도 **다른 사람이 10%를 골라 본다.** 틀린 라벨이 2%를 넘으면 전체를 다시 본다.

## 7. 기록과 보관

사진 묶음마다 `photos.csv`를 둔다. 이 기록으로 위의 기준을 세어 볼 수 있다.

`image, place, layout, direction, fov, height_m, light, asset_ids, occluded, straddle, maker, split, is_synthetic`

- `split`은 `train` 또는 `synthetic_eval`, `is_synthetic`은 항상 `true`다.
- 학습용과 평가용은 **장소와 3D 모양이 겹치지 않는다.**
- 3D 모양과 바닥, 벽 그림마다 주소와 이용 조건을 `sources.csv`에 적는다. 조건을 모르면 쓰지 않는다.
- 공개 저장소에 올리지 않고 비공개 저장소 `A7-1-models`에 둔다.
- AI-Hub 사진과 현장 사진을 배경으로 쓰거나 외부 생성 서비스에 올리지 않는다.
- 그림 생성 AI로 만든 사진은 이번에는 쓰지 않는다. 물건 모양이 틀리거나 라벨이 어긋나기 쉽다.

## 8. 만드는 순서

1. **시험분 20장**을 먼저 만든다. 장소 1곳, 배치 5번, 4방향이다.
2. 셋이 바꿔 보고 라벨과 모양이 맞는지 확인한다. 필요하면 이 문서의 숫자를 고친다.
3. 나머지를 만든다.
4. 학습용은 세 사람의 것을 모두 모아 **YOLO26s와 RF-DETR에 똑같이** 넣는다.

## 9. 학습과 평가에 쓸 때

- 합성은 학습 사진의 **30%를 넘기지 않는다.** 같은 사진을 여러 번 보여 주면 그 횟수로 센다. 지금의 12,040장에 1,080장을 한 번씩 넣으면 8%, 네 번씩이면 26%, 다섯 번씩이면 31%로 넘는다.
  - **예외:** cheol 작성자가 Kaggle에서 하는 RF-DETR 실험은 학습 사진 대부분이 합성이라 이 제한을 쓰지 않는다([이슈 44](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/44)). 합성 비율을 결과에 적고, 서비스에 쓸 모델과 따로 둔다.
- 합성을 **넣지 않은 것, 15%, 30%**를 견준다([학습 계획](fine_tuning_and_continual_learning_plan.md)). 아래의 합성 평가 사진에서 나아질 때만 쓴다.
- **모델은 합성 평가 사진으로 고른다**(2026-12-25, giyeop 작성자가 정함. 전에는 직접 찍은 사진으로 고르기로 했다). 직접 찍지 않기로 해서 같은 사진으로 견줄 것이 이것뿐이다. **이렇게 고른 모델은 현장 사진으로 재기 전까지 "임시"로만 쓴다.**

> **합성 평가 사진의 점수는 현장 성능이 아니다.** 어느 모델이 나은지 견주는 데만 쓰고, "우리 창고에서 몇 % 맞는다"고 말하지 않는다. 합성으로 학습한 모델은 합성 사진에서 유리하므로, 합성을 넣은 모델과 넣지 않은 모델을 견줄 때는 이 점을 함께 적는다.

- `split` 이름은 `synthetic_eval`을 쓴다. 서버는 합성 사진이 `test`에 들어오는 것을 계속 막는다. 나중에 직접 찍은 사진이 생기면 섞이지 않는다.

### 구역 판정을 재는 사진

물건 다섯 가지를 다섯 경우(제자리, 둘 놓기, 선에 걸침, 선 바로 밖, 멀리 밖)로 놓는다. 장소 3곳, 카메라 4대로 **75배치, 300장**이다([이슈 30](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/30)). 학습용과 장소, 바닥, 3D 모양이 겹치지 않는다. 종이상자만 3D 모양이 하나뿐이라, 학습용 합성 사진에 가리는 물건으로 나온 것과 같다.

```bash
.venv-render/bin/python scripts/dataset/synth/render.py --assets data/raw/render_assets --out data/synthetic/judge --judge --maker giyeop
```

정답은 물건이 바닥에 닿은 자리(cm)로 계산한다. 서버의 판정 코드를 쓰지 않으므로 그 코드의 틀림도 드러난다. 가려져 안 보이는 물건은 묻지 않는다.

```bash
.venv/bin/python scripts/dataset/synth/eval_manifest.py data/synthetic/judge --out data/synthetic/judge/q40.jsonl
```

기준 사진 비교(`ZONE_INSPECTOR=reference`)를 재려면 같은 장소의 **빈 바닥 사진**이 필요하다. 카메라 12대를 조명 세 가지로 그려 36장이다. `--reference-light day`는 카메라마다 낮 사진 한 장만 쓰고, `day night`처럼 여러 개를 적으면 서버와 똑같이 밝기가 가장 비슷한 것을 고른다. `same`은 사진과 조명을 맞춘다. 이 방식은 물건의 종류를 모르므로 `--any-item`으로 "무엇이든 두면 안 되는 구역"의 정답표도 만들어 잰다.

```bash
.venv-render/bin/python scripts/dataset/synth/render.py --assets data/raw/render_assets --out data/synthetic/judge --empty --maker giyeop
```

```bash
.venv/bin/python scripts/dataset/synth/eval_manifest.py data/synthetic/judge --reference data/synthetic/judge/reference --any-item --out data/synthetic/judge/any_day.jsonl
```

모델마다 `eval_zone_judgment.py photos`로 재고 `compare`로 나란히 본다([방법](change_gate_and_zone_accuracy.md#5-다시-재기)). **신뢰도는 이 사진으로 맞추지 않는다.** 학습용 합성 사진으로 맞춘다. 같은 `eval_manifest.py`로 정답표를 만들고 `photos --confidence 0.05 0.1 0.25`로 잰다.

## 10. 만드는 도구

[`scripts/dataset/synth/`](../scripts/dataset/synth/)가 위 기준대로 장소, 카메라, 배치를 정하고 사진과 라벨을 함께 만든다. 네 물건의 3D 모양(학습용 4개, 평가용 2개씩)과 장소 9곳이 들어 있다. 모양은 Poly Haven(CC0)과 직접 그린 도형이다.

```bash
python3.13 -m venv .venv-render && .venv-render/bin/pip install bpy==5.3.1 opencv-python-headless
```

```bash
.venv-render/bin/python scripts/demo/render3d/fetch_assets.py data/raw/render_assets --synth
```

시험분 20장이다. 맡은 물건과 만든 사람을 바꿔 넣는다.

```bash
.venv-render/bin/python scripts/dataset/synth/render.py --assets data/raw/render_assets --out data/synthetic/cart_train --labels hand_cart --split train --maker cho --places t1 --layouts 0-4
```

전부 만들 때는 `--places`와 `--layouts`를 뺀다. 이미 만든 배치는 건너뛰므로 끊겨도 이어서 할 수 있다. 다 만들면 기준을 지켰는지 센다.

```bash
python scripts/dataset/synth/plan.py check data/synthetic/cart_train
```

| 이슈 | 학습용 (`--split train`) | 평가용 (`--split synthetic_eval`) |
|---|---|---|
| [81](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/81) | `--labels jerrycan fire_extinguisher` | `--labels wood_crate` |
| [82](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/82) | `--labels wood_crate` | `--labels hand_cart` |
| [83](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/83) | `--labels hand_cart` | `--labels jerrycan fire_extinguisher` |

- 그래픽카드 없이 CPU 4개로 한 장에 약 30초 걸렸다. 360장이면 3시간쯤이다. `--samples 16`으로 줄이면 빨라지고 사진이 조금 거칠어진다.
- 둘레가 비어 있고 물건이 새것처럼 깨끗해 실제 창고보다 단순하다. 그래서 이 사진으로 잰 점수를 현장 성능으로 읽지 않는다.

## 11. 받아서 쓰는 합성 자료: SORDI.ai

[Industrial Scene 04](https://www.kaggle.com/datasets/sordi-ai/industrial-scene-04-dataset)를 학습에 함께 쓴다(2026-12-25, giyeop 작성자가 정함).

| 항목 | 내용 |
|---|---|
| 양 | 사진 48,501장(8,742 + 39,759), 720p, 약 9.6GB |
| 이용 조건 | MIT (Kaggle 페이지의 표시) |
| 우리가 쓰는 물건 | `fire_extinguisher` → 소화기, `jack`과 `trolley` → 대차 |
| 없는 물건 | 말통, 나무상자. **이 자료로 대신하지 못한다** |

**고른 553장이 비공개 저장소 `A7-1-models`의 `synthetic-sordi-extinguisher-cart-2026-12-25`에 있다.** 그것을 받아 쓰면 4번만 하면 된다.

**한 사람 몫(2절)에 어디까지 치나** (권장): 소화기 210장과 대차 344장은 학습용 **장수에 넣는다.** 같은 가상 방에서 벽과 조명만 바꾼 사진이 많아 **장소, 카메라 방향, 배치 기준은 채우지 못한다.** 그것은 직접 만든 사진으로 채운다. 말통, 나무상자와 평가용은 모두 직접 만든다.

1. Kaggle에 로그인해 받고 압축을 푼다. `data/raw/`는 Git에 올라가지 않는다.
2. 물건 이름과 견본을 본다. `jack`은 자키가 맞다. `dolly`, `electrical_jack`(전동 자키), `stillage`를 대차로 볼지는 여기서 정한다.

   ```bash
   python scripts/dataset/sordi_to_yolo.py inspect data/raw/sordi04 --sheet runs/sordi04.jpg
   ```

3. 600장을 골라 바꾼다. 라벨을 그려 눈으로 보고, 뺄 사진의 `original`을 한 줄에 하나씩 적어 `--drop`으로 주면 뺀다.

   ```bash
   python scripts/dataset/sordi_to_yolo.py convert data/raw/sordi04 --output data/synthetic/sordi04 --limit 600
   ```

4. 학습 목록에 넣는다. 우리가 만든 것과 합쳐 30%를 넘으면 멈춘다.

   ```bash
   python scripts/dataset/add_open_photos.py --base <장소를 나눈 폴더> --synthetic data/synthetic/sordi04 data/synthetic/cart_train --output <새 폴더>
   ```

**조심할 것**

- `dolly`, `electrical_jack`, `stillage`가 나온 사진은 정할 때까지 뺀다(48,501장 가운데 36,855장). 라벨 없이 넣으면 대차를 배경으로 배운다. 정하면 `sordi_to_yolo.py`의 `MAP`으로 옮긴다.
- 가려져 거의 안 보이는 물건에도 라벨이 있다. 짧은 변이 40픽셀보다 작거나, 화면의 절반보다 넓거나, 앞의 물건에 60% 넘게 덮인 네모가 있는 사진은 뺀다. 덮인 정도는 네모로만 어림한다.
- 거울 같은 벽에 비친 물건에는 라벨이 없다. 도구가 걸러 내지 못하므로 눈으로 보고 뺀다.
- 실제 자료 48,501장으로 돌려 봤다(2026-12-25). 이것으로 학습해 보지는 않았다.
