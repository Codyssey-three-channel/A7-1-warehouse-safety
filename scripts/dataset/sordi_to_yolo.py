#!/usr/bin/env python3
"""Kaggle의 SORDI.ai Industrial Scene 04(합성, MIT)를 우리 학습 자료로 바꾼다.

  1) https://www.kaggle.com/datasets/sordi-ai/industrial-scene-04-dataset 에서 받아 압축을 푼다 (약 9.6GB, Kaggle 로그인 필요)
  2) sordi_to_yolo.py inspect <푼 폴더>                 # 물건 이름과 개수, 라벨을 그린 견본 (견본은 --sheet)
  3) sordi_to_yolo.py convert <푼 폴더> --output <새 폴더> --limit 600
  4) add_open_photos.py ... --synthetic <새 폴더>       # 합성이 30%를 넘으면 멈춘다

소화기, 자키, 트롤리만 쓴다. 말통과 나무상자는 이 자료에 없다. 학습에만 넣는다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import hashlib
import json
import random
import shutil
from collections import Counter, defaultdict
from pathlib import Path

NAMES = ["person", "cardboard_box", "wood_crate", "fire_extinguisher", "jerrycan", "hand_cart"]
# 자키는 사진에서 대차로 라벨을 단다 (docs/synthetic_data_guide.md)
MAP = {"fire_extinguisher": "fire_extinguisher", "jack": "hand_cart", "trolley": "hand_cart"}
# 우리 물건으로 볼지 눈으로 정하지 못했다. 라벨 없이 넣으면 배경으로 배우므로 이 물건이 나온 사진은 뺀다
UNSURE = {"dolly", "person", "human", "worker", "cardboard_box", "box", "carton", "wood_crate", "wooden_crate", "crate", "jerrycan", "canister", "hand_cart", "handcart", "cart", "pallet_truck", "hand_truck"}
WIDTH, HEIGHT = 1280, 720
IMAGES = {".jpg", ".jpeg", ".png"}


def key(name: str) -> str:
    return name.strip().lower().replace(" ", "_").replace("-", "_")


def read_boxes(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(data, dict):  # 목록을 감싼 모양도 받는다
        data = next((v for v in data.values() if isinstance(v, list)), [])
    return [{"name": key(b["ObjectClassName"]), **{k: float(b[k]) for k in ("Left", "Top", "Right", "Bottom")}} for b in data]


def pairs(root: Path) -> list[tuple[Path, Path]]:
    """사진과 라벨을 짝짓는다. images와 labels 아래의 같은 하위 폴더, 같은 이름이다."""
    labels = {}
    for p in root.rglob("*.json"):
        parts = p.relative_to(root).with_suffix("").parts
        if "labels" in parts:
            labels[tuple("*" if x == "labels" else x for x in parts)] = p
    out = []
    for p in root.rglob("*"):
        if p.suffix.lower() not in IMAGES:
            continue
        parts = p.relative_to(root).with_suffix("").parts
        label = labels.get(tuple("*" if x == "images" else x for x in parts)) if "images" in parts else None
        if label:
            out.append((p, label))
    if not out:
        raise ValueError(f"{root}에서 images와 labels의 짝을 찾지 못했습니다. 압축을 푼 폴더인지 확인하세요.")
    return sorted(out)


def yolo_lines(boxes: list[dict], width: int, height: int, least: float) -> list[str]:
    """화면 밖은 자르고, 짧은 변이 least픽셀보다 작은 네모가 있으면 ValueError를 낸다."""
    lines = []
    for b in boxes:
        if b["name"] not in MAP:
            continue
        x0, x1 = (min(max(b[k], 0), width) for k in ("Left", "Right"))
        y0, y1 = (min(max(b[k], 0), height) for k in ("Top", "Bottom"))
        if min(x1 - x0, y1 - y0) < least:
            raise ValueError("너무 작은 네모")
        lines.append(f"{NAMES.index(MAP[b['name']])} {(x0 + x1) / 2 / width:.6f} {(y0 + y1) / 2 / height:.6f} {(x1 - x0) / width:.6f} {(y1 - y0) / height:.6f}")
    return lines


def inspect(root: Path, sheet: Path | None) -> None:
    found = pairs(root)
    photos, boxes, sample = Counter(), Counter(), defaultdict(list)
    for image, label in found:
        names = [b["name"] for b in read_boxes(label)]
        boxes.update(names)
        for n in set(names):
            photos[n] += 1
            sample[n].append((image, label))
    print(f"사진 {len(found):,}장")
    for n, c in photos.most_common():
        print(f"{n:28} 사진 {c:7,}  네모 {boxes[n]:8,}  {'→ ' + MAP[n] if n in MAP else '이 물건이 나온 사진은 뺀다' if n in UNSURE else ''}")
    if sheet:
        import cv2
        import numpy as np

        rows, rng = [], random.Random(0)
        for n in [n for n in photos if n in MAP or n in UNSURE]:
            cells = []
            for image, label in rng.sample(sample[n], min(4, len(sample[n]))):
                pic = cv2.imread(str(image))
                for b in read_boxes(label):
                    if b["name"] == n:
                        cv2.rectangle(pic, (int(b["Left"]), int(b["Top"])), (int(b["Right"]), int(b["Bottom"])), (0, 0, 255), 3)
                cv2.putText(pic, n, (20, 60), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 255, 255), 4)
                cells.append(cv2.resize(pic, (480, 270)))
            cells += [np.zeros((270, 480, 3), np.uint8)] * (4 - len(cells))
            rows.append(np.hstack(cells))
        cv2.imwrite(str(sheet), np.vstack(rows))
        print(f"견본: {sheet}")


def convert(root: Path, output: Path, limit: int, seed: int, least: float) -> int:
    """물건마다 고르게, 이어 찍힌 사진이 몰리지 않게 고른다."""
    root = root.resolve(strict=True)
    ready, skipped = defaultdict(list), Counter()
    for image, label in pairs(root):
        boxes = read_boxes(label)
        names = {b["name"] for b in boxes}
        if names & UNSURE:
            skipped["정하지 못한 물건이 나옴"] += 1
            continue
        if not names & set(MAP):
            skipped["쓸 물건이 없음"] += 1
            continue
        try:
            lines = yolo_lines(boxes, WIDTH, HEIGHT, least)
        except ValueError:
            skipped["네모가 너무 작음"] += 1
            continue
        ready["+".join(sorted(names & set(MAP)))].append((image, lines))
    rng, chosen = random.Random(seed), []
    groups = sorted(ready.items(), key=lambda g: len(g[1]))
    for i, (_, items) in enumerate(groups):
        share = (limit - len(chosen)) // (len(groups) - i)
        n = min(share, len(items))
        step = len(items) / n if n else 1  # 이름 순서를 같은 간격으로 나눠 칸마다 하나씩
        chosen += [items[min(len(items) - 1, int((k + rng.random()) * step))] for k in range(n)]
    if not chosen:
        raise ValueError("쓸 사진이 없습니다. inspect로 물건 이름을 확인하세요.")
    images, labels = output / "train" / "images", output / "train" / "labels"
    images.mkdir(parents=True, exist_ok=False)
    labels.mkdir(parents=True)
    rows, count = [], Counter()
    for image, lines in chosen:
        source = image.relative_to(root).as_posix()
        name = f"sordi04_{hashlib.sha256(source.encode()).hexdigest()[:16]}"
        target = images / f"{name}{image.suffix.lower()}"
        shutil.copyfile(image, target)
        (labels / f"{name}.txt").write_text("".join(f"{x}\n" for x in lines), encoding="utf-8")
        count.update(NAMES[int(x.split()[0])] for x in lines)
        rows.append({"split": "train", "file": target.name, "sha256": hashlib.sha256(target.read_bytes()).hexdigest(), "source": "SORDI.ai Industrial Scene 04", "page": "https://www.kaggle.com/datasets/sordi-ai/industrial-scene-04-dataset", "original": source, "licence": "MIT", "is_synthetic": True})
    (output / "photos.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    (output / "data.yaml").write_text(f"path: .\ntrain: train/images\nnames: [{', '.join(NAMES)}]\n", encoding="utf-8")
    print(f"사진 {len(rows):,}장, 네모 {dict(count)}. 뺀 사진 {dict(skipped)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="job", required=True)
    look, make = sub.add_parser("inspect"), sub.add_parser("convert")
    for p in (look, make):
        p.add_argument("root", type=Path)
    look.add_argument("--sheet", type=Path, help="라벨을 그린 견본 사진을 쓸 파일")
    make.add_argument("--output", type=Path, required=True)
    make.add_argument("--limit", type=int, default=600)
    make.add_argument("--seed", type=int, default=42)
    make.add_argument("--least", type=float, default=12, help="네모의 짧은 변이 이보다 작은 물건이 있으면 그 사진을 뺀다")
    a = parser.parse_args(argv)
    if a.job == "inspect":
        inspect(a.root, a.sheet)
        return 0
    return convert(a.root, a.output, a.limit, a.seed, a.least)


if __name__ == "__main__":
    raise SystemExit(main())
