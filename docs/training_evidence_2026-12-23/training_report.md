# YOLO 학습 재현 및 결과 보고서
작성일: 2026년 12월 23일
대상: A7-1 현장 안전 점검 프로젝트
범위: 데이터 준비, 학습 환경과 설정, 중단·재개, 최종 평가, 모델 인계 및 재현 절차

## 1. 결과 요약과 추천
YOLOv8n은 100 epoch를 완료했다. YOLO26s는 최적 성능을 낸 67 epoch 이후 20 epoch 동안 전체 검증 성능이 개선되지 않아 87 epoch에서 정상 조기 종료됐다. 최종 전체 검증셋 mAP50-95는 YOLOv8n 90.48%, YOLO26s best67 91.65%다. 완료된 안정 실행의 메모리 오류 재시도는 0회이며, 초기 실패 실행의 메모리 오류와 구분한다.

사람 누락을 우선하는 현장 파일럿의 기본 후보는 YOLO26s best67이다. 같은 confidence 0.25로 검증 사진 4,840장을 재평가했을 때 사람 누락은 best67이 66개, last87이 70개로 best67이 근소하게 적었다. last87은 상자의 누락과 추가 검출이 모두 적어 물류 상자 점검에는 별도 비교 가치가 있다. 두 체크포인트의 순수 추론 속도는 사실상 비슷하다. 표본 차이가 작고 독립 현장 데이터가 아니므로 운영 우위를 확정한 결론은 아니다.

모델별 자동 confidence 선택에서의 사람 재현율은 last87이 더 높았지만, 동일 confidence에서는 순서가 바뀌었다. 따라서 실제 운영 후보 판단에는 아래의 동일 confidence 비교를 우선했다. 전체 mAP 기준 best와 특정 클래스 누락 최소 모델이 항상 같은 것은 아니다.

원격 병합, 푸시, 운영 가중치 교체 또는 배포는 수행하지 않았다. 모든 작업은 로컬 작업 브랜치와 별도 실험 폴더에서 진행했다.

## 2. 제공 파일과 모델 구분
보고서와 모델, 재현 자료를 분리했다. Word/PDF는 검토용, Markdown은 원문, JSON/CSV는 원자료다. 모델 파일은 Ultralytics8.4.253에서 로드하며, 전체 안전 규칙·ROI·추적·알림 시스템 자체를 포함하지 않는다.

| 모델 파일 | 학습 시점 | 용도 | SHA-256 앞 12자리 |
|---|---|---|---|
| yolov8n_best_epoch98_run100.pt | 98 | best | bf480493a062 |
| yolo26s_best_epoch67_run87.pt | 67 | best | 7115bb4eb363 |
| yolo26s_last_epoch87_run87.pt | 87 | last | 53a49964d1e7 |

전체 해시는 모델 ZIP의 MODEL_MANIFEST.json에 있다. 세 파일은 학습 종료 후 optimizer가 정리된 추론용 체크포인트다. 정확한 optimizer 상태로 재개하는 파일이 아니다. 재현 ZIP의 resume_epoch6에는 별도로 보존한 YOLOv8n 6 epoch 재개 체크포인트가 있다.

YOLOv8n은 100epoch를 완료했지만 선택된 best는 98epoch다. CSV 최대 fitness와 best 체크포인트에 저장된 train_metrics의 fitness0.90628을 대조해 확인했다. 모델명에서 완료 epoch와 best epoch를 구분했다.

최종 best67과 앞서 바탕화면에 복사한 67 epoch 모델은 파일 구성·해시가 달라도 50장 예측의 클래스, 좌표, confidence가 모두 완전히 일치했다. 학습 종료 후 optimizer 정리와 메타데이터 저장 차이를 모델 성능 차이로 해석하지 않는다.

## 3. 저장소와 실행 환경
기준 저장소: https://github.com/Codyssey-three-channel/A7-1-Kim_giyeop
작업 브랜치: codex/reconcile-remaining
기반 HEAD: f0428a68693d6679b2ee9c0d3ccd265ba989c4bb

미커밋 변경과 신규 파일이 있으므로 HEAD만 체크아웃하면 이번 실행 코드가 복원되지 않는다. 재현 ZIP의 source 폴더, source_state.json, source_manifest.json을 사용한다. source는 데이터·비밀 환경 파일·가상환경·node_modules를 제외한 실제 작업 파일 스냅샷이다.

| 항목 | 실제 기록 |
|---|---|
| 운영체제 | Windows 10, build 19045, AMD64 |
| GPU | NVIDIA GeForce RTX 4060, VRAM 8,188MiB |
| 드라이버 | 596.21, 보고서 작성 시 확인 |
| Python | 3.12.16 |
| PyTorch / torchvision | 2.8.0+cu126 / 0.23.0+cu126 |
| Ultralytics | 8.4.253 |
| NumPy / OpenCV | 2.5.5 / 5.1.0.95 |
| Pillow / PyYAML | 13.0.0 / 6.0.5 |
| PyTorch / OpenCV CPU 스레드 | 2 / 1 |
| 환경 고정 파일 | reproduction/evidence/requirements.txt |

전체 pip freeze를 함께 제공한다. 일부 패키지는 웹 서비스·개발 도구용이다. CUDA 지원 torch wheel은 공식 cu126 추가 인덱스가 필요하다. Colab에서 사용한 T4와 torch2.14.1+cu130은 로컬 학습 환경과 다르므로 그 추론 속도를 RTX4060 수치와 직접 비교하지 않는다.

## 4. 데이터 출처와 분할
AI-Hub 데이터셋510의 승인된 자료 중 UA-02, UA-04, UC-18, UC-19, UC-20 상황만 선택했다. 원본 이미지는 TS_11 20,164장, TS_02 14,079장, VS_11 2,702장, VS_02 2,138장으로 총39,083장이다. 같은 번호의 TL/VL 라벨 ZIP을 연결했다. ZIP의 이름·크기는 dataset/raw_bundle_inventory.json에 있다. API 키나 인증 파일은 패키지에 포함하지 않는다.

원본 공식 train/val을 유지해 변환했다. 해상도, 이미지 무결성, 원본 ID와 라벨의 대응을 확인했다. 변환 결과는 train34,215장과 val4,840장이었다. target이 없는 일부 이미지와 완전 중복을 제거했다. 공통6클래스는 person, cardboard_box, wood_crate, fire_extinguisher, jerrycan, hand_cart이며 매핑의 정확한 별칭은 source/scripts/dataset/manifest.json에 있다. 사람 WO-01/WO-02, 상자 SO-03, 소화기 SO-12 등이 매핑되며 나머지를 임의로 목표 클래스에 합치지 않았다.

기존 분할 간 dHash거리4 이하 후보가 371,613쌍 발견돼, 이에 걸린 train이미지22,175장을 보수적으로 제외한 파생 데이터셋을 만들었다. 이는 정확한 중복으로 확정한 개수가 아니며 삭제도 아니다. 원본과 val/test를 보존했고 최종 데이터는 train12,040장, val4,840장, test0장이다. 필터 후 검증은 위반0·경고0으로 통과했다. 이 정책은 학습 데이터·클래스 균형에 큰 영향을 주므로 재현 시 동일 선택을 사용해야 한다.

| 클래스 ID / 이름 | train 객체 | val 객체 |
|---|---|---|
| 0 / person | 13282 | 5202 |
| 1 / cardboard_box | 9418 | 4391 |
| 2 / wood_crate | 0 | 0 |
| 3 / fire_extinguisher | 21 | 59 |
| 4 / jerrycan | 0 | 0 |
| 5 / hand_cart | 673 | 823 |

최종 manifest_records.jsonl SHA-256:
2ef7dd1cfafe037c6b7434273251c73a779e6d8811025189d9285df6144ad990

재현 ZIP에는 이 manifest, 제외 목록 filter_audit.json, 이미지별 원본 해시, 변환된 라벨16,880개 및 라벨별 해시가 들어 있다. 대용량 원본 이미지와 약10.87GiB 캐시는 포함하지 않는다. 해당 원본·변환 이미지에 접근할 수 있어야 재현할 수 있다. source_path는 원본 ZIP/상황/파일을 식별한다.

목재상자·말통 양성은 학습과 검증 모두0개다. 소화기 학습 양성21개는 특히 적다. 모델 출력에 클래스 이름이 존재해도 해당 클래스의 성능이 학습·입증됐다는 뜻은 아니다.

## 5. 실제 학습 설정
두 모델은 같은 공식 사전학습 초기 가중치에서 각각 시작했다. 초기 파일과 해시를 재현 ZIP의 initial_weights와 PACKAGE_MANIFEST.json에 보존했다. TS_11 예비5 epoch 모델은 전체 비교의 초기 가중치로 사용하지 않았다.

| 설정 | 두 모델 공통 |
|---|---|
| 입력 / batch / workers | 640px / 2 / 0 |
| 최대 epoch / patience | 100 / 20 |
| optimizer / lr0 / lrf | AdamW / 0.001 / 0.01 |
| cos_lr / seed | true / 42 |
| AMP / deterministic | true / true |
| weight_decay / momentum | 0.0005 / 0.937 |
| warmup_epochs / nbs | 3.0 / 64 |
| warmup_momentum / warmup_bias_lr | 0.8 / 0.1 |
| freeze / multi_scale / compile | 0 / 0.0 / false |
| hsv_h / hsv_s / hsv_v | 0.01 / 0.4 / 0.4 |
| fliplr / flipud | 0.5 / 0.0 |
| mosaic / close_mosaic | 0.8 / 10 |
| translate / scale | 0.1 / 0.5 |
| degrees / shear / perspective | 0.0 / 0.0 / 0.0 |
| mixup / cutmix / copy_paste | 0.0 / 0.0 / 0.0 |
| RAM cache | false |
| 입력 캐시 | 원본과 같은640px resize 픽셀의 무손실 npy 캐시 |
| 실행 순서 | YOLOv8n 다음 YOLO26s, GPU 순차 실행 |

nbs64에 따른 프레임워크 기본 gradient accumulation과 warmup도 적용됐다. 물리 batch2를 유효 batch64와 혼동하지 않는다. 전체 인자는 evidence/yolov8n/args.yaml과 evidence/yolo26s/args.yaml을 기준으로 한다. YAML의 auto_augment 등 task별 기본 항목은 존재만으로 detection에서 모두 적용됐다는 의미는 아니다. actual trainer가 사용한 전체 버전·인자를 함께 고정한다.

최대 예산과 조기 종료 정책은 같지만 실제 epoch는 같지 않다. YOLOv8n은100epoch에 도달했고 YOLO26s는87epoch에서 끝났다. close_mosaic10 정책은 최대100epoch에 대한 마지막10epoch이므로 87epoch에서 끝난 모델이 같은 종료 구간에 도달했다고 가정하지 않는다.

## 6. 중단·재개 및 속도 최적화 이력
초기 batch4/workers2 실행은 이미지 처리 중 host RAM 할당 오류로 중단됐다. workers0/batch4 재시도도 검증 중 NumPy 메모리 할당 오류가 났다. 두 실패 실행은 완료 epoch 체크포인트가 없었고 그 성능을 최종 결과로 사용하지 않았다. 이후 batch2/workers0, 시작 전 RAM/commit/GPU 여유 검사와 실행 중 메모리 보호를 적용해 안정 실행을 진행했다.

TS_11 예비 실험은 별도 train7,484/val4,840, YOLOv8n5epoch로 끝났다. 전체 데이터 학습·최종 모델과 분리했다. 완료된 안정 실행은 memory_retries0회다. 이 수치를 전체 작업에 메모리 오류가 없었다는 뜻으로 해석하지 않는다.

YOLOv8n의6epoch best/last와 optimizer 상태를 해시 검증해 보존한 뒤 동일 학습 예산으로7epoch부터 재개했다. 이때부터640px INTER_LINEAR long-side resize 결과를 저장한 npy 캐시를 사용했다. 모든16,880장에 대해 원본 해시와 캐시 저장 픽셀 동일성을 확인하고 원본 높이·너비를 별도 유지했다. 원본 라벨·좌표·픽셀을 손실 압축하거나 해상도를 낮추지 않았다. 다른 로더 모드·stale source·손상 캐시에서는 기존 로더로 fallback한다. 구현은 Ultralytics8.4.253에 한정한다.

CPU 증강 결과·박스 동일성과 실제 CUDA 소형 학습/저장을 확인했다. 검증 파일 읽기는 같은 검사·결과 순서를 유지하는4스레드로 수행했다. batch·workers를 늘리지 않았고, 이후 학습 프로세스와 감독 프로세스의 CPU 우선순위를 AboveNormal로 조정했다. 외부 GPU 작업은 종료하지 않았다.

workers1 별도8회 시험에서는 정속 처리량이 늘었지만 부모·자식 RAM도 증가했다. 이미 끝난 YOLOv8n과 조건을 비대칭으로 바꾸지 않기 위해 본 비교에는 적용하지 않았다. 양 모델의 최종 학습 workers는0이다.

무손실 캐시가 입력 의미를 보존하더라도 재개·worker RNG·GPU/드라이버·연산 구현 차이에 따른 난수 궤적과 byte-level 가중치 동일성은 보장하지 않는다. 아래 절차는 데이터 선택·인자·초기 가중치·실행 로직 재현을 위한 것이며 정확히 같은 최적 epoch·수치를 보장하지 않는다.

## 7. 전체 검증셋 최종 결과
아래는 동일한 공개 val4,840장, 640px, batch2, workers0에서 각 best를 평가한 결과다. 같은 val을 학습 중 검증과 early stopping에도 사용했으므로 독립 현장 test가 아니다.

| 모델 | 완료 / best epoch | mAP50 | mAP50-95 | 순수 추론 ms/장 |
|---|---|---|---|---|
| YOLOv8n | 100 / 98 | 96.34% | 90.48% | 2.55 |
| YOLO26s | 87 / 67 | 96.46% | 91.65% | 2.87 |

| 클래스 | YOLOv8n P / R | YOLO26s best67 P / R |
|---|---|---|
| person | 99.30% / 97.60% | 98.91% / 98.21% |
| cardboard_box | 97.45% / 95.99% | 98.74% / 94.60% |
| wood_crate | 평가 불가 | 평가 불가 |
| fire_extinguisher | 99.23% / 100.00% | 98.93% / 100.00% |
| jerrycan | 평가 불가 | 평가 불가 |
| hand_cart | 96.32% / 85.85% | 98.22% / 83.72% |

P는정밀도, R은재현율이다. 이 표의 P/R은 Ultralytics가 선택한 운영점이며 모델마다 confidence가 다를 수 있다. 이를 동일 confidence0.25의 누락 개수와 혼합하지 않는다. mAP50-95는 여러 confidence와 IoU에 대한 종합 지표이며 단일 confidence P/R과 목적이 다르다.

## 8. YOLO26s 67 epoch와87 epoch 직접 비교
완료 후 두 체크포인트를 같은4840장에 두 번의 목적별 평가로 비교했다. 기본 val에서 전체 mAP50-95는 best67 91.65%, last87 90.48%였다. 사람 AP50-95는 last87이 약간 높았고, 소화기·손수레 AP는 best67이 더 높았다. 이 때문에 best67이라는 이름만으로 모든 클래스가 우세하다고 판단할 수 없다.

실제 운영 confidence를 맞추기 위해 추가 평가에서는 예측 단계부터 confidence0.25로 고정했다. IoU0.5의 표준 validator 매칭 통계에서 TP/FP/FN을 직접 집계했고 모든 정답 수가 최종 데이터 객체 수와 일치함을 확인했다. 아래는 그 고정 operating point다. FP는 제공 라벨에 대응되지 않은 예측이며 라벨 완전성까지 입증한 수치는 아니다.

| 클래스 | 정답 | 67 누락 / 추가 | 87 누락 / 추가 | 67 / 87 재현율 |
|---|---|---|---|---|
| person | 5202 | 66 / 81 | 70 / 70 | 98.73% / 98.65% |
| cardboard_box | 4391 | 203 / 108 | 177 / 85 | 95.38% / 95.97% |
| fire_extinguisher | 59 | 0 / 0 | 0 / 0 | 100.00% / 100.00% |
| hand_cart | 823 | 126 / 22 | 129 / 21 | 84.69% / 84.33% |

사람은 67 epoch가 4개 덜 놓치지만 추가 검출은11개 많다. 상자는 87 epoch가 누락26개·추가 검출23개 모두 적다. 손수레는 67 epoch가 3개 덜 놓치고 추가 검출1개가 많다. 소화기는 두 모델 모두 59개를 찾았으나 동일 영상 프레임의 상관과 적은 학습 양성으로 일반화를 보장할 수 없다. 목재상자·말통은 두 모델 모두 판단 불가다.

동일 모델 구조라 속도 차이는 거의 없다. 동일 기본 val 평가에서 best67 2.85ms/장, last87 2.86ms/장이었다. 단일 실행의 작은 속도 차이를 모델 구조의 개선으로 해석하지 않는다. 사람 누락 우선이라는 현재 조건에서는 best67을 기본 후보로 유지하고, 상자 중심 용도는 last87을 비교 후보로 보존한다. 현장 조건에서의 실제 누락과 오경보, 전체 파이프라인 지연을 따로 검증해야 한다.

## 9. 50장 재시험과 기존 Colab 결과
선정 주제는 사람 20장, 상자 15장, 손수레 10장, 소화기 5장이다. 한 사진에 여러 클래스가 있어 정답 객체는 사람 49개, 상자 36개, 소화기 5개, 손수레 11개로 총 101개다. 이전 8장과 원본 프레임이 겹치지 않으며 46개 파일명 기반 영상 그룹에서 골랐다. 소화기 5장은 같은 그룹에서 나온 프레임이므로 독립 표본으로 취급하지 않는다.

사용자 Colab 결과 ZIP에는 이전 8장과 새 50장이 함께 들어 있었다. 선정 manifest의 파일명으로 새 50장만 분리했다. 그때 YOLO26s는 43 epoch 모델이었다. 이후 최종 모델, 바탕화면의 67 epoch 복사본, 이전 43 epoch 모델을 같은 50장에 실제 추론했다. confidence 0.25, matching IoU 0.5, FP16, 실제 batch1, 첫 실제 이미지 5회 워밍업 조건이다.

| 모델 | 검출 / 정답 | 추가 / 누락 | 순수 추론 중앙값 |
|---|---|---|---|
| YOLOv8n 최종 best98 | 97 / 101 | 4 / 4 | 2.96ms |
| YOLO26s best67 | 96 / 101 | 3 / 5 | 4.59ms |
| YOLO26s 이전43 | 95 / 101 | 3 / 6 | 5.14ms |

best67과 last87의 50장 클래스별 검출 수는 같았다. 사람 47/49, 상자 35/36, 소화기 5/5, 손수레 9/11이었다. 작은 표본으로는 전체 검증셋에서 확인된 차이를 구분하지 못했다. 속도는 RTX4060의 단일 실행 참고값이며 영상 전체 FPS가 아니다. Colab T4에서 얻은 수치와 직접 비교하지 않는다.

리스트 입력이 내부적으로 일괄 배치가 될 수 있어 최종 속도 시험은 경로를 한 장씩 호출하도록 수정했다. 수정 후 실제 batch1 결과만 위 표에 사용했다. 4개 가중치 각각 50장 시험이 메모리 오류 없이 끝났고 RAM 여유의 관측 최솟값은 16.64GiB였다.

## 10. 새 환경에서 재현하는 순서
기존 결과를 덮어쓰지 않는 새 작업·출력 폴더를 사용한다. 이번 인계를 위해 재학습하지는 않았다. Python과 의존성을 준비한 뒤 데이터, 캐시, 학습, 평가 순으로 진행한다.

### 10.1 코드와 환경 복원
재현 ZIP을 풀면 source, evidence, dataset, initial_weights, resume_epoch6 폴더가 나온다. source 폴더를 작업 루트로 사용한다. 같은 HEAD만 clone하는 것으로 작업 스냅샷을 대체하지 않는다. 아래 명령은 source 폴더에서 실행하며 Python3.12.16을 전제로 한다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r ..\evidence\requirements.txt --extra-index-url https://download.pytorch.org/whl/cu126
Copy-Item ..\initial_weights\yolov8n.pt .\yolov8n.pt
Copy-Item ..\initial_weights\yolo26s.pt .\yolo26s.pt
```

압축 해제 구조가 다르면 상대 경로를 맞춘다. Python, torch CUDA, Ultralytics와 핵심 패키지 버전을 environment.json과 대조한다. 초기 가중치와 코드의 해시도 확인한다. 설치 환경과 네트워크 상태에 따라 패키지 설치가 별도로 필요하다.

### 10.2 같은 데이터 선택 복원
같은 PC에서는 이미 변환된 원본 이미지를 재사용한다. ZIP부터 변환하려면 prepare_selected.py와 고정된 클래스 매핑을 사용하고 공식 train/val을 유지한다. 무작위로 분할을 다시 만들지 않는다.

다음 명령은 기존 변환 이미지와 패키지의 선택표·정답 라벨로 같은 필터 데이터셋을 새 폴더에 복원한다. 파일 해시를 확인하고 같은 볼륨에서는 가능하면 hardlink를 사용한다. 원본 파일을 수정하지 않는다.

```powershell
.\.venv\Scripts\python.exe scripts/dataset/restore_selected_training_data.py --source D:/A7-1-data/processed/aihub510_20261222_184132 --selection ../dataset --output D:/A7-1-data/processed/reproduced_filtered_20261223
.\.venv\Scripts\python.exe scripts/dataset/validate_splits.py --dataset-dir D:/A7-1-data/processed/reproduced_filtered_20261223 --workers 4 --report-out D:/A7-1-data/processed/reproduced_filtered_20261223/validation.json
```

결과는 train12,040/val4,840/test0이며 위반·경고가 모두 0이어야 한다. manifest 해시는 4절과 같아야 한다. 복원 CLI는 새 출력 폴더만 허용하고 중간 실패를 완료로 표시하지 않는다. 원본 이미지가 없으면 이 패키지만으로 학습할 수 없다.

### 10.3 캐시와 새 학습 실행
약10.87GiB의 입력 캐시와 디스크 여유를 확보한다. 캐시 작성기는 40GiB의 디스크 여유를 유지하는 보호 조건이 있다. 아래 출력 폴더들은 아직 존재하지 않는 새 이름을 사용한다.

```powershell
.\.venv\Scripts\python.exe scripts/training/resized_image_cache.py --dataset D:/A7-1-data/processed/reproduced_filtered_20261223 --output D:/A7-1-data/runs/reproduced_cache640_20261223
.\.venv\Scripts\python.exe scripts/ops/run_training_comparison.py --data D:/A7-1-data/processed/reproduced_filtered_20261223/dataset.yaml --output D:/A7-1-data/runs/reproduced_comparison_20261223 --resized-cache D:/A7-1-data/runs/reproduced_cache640_20261223
```

감독 스크립트는 RAM12GiB, commit12GiB, GPU3.5GiB 여유를 기다린 뒤 workers0/batch2로 두 모델을 순차 학습한다. 실행 중에는 RAM4GiB 또는 commit6GiB 미만에서 대기한다. 외부 작업의 급격한 자원 변화까지 무오류를 보장하지는 않는다. 같은 출력에 중복 실행하지 않는다.

새 실행은 처음부터 캐시를 사용하므로 원래 YOLOv8n의 6 epoch 이전과 7 epoch 이후 재개 이력까지 복제하지는 않는다. 입력 픽셀 동등성은 확인했지만 난수 순서와 수치 동일성은 별개다. 원래 재개 경로는 제공한 resume_epoch6 체크포인트와 설정·CSV를 이용해 추적할 수 있다. 새 학습의 best epoch가 원본과 같다고 가정하지 않는다.

### 10.4 6 epoch 체크포인트에서 재개
이 경로는 YOLOv8n의 저장된 optimizer 상태를 사용하려는 경우다. 아직 존재하지 않는 새 출력 폴더를 만들고 패키지의 resume_epoch6 내용 전체를 그 폴더로 복사한다. 인계 코드가 새 데이터 경로와 save_dir를 재개 호출에 명시적으로 전달한다. 원래 출력 폴더를 재사용하지 않으며 데이터 manifest 해시는 원본과 같아야 한다.

```powershell
New-Item -ItemType Directory D:/A7-1-data/runs/replay_from_epoch6_20261223
Copy-Item ../resume_epoch6/* D:/A7-1-data/runs/replay_from_epoch6_20261223/ -Recurse
.\.venv\Scripts\python.exe scripts/ops/run_training_comparison.py --data D:/A7-1-data/processed/reproduced_filtered_20261223/dataset.yaml --output D:/A7-1-data/runs/replay_from_epoch6_20261223 --resized-cache D:/A7-1-data/runs/reproduced_cache640_20261223 --continue-run
```

비교 스크립트가 데이터 manifest를 확인한 뒤 YOLOv8n은 7 epoch부터 남은 예산을 진행하고 YOLO26s는 초기 가중치에서 시작한다. 완료된 87 epoch last는 optimizer가 정리됐으므로 이 재개 파일을 대신할 수 없다. 이 경로도 전체 RNG 상태를 완벽히 복원한다고 보장하지 않는다.

### 10.5 완료 확인과 평가
CSV가 100행인지가 아니라 progress.json/pipeline_status의 completed, 종료 코드0, 두 모델의 평가 결과가 있는지를 확인한다. 설정된 조기 종료로 100 epoch 미만에 끝나도 정상이다. comparison.json, comparison.md, args.yaml, results.csv, 환경과 가중치 해시를 함께 보관한다.

67/87 상세 비교 코드는 scripts/ops/compare_yolo26_checkpoints.py에 있다. 기본 val과 fixed-confidence0.25 평가를 구분한다. 코드의 best67/last87 표시는 이번 보관 실행 전용이며 신규 학습의 최적 epoch가 달라지면 표시도 수정해야 한다. 신규 학습의 기본 평가는 compare_yolo.py가 자동 생성한다.

## 11. 해시와 재현 범위
MODEL_MANIFEST는 모델 파일을, source_manifest는 실제 코드를, dataset/integrity는 원본 이미지와 라벨을 검증한다. PACKAGE_MANIFEST는 인계 파일 전체를 검증한다. 서로 다른 검증 범위를 혼동하지 않는다.

```powershell
Get-FileHash .\yolo26s_best_epoch67_run87.pt -Algorithm SHA256
```

설정·버전·초기 가중치·데이터 선택·입력 픽셀이 같아도 GPU, 드라이버, 연산 구현, 재개 시 RNG 차이로 최적 epoch와 소수점 결과가 달라질 수 있다. 같은 파일 해시의 확인과 같은 실험 절차의 재현을 구분한다. 첫6epoch 이후 재개 체크포인트는 추가적인 추적 자료다.

## 12. 남은 검증과 인계 상태
독립 Q40 현장 영상, 가림·역광·원거리 사람, 객체가 없는 배경 장면, 실제 카메라 입력과 다중 카메라 전체 지연은 아직 평가하지 않았다. 손수레는 고정 confidence에서도 약15%를 놓쳤고 목재상자·말통은 양성 자료가 없다. 창고 배경의 모든 상자를 라벨이 완전하게 주석했는지도 별도 검토해야 한다.

사람 누락 우선이라는 현재 조건에서는 YOLO26s best67과 confidence0.25를 초기 현장 시험 조건으로 추천한다. 상자 중심 용도에서는 last87도 비교하고, 속도·경량성이 우선이면 YOLOv8n을 대안으로 유지한다. 이는 파일럿 후보 선택이며 자동 안전 판정이나 배포 승인으로 간주하지 않는다.

원본 데이터, 기존 체크포인트, 바탕화면 보관본, 작업 브랜치는 보존했다. 이번 보고서와 패키지를 작성하며 배포·병합·커밋·푸시하지 않았다.

## 13. 증거 파일
재현 ZIP의 evidence에 최종 결과, 환경, 전체 인자와 학습 CSV를 보관했다. source/docs 안의 상세 점검 기록도 참고할 수 있다.

- comparison.json, environment.json, requirements.txt, validation.json
- yolov8n/args.yaml, results.csv와 yolo26s/args.yaml, results.csv
- 67_vs_87_default_val.json: 기본 val의 클래스별 AP와 P/R
- 67_vs_87_fixed_conf025.json: 같은 confidence의 전체4840장 TP/FP/FN
- selected50_final.json: 최종 모델과 67/43 복사본의 실제 추론
- colab_43epoch_50_and_8.json: 사용자 Colab 결과의50장/8장 분리 분석
- selected50_manifest.json: 선정 기준, 영상 그룹, 유사 후보와 사진 해시
- dataset/filter_audit.json, manifest_records.jsonl, integrity.json과 정답 라벨
- source_state.json, source_manifest.json과 실제 작업 코드

인계 과정에서 새 데이터·출력 경로로 재개할 때 원래 경로가 상속되지 않도록 compare_yolo.py의 경로 전달을 보완했다. 학습 수학 인자는 바꾸지 않았고 수정 전 스크립트를 evidence/training_code_before_path_fix에 보관했다. 고정 버전 trainer에서 새 data/save_dir 적용을 확인하는 테스트1개, 데이터 복원·변조 거부 테스트2개와 기존 비교 가드3개가 통과했다. 기존 완료 모델은 변경하거나 재학습하지 않았다.

원래 최종 실행 경로는 D:/A7-1-data/runs/comparison_memorysafe_20261222_211203이다. 최종 모델3개는 보고서·재현 자료와 분리한 모델 ZIP으로 제공한다.
