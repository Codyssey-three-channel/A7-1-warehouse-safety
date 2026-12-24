#!/usr/bin/env python3
"""RF-DETR을 YOLO26s와 같은 사진으로 학습하고 채점까지 한다. 멈추면 같은 명령을 다시 실행한다. 끝난 단계는 건너뛴다.

  python scripts/training/run_rfdetr_comparison.py --dataset <filtered_dataset> --yolo models/yolo26s_best_epoch67_run87.pt

GPU 메모리가 모자라면 --batch 2, 그래도 모자라면 --save-memory를 더한다.
단계별 설명과 결과 읽는 법: docs/rfdetr_comparison.md
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXPECTED = {"train": 12040, "val": 4840, "unseen": 909}  # 지난번 학습과 같은 사진인지 장수로 확인한다


def set_aside(path: Path) -> None:
    """중간에 멈춰 쓸 수 없는 폴더를 지우지 않고 옆으로 옮긴다."""
    if path.exists():
        n = 1
        while (moved := path.with_name(f"{path.name}_stopped{n}")).exists():
            n += 1
        path.rename(moved)
        print(f"멈춘 폴더를 옮겼습니다: {moved}", flush=True)


def steps(args: argparse.Namespace) -> list[tuple[str, Path, Path, list[str]]]:
    """(이름, 폴더, 다 됐다는 표시 파일, 명령)"""
    coco, unseen, model, score = (args.runs / n for n in ("coco", "unseen", "rfdetr", "score"))
    train = ["scripts/training/train_rfdetr.py", "--data", str(coco), "--output", str(model), "--epochs", str(args.epochs),
             "--batch", str(args.batch), "--workers", str(args.workers), "--device", args.device]
    if args.save_memory:
        train.append("--save-memory")
    if (model / "last.ckpt").is_file():
        train.append("--resume")
    return [
        ("자료 바꾸기", coco, coco / "summary.json", ["scripts/dataset/to_coco.py", "--data", str(args.dataset / "dataset.yaml"), "--output", str(coco)]),
        ("채점할 사진 고르기", unseen, unseen / "summary.json", ["scripts/dataset/clip_split.py", "--dataset", str(args.dataset), "--output", str(unseen)]),
        ("RF-DETR 학습", model, model / "train_manifest.json", train),
        ("채점", score, score / "scores.md", ["scripts/training/score_detectors.py", "--data", str(unseen / "dataset.yaml"), "--output", str(score), "--device", args.device,
                                             "--model", f"yolo26s={args.yolo}@0.25", "--model", f"rfdetr={model / 'checkpoint_best_total.pth'}@0.50"]),
    ]


def wrong_counts(runs: Path) -> list[str]:
    coco, unseen = (json.loads((runs / n / "summary.json").read_text(encoding="utf-8")) for n in ("coco", "unseen"))
    got = {"train": coco["train"]["photos"], "val": coco["val"]["photos"], "unseen": unseen["val"]["photos"]}
    return [f"{k}: {got[k]}장 (지난번 {want}장)" for k, want in EXPECTED.items() if got[k] != want]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", type=Path, required=True, help="지난번 학습에 쓴 filtered_dataset 폴더")
    parser.add_argument("--yolo", type=Path, required=True, help="비교할 YOLO26s 모델 파일")
    parser.add_argument("--runs", type=Path, default=Path("runs/rfdetr_comparison"), help="결과를 둘 폴더")
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--batch", type=int, default=4)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--save-memory", action="store_true")
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--allow-other-photos", action="store_true", help="사진 수가 지난번과 달라도 계속한다")
    args = parser.parse_args(argv)
    for name in ("dataset", "yolo"):
        path = getattr(args, name)
        if not path.exists():
            print(f"[ERROR] 없습니다: {path}", file=sys.stderr)
            return 2
        setattr(args, name, path.resolve())
    args.runs = args.runs.resolve()
    args.runs.mkdir(parents=True, exist_ok=True)

    for i, (name, folder, done, command) in enumerate(steps(args), 1):
        if i == 3 and (wrong := wrong_counts(args.runs)) and not args.allow_other_photos:
            print("[ERROR] 지난번 학습과 사진 수가 다릅니다. 같은 조건의 비교가 아닙니다.\n  " + "\n  ".join(wrong), file=sys.stderr)
            return 3
        if done.is_file():
            print(f"[{i}/4] {name}: 이미 끝났습니다.", flush=True)
            continue
        print(f"[{i}/4] {name}", flush=True)
        if "--resume" not in command:
            set_aside(folder)
        code = subprocess.run([sys.executable, *command], cwd=ROOT).returncode
        if code or not done.is_file():
            print(f"[ERROR] {name}에서 멈췄습니다. 위 오류를 고친 뒤 같은 명령을 다시 실행하세요.", file=sys.stderr)
            return code or 4
    print(f"\n끝났습니다. 보내 줄 파일:\n  {args.runs / 'score' / 'scores.md'}\n  {args.runs / 'score' / 'scores.json'}\n  {args.runs / 'rfdetr' / 'train_manifest.json'}\n  {args.runs / 'rfdetr' / 'metrics.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
