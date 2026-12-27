#!/usr/bin/env python3
"""RF-DETR Small을 우리 물건으로 추가 학습한다. 자료는 scripts/dataset/to_coco.py로 먼저 바꾼다.

  시간 재기: train_rfdetr.py --data <COCO 폴더> --output runs/rfdetr_try --epochs 1
  학습:      train_rfdetr.py --data <COCO 폴더> --output runs/rfdetr
  이어서:    train_rfdetr.py --data <COCO 폴더> --output runs/rfdetr --resume
  더 가르치기: train_rfdetr.py --data <COCO 폴더> --output runs/rfdetr_more --start <우리 모델.pth> --lr 0.00005
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import json
import sys
import time
from importlib.metadata import version
from pathlib import Path

from train_yolo import sha256_file


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, required=True, help="to_coco.py가 만든 폴더")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--patience", type=int, default=10, help="검증 점수가 이만큼의 에폭 동안 오르지 않으면 멈춘다")
    parser.add_argument("--batch", type=int, default=4, help="GPU 메모리가 모자라면 2로 줄인다")
    parser.add_argument("--save-memory", action="store_true", help="느려지는 대신 GPU 메모리를 덜 쓴다")
    parser.add_argument("--workers", type=int, default=2, help="PC 메모리가 모자라면 0")
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--start", type=Path, help="이 모델에서 시작한다. 적지 않으면 COCO로 미리 학습한 가중치에서 시작한다")
    parser.add_argument("--lr", type=float, default=1e-4, help="학습률. 우리 모델을 더 가르칠 때는 낮춘다")
    parser.add_argument("--resume", action="store_true", help="같은 --output의 last.ckpt에서 이어서 한다")
    args = parser.parse_args(argv)

    data, out = args.data.resolve(strict=True), args.output.resolve()
    last = out / "last.ckpt"
    if args.resume and not last.is_file():
        print(f"[ERROR] 이어서 할 파일이 없습니다: {last}", file=sys.stderr)
        return 2
    if not args.resume and out.exists() and any(out.iterdir()):
        print(f"[ERROR] 비어 있지 않은 폴더입니다. 새 폴더를 쓰거나 --resume을 붙이세요: {out}", file=sys.stderr)
        return 2

    import rfdetr
    import torch

    if args.device.startswith("cuda") and not torch.cuda.is_available():
        print("[ERROR] GPU를 쓸 수 없습니다. CUDA용 PyTorch를 설치하세요.", file=sys.stderr)
        return 3

    started = time.monotonic()
    start = {"pretrain_weights": str(args.start.resolve(strict=True))} if args.start else {}
    model = rfdetr.RFDETRSmall(gradient_checkpointing=args.save_memory, **start)
    model.train(
        dataset_dir=str(data), output_dir=str(out), epochs=args.epochs, device=args.device, seed=args.seed,
        batch_size=args.batch, grad_accum_steps=max(1, 16 // args.batch),  # 한 번에 고치는 단위를 16장으로 맞춘다
        lr=args.lr, lr_encoder=args.lr * 1.5,  # rfdetr의 기본 비율
        num_workers=args.workers, early_stopping=True, early_stopping_patience=args.patience,
        tensorboard=False, **({"resume": str(last)} if args.resume else {}),
    )

    best = out / "checkpoint_best_total.pth"
    if not best.is_file():
        print(f"[ERROR] 학습은 끝났지만 {best.name}이 없습니다.", file=sys.stderr)
        return 4
    summary = json.loads((data / "summary.json").read_text(encoding="utf-8"))
    report = {
        "best": str(best),
        "minutes": round((time.monotonic() - started) / 60, 1),
        "peak_gpu_gb": round(torch.cuda.max_memory_reserved() / 1024**3, 2) if torch.cuda.is_available() else None,
        "rfdetr": version("rfdetr"),
        "settings": {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
        # 서비스에 쓰게 되면 backend/app/model_cards.json에 그대로 더한다
        "model_card": {"file": best.name, "sha256": sha256_file(best), "trained_objects": summary["train"]["objects"]},
    }
    (out / "train_manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
