#!/usr/bin/env python3
"""말통, 소화기, 나무상자, 손수레를 가르칠 사진을 zip 하나로 묶는다. 코랩의 yolo26s_new_items.ipynb가 읽는다.

  python scripts/training/colab/pack_new_items.py --models <A7-1-models 폴더> --sordi <받은 SORDI zip을 푼 폴더> --output new_items.zip

RF-DETR 실험의 "나"와 "다"가 배운 2,134장(이슈 44)에 나무 틀 상자 360장(이슈 82)을 더한 2,494장이다. 공개 사진은 3번씩 센다.
AI-Hub 사진은 넣지 않는다. 사진이 기록(photos.jsonl)과 다르거나 평가용이 학습에 섞이면 멈춘다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 새로 만들었다.
from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts/dataset"))
from add_open_photos import check_photos  # noqa: E402

NAMES = ["person", "cardboard_box", "wood_crate", "fire_extinguisher", "jerrycan", "hand_cart"]
OPEN = ("photos-2026-12-24", "photos-pallet-crate-2026-12-24", "photos-jerrycan-crate-2026-12-24")
MADE = ("synthetic-jerrycan-extinguisher-train-2026-12-25", "synthetic-crate-train-2026-12-26", "synthetic-cart-train-2026-12-26", "synthetic-crate-frame-train-2026-12-28")
EVALS = {"judge": "synthetic-judge-eval-2026-12-25", "crate": "synthetic-crate-eval-2026-12-25", "cart": "synthetic-cart-eval-2026-12-26"}
WEIGHTS = "yolo-2026-12-23/yolo26s_best_epoch67_run87.pt"
OPEN_REPEAT = 3


def collect(models: Path, sordi: Path) -> tuple[dict[str, list[str]], dict[str, Path]]:
    """(목록 이름 -> zip 안의 경로들, zip 안의 경로 -> 파일)"""
    lists: dict[str, list[str]] = {"train": [], "open_val": []}
    files: dict[str, Path] = {"yolo26s_before.pt": models / WEIGHTS}

    def add(image: Path, group: str) -> str:
        inside = f"photos/{group}/images/{image.name}"
        label = image.parent.parent / "labels" / f"{image.stem}.txt"
        if inside in files:
            raise ValueError(f"이름이 같은 사진이 둘 있습니다: {inside}")
        if not label.is_file():
            raise ValueError(f"라벨이 없습니다: {label}")
        files[inside], files[f"photos/{group}/labels/{image.stem}.txt"] = image, label
        return inside

    for name in OPEN:
        found = check_photos(models / name)
        lists["train"] += [add(p, f"{name}-train") for p in found["train"]] * OPEN_REPEAT
        lists["open_val"] += [add(p, f"{name}-val") for p in found["val"]]
    for folder in (*(models / n for n in MADE), sordi):
        found = check_photos(folder)  # 평가용(synthetic_eval)이 들어 있으면 여기서 멈춘다
        if found["val"]:
            raise ValueError(f"합성 사진은 검증에 넣지 않습니다: {folder}")
        lists["train"] += [add(p, folder.name) for p in found["train"]]
    for key, name in EVALS.items():
        lists[key] = [add(p, name) for p in sorted((models / name / "synthetic_eval/images").glob("*.jpg"))]
    return lists, files


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", type=Path, required=True)
    ap.add_argument("--sordi", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    a = ap.parse_args(argv)
    lists, files = collect(a.models.resolve(strict=True), a.sordi.resolve(strict=True))
    counts = {k: len(v) for k, v in lists.items()}
    synthetic = sum("/synthetic-" in x for x in lists["train"])
    with zipfile.ZipFile(a.output, "x") as z:  # 사진은 이미 압축돼 있어 묶기만 한다
        for inside, path in files.items():
            z.write(path, inside)
        for name, lines in lists.items():
            z.writestr(f"{name}.txt", "".join(f"./{x}\n" for x in lines))
        z.writestr("pack.json", json.dumps({"names": NAMES, "counts": counts, "synthetic_share": round(synthetic / counts["train"], 3)}, ensure_ascii=False, indent=2))
    print(json.dumps({**counts, "합성 비율": round(synthetic / counts["train"], 3), "MB": round(a.output.stat().st_size / 1e6)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
