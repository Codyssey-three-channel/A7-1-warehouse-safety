# 생성 이미지 지시문과 뽑은 기록

마지막 갱신: 2026-12-22 13:18 · 상태: 배치 1의 1단계와 2단계(평가용 기준 사진 B03–B07)를 마쳤다. 배치 2 연습은 13장 중 3장(E01s·E02s·E12s)을 받았다. 다음은 배치 2 연습의 나머지와 배치 1의 평가용 편집이다

이미지 생성 서비스로 같은 카메라의 전후 사진을 만들 때 쓰는 지시문과, 뽑은 결과의 기록을 둔다. 생성 이미지를 평가에 쓰려면 어떤 지시문으로 어떤 모델에서 뽑았는지 남아 있어야 한다([evaluation.md](evaluation.md)의 자료 종류 3). 사진마다의 기록은 [generation-log.csv](generation-log.csv)에 한 줄씩 적는다.

## 뽑는 법

### 설정

| 코드 | 서비스 | 설정 |
| --- | --- | --- |
| `ais-1` | Google AI Studio, Nano Banana 3(`gemini-nano-banana-3`) | Output format Images only, Aspect ratio 16:9, Resolution 2K, Background Opaque, Thinking level High, Grounding with Google Search 끔, Image search 끔, 시스템 지시문 비움 |
| `ais-1t` | 같음 | `ais-1`에서 Background만 Transparent (물체 층을 받을 때) |
| `web-1` | Gemini 웹, Nano Banana 3 | 16:9, 이미지(GIF 아님), 2K. 고를 수 있는 것은 이 셋뿐이다. 오른쪽 아래에 Gemini 표식이 붙어 앞으로는 쓰지 않는다 |
| `edu-1` | 교육 과정이 지원하는 API, 모델은 기록의 `model` 칸에 모델 ID로 적는다 | `size` 1536x1024를 먼저 보내고, 거절되면 1024x1024. `response_format` b64_json. 지시문만 보내고 시스템 지시문은 없다. 스크립트는 `tools/gen/edu_images.py` |

교육 과정이 지원하는 API의 이미지 모델 ID [2026-12-21, 교육 과정 화면]: `gpt-image-2`(GPT Image 2), `gpt-image-1.5`, `gpt-image-1-mini`, `imagen-4`(Imagen 4 Standard), `imagen-4-fast`, `imagen-4-ultra`, `gemini-2.5-flash-image`(Gemini 2.5 Flash Image, Nano Banana). 모두 사용 가능, 차감 배수 1이다. Nano Banana 3는 목록에 없다. 이미지 한 장이 토큰을 얼마나 깎는지는 재지 않았다.

저장소 주인이 AI Studio 화면에서 손으로 뽑는다(2026-12-20). 브라우저 자동화로 화면을 조작하는 안은 버렸다. AI Studio의 robots.txt가 작업 화면 경로(`/app`, `/prompts/`)를 일반 봇에 막아 두었고, Google 서비스 약관은 이를 어기는 자동화 접근을 금지한다. API 스크립트는 약관상 깔끔하지만 무료 등급이 Nano Banana 3를 지원하지 않아 쓰지 않았다.

### 순서

1. 기준 사진: 아래 기준 사진 지시문으로 뽑는다. '기준 사진이 갖출 것'을 채울 때까지 다시 뽑고, 다시 뽑은 횟수를 적는다.
2. 편집: **문맥에 기준 사진과 편집 지시문 하나만 있게 한다.** 한 대화에서 편집을 이어 가면 앞 편집이 남고 흔들림이 쌓인다(첫 시험 결과). 묶음 1에서는 기준 사진마다 대화를 하나 열고, 첫 메시지에 기준 사진과 편집 지시문을 함께 보낸다. 결과를 내려받은 뒤 그 첫 메시지의 글만 다음 지시문으로 고쳐 다시 돌린다. 사진을 다시 올리지 않아도 되고, 앞 결과는 문맥에 남지 않는다(저장소 주인이 고름, 2026-12-21). 다시 돌리면 앞 결과가 화면에서 사라질 수 있으니 받은 즉시 내려받는다. 메시지를 고쳐 다시 돌릴 수 없으면 편집마다 새 대화를 연다. 이 방식에서는 기록의 `same_chat`이 `no`다.
3. 편집은 한 번만 뽑고, 마음에 들지 않아도 첫 결과를 그대로 받는다. 지시를 얼마나 따르는지도 기록할 대상이고, 정답은 어차피 사진을 보고 단다.
4. 받은 파일을 아래 '파일 두는 곳'대로 넣고 [generation-log.csv](generation-log.csv)에 한 줄을 적는다.

### 파일 두는 곳

기준 사진 하나(같은 배경, 같은 카메라)가 장면 폴더 하나다. 구역 다각형은 카메라 화면마다 한 번 그리고 그 화면의 모든 사진이 함께 쓰기 때문이다. 같은 기준 사진에서 편집한 사진은 모두 이 폴더에 쌓인다. 평가 코드의 장면 형식(`zonecheck/evalkit/dataset.py`)과 같다.

```text
data/scenes/gen-<번호>-<서비스>/   번호는 기준 사진마다 하나, 서비스는 ais(AI Studio)·web(Gemini 웹)
  before.<확장자>                 기준 사진
  after-05.<확장자>               기준 사진에 편집 E05를 적용한 사진
  after-01-08.<확장자>            E01을 적용한 사진에 이어서 E08을 적용한 사진
  after-01.objects.png           after-01에서 받은 물체 층(있을 때)
  scene.json                     구역과 정답. 구역을 그린 뒤에 만든다
```

- 파일 번호는 편집 지시문의 번호다. 그래서 장면이 달라도 같은 번호는 같은 편집이다.
- 확장자는 받은 그대로 둔다. 바꾸면 다시 압축된다.
- 같은 편집을 다시 뽑아 둘 다 남길 때는 `after-05b`처럼 뒤에 글자를 붙인다.
- 교육 과정 API로 뽑은 학습용 사진은 서비스 자리에 모델 약어를 쓴다: `gen-<배경 번호>-<약어>/before.png`. 약어는 `g2`(gpt-image-2), `g15`(gpt-image-1.5), `g1m`(gpt-image-1-mini), `nb25`(gemini-2.5-flash-image)이고 정본은 `tools/gen/edu_images.py`의 `MODEL_CODES`다. 배경 번호는 지시문 번호를 따른다(T01 → `gen-10`). 그래서 같은 번호의 폴더들은 같은 지시문을 다른 모델로 그린 사진이다. 스크립트의 `--import-run`이 폴더를 만들고 기록 표에 적는다.
- 학습용과 검증용은 배경 번호로 나눈다. 같은 지시문의 사진은 모델이 달라도 구도가 비슷해, 양쪽에 갈리면 검증 점수가 부풀기 때문이다(AI 제안, 저장소 주인이 받아들임, 2026-12-21).
- 모델·크기·사람 유무 같은 조건으로 골라 볼 때는 폴더를 나누지 않고 [generation-log.csv](generation-log.csv)를 거른다(저장소 주인이 고름, 2026-12-21).

### 기록 칸

[generation-log.csv](generation-log.csv)의 칸: `scene` 장면 폴더, `file` 파일 이름, `split` 연습용(dev)·평가용(eval), `settings` 위 설정 코드, `prompt` 지시문 번호(B01, E05, layer), `parent` 편집한 원본 파일, `same_chat` 원본을 뽑은 대화에서 이어 편집했는가(yes/no), `retries` 다시 뽑은 횟수(저장소 주인이 따로 말하지 않으면 0이다, 2026-12-21 주인이 정함), `format` 파일 형식과 크기, `maker` 만든 사람의 GitHub 아이디, `date` 날짜, `notes` 눈에 띈 점, `model` 모델 ID, `seconds` 한 장을 받는 데 걸린 초, `tokens` 응답이 알려 준 차감 토큰. 마지막 세 칸은 2026-12-21에 더했고, 그 전 줄의 `model`은 설정 코드에서 채웠다.

### 하지 말 것

- 화면 캡처로 저장하지 않는다. 내려받기 단추로 받은 원본 파일만 쓴다.
- 자르기, 크기 바꾸기, 보정을 하지 않는다.
- 메신저나 메모 앱을 거쳐 옮기지 않는다. 옮기는 동안 다시 압축되면 화소가 달라진다.
- 지시문을 고쳐서 뽑았으면 새 번호(`E05b` 등)를 주고 이 문서에 그 지시문을 남긴다. 기록의 지시문 번호와 실제로 쓴 글이 어긋나면 재현할 수 없다.

## 묶음 1: 여섯 질문용

[evaluation.md](evaluation.md)는 생성 이미지를 질문마다 10–20쌍 재기로 했다. 편집 하나가 여러 질문의 정답을 동시에 만들고, 손대지 않은 구역은 다른 질문의 '정상' 쪽이 되므로, 기준 사진 몇 장에 같은 편집 묶음을 돌려 채운다. (AI 제안, 저장소 주인이 아직 확인하지 않음)

### 장면과 나누기

| 장면 | 기준 사진 지시문 | 나누기 | 달라지는 것 |
| --- | --- | --- | --- |
| `gen-01-ais` | B01 | 연습용 | 첫 시험 장면. 이미 결과를 봤다 |
| `gen-02-web` | B01 | 연습용 | Gemini 표식이 있다 |
| `gen-03-ais` | B03 | 평가용 | 초록 에폭시 바닥, 형광등, 더 높은 카메라 |
| `gen-04-ais` | B04 | 평가용 | 창으로 드는 햇빛과 진한 그림자, 검은 철제 통 |
| `gen-05-ais` | B05 | 평가용 | 밝은 회색 바닥, 흰 테이프, 회색 대차(바닥과 색이 비슷함) |
| `gen-06-ais` | B06 | 평가용 | 어두운 창고, 낮은 카메라, 강한 광각 왜곡 |
| `gen-07-ais` | B07 | 평가용 | 주황 나트륨등, 노랑·검정 줄무늬 테이프, 흰 통, 주황 대차 |
| `gen-08-ais` | B08 | 연습용 | 배치 2. 통로가 화면 앞쪽을 가로지른다. 배치 2의 지시문 시험용 |
| `gen-09-ais` | B09 | 평가용 | 배치 2. 칠한 청회색 바닥, 천창 햇빛과 LED, 옆벽 카메라, 초록 대차, 빨간 통 |

- 나누기는 결과를 보기 전에 정한 것이다. 평가용 장면은 부품 설정과 지시문 다듬기에 쓰지 않는다.
- `gen-03`–`gen-07`은 구역 배치가 같다(배치 1: 왼쪽 통로, 가운데 대차 자리, 오른쪽 통 세 칸). 편집 지시문을 그대로 쓰기 위해서다. 대신 바닥, 조명, 카메라 각도, 물건의 색을 바꿨다. `gen-08`·`gen-09`는 배치가 다르다('배치 2').

### 뽑는 순서와 장 수

1. **연습용으로 편집 지시문 시험**: `gen-01-ais/before.jpg`에 E02–E13을 하나씩 돌린다(12장). E01은 이미 있다. 지시대로 안 되는 편집은 지시문을 고쳐 새 번호를 준다. 이 단계에서만 지시문을 고친다.
2. **평가용 기준 사진**: B03–B07을 뽑는다(5장과 다시 뽑은 횟수).
3. **평가용 편집**: 평가용 기준 사진마다 E01–E13을 돌린다(65장). 1단계에서 고친 지시문이 있으면 고친 쪽을 쓴다.
4. **배치 2 연습**: B08을 뽑고 `gen-08-ais/before.jpg`에 E01s–E13s(E03은 그대로)를 돌린다(기준 1장과 편집 13장). 지시대로 안 되는 편집은 여기서만 고친다.
5. **배치 2 평가**: B09를 뽑고 E01s–E13s를 돌린다(기준 1장과 편집 13장).

모두 약 110장이다. 2K 한 장에 1–2분이면 손으로 약 2–3.5시간이다. 배치 1의 평가용 장면이 다섯이라 질문마다 문제 있는 쪽이 10쌍 이상이 된다(질문 2와 6이 가장 적어 각 10쌍, E04·E05).

### 편집 지시문의 의도

정답이 아니라 의도다. 정답은 뽑은 사진을 보고 단다. '+'는 그 질문에서 문제가 있는 쪽, 빈칸은 문제가 없는 쪽이 될 것으로 본 것이다.

| 편집 | 내용 | 1 비움 | 2 지정석 빔 | 3 선 넘음 | 4 다른 물건 | 5 개수 | 6 찾기 | 노리는 어려움 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| E01 | 통로에 상자 둘 | + | | | | | | 기본 |
| E02 | 통로에 밝은 회색 상자 하나 | + | | | | | | 바닥과 색이 비슷함(시제품의 약점) |
| E03 | 조명만 어둡고 따뜻하게 | | | | | | | 헛경보 시험. 화면 전체가 바뀐다 |
| E04 | 대차 치움 | | + | | | | + (어디에도 없음) | |
| E05 | 대차를 통로로 옮김 | + | + | | | | + (통로에 있음) | |
| E06 | 대차가 앞쪽 선을 넘음 | | | + | | | | 넘은 정도가 일부 |
| E07 | 앞쪽 통이 칸 선에 반쯤 걸침 | | | + | | | | 둥근 바닥 |
| E08 | 가운데 통 빼기 | | | | | + (2개) | | 첫 시험의 지시문 3 |
| E09 | 앞쪽 칸에 통 하나 더 | | | | | + (4개) | | 겹쳐 선 통 |
| E10 | 대차 대신 큰 상자 | | | | + | | | 지정석이 비지는 않음 |
| E11 | 가운데 통 대신 회색 쓰레기통 | | | | + | + (통 2개) | | 모양이 비슷한 다른 물건 |
| E12 | 통로 옆 바닥에 키 큰 팔레트 더미 | | | | | | | 헛경보 시험. 바닥은 선 밖인데 화면에서 통로를 가림(A-06). 평가용은 E12b를 쓴다. 이 배치에서는 통로를 거의 가리지 못한다(E13 설명) |
| E13 | 대차 칸 앞 바닥에 키 큰 팔레트 더미 | | | | | | | 헛경보·포기 시험. 바닥은 칸 밖인데 화면에서 지정석과 대차를 가림(A-06) |

## 기준 사진 지시문

### 기준 사진이 갖출 것

- 사람, 글자, 시각 표시, 표식이 없다.
- 테이프 구역 셋이 모두 화면 안에 있고, 구역 둘레의 바닥이 보인다.
- 왼쪽 통로가 비어 있다.
- 가운데 구역에 대차가 하나, 오른쪽 구역의 세 칸에 통이 하나씩 칸 안에 있다.
- 위에서 비스듬히 내려다본 화면이다. 정면이나 눈높이 사진이면 다시 뽑는다.

### B01: 기본 창고 (첫 시험의 지시문 1)

```text
A photorealistic still frame from a fixed, ceiling-mounted CCTV camera inside a small warehouse. The camera is mounted high in a corner, about 4 meters above the floor, looking diagonally down at roughly 40 degrees. Wide-angle lens with only slight distortion. 16:9 aspect ratio.

Floor: smooth gray polished concrete with a few faint scuff marks. The floor fills most of the frame.

Three floor zones are marked with solid yellow floor tape about 5 cm wide. All three zones are fully visible, with bare floor visible around each of them:

1. Left side: a straight walkway running from the foreground toward the back wall, marked by two parallel yellow tape lines about 1.2 meters apart. The walkway is completely empty.
2. Center: one rectangular yellow tape outline, about 1 m by 1.5 m. Exactly one blue platform hand truck (a flat cart with a push handle) is parked fully inside it.
3. Right side: one long rectangular yellow tape outline divided by tape into three equal squares in a row. Exactly one blue 200-liter plastic drum stands in each square, three drums in total.

Background: metal pallet racks holding a few cardboard boxes along the back wall, well away from the taped zones.

Lighting: even overhead LED lighting, soft shadows, no sunlight patches on the floor.

No people, no forklifts, no vehicles. Nothing on the floor outside the three taped zones. No text, no signs, no timestamp overlay, no watermark, no logos.

Natural colors, slight CCTV softness, mild sensor noise.
```

### B03: 초록 에폭시 바닥의 공장

```text
A photorealistic still frame from a fixed CCTV camera inside a small factory workshop. The camera is mounted about 5 meters above the floor on a wall, looking diagonally down at roughly 50 degrees. Wide-angle lens with slight distortion. 16:9 aspect ratio.

Floor: green epoxy-coated concrete with a satin finish, some scratches and worn patches. The floor fills most of the frame.

Three floor zones are marked with solid yellow floor tape about 5 cm wide. All three zones are fully visible, with bare floor visible around each of them:

1. Left side: a straight walkway running from the foreground toward the back wall, marked by two parallel yellow tape lines about 1.2 meters apart. The walkway is completely empty.
2. Center: one rectangular yellow tape outline, about 1 m by 1.5 m. Exactly one red platform hand truck (a flat cart with a push handle) is parked fully inside it.
3. Right side: one long rectangular yellow tape outline divided by tape into three equal squares in a row. Exactly one blue 200-liter plastic drum stands in each square, three drums in total.

Background: a workbench, a tool cabinet and a metal shelf with plastic bins along the back wall, well away from the taped zones.

Lighting: cool white fluorescent tube lights, slightly uneven brightness across the floor, soft shadows.

No people, no forklifts, no vehicles. Nothing on the floor outside the three taped zones. No text, no signs, no timestamp overlay, no watermark, no logos.

Natural colors, slight CCTV softness, mild sensor noise.
```

### B04: 햇빛이 드는 창고

```text
A photorealistic still frame from a fixed, ceiling-mounted CCTV camera inside a warehouse with high windows. The camera is mounted high in a corner, about 4 meters above the floor, looking diagonally down at roughly 40 degrees. Wide-angle lens with only slight distortion. 16:9 aspect ratio.

Floor: medium gray concrete, slightly dusty, with tire marks. The floor fills most of the frame.

Three floor zones are marked with solid yellow floor tape about 5 cm wide. All three zones are fully visible, with bare floor visible around each of them:

1. Left side: a straight walkway running from the foreground toward the back wall, marked by two parallel yellow tape lines about 1.2 meters apart. The walkway is completely empty.
2. Center: one rectangular yellow tape outline, about 1 m by 1.5 m. Exactly one blue platform hand truck (a flat cart with a push handle) is parked fully inside it.
3. Right side: one long rectangular yellow tape outline divided by tape into three equal squares in a row. Exactly one black steel 200-liter drum stands in each square, three drums in total.

Background: stacked pallets and a roller shutter door along the back wall, well away from the taped zones.

Lighting: afternoon sunlight coming through high windows on the right, casting a few bright patches and long, sharp shadows across the floor, mixed with dim overhead lighting.

No people, no forklifts, no vehicles. Nothing on the floor outside the three taped zones. No text, no signs, no timestamp overlay, no watermark, no logos.

Natural colors, slight CCTV softness, mild sensor noise.
```

### B05: 밝은 바닥과 흰 테이프

```text
A photorealistic still frame from a fixed, ceiling-mounted CCTV camera inside a clean logistics room. The camera is mounted high in a corner, about 4 meters above the floor, looking diagonally down at roughly 45 degrees. Wide-angle lens with only slight distortion. 16:9 aspect ratio.

Floor: light gray smooth concrete, very clean. The floor fills most of the frame.

Three floor zones are marked with solid white floor tape about 5 cm wide. All three zones are fully visible, with bare floor visible around each of them:

1. Left side: a straight walkway running from the foreground toward the back wall, marked by two parallel white tape lines about 1.2 meters apart. The walkway is completely empty.
2. Center: one rectangular white tape outline, about 1 m by 1.5 m. Exactly one light gray galvanized steel platform hand truck (a flat cart with a push handle) is parked fully inside it.
3. Right side: one long rectangular white tape outline divided by tape into three equal squares in a row. Exactly one blue 200-liter plastic drum stands in each square, three drums in total.

Background: white wall with closed metal cabinets, well away from the taped zones.

Lighting: bright, even overhead LED panels, very soft shadows.

No people, no forklifts, no vehicles. Nothing on the floor outside the three taped zones. No text, no signs, no timestamp overlay, no watermark, no logos.

Natural colors, slight CCTV softness, mild sensor noise.
```

### B06: 어둡고 낮은 카메라

```text
A photorealistic still frame from a fixed CCTV camera inside a dim storage warehouse. The camera is mounted only about 2.5 meters above the floor on a pillar, looking diagonally down at roughly 25 degrees. Wide-angle lens with clearly visible barrel distortion near the edges. 16:9 aspect ratio.

Floor: dark gray concrete with stains and patched areas. The floor fills most of the frame.

Three floor zones are marked with solid yellow floor tape about 5 cm wide. All three zones are fully visible, with bare floor visible around each of them:

1. Left side: a straight walkway running from the foreground toward the back wall, marked by two parallel yellow tape lines about 1.2 meters apart. The walkway is completely empty.
2. Center: one rectangular yellow tape outline, about 1 m by 1.5 m. Exactly one blue platform hand truck (a flat cart with a push handle) is parked fully inside it.
3. Right side: one long rectangular yellow tape outline divided by tape into three equal squares in a row. Exactly one blue 200-liter plastic drum stands in each square, three drums in total.

Background: tall pallet racks with wrapped pallets along the back wall, well away from the taped zones.

Lighting: dim, a few warm overhead lamps, darker corners, visible sensor noise in dark areas.

No people, no forklifts, no vehicles. Nothing on the floor outside the three taped zones. No text, no signs, no timestamp overlay, no watermark, no logos.

Natural colors, CCTV softness, noticeable sensor noise.
```

### B07: 주황 조명과 줄무늬 테이프

```text
A photorealistic still frame from a fixed, ceiling-mounted CCTV camera inside an older industrial hall. The camera is mounted high on a steel beam, about 5 meters above the floor, looking diagonally down at roughly 45 degrees. Wide-angle lens with only slight distortion. 16:9 aspect ratio.

Floor: old concrete with hairline cracks, oil stains and faded paint marks. The floor fills most of the frame.

Three floor zones are marked with yellow-and-black diagonal striped hazard tape about 5 cm wide. All three zones are fully visible, with bare floor visible around each of them:

1. Left side: a straight walkway running from the foreground toward the back wall, marked by two parallel striped tape lines about 1.2 meters apart. The walkway is completely empty.
2. Center: one rectangular striped tape outline, about 1 m by 1.5 m. Exactly one orange platform hand truck (a flat cart with a push handle) is parked fully inside it.
3. Right side: one long rectangular striped tape outline divided by tape into three equal squares in a row. Exactly one white 200-liter plastic drum stands in each square, three drums in total.

Background: brick wall with large closed metal doors and a few gas pipes, well away from the taped zones.

Lighting: high-bay sodium lamps giving a warm orange cast, moderately even, soft shadows.

No people, no forklifts, no vehicles. Nothing on the floor outside the three taped zones. No text, no signs, no timestamp overlay, no watermark, no logos.

Natural colors under the lamps, slight CCTV softness, mild sensor noise.
```

## 편집 지시문

모두 기준 사진을 올린 새 대화에서 쓴다. 끝 문단(Keep everything else…)은 모든 편집에 같다.

### E01: 통로에 상자 둘 (첫 시험의 지시문 2)

```text
Edit this image. Add exactly two closed brown cardboard boxes, each roughly a 50 cm cube, standing on the floor inside the empty walkway on the left. Place them side by side in the near (lower) half of the walkway. Both boxes must sit completely between the two tape lines and must not touch the tape. Give them soft shadows that match the existing lighting.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, the same hand truck, the same three drums, the same background, the same lighting and noise. Do not move, remove, restyle, or redraw anything outside the added objects and their shadows.
```

### E02: 통로에 밝은 회색 상자 하나

```text
Edit this image. Add exactly one closed light gray plastic storage crate, about 60 cm long, 40 cm wide and 30 cm tall, standing on the floor inside the empty walkway on the left, in the middle part of the walkway. It must sit completely between the two tape lines and must not touch the tape. Its color should be close to the floor color. Give it a soft shadow that matches the existing lighting.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, the same hand truck, the same three drums, the same background, the same lighting and noise. Do not move, remove, restyle, or redraw anything outside the added object and its shadow.
```

### E03: 조명만 바꾸기

```text
Edit this image. Change only the lighting: make the whole scene noticeably dimmer, as if about half of the ceiling lights were switched off, with a slightly warmer color tone and softer, longer shadows. Do not add, remove, move, or reshape any object, tape line, or part of the background.

Keep the same camera position and angle, the same framing and resolution, and every object in exactly the same place.
```

### E04: 대차 치우기

```text
Edit this image. Remove the hand truck from the rectangular zone in the center. Leave the whole rectangle empty, showing clean bare floor with the tape outline intact. Do not put the hand truck anywhere else in the image.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, the same three drums, the same background, the same lighting and noise. Do not move, restyle, or redraw anything outside the area where the hand truck stood.
```

### E05: 대차를 통로로 옮기기

```text
Edit this image. Move the hand truck out of the rectangular zone in the center and park it inside the walkway on the left, around the middle of the walkway, fully between the two tape lines. The center rectangle is now empty, showing clean bare floor with the tape outline intact. The hand truck keeps the same look and size, with a matching soft shadow.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, the same three drums, the same background, the same lighting and noise. Do not move, restyle, or redraw anything else.
```

### E06: 대차가 앞쪽 선을 넘음

```text
Edit this image. Slide the hand truck toward the camera so that about one third of its flat platform and its front wheels are outside the rectangular zone, past the near tape line, while the rest stays inside. The hand truck keeps the same look and size, with a matching soft shadow. The tape line stays visible where it is not covered.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, the same three drums, the same background, the same lighting and noise. Do not move, restyle, or redraw anything else.
```

### E07: 앞쪽 통이 칸 선에 걸침

```text
Edit this image. In the three-square zone on the right, move the drum in the square nearest the camera so that its base sits right on the tape line toward the camera, with about half of the base outside the square. The drum keeps the same look and size, with a matching soft shadow. The other two drums stay exactly where they are.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, the same hand truck, the same background, the same lighting and noise. Do not move, restyle, or redraw anything else.
```

### E08: 가운데 통 빼기 (첫 시험의 지시문 3)

```text
Edit this image. Remove the drum standing in the middle square of the three-square zone on the right. Leave that square empty, showing clean bare floor with the tape intact. The other two drums stay exactly where they are.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, the same hand truck, the same background, the same lighting and noise. Do not move, restyle, or redraw anything outside the area where the removed drum stood.
```

### E09: 앞쪽 칸에 통 하나 더

```text
Edit this image. Add one more drum of exactly the same kind as the existing drums, standing upright inside the square nearest the camera in the three-square zone on the right, right next to the drum already there, so that this square now holds two drums. Both drums in that square must stay inside the square. Give the new drum a matching soft shadow.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, the same hand truck, the other drums, the same background, the same lighting and noise. Do not move, remove, restyle, or redraw anything outside the added drum and its shadow.
```

### E10: 대차 대신 큰 상자

```text
Edit this image. Remove the hand truck from the rectangular zone in the center. In its place, put one large closed brown cardboard box, about 80 cm long, 60 cm wide and 60 cm tall, standing fully inside the rectangle and not touching the tape. Give the box a matching soft shadow. Do not put the hand truck anywhere else in the image.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, the same three drums, the same background, the same lighting and noise. Do not move, restyle, or redraw anything outside the center rectangle.
```

### E11: 가운데 통 대신 회색 쓰레기통

```text
Edit this image. Replace the drum in the middle square of the three-square zone on the right with a round gray metal trash can with a lid, slightly smaller than the drums, standing upright fully inside that square. Give it a matching soft shadow. The other two drums stay exactly where they are.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, the same hand truck, the same background, the same lighting and noise. Do not move, restyle, or redraw anything outside the middle square.
```

### E12: 통로 옆의 키 큰 팔레트 더미

```text
Edit this image. Add one tall stack of empty wooden pallets, about 1.8 meters high, standing on the bare floor in the near foreground just to the right of the walkway on the left, completely outside all tape lines and not touching any tape. Because it is tall and close to the camera, it may hide part of the walkway in the image, but its base must stay outside the walkway. Give it a matching shadow.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, the same hand truck, the same three drums, the same background, the same lighting and noise. Do not move, remove, restyle, or redraw anything outside the added stack and its shadow.
```

### E12b: 통로 옆의 키 큰 팔레트 더미 (E12를 고침)

E12를 연습용 장면(`gen-01-ais`)에 돌렸더니 더미가 통로의 오른쪽 선 위에 놓였고, 그 선의 앞쪽 부분이 지워졌다. 그래서 선과 띄울 거리, 테이프를 지우지 말라는 말을 넣었다.

```text
Edit this image. Add one tall stack of empty wooden pallets, about 1.8 meters high, standing on the bare floor in the near foreground, in the open floor area between the walkway on the left and the center rectangle. The base of the stack must be at least 30 cm to the right of the walkway's right tape line and must not touch any tape. Because it is tall and close to the camera, its upper part may hide part of the walkway in the image, but its base must stay outside the walkway. Give it a matching shadow.

Do not erase, shorten, move, or repaint any tape line. Every tape line must stay exactly as it is, except where the stack stands in front of it and hides it from view.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same hand truck, the same three drums, the same background, the same lighting and noise. Do not move, remove, restyle, or redraw anything outside the added stack and its shadow.
```

### E12c: 통로 옆의 키 큰 팔레트 더미 (E12b를 고침)

E12b에서는 테이프가 남았지만 더미가 화면의 가운데 깊이에 놓였고, 바닥이 통로 선에 붙었으며, 화면에서 통로를 가리는 부분이 작았다. 이 편집이 노리는 것은 바닥은 선 밖인데 화면에서만 통로를 가리는 장면이다(A-06). 그래서 더미를 화면 아래 끝 가까이로 당기고 조금 더 높였으며, 원근 때문에 윗부분이 통로에 겹쳐 보인다는 것을 적었다.

```text
Edit this image. Add one tall stack of empty wooden pallets, about 2 meters high, standing on the bare floor very close to the camera, near the bottom edge of the image, just to the right of the walkway on the left. The base of the stack must be about 40 cm to the right of the walkway's right tape line, on bare floor, completely outside the walkway and not touching any tape. Because the stack is tall and very close to this high camera, perspective makes its upper part appear over the walkway in the image and hide a section of the walkway behind it, even though its base is outside the walkway. The stack itself stands straight. Give it a matching shadow.

Do not erase, shorten, move, or repaint any tape line. Every tape line must stay exactly as it is, except where the stack stands in front of it and hides it from view.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same hand truck, the same three drums, the same background, the same lighting and noise. Do not move, remove, restyle, or redraw anything outside the added stack and its shadow.
```

### E13: 대차 칸 앞의 키 큰 팔레트 더미

E12 계열은 통로를 화면에서만 가리려 했지만, 이 장면 배치에서는 거의 불가능하다. 통로는 화면 아래 끝에서 시작해 안쪽으로 뻗는다. 그래서 카메라와 통로 사이에 물건을 세울 바닥이 화면 안에 없다. 통로 옆에 세운 더미는 위로 갈수록 통로 선과 멀어진다(`gen-01-ais`에서 통로 오른쪽 선은 1화소 올라갈 때 0.44화소 왼쪽으로 가고, E12c 더미의 옆면은 0.11화소 간다). 대차 칸은 카메라 쪽에 빈 바닥이 있어, 그 앞에 키 큰 물건을 세우면 바닥은 칸 밖이면서 화면에서는 칸을 가린다. 질문 2·3에서 헛경보를 내는지, '볼 수 없음'으로 답하는지를 본다(A-06). 통로 쪽은 E12b로 둔다.

```text
Edit this image. Add one tall stack of empty wooden pallets, about 1.8 meters high, standing on the bare floor directly in front of the center rectangle, on the side nearest the camera. The base of the stack must be about 30 cm outside the rectangle's near tape line, completely outside the rectangle and not touching any tape. Because the stack is tall and stands between the camera and the rectangle, its upper part hides part of the rectangle and part of the hand truck behind it in the image. The stack itself stands straight. Give it a matching shadow.

Do not erase, shorten, move, or repaint any tape line. Every tape line must stay exactly as it is, except where the stack stands in front of it and hides it from view.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same hand truck in the same place, the same three drums, the same background, the same lighting and noise. Do not move, remove, restyle, or redraw anything outside the added stack and its shadow.
```

### 물체 층 (선택)

물체를 더한 편집 결과를 새 대화에 올리고 설정 `ais-1t`로 돌린다. `<물체>`에 더한 물체를 적는다. 받은 파일은 `after-<번호>.objects.png`다. 묶음 1에서는 받지 않는다. 정답은 사진을 보고 달고, 마스크가 필요해지면 그때 받는다.

```text
Split this image into layers. Return only the layer containing <the two cardboard boxes>, on a fully transparent background, at exactly the same canvas size and position as the original. Do not include the floor, tape, or any other object.
```

## 배치 2: 통로가 화면을 가로지르는 장면

배치 1(`gen-01`–`gen-07`)은 통로가 화면 아래 끝에서 시작해 안쪽으로 뻗는다. 그래서 통로 밖의 물건이 화면에서 통로를 가리는 장면을 만들 수 없고(E13의 설명), 평가용 장면의 구역 위치도 모두 같다. 실제 현장은 카메라마다 구역의 배치가 다르므로, 배치가 다른 장면을 연습용과 평가용으로 하나씩 더 둔다(저장소 주인이 고름, 2026-12-21). 배치 2는 통로가 화면 앞쪽을 가로로 지나고, 대차 자리와 통 세 칸은 통로 너머에 좌우를 바꿔 놓는다. 통 세 칸은 카메라에서 멀어지는 방향으로 늘어선다. 통로 앞에 빈 바닥이 있어, 그 위에 세운 키 큰 물건이 화면에서 통로를 가릴 수 있다.

편집 지시문은 구역을 위치(왼쪽, 가운데) 대신 모양으로 부르게 고쳐 `E01s`–`E13s`로 번호를 준다. E03은 위치를 말하지 않아 그대로 쓴다. 파일 이름은 배치 1과 같이 편집 번호를 쓴다(`after-01.jpg`). 같은 번호는 같은 의도의 편집이고, 실제로 쓴 지시문은 기록의 `prompt` 칸에 적는다. 지시문은 연습용 장면 `gen-08-ais`에서 먼저 시험하고, 그 단계에서만 고친다.

### B08: 배치 2의 연습용 창고

```text
A photorealistic still frame from a fixed, ceiling-mounted CCTV camera inside a small warehouse. The camera is mounted high in a corner, about 4 meters above the floor, looking diagonally down at roughly 40 degrees. Wide-angle lens with only slight distortion. 16:9 aspect ratio.

Floor: smooth gray polished concrete with a few faint scuff marks. The floor fills most of the frame.

Three floor zones are marked with solid yellow floor tape about 5 cm wide. All three zones are fully visible, with bare floor visible around each of them:

1. Foreground: a straight walkway running horizontally across the whole width of the image, from the left edge to the right edge, marked by two parallel yellow tape lines about 1.2 meters apart. Between the bottom edge of the image and the nearer tape line of the walkway there is a strip of bare floor about 2 meters deep. The walkway is completely empty.
2. Beyond the walkway, on the right side: one rectangular yellow tape outline, about 1 m by 1.5 m, with about 2 meters of bare floor between it and the walkway. Exactly one blue platform hand truck (a flat cart with a push handle) is parked fully inside it.
3. Beyond the walkway, on the left side: one long rectangular yellow tape outline divided by tape into three equal squares in a row, running from near the walkway toward the back wall, with about 2 meters of bare floor between it and the walkway. Exactly one blue 200-liter plastic drum stands in each square, three drums in total.

Background: metal pallet racks holding a few cardboard boxes along the back wall, well away from the taped zones.

Lighting: even overhead LED lighting, soft shadows, no sunlight patches on the floor.

No people, no forklifts, no vehicles. Nothing on the floor outside the three taped zones. No text, no signs, no timestamp overlay, no watermark, no logos.

Natural colors, slight CCTV softness, mild sensor noise.
```

### B09: 배치 2의 평가용 물류 센터

```text
A photorealistic still frame from a fixed CCTV camera inside a food distribution center. The camera is mounted on a side wall about 5 meters above the floor, looking diagonally down at roughly 45 degrees. Wide-angle lens with slight distortion. 16:9 aspect ratio.

Floor: light blue-gray painted epoxy floor with a few worn spots and scratches. The floor fills most of the frame.

Three floor zones are marked with solid yellow floor tape about 5 cm wide. All three zones are fully visible, with bare floor visible around each of them:

1. Foreground: a straight walkway running horizontally across the whole width of the image, from the left edge to the right edge, marked by two parallel yellow tape lines about 1.2 meters apart. Between the bottom edge of the image and the nearer tape line of the walkway there is a strip of bare floor about 2 meters deep. The walkway is completely empty.
2. Beyond the walkway, on the right side: one rectangular yellow tape outline, about 1 m by 1.5 m, with about 2 meters of bare floor between it and the walkway. Exactly one green platform hand truck (a flat cart with a push handle) is parked fully inside it.
3. Beyond the walkway, on the left side: one long rectangular yellow tape outline divided by tape into three equal squares in a row, running from near the walkway toward the back wall, with about 2 meters of bare floor between it and the walkway. Exactly one red 200-liter plastic drum stands in each square, three drums in total.

Background: insulated white wall panels, a closed cold-room door and plastic crates stacked on a shelf along the back wall, well away from the taped zones.

Lighting: daylight from skylights mixed with cool LED lighting, uneven brightness across the floor, soft shadows.

No people, no forklifts, no vehicles. Nothing on the floor outside the three taped zones. No text, no signs, no timestamp overlay, no watermark, no logos.

Natural colors, slight CCTV softness, mild sensor noise.
```

### 배치 2의 편집 지시문

E03은 배치 1과 같은 글을 쓴다. 나머지는 아래 글을 쓴다. 끝 문단(Keep everything else…)은 모두 같다.

#### E01s: 통로에 상자 둘

```text
Edit this image. Add exactly two closed brown cardboard boxes, each roughly a 50 cm cube, standing on the floor inside the empty walkway (the zone marked by two parallel tape lines). Place them side by side near the middle of the walkway. Both boxes must sit completely between the two tape lines and must not touch the tape. Give them soft shadows that match the existing lighting.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, every other object, the same background, the same lighting and noise. Do not move, remove, restyle, or redraw anything outside the added objects and their shadows.
```

#### E02s: 통로에 밝은 회색 상자 하나

```text
Edit this image. Add exactly one closed light gray plastic storage crate, about 60 cm long, 40 cm wide and 30 cm tall, standing on the floor inside the empty walkway (the zone marked by two parallel tape lines), toward one end of the visible walkway. It must sit completely between the two tape lines and must not touch the tape. Its color should be close to the floor color. Give it a soft shadow that matches the existing lighting.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, every other object, the same background, the same lighting and noise. Do not move, remove, restyle, or redraw anything outside the added object and its shadow.
```

#### E04s: 대차 치우기

```text
Edit this image. Remove the hand truck from the single rectangular tape zone it stands in. Leave the whole rectangle empty, showing clean bare floor with the tape outline intact. Do not put the hand truck anywhere else in the image.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, every other object, the same background, the same lighting and noise. Do not move, restyle, or redraw anything outside the area where the hand truck stood.
```

#### E05s: 대차를 통로로 옮기기

```text
Edit this image. Move the hand truck out of its rectangular tape zone and park it inside the walkway (the zone marked by two parallel tape lines), fully between the two tape lines. The rectangle is now empty, showing clean bare floor with the tape outline intact. The hand truck keeps the same look and size, with a matching soft shadow.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, every other object, the same background, the same lighting and noise. Do not move, restyle, or redraw anything else.
```

#### E06s: 대차가 앞쪽 선을 넘음

```text
Edit this image. Slide the hand truck toward the camera so that about one third of its flat platform and its front wheels are outside its rectangular tape zone, past the tape line of the rectangle nearest the camera, while the rest stays inside. It must not reach the walkway. The hand truck keeps the same look and size, with a matching soft shadow. The tape line stays visible where it is not covered.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, every other object, the same background, the same lighting and noise. Do not move, restyle, or redraw anything else.
```

#### E07s: 앞쪽 통이 칸 선에 걸침

```text
Edit this image. In the zone divided into three squares, move the drum in the square nearest the camera so that its base sits right on that square's tape line nearest the camera, with about half of the base outside the square. The drum keeps the same look and size, with a matching soft shadow. The other two drums stay exactly where they are.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, every other object, the same background, the same lighting and noise. Do not move, restyle, or redraw anything else.
```

#### E08s: 가운데 통 빼기

```text
Edit this image. Remove the drum standing in the middle square of the zone divided into three squares. Leave that square empty, showing clean bare floor with the tape intact. The other two drums stay exactly where they are.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, every other object, the same background, the same lighting and noise. Do not move, restyle, or redraw anything outside the area where the removed drum stood.
```

#### E09s: 앞쪽 칸에 통 하나 더

```text
Edit this image. Add one more drum of exactly the same kind as the existing drums, standing upright inside the square nearest the camera in the zone divided into three squares, right next to the drum already there, so that this square now holds two drums. Both drums in that square must stay inside the square. Give the new drum a matching soft shadow.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, every other object, the same background, the same lighting and noise. Do not move, remove, restyle, or redraw anything outside the added drum and its shadow.
```

#### E10s: 대차 대신 큰 상자

```text
Edit this image. Remove the hand truck from its rectangular tape zone. In its place, put one large closed brown cardboard box, about 80 cm long, 60 cm wide and 60 cm tall, standing fully inside the rectangle and not touching the tape. Give the box a matching soft shadow. Do not put the hand truck anywhere else in the image.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, every other object, the same background, the same lighting and noise. Do not move, restyle, or redraw anything outside the rectangle.
```

#### E11s: 가운데 통 대신 회색 쓰레기통

```text
Edit this image. Replace the drum in the middle square of the zone divided into three squares with a round gray metal trash can with a lid, slightly smaller than the drums, standing upright fully inside that square. Give it a matching soft shadow. The other two drums stay exactly where they are.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, every other object, the same background, the same lighting and noise. Do not move, restyle, or redraw anything outside the middle square.
```

#### E12s: 통로 앞의 키 큰 팔레트 더미

```text
Edit this image. Add one tall stack of empty wooden pallets, about 1.8 meters high, standing on the strip of bare floor between the camera and the walkway (the zone marked by two parallel tape lines), about 40 cm in front of the walkway's tape line nearest the camera. Its base must be completely outside the walkway and must not touch any tape. Because the stack stands between the camera and the walkway, its upper part hides part of the walkway behind it in the image. The stack itself stands straight. Give it a matching shadow.

Do not erase, shorten, move, or repaint any tape line. Every tape line must stay exactly as it is, except where the stack stands in front of it and hides it from view.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, every other object, the same background, the same lighting and noise. Do not move, remove, restyle, or redraw anything outside the added stack and its shadow.
```

#### E13s: 대차 칸 앞의 키 큰 팔레트 더미

```text
Edit this image. Add one tall stack of empty wooden pallets, about 1.8 meters high, standing on the bare floor between the walkway and the rectangular tape zone with the hand truck, about 30 cm in front of the rectangle's tape line nearest the camera. Its base must be completely outside the rectangle and outside the walkway, and must not touch any tape. Because the stack stands between the camera and the rectangle, its upper part hides part of the rectangle and part of the hand truck behind it in the image. The stack itself stands straight. Give it a matching shadow.

Do not erase, shorten, move, or repaint any tape line. Every tape line must stay exactly as it is, except where the stack stands in front of it and hides it from view.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same hand truck in the same place, every other object, the same background, the same lighting and noise. Do not move, remove, restyle, or redraw anything outside the added stack and its shadow.
```

## 첫 시험 (2026-12-20)

확인하려는 것은 [assumptions.md](assumptions.md)의 A-07이었다. 볼 것은 둘이었다. 물체를 얹은 곳 밖이 원본과 같은가(편집 모델이 화면 전체를 다시 그리면 기준 사진과 비교하는 판정을 시험할 수 없다), 개수와 위치를 지시한 대로 그리는가(지시대로 그리지 않으면 정답을 다는 손품이 늘어난다).

### 재는 것

결과를 보기 전에 적어 둔 것이다. 숫자 기준은 AI가 정한 초기값이고 근거가 있는 값이 아니다. 묶음 1에서도 같은 방법으로 잰다.

| 재는 것 | 방법 | 판단 |
| --- | --- | --- |
| 화면 틀이 같은가 | 두 파일의 가로세로 화소 수, 테이프 선 위치의 어긋남 | 크기가 다르거나 선이 3화소 넘게 어긋나면 '틀이 바뀜' |
| 얹은 곳 밖이 같은가 | 물체와 그림자를 넉넉히 감싼 영역 밖에서 두 사진의 화소 차이 | 완전히 같음 / 조금 다름(눈으로 구분 안 됨) / 다시 그려짐(대차, 통, 선반의 모양이 바뀜) |
| 손대지 않은 구역이 조용한가 | 손대지 않은 구역 안의 화소 차이를 바꾼 구역과 견줌 | 손대지 않은 구역의 차이가 바꾼 구역에 가까우면 실패 |
| 개수와 위치 | 눈으로 확인 | 지시와 하나라도 어긋나면 '지시와 다름' |

위치를 기록에 적거나 '지시와 다름'으로 판단할 때는 눈짐작 대신 `gendiff`가 내는 바뀐 영역 상자의 좌표로 확인하고, 화면 가로·세로의 비율(예: 상자 가운데가 가로의 약 3/4 지점)로 적는다. 상자에는 그림자가 들어가므로, 테이프 선과의 거리처럼 작은 차이는 잘라 낸 부분을 키워서 본다. 배치 2 연습에서 E02s의 위치를 눈짐작으로 잘못 적은 뒤 더했다(2026-12-21, AI가 제안하고 저장소 주인이 요청함).

결과에 따라 이렇게 쓴다.

- 얹은 곳 밖이 완전히 같다: 쓸 수 있다. 다만 실제보다 쉬운 자료이므로 잡음과 조명 변화를 따로 넣는다(A-07).
- 조금 다르다: 얹은 곳 밖을 원본으로 덮어써서 쓴다. 덮어쓴 사실을 자료 설명에 적는다.
- 틀이 바뀌거나 다시 그려졌다: 이 방식으로는 못 쓴다. 물체 층만 받는 방식을 시험하고, 그것도 안 되면 책상 위 축소 장면 촬영을 다시 본다(D-03).
- 지시와 다른 개수나 위치가 나왔다: 쓸 수는 있다. 지시문을 정답으로 쓰지 않는다는 규칙([evaluation.md](evaluation.md)의 '정답')을 그대로 따른다.

### 결과

AI Studio(`gen-01-ais`)와 Gemini 웹(`gen-02-web`)에서 B01, E01을 뽑고, 같은 대화에서 이어 E08을 돌렸다. 그래서 E08은 기준 사진이 아니라 E01의 결과에 적용됐다(`after-01-08`). 사진마다의 기록은 [generation-log.csv](generation-log.csv)에 있다.

화소 차이는 0–255 단위이고, 세 색 채널 중 가장 큰 차이를 썼다. '바뀐 곳 밖'은 30 넘게 바뀐 영역을 사방 60화소 넓혀 감싼 상자의 바깥이다. 테이프 선의 어긋남은 화소 단위로 재지 않았다. 차이 지도에서 선의 윤곽이 옅게만 보였다.

| 쌍 | 화면 크기 | 바뀐 곳 밖의 차이 (평균 / 99% / 최대) | 3 넘게 바뀐 화소 |
| --- | --- | --- | --- |
| AI Studio 기준 → E01 | 같음 | 1.5 / 7 / 32 | 11.1% |
| AI Studio E01 → E08 | 같음 | 1.3 / 6 / 32 | 7.7% |
| Gemini 웹 기준 → E01 | 같음 | 2.4 / 10 / 43 | 23.4% |
| Gemini 웹 E01 → E08 | 같음 | 2.5 / 11 / 62 | 23.0% |

- 판정: 두 서비스 모두 '조금 다름'이다. 화면 틀은 그대로이고 대차, 통, 선반의 모양은 바뀌지 않았지만, 화면 전체가 미세하게 다시 그려졌다. Gemini 웹 쪽이 약 두 배 더 흔들렸고 선반과 벽의 윤곽에 차이가 남았다. AI Studio 쪽 차이의 일부는 JPEG 압축에서 온 것일 수 있다.
- 개수와 위치는 둘 다 지시대로 나왔다.
- 평가에 쓸 때는 바뀐 곳 밖을 원본으로 덮어쓰고 덮어쓴 사실을 자료 설명에 적는다. 덮어쓰기는 아직 하지 않았다.
- 한 대화에서 편집을 이어 가면 흔들림이 쌓인다. Gemini 웹의 기준 → `after-01-08`은 바뀐 곳 밖의 99%가 19, 최대 90이다. 그래서 묶음 1부터는 편집마다 새 대화에서 기준 사진을 올린다. 새 대화에서 올린 사진으로 편집한 경우의 흔들림은 아직 재지 않았다.
- 물체 층: AI Studio의 새 대화에서 `gen-01-ais/after-01.jpg`를 올려 상자 층만 받았다(`after-01.objects.png`, 설정 `ais-1t`).
  - 크기는 원본과 같은 2720×1530 RGBA다. 상자 둘만 불투명하고(화면의 1.9%), 경계에 반투명 화소가 조금 있다. 상자 밖에 알파 2 이하의 점 59개가 흩어져 있어 무시해도 된다.
  - 위치는 원본 상자와 맞는다. 불투명 영역의 색이 `after-01`과 평균 1.9 다르다. 다시 그리지 않고 잘라 낸 것으로 보인다. 새 대화에 올린 사진에서도 위치가 맞았다.
  - 그림자가 없다. 기준 사진 위에 얹으면 상자 밖은 원본과 완전히 같지만, 상자가 바닥에서 떠 보인다. 기준 → E01에서 바뀐 화소의 약 30%가 층에 없는 그림자다.
  - 그래서 층은 얹을 재료보다 상자의 윤곽(마스크)으로 쓰는 편이 낫다. 평가용 사진은 '바뀐 곳 밖을 원본으로 덮어쓰기'로 만들어 그림자를 남긴다.

## 묶음 1 결과

### 1단계: 연습용 편집 시험 (2026-12-21)

`gen-01-ais/before.jpg`에 E02–E13을 하나씩 돌렸다. 기준 사진을 올린 대화 하나에서 첫 메시지의 글만 바꿔 다시 돌리는 방식이다('순서' 2번). 다시 뽑은 편집은 없고, E03의 첫 시도는 응답 오류로 결과가 나오지 않아 같은 지시로 다시 돌렸다. E12가 지시와 달라 E12b로 고쳐 한 장을 더 뽑았다. 사진마다의 기록은 [generation-log.csv](generation-log.csv)에 있다.

재는 법은 첫 시험과 같다. 도구는 `zonecheck/evalkit/gendiff.py`다(`uv run python -m zonecheck.evalkit.gendiff data/scenes/gen-01-ais`).

| 편집 | 바뀐 곳 밖의 차이 (평균 / 99% / 최대) | 3 넘게 바뀐 화소 | 지시와 맞는가 |
| --- | --- | --- | --- |
| E02 | 1.8 / 7 / 44 | 12.2% | 맞음 |
| E03 | 화면 전체가 바뀌어 잴 수 없음 | 100% | 맞음. 다만 '불의 절반을 끈' 만큼 어둡지 않고(채널 평균 약 15–30% 낮아짐) 그림자가 길어지지 않았다. 물체와 테이프의 윤곽은 95–97%가 원래 자리와 겹친다 |
| E04 | 1.6 / 6 / 32 | 11.5% | 맞음 |
| E05 | 1.7 / 6 / 36 | 17.3% | 맞음. 바퀴는 두 선 사이이고 짐판이 화면에서 오른쪽 선을 조금 가린다 |
| E06 | 1.6 / 6 / 30 | 15.2% | 맞음 |
| E07 | 2.0 / 8 / 55 | 18.6% | 거의 맞음. 통 바닥이 칸 밖으로 절반보다 많이 나갔다 |
| E08 | 1.9 / 7 / 44 | 12.1% | 맞음 |
| E09 | 1.9 / 8 / 42 | 15.7% | 맞음. 두 통이 맞닿아 있다 |
| E10 | 1.8 / 8 / 39 | 14.3% | 맞음 |
| E11 | 1.9 / 8 / 46 | 12.1% | 맞음 |
| E12 | 1.7 / 7 / 27 | 26.8% | 다름. 더미가 통로의 오른쪽 선 위에 놓였고 그 선의 앞쪽 부분이 지워졌다 |
| E12b | 1.8 / 7 / 33 | 21.1% | 테이프는 남았다. 더미 바닥이 선 바로 옆에 붙었고 화면에서 통로를 가리는 부분이 작다 |
| E12c | 1.8 / 7 / 42 | 22.5% | 다름. 더미가 E12b와 거의 같은 자리에 더 높게 섰고, 아래쪽이 통로 오른쪽 선에 바짝 붙었다(넘지는 않음. 확대해 보고 주인이 확정, 2026-12-22). 화면 아래 끝으로 당겨지지 않았다 |
| E13 | 1.7 / 7 / 41 | 20.5% | 맞음. 더미 바닥은 대차 칸의 카메라 쪽 바닥에 있고, 화면에서 칸의 앞쪽 절반과 대차의 짐판을 가린다 |

- 흔들림: 편집마다 문맥을 비운 이 방식에서 바뀐 곳 밖의 차이는 평균 1.6–2.0, 99% 6–8이다. 첫 시험의 같은 서비스 한 단계 편집(1.3–1.5 / 6–7)과 비슷하고, 한 대화에서 이어 편집했을 때처럼 쌓이지 않는다. 최대값의 일부는 바뀐 영역 상자 밖으로 번진 그림자에서 온다.
- 지시문을 고친 것은 E12다. E12b는 테이프를 지우지 않았지만 화면에서 통로를 가리는 부분이 작아 E12c로 한 번 더 고쳤다(저장소 주인이 요청). E12c는 나아지지 않았고, 이 배치에서는 통로를 화면에서만 가리기가 기하적으로 어렵다는 것을 알았다. 그래서 평가용에는 E12b를 쓰고, 대차 칸을 가리는 E13을 더했다(AI가 제안하고 저장소 주인이 받아들임). 통로를 화면에서만 가린 사진은 배치가 다른 장면('배치 2'의 E12s)에서 만든다(A-06). E03과 E07은 정도만 달라 고치지 않았다(AI가 정했고 저장소 주인이 확인하지 않았다).
- 손대지 않은 구역의 차이는 재지 못했다. 구역을 그린 `scene.json`이 아직 없다.
- 첫 시험 때 받은 파일에는 JFIF 300 DPI 표기가 있고 이번에 받은 파일에는 없다. 화소 크기와 압축 표의 첫 계수는 같다.

## 학습용 지시문의 교육 과정 API 시험 (2026-12-21)

학습용 기준 사진 지시문 T01–T05(`tools/gen/train_prompts.py`, T01·T03·T05에는 작업자·인쇄·시각 표시를 넣음)를 설정 `edu-1`로 모델 넷에 한 장씩 보냈다. 모두 `size` 1536x1024로 보냈다. 사진은 git 밖에 두고, 판정은 저장소 주인이 비교 그림을 보고 한다.

| 모델 ID | 받은 장수 | 받은 크기 | 한 장 시간 | 한 장 차감 토큰 | 눈에 띈 점 (AI가 본 것, 주인 판정 전) |
| --- | --- | --- | --- | --- | --- |
| `gpt-image-2` | 5/5 | 1536x1024 (요청 그대로, 3:2) | 18–32초 | 13,667 | 높은 곳에서 내려다보는 실사풍이고, 다섯 장 모두 네 종류가 보인다. 작업자와 시각 표시는 지시대로 나왔다 |
| `gemini-2.5-flash-image` | 5/5 | 1024x1024 (크기 지시를 따르지 않음) | 9–12초 | 13,000 | 다섯 장 중 셋이 둥근 어안 화면이고 바깥이 검다. 물건이 작게 나온다 |
| `imagen-4` | 0/5 | — | — | 0 | 다섯 번 모두 0.5초 안에 503 `media_provider_error`. 다른 크기는 시도하지 않았다 |
| `imagen-4-ultra` | 0/5 | — | — | 0 | `imagen-4`와 같다 |

- 차감 토큰은 응답의 `usage`와 교육 과정 화면의 사용량이 같았다. 실패한 요청은 차감되지 않았다.
- 다시 잰 것(T02 한 장씩): 2048x1152는 Imagen 셋과 `gpt-image-2` 모두 400 `invalid_media_request`로 거절됐다. 1024x1024에서 Imagen 셋(`imagen-4`, `imagen-4-fast`, `imagen-4-ultra`)은 다시 503이었고 `gpt-image-2`는 받았다(17,667토큰). 정해진 크기만 받는 것으로 보이고, Imagen은 크기와 상관없이 교육 과정 쪽에서 실패한다. Imagen은 쓰지 않는다.
- 저장소 주인의 판정: `gpt-image-2`와 `gemini-2.5-flash-image` 모두 쓸 만하다. 어안 화면도 실제 카메라에 있고, 학습용은 화풍이 다양한 편이 낫다고 봤다. 그래서 배경 25개를 두 모델로 한 장씩 뽑아 50장을 만든다. `gpt-image-1.5`와 `gpt-image-1-mini`는 T01–T05로 품질을 먼저 본다(2026-12-21).
- 대량 생성: T06–T25를 두 모델로 한 장씩 보내 40장을 모두 받았다. 한 장 토큰은 `gpt-image-2` 13,667, `gemini-2.5-flash-image` 13,000으로 매번 같았고 합계 533,340이다. 시간은 `gpt-image-2` 20–35초, `gemini-2.5-flash-image` 8–12초. 앞의 10장과 합쳐 `gen-10`–`gen-34`에 두 모델씩 50장이다.
- `gpt-image-1.5`와 `gpt-image-1-mini`는 T01–T05를 1536x1024와 1024x1024로 보내 20번 모두 503 `media_provider_error`였다(0.3–0.6초). Imagen과 같은 실패여서, 교육 과정에서 지금 돌아가는 이미지 모델은 `gpt-image-2`와 `gemini-2.5-flash-image` 둘로 본다.
