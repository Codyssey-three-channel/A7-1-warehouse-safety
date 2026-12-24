#!/usr/bin/env python3
"""운영(Production) 배포 사전 검증 CLI (preflight_check.py).

- .env 파일의 데모 플래그/약한 비밀키/SQLite/Mock 어댑터/CORS 설정 검증
- 모델 파일이 있는지, 학습 기록의 SHA-256과 같은지 확인
"""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop scripts/ops/preflight_check.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

MODEL_CARDS = Path(__file__).resolve().parents[2] / "backend/app/model_cards.json"


# 물건 윤곽을 찾는 MobileSAM. 받는 곳은 docs/training_results_2026-12-23.md 5절
FACE_SHA256 = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
SEGMENTER_SHA256 = "6dbb90523a35330fedd7f1d3dfc66f995213d81b29a5ca8108dbcdd4e37d6c2f"


def parse_env_file(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        data[k.strip()] = v.strip().strip('"').strip("'")
    return data


def check_prod_env(env: dict[str, str]) -> list[str]:
    errs: list[str] = []
    if env.get("APP_MODE") != "production":
        errs.append("APP_MODE 는 반드시 'production' 이어야 합니다.")
    if env.get("ENABLE_DEMO_SEED", "").lower() != "false":
        errs.append("ENABLE_DEMO_SEED 는 반드시 'false' 여야 합니다.")
    if env.get("ENABLE_DEMO_ENDPOINTS", "").lower() != "false":
        errs.append("ENABLE_DEMO_ENDPOINTS 는 반드시 'false' 여야 합니다.")
    if env.get("ALLOW_MOCK_FALLBACK", "").lower() != "false":
        errs.append("ALLOW_MOCK_FALLBACK 는 운영에서 'false' 를 권장/강제합니다.")

    for key, min_len in (("APP_SECRET_KEY", 32), ("EDGE_API_TOKEN", 16), ("BOOTSTRAP_ADMIN_TOKEN", 16)):
        val = env.get(key, "")
        if len(val) < min_len or "REPLACE" in val or "CHANGE_ME" in val or val.startswith("dev-"):
            errs.append(f"{key} 가 비어 있거나 플레이스홀더/약한 값입니다 (최소 {min_len}자).")

    db_url = env.get("DATABASE_URL", "")
    if not db_url.startswith("postgresql"):
        errs.append("DATABASE_URL 은 운영 PostgreSQL URL 이어야 합니다.")
    if "REPLACE" in db_url or "CHANGE_ME" in db_url:
        errs.append("DATABASE_URL 에 플레이스홀더 비밀번호가 남아 있습니다.")

    llm_ro_url = env.get("LLM_RO_DATABASE_URL", "")
    if not llm_ro_url.startswith("postgresql"):
        errs.append("LLM_RO_DATABASE_URL 은 읽기 전용 PostgreSQL(llm_ro) URL 이어야 합니다.")
    elif "REPLACE" in llm_ro_url or "CHANGE_ME" in llm_ro_url:
        errs.append("LLM_RO_DATABASE_URL 에 플레이스홀더 비밀번호가 남아 있습니다.")
    elif llm_ro_url == db_url:
        errs.append("LLM_RO_DATABASE_URL 은 DATABASE_URL(app_rw)과 분리된 llm_ro 계정이어야 합니다.")

    if env.get("DETECTOR_BACKEND", "mock") == "mock":
        errs.append("운영에서는 DETECTOR_BACKEND=yolov8, yolo26, rfdetr, onnx 중 하나를 지정해야 합니다.")
    for key in ("POSTGRES_ADMIN_PASSWORD", "POSTGRES_APP_PASSWORD", "POSTGRES_LLM_RO_PASSWORD", "REDIS_PASSWORD", "MINIO_ACCESS_KEY", "MINIO_SECRET_KEY"):
        if not env.get(key) or "REPLACE" in env[key]:
            errs.append(f"{key} 가 비어 있거나 플레이스홀더입니다.")
    weights = env.get("DETECTOR_WEIGHTS_PATH", "")
    if weights.startswith("/models/"):  # compose가 MODELS_DIR을 /models로 연결한다
        local = Path(env.get("MODELS_DIR") or "models") / weights.removeprefix("/models/")
        cards = {c["file"]: c["sha256"] for c in json.loads(MODEL_CARDS.read_text(encoding="utf-8"))}
        if not local.is_file():
            errs.append(f"모델 파일이 없습니다: {local}. docs/training_results_2026-12-23.md의 '모델 넣는 법'을 보세요.")
        elif local.name not in cards:
            print(f"[WARN] 학습 기록이 없는 모델입니다: {local.name}. backend/app/model_cards.json에 추가하지 않으면 배우지 않은 물건도 찾을 수 있다고 봅니다.")
        elif hashlib.sha256(local.read_bytes()).hexdigest() != cards[local.name]:
            errs.append(f"모델 파일이 기록과 다릅니다(SHA-256): {local}")
    segmenter = env.get("SEGMENTER_WEIGHTS_PATH", "")
    if env.get("SEGMENTER_BACKEND") == "mobilesam" and segmenter.startswith("/models/"):
        local = Path(env.get("MODELS_DIR") or "models") / segmenter.removeprefix("/models/")
        if not local.is_file():
            errs.append(f"윤곽 모델 파일이 없습니다: {local}. docs/training_results_2026-12-23.md의 '모델 넣는 법'을 보세요.")
        elif hashlib.sha256(local.read_bytes()).hexdigest() != SEGMENTER_SHA256:
            errs.append(f"윤곽 모델 파일이 기록과 다릅니다(SHA-256): {local}")
    face = env.get("FACE_MODEL_PATH", "")
    if not face:
        errs.append("FACE_MODEL_PATH 가 비어 있습니다. 보고서 사진의 얼굴을 가릴 수 없습니다. docs/face_blur_check.md를 보세요.")
    elif face.startswith("/models/"):
        local = Path(env.get("MODELS_DIR") or "models") / face.removeprefix("/models/")
        if not local.is_file():
            errs.append(f"얼굴 찾기 모델 파일이 없습니다: {local}. docs/face_blur_check.md를 보세요.")
        elif hashlib.sha256(local.read_bytes()).hexdigest() != FACE_SHA256:
            errs.append(f"얼굴 찾기 모델 파일이 기록과 다릅니다(SHA-256): {local}")
    if env.get("LLM_BACKEND", "mock") == "mock":
        errs.append("운영에서는 LLM_BACKEND=api(기본) 또는 ollama 를 써야 합니다.")
    if env.get("LLM_BACKEND") == "api" and not (env.get("LLM_API_BASE_URL", "").startswith("https://") and env.get("LLM_API_KEY") and env.get("LLM_API_MODEL")):
        errs.append("LLM_BACKEND=api 는 LLM_API_BASE_URL(https), LLM_API_KEY, LLM_API_MODEL 이 필요합니다.")
    if env.get("STORAGE_BACKEND", "local") != "minio":
        errs.append("운영에서는 STORAGE_BACKEND=minio 를 사용하세요.")
    cors = env.get("CORS_ALLOW_ORIGINS", "")
    if "*" in cors or "localhost" in cors or "127.0.0.1" in cors:
        errs.append("CORS_ALLOW_ORIGINS 에서 wildcard/localhost 를 제거하고 실제 HTTPS 도메인을 지정하세요.")
    return errs


def check_compose_pinned_tags(compose_path: Path) -> list[str]:
    errs: list[str] = []
    for lineno, line in enumerate(compose_path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if stripped.startswith("image:") and ":latest" in stripped:
            errs.append(f"{compose_path.name}:{lineno} 에 ':latest' 태그가 남아 있습니다: {stripped}")
    return errs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="운영 배포 사전 보안 검증")
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--check-compose", type=Path, action="append", default=[])
    args = parser.parse_args(argv)
    if not args.env_file.exists():
        print(f"[ERROR] env 파일 없음: {args.env_file}", file=sys.stderr)
        return 2
    errs = check_prod_env(parse_env_file(args.env_file))
    for cp in args.check_compose:
        if cp.exists():
            errs.extend(check_compose_pinned_tags(cp))
        else:
            errs.append(f"compose 파일 없음: {cp}")
    if errs:
        print(f"[FAIL] {len(errs)}개 항목 조치 필요:")
        for e in errs:
            print(f"  - {e}")
        return 1
    print("[OK] 운영 사전 검증 통과!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
