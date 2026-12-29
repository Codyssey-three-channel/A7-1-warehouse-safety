# 파인튜닝 · 추가 학습 스크립트 (`scripts/training/`)

상세 전략과 단계별 기준은 [`../../docs/fine_tuning_and_continual_learning_plan.md`](../../docs/fine_tuning_and_continual_learning_plan.md)를 참고하세요. Kaggle에서 학습하는 방법은 [Kaggle 학습 안내](../../docs/kaggle_training_guide.md)에 있습니다. Qwen v7을 캐글에서 학습할 때는 [`kaggle/qwen_v7_github.ipynb`](kaggle/qwen_v7_github.ipynb)를 Import해 씁니다.

```bash
# 1) 학습 계획 드라이런 (GPU 불필요)
python3 scripts/training/train_yolo.py --config configs/train/baseline_6class.yaml --dry-run

# 2) Stage 3 추가 학습 풀 빌드 (Replay Buffer 25% + 합성 비중 상한 30% + Q7 test 혼입 차단)
python3 scripts/training/build_retrain_pool.py --prior-jsonl data/processed/manifest_records.jsonl --fp-json retrain_export.json --out data/processed/retrain_v1_1.json

# 3) Stage 4 승격 게이트 판정 (F-15 결재 입력용, 자동 배포 금지)
python3 scripts/training/eval_on_q40.py --baseline-report eval_base.json --candidate-report eval_cand.json

# 4) ONNX 변환 + weights_sha256 매니페스트 생성
python3 scripts/training/export_onnx.py --weights runs/safety_cv_train/train/weights/best.pt --imgsz 640

# 5) 시간이 정해진 GPU에서 학습: 시간이 되면 멈추고 resume.pt를 남긴다. 그 파일로 이어서 한다
python3 scripts/training/train_yolo.py --data <dataset.yaml> --max-hours 11
python3 scripts/training/train_yolo.py --data <dataset.yaml> --max-hours 11 --resume runs/safety_cv_train/resume.pt

# 6) 두 모델을 같은 조건으로 학습·비교 (2026-12-23에 쓴 방법, Windows + 8GB GPU)
pip install -r scripts/training/requirements.txt
python scripts/ops/run_training_comparison.py --data <dataset.yaml> --output <새 폴더>

# 7) 학습과 검증이 같은 촬영분을 나눠 갖지 않게 목록을 다시 나누기
python scripts/dataset/clip_split.py --dataset <폴더> --output <새 폴더> --holdout-places F02,G03,G05

# 7-1) 처음 보는 사진으로 채점하고, 장소를 나눠 다시 학습해 채점하기까지 한 번에
python scripts/training/run_place_split.py --filtered <filtered_dataset> --full <거르기 전 폴더>

# 8) RF-DETR 학습과 YOLO26s와의 비교: docs/rfdetr_comparison.md

# 9) Qwen3.5 파인튜닝(윈도우): docs/qwen_windows_guide.md

# 10) 단위 테스트 (GPU 불필요)
python3 -m unittest scripts/training/test_training_pipeline.py -v
```
