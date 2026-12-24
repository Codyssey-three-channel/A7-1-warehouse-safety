#!/usr/bin/env python3
"""동결 Q40 평가셋(test) 평가 & Stage 4 승격 게이트 판정기 (자동 배포 금지 — 결재 입력용)."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop scripts/training/eval_on_q40.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def evaluate_promotion_gate(
    *,
    baseline_metrics: dict[str, Any],
    candidate_metrics: dict[str, Any],
    safety_classes: tuple[str, ...] = ("person", "fire_extinguisher"),
    max_safety_recall_drop: float = 0.01,
    min_map50_95_delta: float = 0.0,
) -> dict[str, Any]:
    """직전 운영 모델 대비 후보 모델의 승격 게이트 통과 여부 판정."""
    reasons: list[str] = []

    base_map = float(baseline_metrics.get("map50_95", 0.0))
    cand_map = float(candidate_metrics.get("map50_95", 0.0))
    map_delta = round(cand_map - base_map, 6)
    if map_delta < min_map50_95_delta:
        reasons.append(f"mAP50-95 하락: {base_map:.4f} -> {cand_map:.4f} (기준 delta >= {min_map50_95_delta})")

    base_pc = baseline_metrics.get("per_class_recall") or {}
    cand_pc = candidate_metrics.get("per_class_recall") or {}
    class_deltas: dict[str, float | None] = {}
    for cls in safety_classes:
        if cls in base_pc and cls in cand_pc:
            drop = float(base_pc[cls]) - float(cand_pc[cls])
            class_deltas[cls] = round(float(cand_pc[cls]) - float(base_pc[cls]), 6)
            if drop > max_safety_recall_drop:
                reasons.append(
                    f"안전 클래스 {cls} Recall 하락 {drop:.4f} > 허용치 {max_safety_recall_drop:.4f}"
                )
        else:
            class_deltas[cls] = None
            if cls not in cand_pc:
                reasons.append(f"안전 클래스 {cls} Recall 지표 누락")

    if int(candidate_metrics.get("synthetic_in_test_count", 0)) > 0:
        reasons.append("Q7 위반: 평가셋(test)에 합성 데이터가 혼입됨")

    return {
        "passed": len(reasons) == 0,
        "requires_f15_approval": True,
        "auto_deploy_allowed": False,
        "map50_95_delta": map_delta,
        "safety_recall_deltas": class_deltas,
        "reasons": reasons,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Q40 평가셋 기반 승격 게이트 판정기")
    parser.add_argument("--baseline-report", type=Path, required=True)
    parser.add_argument("--candidate-report", type=Path, required=True)
    parser.add_argument("--max-safety-recall-drop", type=float, default=0.01)
    parser.add_argument("--min-map50-95-delta", type=float, default=0.0)
    args = parser.parse_args(argv)

    base = json.loads(args.baseline_report.read_text(encoding="utf-8"))
    cand = json.loads(args.candidate_report.read_text(encoding="utf-8"))
    result = evaluate_promotion_gate(
        baseline_metrics=base,
        candidate_metrics=cand,
        max_safety_recall_drop=args.max_safety_recall_drop,
        min_map50_95_delta=args.min_map50_95_delta,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
