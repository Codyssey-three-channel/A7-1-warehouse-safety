# 생성 이미지 지시문과 뽑은 기록

마지막 갱신: 2026-12-20 19:33 · 상태: 첫 시험을 두 서비스에서 뽑아 쟀다. 결과는 '조금 다름'

이미지 생성 서비스로 같은 카메라의 전후 사진을 만들 때 쓰는 지시문과, 뽑은 결과의 기록을 둔다. 생성 이미지를 평가에 쓰려면 어떤 지시문으로 어떤 모델에서 뽑았는지 남아 있어야 한다([evaluation.md](evaluation.md)의 자료 종류 3).

## 첫 시험: 전후 사진 한 쌍

확인하려는 것은 [assumptions.md](assumptions.md)의 A-07이다. 볼 것은 둘이다.

1. 물체를 얹은 곳 밖이 원본과 같은가. 편집 모델이 화면 전체를 다시 그리면 기준 사진과 비교하는 판정을 시험할 수 없다.
2. 개수와 위치를 지시한 대로 그리는가. 지시대로 그리지 않으면 정답을 다는 손품이 늘어난다.

장면은 구역 셋이 한 화면에 들어가게 잡았다. 비워 둘 통로, 대차 자리, 통 세 개 자리다. 이 기준 사진 하나로 여섯 질문의 장면을 나중에 모두 만들 수 있다.

### 뽑는 순서

1. 이미지 생성 서비스에서 가로 16:9, 고를 수 있는 가장 큰 해상도로 설정한다.
2. 아래 **지시문 1**로 기준 사진을 만든다. '기준 사진이 갖출 것'을 채울 때까지 다시 뽑는다. 다시 뽑은 횟수를 적는다.
3. 기준 사진을 원본 파일로 내려받는다(`before`).
4. **같은 대화에서, 또는 내려받은 파일을 다시 올려서** 아래 **지시문 2**로 편집한다. 한 번만 뽑고, 마음에 들지 않아도 첫 결과를 그대로 내려받는다(`after-01`). 지시를 얼마나 따르는지가 시험 대상이기 때문이다.
5. 여유가 있으면 기준 사진에 **지시문 3**도 한 번 돌려 내려받는다(`after-02`). 같은 대화에서 이어 돌리면 지시문 2의 결과에 적용되니, 기준 사진에서 하려면 새 대화에 기준 사진을 올린다.
6. 아래 '파일 두는 곳'대로 넣고 '뽑은 기록' 표를 채운다. 서비스 둘 이상에서 뽑아 견줄 때는 같은 지시문을 그대로 쓴다.

### 파일 두는 곳

기준 사진 하나(같은 배경, 같은 카메라)가 장면 폴더 하나다. 구역 다각형은 카메라 화면마다 한 번 그리고 그 화면의 모든 사진이 함께 쓰기 때문이다. 같은 기준 사진에서 편집한 사진은 모두 이 폴더에 쌓인다. 평가 코드의 장면 형식(`zonecheck/evalkit/dataset.py`)과 같다.

```text
data/scenes/gen-<번호>-<서비스>/   번호는 기준 사진마다 하나씩, 서비스는 ais(AI Studio)·web(Gemini 웹)
  before.<확장자>                 기준 사진
  after-01.<확장자>               점검 사진. 편집한 순서대로 번호를 붙인다
  after-01.objects.png           after-01에서 받은 물체 층(있을 때)
  scene.json                     구역과 정답. 구역을 그린 뒤에 만든다
```

- 확장자는 받은 그대로 둔다. 바꾸면 다시 압축된다.
- 어느 사진에서 어떤 지시문으로 편집했는지는 파일 이름에 넣지 않고 아래 '뽑은 기록' 표에 적는다.

### 하지 말 것

- 화면 캡처로 저장하지 않는다. 내려받기 단추로 받은 원본 파일만 쓴다.
- 자르기, 크기 바꾸기, 보정을 하지 않는다.
- 메신저나 메모 앱을 거쳐 옮기지 않는다. 옮기는 동안 다시 압축되면 화소가 달라진다.
- PNG로 받을 수 있으면 PNG로 받는다. JPEG만 되면 그대로 받고 기록에 적는다.

### 지시문 1: 기준 사진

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

### 기준 사진이 갖출 것

- 사람, 글자, 시각 표시가 없다.
- 노란 테이프 구역 셋이 모두 화면 안에 있고, 구역 둘레의 바닥이 보인다.
- 왼쪽 통로가 비어 있다.
- 가운데 구역에 대차가 하나, 오른쪽 구역의 세 칸에 통이 하나씩 있다.
- 위에서 비스듬히 내려다본 화면이다. 정면이나 눈높이 사진이면 다시 뽑는다.

### 지시문 2: 통로에 상자 두 개 놓기

```text
Edit this image. Add exactly two closed brown cardboard boxes, each roughly a 50 cm cube, standing on the floor inside the empty walkway on the left. Place them side by side in the near (lower) half of the walkway. Both boxes must sit completely between the two yellow tape lines and must not touch the tape. Give them soft shadows that match the existing lighting.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, the same hand truck, the same three drums, the same racks, the same lighting and noise. Do not move, remove, restyle, or redraw anything outside the two boxes and their shadows.
```

### 지시문 3 (선택): 가운데 통 빼기

물건을 없애면 가려졌던 바닥을 모델이 새로 그려야 한다. 지정석이 비는 장면과 개수가 줄어드는 장면을 만들 수 있는지 미리 본다.

```text
Edit this image. Remove the drum standing in the middle square of the three-square zone on the right. Leave that square empty, showing clean bare concrete floor with the yellow tape intact. The other two drums stay exactly where they are.

Keep everything else exactly as it is: the same camera position and angle, the same framing and resolution, the same floor, the same tape lines, the same hand truck, the same racks, the same lighting and noise. Do not move, restyle, or redraw anything outside the area where the removed drum stood.
```

### 물체 층만 받을 수 있는 서비스라면

사진을 배경, 물체로 층을 나눠 주는 기능이 있으면 지시문 2의 결과에서 상자 층만 투명 배경 PNG로도 받아 둔다(`after-01.objects.png`). 이 층을 기준 사진 위에 얹으면 배경이 원본과 완전히 같은 쌍을 만들 수 있다. 기능이 없으면 건너뛴다.

## 받은 뒤에 재는 것

결과를 보기 전에 적어 둔다. 숫자 기준은 AI가 정한 초기값이고 근거가 있는 값이 아니다.

| 재는 것 | 방법 | 판단 |
| --- | --- | --- |
| 화면 틀이 같은가 | 두 파일의 가로세로 화소 수, 테이프 선 위치의 어긋남 | 크기가 다르거나 선이 3화소 넘게 어긋나면 '틀이 바뀜' |
| 얹은 곳 밖이 같은가 | 상자와 그림자를 넉넉히 감싼 영역 밖에서 두 사진의 화소 차이 | 완전히 같음 / 조금 다름(눈으로 구분 안 됨) / 다시 그려짐(대차, 통, 선반의 모양이 바뀜) |
| 손대지 않은 구역이 조용한가 | 대차 자리와 통 자리 안의 화소 차이를 통로 구역과 견줌 | 손대지 않은 구역의 차이가 통로 구역에 가까우면 실패 |
| 개수와 위치 | 눈으로 확인 | 상자 둘, 두 선 사이, 선에 닿지 않음. 하나라도 어긋나면 '지시와 다름' |

결과에 따라 이렇게 쓴다.

- 얹은 곳 밖이 완전히 같다: 쓸 수 있다. 다만 실제보다 쉬운 자료이므로 잡음과 조명 변화를 따로 넣는다(A-07).
- 조금 다르다: 얹은 곳 밖을 원본으로 덮어써서 쓴다. 덮어쓴 사실을 자료 설명에 적는다.
- 틀이 바뀌거나 다시 그려졌다: 이 방식으로는 못 쓴다. 물체 층만 받는 방식을 시험하고, 그것도 안 되면 책상 위 축소 장면 촬영을 다시 본다(D-03).
- 지시와 다른 개수나 위치가 나왔다: 쓸 수는 있다. 지시문을 정답으로 쓰지 않는다는 규칙([evaluation.md](evaluation.md)의 '정답')을 그대로 따른다.

## 뽑은 기록

두 서비스 모두 한 대화에서 지시문 1, 2, 3을 차례로 돌렸다. 그래서 지시문 3은 기준 사진이 아니라 지시문 2의 결과(상자가 놓인 사진)에 적용됐다. `after-02`에는 상자 둘과 빠진 통이 함께 있다. 파일은 `data/scenes/gen-01-ais/`와 `data/scenes/gen-02-web/`에 있다(git 제외). 아직 `scene.json`은 없다.

뽑을 때의 설정

- Google AI Studio, 모델 Nano Banana 3(`gemini-nano-banana-3`): Output format Images only, Aspect ratio 16:9, Resolution 2K, Background Opaque, Thinking level High, Grounding with Google Search 끔, Image search 끔. 시스템 지시문은 비웠다.
- Gemini 웹, 모델 Nano Banana 3: 고를 수 있는 것이 셋뿐이다. 가로세로 16:9, 이미지(GIF 아님), 해상도 2K(1K와 2K 중).

| 날짜 | 서비스와 모델 | 파일 | 지시문 | 편집한 원본 | 다시 뽑은 횟수 | 파일 형식과 크기 | 눈에 띈 점 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-20 | AI Studio, Nano Banana 3 | `gen-01-ais/before.jpg` | 1 | — | 기록 없음 | JPEG, 2720×1530 | PNG를 고를 수 없었다. 오른쪽 첫 통이 칸의 뒤쪽 선에 걸쳐 있다 |
| 2026-12-20 | AI Studio, Nano Banana 3 | `gen-01-ais/after-01.jpg` | 2 | `before` | 0 | JPEG, 2720×1530 | 상자 둘, 두 선 사이, 선에 닿지 않음 |
| 2026-12-20 | AI Studio, Nano Banana 3 | `gen-01-ais/after-02.jpg` | 3 | `after-01` | 0 | JPEG, 2720×1530 | 가운데 통이 빠지고 칸의 바닥이 새로 그려짐 |
| 2026-12-20 | Gemini 웹, Nano Banana 3 | `gen-02-web/before.png` | 1 | — | 기록 없음 | PNG(RGBA, 알파는 모두 불투명), 2720×1530 | 오른쪽 아래 구석에 Gemini 표식이 보인다. 지시문의 '워터마크 없음'을 따르지 않았다 |
| 2026-12-20 | Gemini 웹, Nano Banana 3 | `gen-02-web/after-01.png` | 2 | `before` | 0 | 같음 | 상자 둘, 두 선 사이, 선에 닿지 않음 |
| 2026-12-20 | Gemini 웹, Nano Banana 3 | `gen-02-web/after-02.png` | 3 | `after-01` | 0 | 같음 | 가운데 통이 빠짐 |

## 첫 시험 결과 (2026-12-20)

화소 차이는 0–255 단위이고, 세 색 채널 중 가장 큰 차이를 썼다. '바뀐 곳 밖'은 30 넘게 바뀐 영역을 사방 60화소 넓혀 감싼 상자의 바깥이다. 테이프 선의 어긋남은 화소 단위로 재지 않았다. 차이 지도에서 선의 윤곽이 옅게만 보였다.

| 쌍 | 화면 크기 | 바뀐 곳 밖의 차이 (평균 / 99% / 최대) | 3 넘게 바뀐 화소 |
| --- | --- | --- | --- |
| AI Studio 기준 → 상자 | 같음 | 1.5 / 7 / 32 | 11.1% |
| AI Studio 상자 → 통 빼기 | 같음 | 1.3 / 6 / 32 | 7.7% |
| Gemini 웹 기준 → 상자 | 같음 | 2.4 / 10 / 43 | 23.4% |
| Gemini 웹 상자 → 통 빼기 | 같음 | 2.5 / 11 / 62 | 23.0% |

- 판정: 두 서비스 모두 '조금 다름'이다. 화면 틀은 그대로이고 대차, 통, 선반의 모양은 바뀌지 않았지만, 화면 전체가 미세하게 다시 그려졌다. Gemini 웹 쪽이 약 두 배 더 흔들렸고 선반과 벽의 윤곽에 차이가 남았다. AI Studio 쪽 차이의 일부는 JPEG 압축에서 온 것일 수 있다.
- 개수와 위치는 둘 다 지시대로 나왔다.
- 위 '결과에 따라 이렇게 쓴다'의 규칙대로, 평가에 쓸 때는 바뀐 곳 밖을 원본으로 덮어쓰고 덮어쓴 사실을 자료 설명에 적는다. 덮어쓰기는 아직 하지 않았다.
- 물체 층: AI Studio의 새 대화에서 `gen-01-ais/after-01.jpg`를 올려 상자 층만 받았다(`after-01.objects.png`, 아래 지시문, Background Transparent, 나머지 설정은 같음). 결과는 다음과 같다.
  - 크기는 원본과 같은 2720×1530 RGBA다. 상자 둘만 불투명하고(화면의 1.9%), 경계에 반투명 화소가 조금 있다. 상자 밖에 알파 2 이하의 점 59개가 흩어져 있어 무시해도 된다.
  - 위치는 원본 상자와 맞는다. 불투명 영역의 색이 `after-01`과 평균 1.9 다르다. 다시 그리지 않고 잘라 낸 것으로 보인다.
  - 그림자가 없다. 기준 사진 위에 얹으면 상자 밖은 원본과 완전히 같지만, 상자가 바닥에서 떠 보인다. 기준 → 상자에서 바뀐 화소의 약 30%가 층에 없는 그림자다.
  - 그래서 층은 얹을 재료보다 상자의 윤곽(마스크)으로 쓰는 편이 낫다. 정답의 물건 영역을 손으로 그리지 않아도 된다. 평가용 사진은 '바뀐 곳 밖을 원본으로 덮어쓰기'로 만들어 그림자를 남긴다.

```text
Split this image into layers. Return only the layer containing the two cardboard boxes, on a fully transparent background, at exactly the same canvas size and position as the original. Do not include the floor, tape, or any other object.
```
- 한 대화에서 편집을 이어 가면 흔들림이 쌓인다. Gemini 웹의 기준 → 통 빼기는 바뀐 곳 밖의 99%가 19, 최대 90이다. 기준 사진에서 바로 편집하는 것과 견주지는 않았다.
