# 데이터셋 다운로드 · 라벨 매핑 · 혼입 검증 도구 (`Q7`, `Q37`, `Q40`, `Q42`)

로컬 PC(또는 국내 현장 전용 서버)에서 **AI-Hub 「물류창고 내 작업 안전(`dataSetSn=510`)」**과 **Roboflow CC BY 4.0 후보**를 내려받아 **통합 6클래스 YOLO 형식**으로 병합하고, **`train`/`val`/`test` 혼입·중복 유출을 차단**하는 표준 CLI 도구입니다.

> **핵심 원칙**
> 1. `data/raw/`, `data/processed/`, `data/synthetic/`, `image-search/`는 `.gitignore`로 Git 커밋을 차단합니다.
> 2. **공개 데이터셋·합성 데이터셋은 `train`/`val` 전용**입니다(원본 `test/`는 자동으로 `train`으로 흡수).
> 3. **`test` 평가셋**은 `Q40` 기준 **연구소 겸 소형 창고** 직접 촬영본(`--real-eval-dir`)만 허용합니다.
> 4. **AI-Hub 데이터 주의:** 내국인 본인인증 승인(3개월 유효)·국내 IP 환경 필수, **원본/단순가공본 재배포 금지**, 학습 모델·서비스 활용 시 정식 명칭(`물류창고 내 작업 안전 데이터`, AI-Hub) 출처 표기 필수. (`aihubshell` 스크립트는 한글 파일명 처리 시 `printf '%q'` 이스케이프 이슈가 발생할 수 있어 오류 시 이노릭스 수동 다운로드 후 `--init-meta` 사용 권장.)
> 5. API 키(`AIHUB_API_KEY`, `ROBOFLOW_API_KEY`)는 환경변수로만 주입하며 코드/로그/파일에 저장하지 않습니다.

---

## 1. AI-Hub 510 공식 클래스 매핑표 (`manifest.json` v1.1)

| AI-Hub `class_id` | 원 의미 (객체 수) | 통합 클래스 | 기본 포함 |
|---|---|---|:---:|
| `WO-01` | 작업자(작업복 착용, 535,554) | `person` (`0`) | 예 |
| `WO-02` | 작업자(작업복 미착용, 27,340) | `person` (`0`) | 예 |
| `SO-03` | 물류(개별, 431,255) | `cardboard_box` (`1`) | 예 |
| `SO-12` | 소화기(4,857) | `fire_extinguisher` (`3`) | 예 |
| `WO-05` | 핸드파레트카(34,856) | `hand_cart` (`5`) | 예 |
| `WO-06` | 롤테이너(41,425) | `hand_cart` (`5`) | 예 |
| `WO-07` | 운반수레(64,953) | `hand_cart` (`5`) | 예 |
| `SO-02` | 적재물류(그룹, 921,063) | `cardboard_box` (`1`) | **옵션** (`--include-aihub-group-boxes`) |
| `SO-22` | 가연물·인화물(목재·섬유·석유통) | *자동 매핑 금지* | 수동 선별 권장 |

- **추천 상황 필터 (`--aihub-situations`):** `UC-08`(통로 미표시), `UC-09`(도크 출입문 앞 장애물), `UC-13`(빈 파렛트 미정돈), `UC-18`(소화기 미비치), `UC-19`(출입제한 구역 문 열림), `UC-20`(화재 대피로 적재물)
- **창고 누수 방지:** `Raw data Info.location_ID` 기준으로 `train`/`val`을 결정론적 그룹 분할합니다.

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
  --aihub-situations UC-09,UC-13,UC-18,UC-20 \
  --max-aihub-images 5000 \
  --synthetic-dir data/synthetic \
  --real-eval-dir data/real_eval \
  --real-eval-group lab_warehouse_roomB_2026-12-25
```
- `--include-aihub-group-boxes`: `SO-02`(묶음 적재물류)까지 `cardboard_box`에 포함하고 싶을 때만 추가.
- `--synthetic-dir`, `--real-eval-dir`, `--aihub-situations`, `--max-aihub-images`는 모두 선택 사항.

### Step 5. 혼입·무결성 검증 게이트 (학습 전 필수!)
```bash
pip install Pillow  # 선택: dHash 근사 중복 검사 활성화
python3 scripts/dataset/validate_splits.py \
  --dataset-dir data/processed \
  --require-test-non-empty \
  --report-out data/processed/validation_report.json
```

---

## 3. 단위 테스트
```bash
python3 -m unittest scripts/dataset/test_dataset_pipeline.py -v
```
