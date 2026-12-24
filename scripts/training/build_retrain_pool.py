#!/usr/bin/env python3
"""Stage 3 추가 학습용 retrain_pool 빌더 (Hard Negative + Replay Buffer 20~30% 혼합, Q7 가드)."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop scripts/training/build_retrain_pool.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any


def build_retrain_manifest(
    *,
    prior_train_records: list[dict[str, Any]],
    new_fp_records: list[dict[str, Any]],
    replay_ratio: float = 0.25,
    max_synthetic_ratio: float = 0.30,
    seed: int = 42,
) -> dict[str, Any]:
    """기존 train 대표 샘플(Replay Buffer)과 신규 승인 오탐(FP)을 안전하게 병합한다."""
    if not (0.0 <= replay_ratio <= 1.0):
        raise ValueError("replay_ratio 는 0.0~1.0 범위여야 합니다.")
    if not (0.0 <= max_synthetic_ratio <= 1.0):
        raise ValueError("max_synthetic_ratio 는 0.0~1.0 범위여야 합니다.")

    # Q7 가드: test 분할 레코드는 절대 추가 학습 풀로 혼입하지 않음
    for rec in list(prior_train_records) + list(new_fp_records):
        if str(rec.get("split", "")).lower() == "test":
            raise ValueError("Q7 위반: test 평가셋 샘플은 retrain_pool 학습 풀에 포함할 수 없습니다.")

    rng = random.Random(seed)
    real_prior = [r for r in prior_train_records if not r.get("is_synthetic")]
    syn_prior = [r for r in prior_train_records if r.get("is_synthetic")]

    # 신규 실촬영 FP 건수 대비 최소 replay_ratio 비중(또는 기존 real_prior의 replay_ratio) 확보
    target_replay = max(1, int(round(len(real_prior) * replay_ratio))) if real_prior else 0
    selected_real = rng.sample(real_prior, min(target_replay, len(real_prior))) if real_prior else []

    combined_real = list(new_fp_records) + selected_real
    # 합성 비중 상한 제어
    max_syn_count = int((len(combined_real) * max_synthetic_ratio) / max(1e-9, 1.0 - max_synthetic_ratio))
    selected_syn = rng.sample(syn_prior, min(max_syn_count, len(syn_prior))) if syn_prior and max_syn_count > 0 else []

    merged = combined_real + selected_syn
    # 중복 키 제거 (id 또는 sha256 기준)
    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for r in merged:
        key = str(r.get("sha256") or r.get("id") or json.dumps(r, sort_keys=True))
        if key in seen:
            continue
        seen.add(key)
        deduped.append({**r, "split": "train"})

    syn_count = sum(1 for r in deduped if r.get("is_synthetic"))
    return {
        "total": len(deduped),
        "new_fp_count": len(new_fp_records),
        "replay_real_count": len(selected_real),
        "synthetic_count": syn_count,
        "synthetic_ratio": round(syn_count / len(deduped), 4) if deduped else 0.0,
        "records": deduped,
    }


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s:
            rows.append(json.loads(s))
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stage 3 Hard-Negative + Replay Buffer 학습 풀 빌더")
    parser.add_argument("--prior-jsonl", type=Path, required=True)
    parser.add_argument("--fp-json", type=Path, required=True, help="/custom-datasets/{id}/export 결과 JSON")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--replay-ratio", type=float, default=0.25)
    parser.add_argument("--max-synthetic-ratio", type=float, default=0.30)
    args = parser.parse_args(argv)

    prior = _read_jsonl(args.prior_jsonl)
    fp_doc = json.loads(args.fp_json.read_text(encoding="utf-8"))
    fp_rows = fp_doc.get("samples", fp_doc if isinstance(fp_doc, list) else [])

    built = build_retrain_manifest(
        prior_train_records=prior,
        new_fp_records=fp_rows,
        replay_ratio=args.replay_ratio,
        max_synthetic_ratio=args.max_synthetic_ratio,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(built, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in built.items() if k != "records"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
