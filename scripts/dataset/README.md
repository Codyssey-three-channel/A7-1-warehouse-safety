# 데이터셋 다운로드 · 라벨 매핑 · 혼입 검증 도구 (`Q7`, `Q37`, `Q40`, `Q42`)

로컬 PC(또는 국내 현장 전용 서버)에서 **AI-Hub 「물류창고 내 작업 안전(`dataSetSn=510`)」**과 **Roboflow CC BY 4.0 후보**를 내려받아 **통합 6클래스 YOLO 형식**으로 병합하고, **`train`/`val`/`test` 혼입·중복 유출을 차단**하는 표준 CLI 도구입니다.

> **핵심 원칙**
> 1. `data/raw/`, `data/processed/`, `data/synthetic/`, `image-search/`는 `.gitignore`로 Git 커밋을 차단합니다.
> 2. **공개 데이터셋·합성 데이터셋은 `train`/`val` 전용**입니다(원본 `test/`는 자동으로 `train`으로 흡수).
> 3. **`test` 평가셋**은 `Q40` 기준 **연구소 겸 소형 창고** 직접 촬영본(`--real-eval-dir`)만 허용합니다.
> 4. **AI-Hub 데이터 주의:** 내국인 본인인증 승인(3개월 유효)·국내 IP 환경 필수, **원본/단순가공본 재배포 금지**, 학습 모델·서비스 활용 시 정식 명칭(`물류창고 내 작업 안전 데이터`, AI-Hub) 출처 표기 필수. (`aihubshell` 스크립트는 한글 파일명 처리 시 `printf '%q'` 이스케이프 이슈가 발생할 수 있어 오류 시 이노릭스 수동 다운로드 후 `--init-meta` 사용 권장.)
> 5. API 키(`AIHUB_API_KEY`, `ROBOFLOW_API_KEY`)는 환경변수로만 주입하며 코드/로그/파일에 저장하지 않습니다.

---

## 1. AI-Hub 510 공식 클래스 매핑표 (`manifest.json` v1.2, 2026-12-20 검증)

| AI-Hub `class_id` | 원 의미 (객체 수 / 비율) | 통합 클래스 | 기본 포함 |
|---|---|---|:---:|
| `WO-01` | 작업자(작업복 착용, 535,554 / 13.81%) | `person` (`0`) | 예 |
| `WO-02` | 작업자(작업복 미착용, 27,340 / 0.71%) | `person` (`0`) | 예 |
| `SO-03` | 물류(개별, 431,255 / 11.12%) | `cardboard_box` (`1`) | 예 |
| `SO-12` | 소화기(4,857 / 0.13%) | `fire_extinguisher` (`3`) | 예 |
| `WO-05` | 핸드파레트카(34,856 / 0.90%) | `hand_cart` (`5`) | 예 |
| `WO-06` | 롤테이너(41,425 / 1.07%) | `hand_cart` (`5`) | 예 |
| `WO-07` | 운반수레(64,953 / 1.68%) | `hand_cart` (`5`) | 예 |
| `SO-02` | 적재물류(그룹, 921,063 / 23.76%) | `cardboard_box` (`1`) | **옵션** (`--include-aihub-group-boxes`) |
| `SO-22` | 가연물·인화물(목재·섬유·석유통, 10,713 / 0.28%) | *자동 매핑 금지* | `review_candidates_so22.jsonl` 수동 선별 |

### 우선 추천 상황 필터 (`--aihub-situations`)

> **코드 확인 메모 (`UA` vs `UC`):** AI-Hub `dataSetSn=510` 공식 통계표에는 **`UC-04` 코드가 존재하지 않으며**, 위험 상황 객체 표의 **`UA-02`**, **`UA-04`**가 해당합니다. `UC-02`(입고 트럭 화물칸 작업자)는 실재하므로 필요 시 함께 지정하세요.

| 코드 | 공식 상황 설명 (건수 / 비율) | 프로젝트 연계 / 활용 | 기본 프리셋 |
|---|---|---|:---:|
| **`UC-18`** | 소화기의 비치가 안되어 있는 상태 (9,647건 / 2.99%) | `UC-04` / `SO-12` 소화기 부재 직결 (**`--keep-empty-for-situations UC-18`**로 음성 배경 보존 권장) | **포함** |
| **`UC-19`** | 출입제한 구역 출입문이 열린 상황 (8,596건 / 2.66%) | `KEEP_OUT` / `SO-16` 출입제한 구역 직결 | **포함** |
| **`UC-20`** | 화재 대피로내 적재물이 있는 상황 (8,480건 / 2.62%) | `UC-01` 비상구·통로 막힘(`SO-17`) 직결 | **포함** |
| **`UA-02`** | 지게차로 화물을 랙에 적재 시 주변에 장애물이 있는 상태 (8,445건 / 2.61%) | 장애물 침범 / 주변 적치 참고 | **포함** |
| **`UA-04`** | 화물이 랙에 보관된 경우에 화물의 적재상태 불량(상황태깅) (9,847건 / 3.05%) | 적재 불량 / 경계 `'걸침'`·3정5S 참고 | **포함** |
| `UC-02` | 지게차를 사용해서 입고 시 화물트럭의 화물칸에 작업자가 있는 상황 (13,551건 / 4.19%) | 작업자 위험구역 참고(필요 시 추가) | 선택 |
| `UC-08` | 지게차 이동통로 미표시 (17,423건 / 5.39%) | 구역 설정 참고 | 선택 |
| `UC-09` | 도크 출입문 앞 장애물(적재물류) (12,468건 / 3.86%) | `UC-01` 유사 도크 막힘 | 선택 |
| `UC-13` | 빈 파렛트 보관·적치 미정돈 (8,550건 / 2.65%) | 정위치 이탈 참고 | 선택 |

- **창고 누수 방지:** `Raw data Info.location_ID` 기준으로 `train`/`val`을 결정론적 그룹 분할합니다.
- **원클릭 래퍼 스크립트 (국내 PC 전용):**
  ```bash
  export AIHUB_API_KEY="YOUR_AIHUB_API_KEY"
  bash scripts/dataset/run_aihub_510_pipeline.sh list
  bash scripts/dataset/run_aihub_510_pipeline.sh run "<KEY1>,<KEY2>" "UA-02,UA-04,UC-18,UC-19,UC-20" 5000
  ```

---

## 2. 사용 순서 (로컬 PC / 국내 서버)

### Step 1. 다운로드 계획 확인 (`dry-run`)
```bash
python3 scripts/dataset/download_datasets.py --source all
```

### Step 2. AI-Hub 「물류창고 내 작업 안전」(`datasetkey=510`, 전체 `522.61 GB`) 선택 다운로드
> 전체 용량이 **522.61 GB**이며 압축 해제 시 **2~3배 여유 공간**이 필요합니다. 반드시 `-mode l`로 `filekey`를 먼저 확인해 **필요한 라벨·원천 파일만 선택 다운로드**하세요.

```bash
# 1) aihubshell 설치 (국내 Linux/macOS; Windows는 이노릭스 사용)
curl -o aihubshell https://api.aihub.or.kr/api/aihubshell.do && chmod +x aihubshell
sudo mv aihubshell /usr/local/bin/aihubshell

# 2) filekey 목록 확인
python3 scripts/dataset/download_datasets.py --source aihub_warehouse_510 --aihub-list

# 3) 선택 다운로드 (승인 완료 + API Key 환경변수)
export AIHUB_API_KEY="YOUR_AIHUB_API_KEY"
python3 scripts/dataset/download_datasets.py \
  --source aihub_warehouse_510 \
  --aihub-filekeys "<KEY1>,<KEY2>" \
  --execute --confirm-licenses
```
*(수동/이노릭스로 `data/raw/aihub_warehouse_510/`에 해제한 경우 `python3 scripts/dataset/download_datasets.py --init-meta aihub_warehouse_510` 실행)*

### Step 3. Roboflow 공개셋 다운로드 (선택: `pip install roboflow`)
각 프로젝트 페이지에서 라이선스(CC BY 4.0 등)와 최신 version 번호를 직접 확인 후 실행하세요.
```bash
export ROBOFLOW_API_KEY="YOUR_ROBOFLOW_API_KEY"
python3 scripts/dataset/download_datasets.py \
  --source all_roboflow \
  --version roboflow_fire_extinguisher_z5atr=<N> \
  --version roboflow_fire_extinguisher_3a=<N> \
  --version roboflow_cart_detection=<N> \
  --execute --confirm-licenses
```

### Step 4. 통합 라벨 매핑 · 병합
```bash
python3 scripts/dataset/remap_and_merge.py \
  --raw-dir data/raw \
  --out-dir data/processed \
  --aihub-situations UA-02,UA-04,UC-18,UC-19,UC-20 \
  --keep-empty-for-situations UC-18 \
  --max-aihub-images 5000 \
  --synthetic-dir data/synthetic \
  --real-eval-dir data/real_eval \
  --real-eval-group lab_warehouse_roomB_2026-12-25
```
- `--include-aihub-group-boxes`: `SO-02`(묶음 적재물류)까지 `cardboard_box`에 포함하고 싶을 때만 추가.
- `--keep-empty-for-situations UC-18`: 소화기(`SO-12`) 등 매핑 객체가 0개인 `UC-18`(소화기 미비치) 프레임을 버리지 않고 빈 `.txt` 음성(배경) 라벨로 보존.
- `SO-22`(가연물·인화물: 목재/섬유/석유통) 포함 프레임은 `jerrycan`으로 자동 매핑하지 않고 `data/processed/review_candidates_so22.jsonl`에 수동 선별 목록으로 출력.
- `--synthetic-dir`, `--real-eval-dir`, `--aihub-situations`, `--keep-empty-for-situations`, `--max-aihub-images`는 모두 선택 사항.

### Step 5. 혼입·무결성 검증 게이트 (학습 전 필수!)
```bash
pip install Pillow  # 선택: dHash 근사 중복 검사 활성화
python3 scripts/dataset/validate_splits.py \
  --dataset-dir data/processed \
  --require-test-non-empty \
  --report-out data/processed/validation_report.json
```

---

## 3. 저장소에 지금 있는 이미지 전부 한 번에 받기 (`download_all_images.py`)

이 저장소에 들어 있는 이미지는 전부 GitHub에 있다. 하나씩 찾지 않고 스크립트 한 번이면 전부 받아 해시 목록(`manifest.json`)과 함께 묶는다. 파일 하나만 복사해 어디서든 실행해도 된다(표준 라이브러리만 쓴다).

```bash
# GitHub main에서 전부 받아 downloaded_images/에 저장
python3 scripts/dataset/download_all_images.py

# zip 파일 하나로
python3 scripts/dataset/download_all_images.py --zip training_images.zip --no-output

# 이미 클론한 저장소에서 지금 있는 파일을 복사(오프라인)
python3 scripts/dataset/download_all_images.py --source local

# 학습·데모·평가 장면 사진만 (화면 캡처 제외)
python3 scripts/dataset/download_all_images.py --scope training

# 목록만 본다(아무것도 쓰지 않는다)
python3 scripts/dataset/download_all_images.py --list
```

| 범위 (`--scope`) | 내용 | 지금 장수 (2026-12-30 확인) |
|---|---|---:|
| `all` (기본) | 저장소의 이미지 전부 | 53장 · 6,217,733 bytes |
| `training` | `demo_frames` 14 + `virtual_refs` 7 + 평가 영상 썸네일 17 | 38장 |
| `demo` | `demo_frames` + `virtual_refs` | 21장 |
| `eval` | 평가 영상 썸네일만 | 17장 |
| `docs` | 용어집 예시 2 + 화면 캡처 13 | 15장 |

- 받는 방식은 `api`(목록+사진만, 영상 80MB 제외) → `gh`(로그인됨) → `archive`(공개 zip) 순으로 자동 전환한다(`--method`로 고정 가능). 다시 실행하면 해시가 같은 파일은 건너뛴다.
- `--source local --include-local-data`를 주면 Git에 없는 `data/` 아래 사진까지 복사한다. AI-Hub 원본은 재배포 금지이므로 남에게 넘기지 않는다.
- **주의:** 이 스크립트는 *이 저장소에 있는* 이미지만 받는다. 대규모 학습셋(AI-Hub 510 선별본, Roboflow 공개셋, 비공개 `A7-1-models`의 팀 사진)은 저장소에 없으므로 위 Step 2~3과 `get_all_photos.py`를 쓴다.
- 출력물 `downloaded_images/`, `training_images.zip`은 `.gitignore`에 넣어 두었다.

---

## 4. 단위 테스트
```bash
python3 -m unittest scripts/dataset/test_dataset_pipeline.py -v
python3 -m unittest scripts/dataset/test_download_all_images.py -v
```
