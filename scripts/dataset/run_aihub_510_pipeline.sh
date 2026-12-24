#!/usr/bin/env bash
# 국내 IP / AI-Hub 승인 완료 로컬 PC 전용: AI-Hub 510 선택 다운로드 -> 리매핑/병합 -> 분할 검증
# 사용 예:
#   export AIHUB_API_KEY='<YOUR_KEY>'
#   bash scripts/dataset/run_aihub_510_pipeline.sh list
#   bash scripts/dataset/run_aihub_510_pipeline.sh run "KEY1,KEY2"
#   bash scripts/dataset/run_aihub_510_pipeline.sh run "KEY1,KEY2" "UA-02,UA-04,UC-18,UC-19,UC-20,UC-02" 5000

set -euo pipefail

MODE="${1:-list}"
FILEKEYS="${2:-}"
SITUATIONS="${3:-UA-02,UA-04,UC-18,UC-19,UC-20}"
MAX_IMAGES="${4:-5000}"

if ! command -v aihubshell >/dev/null 2>&1; then
  echo "[ERROR] aihubshell 미설치. 국내 IP 환경에서 아래 명령으로 설치하세요:"
  echo "  curl -o aihubshell https://api.aihub.or.kr/api/aihubshell.do && chmod +x aihubshell"
  exit 2
fi

if [[ "$MODE" == "list" ]]; then
  aihubshell -mode l -datasetkey 510
  exit 0
fi

if [[ -z "${AIHUB_API_KEY:-}" ]]; then
  echo "[ERROR] AIHUB_API_KEY 환경변수가 비어 있습니다."
  exit 2
fi
if [[ -z "$FILEKEYS" ]]; then
  echo "[ERROR] 전체 용량이 522.61 GB이므로 filekey 인자(예: \"KEY1,KEY2\")를 지정하세요."
  exit 2
fi

python3 scripts/dataset/download_datasets.py \
  --source aihub_warehouse_510 \
  --aihub-filekeys "$FILEKEYS" \
  --execute --confirm-licenses

python3 scripts/dataset/remap_and_merge.py \
  --raw-dir data/raw \
  --out-dir data/processed \
  --aihub-situations "$SITUATIONS" \
  --keep-empty-for-situations "UC-18" \
  --max-aihub-images "$MAX_IMAGES"

python3 scripts/dataset/validate_splits.py \
  --dataset-dir data/processed \
  --report-out data/processed/validation_report.json
