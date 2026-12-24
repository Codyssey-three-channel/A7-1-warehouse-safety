#!/usr/bin/env python3
"""YOLO 형식 자료(dataset.yaml)를 RF-DETR이 읽는 COCO 형식으로 바꾼다.

사진은 복사하지 않는다. 정답 파일(_annotations.coco.json)에 사진의 전체 경로를 적는다.
학습과 검증 목록은 dataset.yaml 그대로 쓰므로 YOLO와 같은 사진으로 학습하고 채점하게 된다.

  to_coco.py --data <dataset.yaml> --output <새 폴더>
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def list_images(data_yaml: Path, split: str) -> list[Path]:
    """dataset.yaml의 split이 폴더든 목록 파일(.txt)이든 사진 경로를 돌려준다."""
    import yaml

    cfg = yaml.safe_load(data_yaml.read_text(encoding="utf-8"))
    root = data_yaml.parent / cfg.get("path", ".")
    source = root / cfg.get(split, f"{split}/images")
    if source.is_file():
        lines = [line.strip() for line in source.read_text(encoding="utf-8").splitlines() if line.strip()]
        return [(source.parent / line).resolve() for line in lines]
    if not source.is_dir():
        raise FileNotFoundError(f"{split} 사진을 찾을 수 없습니다: {source}")
    return sorted(p.resolve() for p in source.rglob("*") if p.suffix.lower() in IMAGE_SUFFIXES)


def class_names(data_yaml: Path) -> list[str]:
    import yaml

    names = yaml.safe_load(data_yaml.read_text(encoding="utf-8"))["names"]
    return [names[k] for k in sorted(names)] if isinstance(names, dict) else list(names)


def label_path(image: Path) -> Path:
    """.../images/a.jpg -> .../labels/a.txt (Ultralytics와 같은 규칙)"""
    parts = list(image.parts)
    at = len(parts) - 1 - parts[::-1].index("images")
    parts[at] = "labels"
    return Path(*parts).with_suffix(".txt")


def build_coco(images: list[Path], names: list[str]) -> dict:
    from PIL import Image

    # supercategory가 다른 물건의 이름과 같으면 rfdetr가 그 물건을 묶음 이름으로 보고 지운다
    out: dict = {"info": {}, "licenses": [], "images": [], "annotations": [],
                 "categories": [{"id": i, "name": n, "supercategory": "object"} for i, n in enumerate(names)]}
    for image_id, path in enumerate(images):
        with Image.open(path) as im:
            w, h = im.size
            if im.getexif().get(0x0112, 1) != 1:
                raise ValueError(f"회전 정보가 있는 사진입니다. 돌려서 다시 저장하세요: {path}")
        out["images"].append({"id": image_id, "file_name": path.as_posix(), "width": w, "height": h})
        label = label_path(path)
        if not label.is_file():
            raise FileNotFoundError(f"정답 파일이 없습니다: {label}")  # 물건이 없는 사진도 빈 파일이 있어야 한다
        for row in label.read_text(encoding="utf-8").splitlines():
            if not row.strip():
                continue
            cls, cx, cy, bw, bh = row.split()
            box_w, box_h = float(bw) * w, float(bh) * h
            out["annotations"].append({
                "id": len(out["annotations"]) + 1, "image_id": image_id, "category_id": int(cls), "iscrowd": 0,
                "bbox": [float(cx) * w - box_w / 2, float(cy) * h - box_h / 2, box_w, box_h], "area": box_w * box_h,
            })
    return out


def object_counts(coco: dict) -> dict[str, int]:
    counts = collections.Counter(a["category_id"] for a in coco["annotations"])
    return {c["name"]: counts[c["id"]] for c in coco["categories"]}


def convert(data_yaml: Path, output: Path) -> dict:
    names = class_names(data_yaml)
    images = {split: list_images(data_yaml, split) for split in ("train", "val")}
    both = set(images["train"]) & set(images["val"])
    if both or not all(images.values()):
        raise ValueError(f"학습과 검증에 함께 든 사진 {len(both)}장, 학습 {len(images['train'])}장, 검증 {len(images['val'])}장")
    output.mkdir(parents=True, exist_ok=False)
    summary = {}
    for split, folder in (("train", "train"), ("val", "valid")):  # RF-DETR은 검증 폴더를 valid라고 부른다
        coco = build_coco(images[split], names)
        (output / folder).mkdir()
        (output / folder / "_annotations.coco.json").write_text(json.dumps(coco), encoding="utf-8")
        summary[split] = {"photos": len(images[split]), "objects": object_counts(coco)}
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    print(json.dumps(convert(args.data.resolve(strict=True), args.output), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
