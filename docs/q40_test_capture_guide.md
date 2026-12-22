# Q40 직접 촬영 분리 평가셋(`test`) 구축 가이드

- **목적:** 공개 데이터셋(`train`/`val`) 및 합성 데이터(`train` 전용)와 **완전히 분리된 실촬영 `test` 평가셋** 구축(`Q7`, `Q40`).
- **절대 원칙:**
  - `is_synthetic=true` 이미지, AI-Hub/Roboflow 공개 이미지, `image-search/` 웹 참고 이미지는 **`test` 분할에 절대 포함 금지** (`422` 차단 + `validate_splits.py` 검증).
  - `train`/`val`과 **촬영 날짜(시간)·위치(각도)**를 분리하여 누수(data leakage) 방지.

> **2026-12-22 변경:** 사람은 찍지 않고, 분량과 일정은 [통합 명세 5.7절](team_spec_2026-12-22.md#57-평가-사진-촬영-a11)을 따른다.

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
