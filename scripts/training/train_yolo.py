#!/usr/bin/env python3
"""파인튜닝 CLI (`ultralytics` 선택 의존성, Q7 사전 검증 + weights_sha256 산출)."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_simple_yaml(path: Path) -> dict[str, Any]:
    """PyYAML 없이도 단순 key: value 설정을 파싱 (PyYAML 설치 시 우선 사용)."""
    text = path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore

        return dict(yaml.safe_load(text) or {})
    except ImportError:
        cfg: dict[str, Any] = {}
        for line in text.splitlines():
            s = line.split("#", 1)[0].strip()
            if not s or ":" not in s or s.startswith("-"):
                continue
            k, v = s.split(":", 1)
            val = v.strip()
            if val in ("", "{}"):
                continue
            try:
                cfg[k.strip()] = json.loads(val)
            except ValueError:
                cfg[k.strip()] = val
        return cfg


def build_train_plan(config_path: Path, data_yaml: Path | None = None, output_dir: Path | None = None) -> dict[str, Any]:
    cfg = load_simple_yaml(config_path)
    resolved_data = str(data_yaml or cfg.get("data_yaml", "data/processed/dataset.yaml"))
    out_dir = str(output_dir or "runs/safety_cv_train")
    return {
        "model": cfg.get("model", "yolov8n.pt"),
        "data": resolved_data,
        "imgsz": int(cfg.get("imgsz", 640)),
        "epochs": int(cfg.get("epochs", 100)),
        "patience": int(cfg.get("patience", 20)),
        "batch": int(cfg.get("batch", 16)),
        "optimizer": cfg.get("optimizer", "AdamW"),
        "lr0": float(cfg.get("lr0", 0.001)),
        "cos_lr": bool(cfg.get("cos_lr", True)),
        "seed": int(cfg.get("seed", 42)),
        "hsv_h": float(cfg.get("hsv_h", 0.01)),
        "flipud": float(cfg.get("flipud", 0.0)),
        "freeze": int(cfg.get("freeze", 0)),
        "project": out_dir,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="YOLOv8/YOLO26 도메인 파인튜닝 실행기")
    parser.add_argument("--config", type=Path, default=Path("configs/train/baseline_6class.yaml"))
    parser.add_argument("--data", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, default=Path("runs/safety_cv_train"))
    parser.add_argument("--dry-run", action="store_true", help="학습 계획을 JSON으로 출력하고 종료")
    parser.add_argument("--skip-split-check", action="store_true")
    args = parser.parse_args(argv)

    plan = build_train_plan(args.config, args.data, args.output_dir)
    if args.dry_run:
        print(json.dumps({"mode": "dry_run", "plan": plan}, ensure_ascii=False, indent=2))
        return 0

    data_path = Path(plan["data"])
    if not data_path.exists():
        print(f"[ERROR] dataset.yaml 없음: {data_path}", file=sys.stderr)
        return 2

    if not args.skip_split_check:
        processed_dir = data_path.parent
        validator = Path("scripts/dataset/validate_splits.py")
        if validator.exists():
            import subprocess

            res = subprocess.run([sys.executable, str(validator), "--dataset-dir", str(processed_dir)])
            if res.returncode != 0:
                print("[ERROR] Q7 분할/혼입 검증 실패 — 학습을 중단합니다.", file=sys.stderr)
                return res.returncode

    try:
        from ultralytics import YOLO  # type: ignore
    except ImportError:
        print("[ERROR] ultralytics 미설치: 학습용 GPU 환경에 `pip install ultralytics` 를 설치하세요.", file=sys.stderr)
        return 3

    model = YOLO(plan["model"])
    train_kwargs = {k: v for k, v in plan.items() if k != "model"}
    model.train(**train_kwargs)

    best_pt = args.output_dir / "train" / "weights" / "best.pt"
    if best_pt.exists():
        meta = {"best_pt": str(best_pt), "weights_sha256": sha256_file(best_pt), "plan": plan}
        (args.output_dir / "train_manifest.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
