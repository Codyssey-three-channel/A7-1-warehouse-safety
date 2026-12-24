#!/usr/bin/env python3
"""파인튜닝 CLI (`ultralytics` 선택 의존성, Q7 사전 검증 + weights_sha256 산출)."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop scripts/training/train_yolo.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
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
        "workers": int(cfg.get("workers", 4)),
        "hsv_h": float(cfg.get("hsv_h", 0.01)),
        "hsv_s": float(cfg.get("hsv_s", 0.4)),
        "hsv_v": float(cfg.get("hsv_v", 0.4)),
        "fliplr": float(cfg.get("fliplr", 0.5)),
        "flipud": float(cfg.get("flipud", 0.0)),
        "mosaic": float(cfg.get("mosaic", 0.8)),
        "freeze": int(cfg.get("freeze", 0)),
        # 상대 경로는 ultralytics가 runs/detect 아래로 옮긴다
        "project": str(Path(out_dir).resolve()),
        "name": "train",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="YOLOv8/YOLO26 도메인 파인튜닝 실행기")
    parser.add_argument("--config", type=Path, default=Path("configs/train/baseline_6class.yaml"))
    parser.add_argument("--data", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, default=Path("runs/safety_cv_train"))
    parser.add_argument("--dry-run", action="store_true", help="학습 계획을 JSON으로 출력하고 종료")
    parser.add_argument("--skip-split-check", action="store_true")
    parser.add_argument("--device", default=None, help="예: 0, cpu. 비우면 자동")
    parser.add_argument("--epochs", type=int, default=None, help="설정 파일의 값 대신 쓴다")
    parser.add_argument("--max-hours", type=float, default=None, help="이 시간이 지나면 에폭이 끝날 때 멈춘다. resume.pt로 이어서 한다")
    parser.add_argument("--resume", type=Path, default=None, help="이전 실행이 남긴 resume.pt")
    args = parser.parse_args(argv)

    plan = build_train_plan(args.config, args.data, args.output_dir)
    if args.device is not None:
        plan["device"] = args.device
    if args.epochs is not None:
        plan["epochs"] = args.epochs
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

    args.output_dir.mkdir(parents=True, exist_ok=True)
    resume_pt = args.output_dir / "resume.pt"
    started, stopped_early = time.monotonic(), []

    def keep_resume_point(trainer) -> None:
        # 학습이 끝나면 last.pt에서 옵티마이저 상태가 지워져 이어서 할 수 없다. 지워지기 전에 복사한다
        shutil.copy(trainer.last, resume_pt)

    def stop_on_time(trainer) -> None:
        if args.max_hours and time.monotonic() - started >= args.max_hours * 3600 and trainer.epoch + 1 < trainer.epochs:
            stopped_early.append(trainer.epoch + 1)
            trainer.stop = True

    model = YOLO(str(args.resume) if args.resume else plan["model"])
    model.add_callback("on_model_save", keep_resume_point)
    model.add_callback("on_fit_epoch_end", stop_on_time)
    if args.resume:
        model.train(resume=True, data=plan["data"], **({"device": args.device} if args.device is not None else {}))
    else:
        model.train(**{k: v for k, v in plan.items() if k != "model"})
    if not stopped_early:
        resume_pt.unlink(missing_ok=True)  # 끝까지 돌았다. 남겨 두면 다음 실행이 이어서 하려고 한다

    best_pt = Path(model.trainer.best)  # 이어서 한 학습은 처음 실행한 폴더에 저장된다
    if best_pt.exists():
        meta = {
            "best_pt": str(best_pt),
            "weights_sha256": sha256_file(best_pt),
            "finished": not stopped_early,
            "last_epoch": model.trainer.epoch + 1,
            "plan": plan,
        }
        (args.output_dir / "train_manifest.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
