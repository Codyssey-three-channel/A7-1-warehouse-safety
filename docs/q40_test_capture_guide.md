# Q40 직접 촬영 분리 평가셋(`test`) 구축 가이드

- **목적:** 공개 데이터셋(`train`/`val`) 및 합성 데이터(`train` 전용)와 **완전히 분리된 실촬영 `test` 평가셋** 구축(`Q7`, `Q40`).
- **절대 원칙:**
  - `is_synthetic=true` 이미지, AI-Hub/Roboflow 공개 이미지, `image-search/` 웹 참고 이미지는 **`test` 분할에 절대 포함 금지** (`422` 차단 + `validate_splits.py` 검증).
  - `train`/`val`과 **촬영 날짜(시간)·위치(각도)**를 분리하여 누수(data leakage) 방지.

> **2026-12-22 변경:** 사람은 찍지 않고, 분량과 일정은 [통합 명세 5.7절](team_spec_2026-12-22.md#57-평가-사진-촬영-a11)을 따른다.

---

## 0. 촬영과 정답 확인 순서

| 누가 | 언제까지 | 할 일 |
|---|---|---|
| giyeop 작성자 | 12/28 | 촬영, `spots.json`과 정답표의 앞쪽 칸 |
| cho 작성자 (본인 확인 필요) | 12/30 | 사진만 보고 정답 확인 |

**찍기 전**

1. 틀을 만든다. 사진과 정답표는 `data/q40/`에 두고 Git에 올리지 않는다.

   ```bash
   python scripts/bench/q40_manifest.py template data/q40
   ```

2. 장소 두 곳에 카메라를 고정한다. 끝날 때까지 움직이지 않는다. 움직였으면 새 장소로 적는다.
3. **빈 바닥 사진**을 먼저 찍는다.
4. 바닥에 네모를 하나 정해 가로·세로를 줄자로 재고, 사진에서 네 모서리의 위치(왼쪽 위, 오른쪽 위, 오른쪽 아래, 왼쪽 아래)를 `spots.json`에 적는다.

**찍을 것** (장소마다 절반씩)

| 질문 | 위반 | 정상 |
|---|---|---|
| 비상구·통로에 물건이 있나 | 상자, 대차 등을 놓고 30장면 | 비었거나 안전 거리 밖에 놓고 30장면 |
| 지정석을 벗어났나 | 완전히 나가게 30장면 | 제대로 놓고 30장면 |
| 말통·소화기가 모자라나 | 일부 또는 전부 치우고 30장면 | 정해진 수량으로 30장면 |

- 선에 걸친 장면도 20장면쯤 따로 찍고, **선을 넘은 길이(cm)를 note에 적는다.** 걸침 기준을 정하는 데 쓴다.
- 장면마다 물건의 위치나 종류를 바꾼다. 연달아 찍은 사진은 `scene`에 같은 이름을 쓴다.
- 낮, 밤, 그림자가 있을 때를 섞는다. **사람은 나오지 않게 한다.**

**찍은 뒤**

1. giyeop 작성자: `labels.csv`에 `image, spot, scene, zone, intended`를 채운다. `checked`는 비워 둔다.
2. 확인하는 사람: `intended`와 모델 결과를 보지 않고 `checked`를 채운다. 값은 정상, 걸침, 이탈, 부족, 초과, 다른물건이다. 비상구를 막은 것도 이탈로 적는다.
3. 검사하고 변환한다. 두 사람의 답이 다르거나 빠진 것이 있으면 알려 준다.

   ```bash
   python scripts/bench/q40_manifest.py build data/q40
   ```

4. 만들어진 `data/q40/q40.jsonl`로 [모델을 비교한다](change_gate_and_zone_accuracy.md#5-다시-재기).

---

## 1. 기준 촬영 환경 (`Q40` 연구소 겸 소형 창고)

| 구역 | 규칙 유형 | 촬영 목표 클래스 | 최소 권장 장수 |
|---|---|---|---|
| 복도·비상구 앞 | `KEEP_OUT` | `cardboard_box`, `wood_crate`, `hand_cart`, `person` | 상황별 각 20장+ (정상 포함) |
| 자재 정위치 3정5S 구역 | `KEEP_IN` | `cardboard_box`, `wood_crate`, `hand_cart` | 정상/걸침(`BOUNDARY`)/이탈 각 15장+ |
| 말통 세트(`jerrycan` PoC) | `ABSENCE_WATCH` | `jerrycan` | **3개(정상) / 2개(`LOW`) / 0개(`FULL`)** 각 15장+ |
| 소화기 세트(`fire_extinguisher` PoC) | `ABSENCE_WATCH` | `fire_extinguisher` | **2개 / 1개 / 0개** 각 15장+ |

## 2. 다양성 체크리스트

- [ ] **조명:** 주간 자연광 / 야간 형광등 / 역광(문 열림) / 그림자
- [ ] **거리·화각:** 설치 예정 고정 CCTV 높이(`2.2m~3.5m` 부근), 원거리/근거리, 경계선 걸침(`1/3` 돌출)
- [ ] **가림(Occlusion):** 박스 겹침, 작업자 일부 가림, `AMBIGUOUS` 검증용 원거리 소형 물체
- [ ] **음성 샘플(오탐 검증):** 노란 안전선 자체, 빈 바닥 반사, 그림자, 정상 정위치 적치물
- [ ] **4점 보정 실측:** 구역별 바닥 사각형 **가로·세로 `cm` 줄자 실측값**과 기준 이미지 `REF` 동시 기록

## 3. 메타데이터 & 검증 절차

1. 촬영본을 `data/raw/q40_field_test/`에 저장 (`meta.json`에 `"origin": "field_capture"`, `"is_synthetic": false`, `"allowed_splits": ["test"]` 지정).
2. `custom-datasets` API 업로드 시 반드시 `split="test", is_synthetic=false`로 등록.
3. 병합 후 `python3 scripts/dataset/validate_splits.py --dataset-dir data/processed --require-test-non-empty` 실행 → 중복 해시/합성 혼입/그룹 누수 `0건` 확인.
4. 검증 전 모델 정확도/mAP 수치를 외부 문서에 보장 수치로 기재하지 않습니다.
