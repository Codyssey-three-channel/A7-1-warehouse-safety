#!/usr/bin/env python3
"""무료 코랩에서 YOLO26s에 말통, 소화기, 나무상자, 손수레를 더 가르치고 전과 견준다. yolo26s_new_items.ipynb가 부른다.

  python colab_yolo.py --pack <drive>/new_items.zip --work /content/new_items --drive <drive>/a7-yolo-new-items

지금 쓰는 YOLO26s(67번째 에폭)에서 시작한다. 끊기면 같은 명령으로 드라이브에 저장한 에폭부터 이어서 한다.
**실험용이다.** 합성 비율이 높고 AI-Hub 창고 사진이 없어, 창고에서 사람과 상자를 찾던 실력을 잊을 수 있다. 서비스에 넣기 전에 따로 잰다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 새로 만들었다. 채점은 scripts/training/score_detectors.py를 부른다.
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from colab_qwen import copy_over  # noqa: E402

SETTINGS = {"imgsz": 640, "epochs": 30, "patience": 8, "optimizer": "AdamW", "lr0": 0.0002, "cos_lr": True, "seed": 42,
            "hsv_h": 0.01, "hsv_s": 0.4, "hsv_v": 0.4, "fliplr": 0.5, "mosaic": 0.8, "close_mosaic": 5}
SAVE_EVERY = 5  # 에폭
SETS = {"open_val": "실제 공개 사진 51장", "judge": "합성 구역 판정 300장", "crate": "합성 나무상자 120장", "cart": "합성 손수레와 자키 120장"}


def unpack(pack: Path, work: Path) -> dict:
    if not (work / "pack.json").exists():
        print("사진을 푼다", flush=True)
        with zipfile.ZipFile(pack) as z:
            names = [n for n in z.namelist() if n != "pack.json"]
            z.extractall(work, names)
            z.extract("pack.json", work)  # 다 풀었다는 표시
    info = json.loads((work / "pack.json").read_text(encoding="utf-8"))
    for name in SETS:  # 에폭은 실제 사진 51장으로 고른다
        lines = [f"path: {json.dumps(work.as_posix())}", "train: train.txt", f"val: {name}.txt", f"names: {json.dumps(info['names'])}"]
        (work / f"{name}.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return info


def train(work: Path, drive: Path, batch: int, device: str, extra: dict) -> Path:
    from ultralytics import YOLO

    run, saved = work / "run", drive / "saved"
    weights = run / "weights"
    if not (weights / "last.pt").exists() and (saved / "last.pt").exists():
        for name in ("last.pt", "best.pt"):
            copy_over(saved / name, weights / name)
        if (saved / "results.csv").exists():
            copy_over(saved / "results.csv", run / "results.csv")
        print("드라이브에 저장한 에폭부터 이어서 한다", flush=True)
    resume = (weights / "last.pt").exists()
    model = YOLO(str(weights / "last.pt" if resume else work / "yolo26s_before.pt"))

    def keep(trainer) -> None:
        if (trainer.epoch + 1) % SAVE_EVERY == 0:
            for path in (weights / "best.pt", weights / "last.pt", run / "results.csv"):
                if path.exists():
                    copy_over(path, saved / path.name)

    model.add_callback("on_model_save", keep)
    if resume:
        model.train(resume=True)
    else:
        model.train(data=str(work / "open_val.yaml"), project=str(work), name="run", exist_ok=True, batch=batch, device=device, workers=2, **SETTINGS | extra)
    return weights / "best.pt"


def score(work: Path, best: Path, drive: Path, device: str) -> None:
    text = ["# YOLO26s에 새 물건을 더 가르친 결과", "", "before가 지금 쓰는 모델이고 after가 더 가르친 모델이다. **실험용이고 현장 성능이 아니다.** 실제 사진 51장은 에폭을 고르는 데도 썼다.", ""]
    for name, title in SETS.items():
        out = work / "scores" / name
        if not (out / "scores.md").exists():
            subprocess.run([sys.executable, str(HERE.parent / "score_detectors.py"), "--data", str(work / f"{name}.yaml"), "--output", str(out), "--device", device,
                            "--model", f"before={work / 'yolo26s_before.pt'}@0.25", "--model", f"after={best}@0.25"], check=True)
        text += [f"## {title}", "", (out / "scores.md").read_text(encoding="utf-8").replace("\n## ", "\n### ").replace("# 모델 비교\n", ""), ""]
        copy_over(out / "scores.json", drive / f"scores_{name}.json")
    (drive / "scores.md").write_text("\n".join(text), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pack", type=Path, required=True)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--drive", type=Path, required=True)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--epochs", type=int, help="시험할 때만 줄인다")
    a = ap.parse_args(argv)
    if not a.pack.is_file():
        raise SystemExit(f"{a.pack}가 없다. A7-1-models의 릴리스에서 new_items.zip을 받아 드라이브에 올린다")
    a.drive.mkdir(parents=True, exist_ok=True)
    work, done = a.work.resolve(), a.drive / "yolo26s_new_items_best.pt"
    info = unpack(a.pack, work)
    print(f"학습 {info['counts']['train']}장(합성 {info['synthetic_share']:.0%}), 실제 검증 {info['counts']['open_val']}장", flush=True)
    if not done.exists():
        copy_over(train(work, a.drive, a.batch, a.device, {"epochs": a.epochs} if a.epochs else {}), done)
    score(work, done, a.drive, a.device)
    print(f"끝났다. 드라이브의 {a.drive.name} 폴더에서 scores.md와 {done.name}을 받는다")
    return 0


if __name__ == "__main__":
    sys.exit(main())
