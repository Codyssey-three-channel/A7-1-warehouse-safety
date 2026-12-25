# 초기화 후 복구 순서

2026-12-21 종료 전 점검. 기준 커밋 e35da55에서 로컬 119개 테스트와 GitHub Actions 세 검사가 통과했다. 데모는 모의 탐지로 작동한다. 모델 학습과 현장 평가는 보류했다.

## 1. 로컬 데모

Windows에서 Git, Python 3.11, Node.js 22, PowerShell 7을 설치하고 아래 명령을 실행한다. 새 클론에서 실행하면 의존성을 설치하고 시연용 SQLite와 로컬 저장소를 만든다. 기존 프로젝트에서 실행하면 npm ci가 frontend/node_modules를 다시 구성한다.

```powershell
git clone https://github.com/Codyssey-three-channel/A7-1-warehouse-safety.git
cd A7-1-warehouse-safety
pwsh -NoProfile -ExecutionPolicy RemoteSigned -File scripts/ops/restore_demo.ps1
```

http://127.0.0.1:5173 에서 안전 담당자로 빠른 로그인 후 비상구 막힘과 사후 조치 대기를 확인한다. API 준비 상태는 http://127.0.0.1:8000/readyz 에서 확인한다. 종료는 Ctrl+C다. 의존성만 점검할 때는 스크립트에 `-CheckOnly`를 붙인다.

GPU 환경까지 복원하려면 실행 시 `-InstallGpu`를 붙인다. RTX 3060 Ti 8GB에서 PyTorch 2.8.0 CUDA 12.6 연산과 pip check를 확인했다. GPU 설치는 학습을 시작하지 않는다.

## 2. 데이터 복구

Git에는 API 키, 승인된 데이터 원본, DB, 학습 가중치가 없다. 초기화로 사라진 로컬 파일은 클론으로 복구되지 않는다. 별도로 보존한 승인 데이터가 있으면 이용 조건에 맞게 원래 폴더에 복원한다. 키는 AI-Hub에서 별도로 준비한다.

1. [선별·학습 인수인계](training_handoff.md)의 2절에 따라 라벨을 다시 받는다. 전체 라벨 520,720개에서 선택한 상황은 39,083개다. 검증용 4,840장과 학습용 목표 34,243장을 구분한다.
2. 기존 report 폴더가 있으면 summary.csv와 라벨 ZIP을 함께 사용한다. 검증용 VS_11과 VS_02는 각각 2,702장, 2,138장이었다. 원본 ID와 해상도를 대조했고 검증 객체는 10,475개였다.
3. 종료 전 TS_02와 TS_11은 수신 중이었다. 미완료 조각을 완성 ZIP으로 간주하지 않는다. 사라진 묶음은 다시 요청한다. 같은 묶음을 동시에 두 번 실행하지 않는다.
4. 빈 출력 폴더에서 변환하고 validation.json과 manifest_records.jsonl을 확인한다. 목재 상자와 말통 양성 샘플 보강, 소화기 표본 검수가 남았다. Q40 직접 촬영은 이번에는 [합성 평가 사진](synthetic_data_guide.md#구역-판정을-재는-사진)으로 대신한다. 실제 모델 승격은 별도 결재가 필요하다.

## 3. 후속 검증

프로젝트 루트의 PowerShell에서 실행한다. 평가 문항 형식 검사는 실제 LLM 평가와 구분한다.

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -X utf8 -m pytest backend/tests -q
& $py -X utf8 -m unittest scripts/dataset/test_dataset_pipeline.py scripts/training/test_training_pipeline.py scripts/bench/test_eval_llm_json.py
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
& $py -X utf8 scripts/bench/eval_llm_json.py --validate-only
```

복구 당시에는 Ollama와 qwen3:4b의 실제 평가 결과가 없었다. 2026-12-23에 잰 결과는 [LLM 연결 5절](llm_connection.md#5-확인한-것)에 있다. 로컬 Ollama를 설치하고 모델을 준비한 다음 아래 명령으로 평가한다. 모의 평가를 모델 정확도로 기록하지 않는다.

```powershell
ollama pull qwen3:4b
& $py -X utf8 scripts/bench/eval_llm_json.py --mode ollama --model qwen3:4b --no-think --report-out .venv/ollama-eval.json
```

운영용 PostgreSQL·Redis·사진 저장소, NVR 연결, 카메라별 4점 보정과 현장 시험은 [외부 실행 절차](external_execution_runbook.md)에 따라 별도로 검증한다. 로컬 SQLite 복구 리허설에서는 35개 테이블의 행 수와 무결성을 확인했다.
