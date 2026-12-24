#!/usr/bin/env python3
"""처음 보는 사진과 장소에서의 점수를 잰다. 멈추면 같은 명령을 다시 실행한다. 끝난 단계는 건너뛴다.

  1) 지금 모델을 학습에 없던 촬영분 909장으로 다시 채점한다 (몇 분)
     python scripts/training/run_place_split.py --filtered <filtered_dataset> --yolo models/yolo26s_best_epoch67_run87.pt
  2) 장소 세 곳을 통째로 빼고 다시 학습해 그 장소에서 채점한다 (며칠 걸릴 수 있다)
     python scripts/training/run_place_split.py --full <거르기 전 폴더>

결과 읽는 법: docs/training_results_2026-12-23.md 4절
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다. 순서를 이어 가는 방법은 run_rfdetr_comparison.py와 같다.
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from run_rfdetr_comparison import ROOT, set_aside

UNSEEN_PHOTOS = 909
FULL_PHOTOS = 34215 + 4840  # 거르기 전 학습과 검증. 거른 폴더를 넣는 실수를 잡는다
PLACES = "F02,G03,G05"
CONFIDENCE = 0.25


def photos(summary: Path) -> dict[str, int]:
    return {k: v["photos"] for k, v in json.loads(summary.read_text(encoding="utf-8")).items()}


def finished(done: Path) -> bool:
    if not done.is_file():
        return False
    # 시간 제한으로 멈춘 학습도 manifest를 남긴다
    return done.name != "train_manifest.json" or json.loads(done.read_text(encoding="utf-8"))["finished"]


def run_step(name: str, folder: Path, done: Path, command: list[str], resume: bool = False) -> int:
    if finished(done):
        print(f"[끝남] {name}", flush=True)
        return 0
    print(f"[시작] {name}", flush=True)
    if not resume:
        set_aside(folder)
    code = subprocess.run([sys.executable, *command], cwd=ROOT).returncode
    if code == 0 and finished(done):
        return 0
    print(f"[ERROR] {name}에서 멈췄습니다. 위 오류를 고친 뒤 같은 명령을 다시 실행하세요.", file=sys.stderr)
    return code or 4


def score(name: str, folder: Path, data: Path, model: Path, device: str) -> int:
    return run_step(name, folder, folder / "scores.md", ["scripts/training/score_detectors.py", "--data", str(data / "dataset.yaml"),
                                                          "--output", str(folder), "--device", device, "--model", f"yolo26s={model}@{CONFIDENCE}"])


def rescore(args: argparse.Namespace) -> int:
    split = args.runs / "unseen"
    if code := run_step("학습에 없던 촬영분 고르기", split, split / "summary.json", ["scripts/dataset/clip_split.py", "--dataset", str(args.filtered), "--output", str(split)]):
        return code
    if (got := photos(split / "summary.json")["val"]) != UNSEEN_PHOTOS and not args.allow_other_photos:
        print(f"[ERROR] 사진이 {got}장입니다. {UNSEEN_PHOTOS}장이어야 지난번 학습과 같은 자료입니다.", file=sys.stderr)
        return 3
    return score("지금 모델 채점", args.runs / "unseen_score", split, args.yolo, args.device)


def retrain(args: argparse.Namespace) -> int:
    split, model = args.runs / "places", args.runs / "yolo26s"
    if code := run_step(f"장소 나누기 ({args.places})", split, split / "summary.json",
                        ["scripts/dataset/clip_split.py", "--dataset", str(args.full), "--output", str(split), "--holdout-places", args.places]):
        return code
    count = photos(split / "summary.json")
    if sum(count.values()) != FULL_PHOTOS and not args.allow_other_photos:
        print(f"[ERROR] 사진이 {sum(count.values())}장입니다. 거르기 전 자료는 {FULL_PHOTOS}장입니다. 거른 폴더를 넣지 않았는지 보세요.", file=sys.stderr)
        return 3
    train = ["scripts/training/train_yolo.py", "--config", str(ROOT / "configs/train/yolo26s_rtx4060.yaml"), "--data", str(split / "dataset.yaml"),
             "--output-dir", str(model), "--device", "0" if args.device == "cuda" else args.device,
             # 목록만 있는 폴더라 사진 검사 도구가 읽지 못한다. 장소로 나눠 같은 촬영분이 양쪽에 들어갈 수 없다
             "--skip-split-check"]
    if args.epochs:
        train += ["--epochs", str(args.epochs)]
    if args.max_hours:
        train += ["--max-hours", str(args.max_hours)]
    if resume := (model / "resume.pt").is_file():
        train += ["--resume", str(model / "resume.pt")]
    if code := run_step(f"다시 학습하기 (학습 {count['train']}장, 처음 보는 장소 {count['val']}장)", model, model / "train_manifest.json", train, resume):
        return code
    best = Path(json.loads((model / "train_manifest.json").read_text(encoding="utf-8"))["best_pt"])
    return score("처음 보는 장소에서 채점", args.runs / "places_score", split, best if best.is_absolute() else ROOT / best, args.device)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--filtered", type=Path, help="지난번 학습에 쓴 filtered_dataset 폴더. 다시 채점할 때")
    parser.add_argument("--yolo", type=Path, default=Path("models/yolo26s_best_epoch67_run87.pt"), help="다시 채점할 모델")
    parser.add_argument("--full", type=Path, help="비슷한 사진을 거르기 전 폴더. 다시 학습할 때")
    parser.add_argument("--places", default=PLACES, help="검증으로 뺄 장소")
    parser.add_argument("--runs", type=Path, default=Path("runs/place_split"), help="결과를 둘 폴더")
    parser.add_argument("--epochs", type=int, default=None)
    parser.add_argument("--max-hours", type=float, default=None, help="이 시간이 지나면 에폭이 끝날 때 멈춘다. 같은 명령으로 이어서 한다")
    parser.add_argument("--device", default="cuda", help="cuda 또는 cpu")
    parser.add_argument("--allow-other-photos", action="store_true", help="사진 수가 지난번과 달라도 계속한다")
    args = parser.parse_args(argv)
    if not args.filtered and not args.full:
        parser.error("--filtered(다시 채점)나 --full(다시 학습) 가운데 하나는 있어야 합니다.")
    for name in ("filtered", "full") + (("yolo",) if args.filtered else ()):
        if path := getattr(args, name):
            if not path.exists():
                print(f"[ERROR] 없습니다: {path}", file=sys.stderr)
                return 2
            setattr(args, name, path.resolve())
    args.runs = args.runs.resolve()
    args.runs.mkdir(parents=True, exist_ok=True)

    results = []
    for wanted, work, folder in ((args.filtered, rescore, "unseen_score"), (args.full, retrain, "places_score")):
        if wanted:
            if code := work(args):
                return code
            results += [args.runs / folder / "scores.md", args.runs / folder / "scores.json"]
    if args.full:
        results.append(args.runs / "yolo26s" / "train_manifest.json")
    print("\n끝났습니다. 보내 줄 파일 (사진과 모델은 Git에 올리지 않는다):\n" + "\n".join(f"  {r}" for r in results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
