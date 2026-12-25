# AI-Hub 510 선별 결과와 학습 재개 절차

> **2026-12-23: 학습을 마쳤다. 결과와 다음에 할 일은 [학습 결과](training_results_2026-12-23.md)에 있다.** 아래는 자료를 고르고 받은 방법이다. AI-Hub의 학습·검증 구분은 같은 촬영분을 나눠 가지므로 다음 학습에서는 `clip_split.py`로 장소를 나눈다.

2026-12-21 로컬 확인 기준이다. 현장 Recall과 운영 승격 결과는 아직 없다. 데모는 합성 장면과 모의 탐지를 사용한다.

## 1. 확보 범위

AI-Hub에서 승인된 계정으로 받은 Training·Validation JSON 520,720개를 검사했다. 상황별 통계 합계 45,015건은 실제 파일 수로 사용하지 않는다. 아래는 `Raw data Info.`의 `situation_ID`로 선별한 JSON 수다.

| 상황 | 학습용 라벨 | 검증용 라벨 | 합계 |
|---|---:|---:|---:|
| UA-02 장애물 | 6,990 | 921 | 7,911 |
| UA-04 적재 불량 | 7,089 | 1,217 | 8,306 |
| UC-18 소화기 미비치 | 6,957 | 806 | 7,763 |
| UC-19 출입제한 구역 문 열림 | 6,326 | 945 | 7,271 |
| UC-20 대피로 적재 | 6,881 | 951 | 7,832 |
| 합계 | 34,243 | 4,840 | 39,083 |

검증 이미지 4,840장의 ID와 해상도를 대조하고 YOLO 객체 10,475개의 좌표 범위를 검사했다. 학습 이미지 34,243장은 다운로드 목표치다. 완료 판단은 ZIP과 변환 보고서를 기준으로 한다.

| 프로젝트 클래스 | 학습 JSON의 매핑 대상 객체 | 검증 변환 객체 |
|---|---:|---:|
| person | 36,824 | 5,202 |
| cardboard_box | 30,095 | 4,391 |
| wood_crate | 0 | 0 |
| fire_extinguisher | 366 | 59 |
| jerrycan | 0 | 0 |
| hand_cart | 3,980 | 823 |

상황은 한 장의 맥락이고 객체는 한 장에 여러 개일 수 있다. UC-18은 소화기가 없는 사례다. 빈 라벨도 배경으로 유지한다. SO-03 개별 물류를 상자로 매핑하므로 표본을 육안 검수한다. SO-02 그룹 상자와 SO-22 가연물을 자동으로 상자·말통에 넣지 않는다. 목재 상자와 말통의 실제 양성 자료, 소화기 추가 사례를 확보하고 사용 조건과 출처를 기록한다. 현재 4개 클래스에서 관측한 결과를 6개 클래스의 성능으로 보고하지 않는다.

## 2. Windows 재현

Python 3.11 환경에서 프로젝트 루트를 기준으로 실행한다. 키는 대화형 프롬프트에서만 입력한다. Git에 키, 다운로드 원본, 사용자 경로, 모델 가중치를 올리지 않는다.

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -X utf8 -m pip install -r backend/requirements.txt
& $py -X utf8 scripts/dataset/aihub_labels.py
```

전체 분석에는 2번을 선택한다. 이미 분석했다면 위 다운로드는 생략한다. 완료 시 출력된 summary.csv의 상위 report 폴더를 사용한다. 아래 명령은 새 결과 폴더에 순차 실행한다.

```powershell
$report = Read-Host "report 폴더 경로"
$out = "data/processed/aihub510_verified"
& $py -X utf8 scripts/dataset/aihub_selected.py $report
if ($LASTEXITCODE) { throw "원본 수신 실패" }
& $py -X utf8 scripts/dataset/prepare_selected.py $report --output $out
if ($LASTEXITCODE) { throw "변환 실패" }
& $py -X utf8 scripts/dataset/validate_splits.py --dataset-dir $out --report-out "$out/validation.json"
if ($LASTEXITCODE) { throw "분할 위반 확인 필요" }
```

보관과 화재만 원본을 요청한다. VS_02, VS_11, TS_02, TS_11의 filekey는 각각 62671, 62680, 62638, 62647이다. 서버가 ZIP 안의 개별 사진 선택을 지원하지 않아 약 108GB를 전송한다. 작업 중 ZIP과 선별 결과를 동시에 둘 공간이 필요하다. 임시 조각은 묶음 처리 후 제거한다. 연결이 끊기면 해당 묶음은 처음부터 다시 받는다. 이전에 완성한 ZIP은 ID 목록을 검사하고 재사용한다.

병렬 실행 시 서로 다른 터미널에서 원본 명령에 각각 `--only TS_02`와 `--only TS_11`을 붙인다. 같은 묶음은 동시에 두 번 실행하지 않는다. 검증용 묶음도 필요하다. Windows 감시기는 `watch_aihub.py <report폴더> <PID1> <PID2>`로 두 작업 종료와 고정된 4개 ZIP 수량을 확인한다. 원본 버전 변경 시 수량과 filekey를 다시 검토한다.

이미 변환 중이면 추가 실행하지 않는다. 출력의 VS_02.json 등 4개 집계, manifest_records.jsonl의 출처와 촬영 그룹, dataset.yaml, validation.json을 확인한다. 결과 폴더가 비어 있지 않으면 재실행에 새 경로를 쓴다. SHA-256 중복은 검증용을 우선 유지한다. 지각 해시 유사 사례와 위치·시간 누수는 검수하고 보류 사유를 기록한다.

## 3. 학습을 재개할 때

Kaggle에서 학습하려면 먼저 [Kaggle 학습 안내](kaggle_training_guide.md)를 본다. 이 문서의 AI-Hub 자료는 Kaggle에 올리지 않고 우리 PC에서 학습한다.

1. [Q40 촬영 지침](q40_test_capture_guide.md)에 따라 현장 직접 촬영본만 별도 test로 동결한다. 이번에는 직접 찍지 않아 모델을 합성 평가 사진(`synthetic_eval`)으로 견주고 "임시"로만 쓴다. 공개·합성 자료를 test에 넣지 않는다. train과 val의 클래스 분포, 이미지·라벨 매칭, test와의 촬영 그룹 분리를 검토하고 최종 통합 폴더에 `validate_splits.py --dataset-dir <폴더> --require-test-non-empty`를 실행한다.
2. 사전학습 모델을 동결한 평가셋에서 측정한다. 환경과 데이터 버전, 클래스 순서, seed, 가중치 해시를 기록한다. RTX 3060 Ti 8GB에서 CUDA 확인 후 메모리 부족 시 배치를 낮춘 실험 설정을 별도 보관한다.
3. 아래 명령은 설정만 출력한다. 기본 설정은 YOLOv8n, 640px, 100 epochs, batch 16, AdamW, seed 42다. 실제 학습은 별도 결정 후 GPU 환경과 최종 데이터 경로를 사용한다. 검증 생략 옵션은 사용하지 않는다.

```powershell
& $py -X utf8 scripts/training/train_yolo.py --data "$out/dataset.yaml" --dry-run
```

4. [학습 계획](fine_tuning_and_continual_learning_plan.md)에 따라 희소 클래스 보강 효과를 합성 0%와 비교한다. 합성은 train에서 최대 30%로 제한한다. Q40 결과로 `eval_on_q40.py`에 baseline과 candidate 보고서를 전달한다. 안전 클래스 Recall 하락 0.01 초과 또는 mAP50-95 하락 시 승격을 중지한다.
5. 통과한 후보만 ONNX로 변환하고 원본 모델과 출력 및 지연을 비교한다. 실카메라 4점 보정과 현장 병행 검증, 결재를 마친 후 배포한다. [운영 절차](external_execution_runbook.md)를 따른다.
