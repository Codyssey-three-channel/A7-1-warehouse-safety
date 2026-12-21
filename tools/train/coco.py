"""물건 탐지(RF-DETR) 학습용 자료를 COCO 형식으로 만든다. ref: D-08 결정 4번

RF-DETR(rfdetr 1.13.2)은 `<자료>/train/_annotations.coco.json`이 있으면 COCO 형식으로 읽는다. 폴더마다
사진과 주석 파일 하나를 두고, `valid/`가 있어야 학습이 돈다. 종류 번호는 `categories`를 번호순으로 늘어놓은
자리(0부터)가 되므로, 여기서는 0–3을 `boxes.CLASSES` 순서대로 준다.

    # 우리 장면(boxes.json) → COCO. 기본은 주인이 확정한 사진만 넣는다
    uv run python tools/train/coco.py scenes --out runs/train-data/ours \
        --split train=data/scenes/gen-10-ais,data/scenes/gen-11-ais --split valid=data/scenes/gen-08-ais

    # 공개 창고 합성 자료(Mact0/warehouse-object-detection의 raw/) → COCO. 클라우드에서 돌린다
    python coco.py mact0 --raw <받은 폴더>/raw --split train --out hf/train

    # 여러 자료를 폴더별로 합친다(train에서 우리 장면을 5번 되풀이)
    python coco.py merge --out dataset --repeat ours=5 ours hf

    # Kaggle에 올릴 zip(ours/와 이 파일)
    uv run python tools/train/coco.py pack --ours runs/train-data/ours --out runs/train-data/zonecheck-ours.zip

이 파일은 저장소 밖(Kaggle)에서도 표준 라이브러리, numpy, opencv만으로 돌게 쓴다.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import struct
import sys
from collections import Counter
from pathlib import Path

import numpy as np

CLASSES = ["box", "drum", "cart", "pallet"]  # tools/label/boxes.py와 같아야 한다
ANN = "_annotations.coco.json"
SPLITS = ("train", "valid", "test")

# 평가용 배경과 Gemini 웹에서 뽑은 사진은 학습에도 설정 고르기에도 넣지 않는다(D-08 결정 4번, A-24)
FORBIDDEN = re.compile(r"^gen-0[3-7]-|^gen-09-|-web$")

# 공개 합성 자료의 종류 → 우리 종류. 사진으로 확인한 것만 넣는다(2026-12-21, A-08).
# 'barel'(원본의 오타)은 200리터 드럼통이 아니라 선반 위의 말통·작은 통이어서 넣지 않는다.
MACT0_MAP = {"box": "box", "pallet": "pallet", "cart": "cart"}
MAX_OCCLUSION = 0.67  # 정답 규칙의 '3분의 1 이상 보이면 단다'와 맞춘다(tools/label/boxes.py)
MIN_SIDE = 8  # 화소. 이보다 좁거나 낮은 상자는 학습에서 뺀다(512×512 원본 기준, AI가 정한 값)


# ---------------------------------------------------------------- 공통

def image_size(path: Path) -> tuple[int, int]:
    """(너비, 높이). PNG는 머리만 읽고, 그 밖은 opencv로 연다(한글 경로 대비)."""
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", head[16:24])
    import cv2
    img = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise ValueError(f"사진을 읽지 못했다: {path}")
    return img.shape[1], img.shape[0]


def place(src: Path, dst: Path) -> None:
    """사진을 옮겨 놓는다. 하드 링크가 되면 쓰고, 안 되면 복사한다(원본은 건드리지 않는다)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def categories() -> list[dict]:
    # supercategory를 'none'으로 두면 rfdetr가 부모 종류로 보고 지우는 일이 없다
    return [{"id": i, "name": c, "supercategory": "none"} for i, c in enumerate(CLASSES)]


class Writer:
    """COCO 주석 파일 하나를 쌓는다."""

    def __init__(self, folder: Path, description: str):
        self.folder = folder
        self.data = {"info": {"description": description}, "licenses": [], "images": [],
                     "categories": categories(), "annotations": []}
        self.counts: Counter = Counter()

    def add_image(self, src: Path, name: str, size: tuple[int, int] | None = None) -> int:
        w, h = size or image_size(src)
        place(src, self.folder / name)
        image_id = len(self.data["images"])
        self.data["images"].append({"id": image_id, "file_name": name, "width": w, "height": h})
        return image_id

    def add_box(self, image_id: int, cls: str, xyxy) -> None:
        x1, y1, x2, y2 = (float(v) for v in xyxy)
        w, h = x2 - x1, y2 - y1
        self.data["annotations"].append({
            "id": len(self.data["annotations"]), "image_id": image_id, "category_id": CLASSES.index(cls),
            "bbox": [x1, y1, w, h], "area": w * h, "iscrowd": 0})
        self.counts[cls] += 1

    def close(self) -> dict:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / ANN).write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        return {"images": len(self.data["images"]), "boxes": dict(self.counts)}


# ---------------------------------------------------------------- 우리 장면

def load_boxes(scene: Path) -> dict:
    path = scene / "boxes.json"
    if not path.exists():
        return {"images": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != "zonecheck-boxes/1" or data.get("classes") != CLASSES:
        raise ValueError(f"{path}: 형식이나 종류 목록이 다르다")
    return data


def scenes_to_coco(splits: dict[str, list[Path]], out: Path, include_drafts: bool = False) -> dict:
    """장면 폴더의 boxes.json을 폴더별 COCO로 바꾼다. 같은 장면을 두 폴더에 넣지 못하게 막는다."""
    seen: dict[str, str] = {}
    for split, scenes in splits.items():
        if split not in SPLITS:
            raise ValueError(f"폴더 이름은 {SPLITS} 중 하나다: {split}")
        for s in scenes:
            if FORBIDDEN.search(s.name):
                raise ValueError(f"{s.name}: 평가용 배경이나 Gemini 웹 사진은 학습 자료에 넣지 않는다(D-08)")
            if s.name in seen:
                raise ValueError(f"{s.name}: {seen[s.name]}와 {split}에 함께 들어갔다. 나누기는 배경 단위다")
            seen[s.name] = split
    summary = {}
    for split, scenes in splits.items():
        wr = Writer(out / split, f"zonecheck scenes {split}")
        skipped = 0
        for scene in scenes:
            for file, entry in sorted(load_boxes(scene)["images"].items()):
                if entry.get("status") != "confirmed" and not include_drafts:
                    skipped += 1
                    continue
                image_id = wr.add_image(scene / file, f"{scene.name}__{file}")
                for b in entry["boxes"]:
                    wr.add_box(image_id, b["cls"], b["xyxy"])
        summary[split] = wr.close() | {"not_confirmed_skipped": skipped,
                                        "scenes": [s.name for s in scenes]}
    return summary


# ---------------------------------------------------------------- 공개 창고 합성 자료

def mact0_names(labels: dict) -> dict[int, str]:
    """사진마다 붙은 종류 표(예: {"15": {"class": "box,data"}})에서 번호 → 이름. 'data' 꼬리표는 뺀다.
    번호와 이름의 짝이 사진마다 달라서 사진마다 읽어야 한다."""
    out = {}
    for k, v in labels.items():
        tags = [t for t in v["class"].split(",") if t and t != "data"]
        if len(tags) == 1:
            out[int(k)] = tags[0]
    return out


def mact0_to_coco(raw: Path, split: str, out: Path, mapping: dict[str, str] = MACT0_MAP,
                  max_occlusion: float = MAX_OCCLUSION, min_side: float = MIN_SIDE,
                  limit: int | None = None) -> dict:
    """raw/<split>/{images,annotations}를 COCO 한 폴더로 바꾼다. 주석 파일(bbox.npy와 labels.json)이
    둘 다 있는 사진만 쓴다(2026-12-21 기준 train 4,654장 중 2,312장, val 1,125장 모두, test 80장 중 53장)."""
    img_dir, ann_dir = raw / split / "images", raw / split / "annotations"
    wr = Writer(out, f"Mact0/warehouse-object-detection raw/{split} (CC BY 4.0)")
    dropped: Counter = Counter()
    used = 0
    for img in sorted(img_dir.glob("warehouse_*.png")):
        stem = img.stem
        bbox_f, lab_f = ann_dir / f"{stem}_bbox.npy", ann_dir / f"{stem}_labels.json"
        if not (bbox_f.exists() and lab_f.exists()):
            dropped["image_without_annotation"] += 1
            continue
        names = mact0_names(json.loads(lab_f.read_text(encoding="utf-8")))
        arr = np.load(bbox_f, allow_pickle=False)
        w, h = image_size(img)
        image_id = wr.add_image(img, f"mact0-{split}__{img.name}", (w, h))
        for r in arr:
            name = names.get(int(r["semanticId"]))
            if name not in mapping:
                continue
            occ = float(r["occlusionRatio"])
            if not 0.0 <= occ < max_occlusion:  # 음수는 계산되지 않은 값이라 뺀다
                dropped["occluded_or_unknown"] += 1
                continue
            x1, y1 = max(0, int(r["x_min"])), max(0, int(r["y_min"]))
            x2, y2 = min(w, int(r["x_max"])), min(h, int(r["y_max"]))
            if x2 - x1 < min_side or y2 - y1 < min_side:
                dropped["too_small"] += 1
                continue
            wr.add_box(image_id, mapping[name], (x1, y1, x2, y2))
        used += 1
        if limit and used >= limit:
            break
    return wr.close() | {"dropped": dict(dropped)}


# ---------------------------------------------------------------- 합치기

def merge(sources: list[Path], out: Path, repeat: dict[str, int] | None = None) -> dict:
    """같은 종류 표를 쓰는 COCO 자료 여러 개를 폴더별로 합친다. 사진 이름 앞에 자료 이름을 붙인다.
    repeat는 train에서 자료마다 몇 번 되풀이해 넣을지다. 우리 장면은 수십 장이라 공개 자료 수천 장에 묻히지
    않게 늘려 넣는다(valid와 test는 되풀이하지 않는다)."""
    summary = {}
    for split in SPLITS:
        parts = [s for s in sources if (s / split / ANN).exists()]
        if not parts:
            continue
        wr = Writer(out / split, f"merged {split}: " + ", ".join(p.name for p in parts))
        for src in parts:
            times = (repeat or {}).get(src.name, 1) if split == "train" else 1
            data = json.loads((src / split / ANN).read_text(encoding="utf-8"))
            if [c["name"] for c in sorted(data["categories"], key=lambda c: c["id"])] != CLASSES:
                raise ValueError(f"{src}/{split}: 종류 표가 다르다")
            for k in range(times):
                tag = src.name if k == 0 else f"{src.name}-r{k}"
                remap = {}
                for im in data["images"]:
                    remap[im["id"]] = wr.add_image(src / split / im["file_name"], f"{tag}__{im['file_name']}",
                                                   (im["width"], im["height"]))
                for a in data["annotations"]:
                    x, y, bw, bh = a["bbox"]
                    wr.add_box(remap[a["image_id"]], CLASSES[a["category_id"]], (x, y, x + bw, y + bh))
        summary[split] = wr.close() | {"sources": [p.name for p in parts],
                                       "repeat": {p.name: (repeat or {}).get(p.name, 1) for p in parts} if split == "train" else {}}
    if "train" not in summary or "valid" not in summary:
        raise ValueError("train과 valid가 모두 있어야 rfdetr가 학습한다")
    return summary


def pack(ours: Path, out: Path) -> dict:
    """Kaggle에 올릴 zip을 만든다. 안에는 우리 장면의 COCO 폴더(ours/)와 이 파일(coco.py)이 든다.
    노트북은 이 coco.py로 공개 자료를 바꾸고 둘을 합친다."""
    import zipfile
    out.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:  # 사진은 이미 압축돼 있다
        z.write(Path(__file__), "coco.py")
        for f in sorted(ours.rglob("*")):
            if f.is_file():
                z.write(f, "ours/" + f.relative_to(ours).as_posix())
                n += 1
    return {"zip": str(out), "files": n, "mb": round(out.stat().st_size / 1e6, 1)}


# ---------------------------------------------------------------- 명령

def parse_split(values: list[str]) -> dict[str, list[Path]]:
    out: dict[str, list[Path]] = {}
    for v in values:
        split, _, scenes = v.partition("=")
        out.setdefault(split, []).extend(Path(s) for s in scenes.split(",") if s)
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("scenes", help="장면 폴더의 boxes.json → COCO")
    a.add_argument("--split", action="append", required=True, help="train=<장면>,<장면> 꼴. 여러 번 줄 수 있다")
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--include-drafts", action="store_true", help="확정하지 않은 초안도 넣는다(시험용)")

    b = sub.add_parser("mact0", help="공개 창고 합성 자료 raw/ → COCO")
    b.add_argument("--raw", type=Path, required=True, help="train/val/test 폴더가 든 raw/")
    b.add_argument("--split", required=True, help="raw/ 아래 폴더 이름(train, val, test)")
    b.add_argument("--out", type=Path, required=True, help="COCO 폴더 하나(예: hf/train)")
    b.add_argument("--map", default=",".join(f"{k}={v}" for k, v in MACT0_MAP.items()),
                   help="원본=우리 종류를 쉼표로. 예: box=box,pallet=pallet,barel=drum")
    b.add_argument("--max-occlusion", type=float, default=MAX_OCCLUSION)
    b.add_argument("--min-side", type=float, default=MIN_SIDE)
    b.add_argument("--limit", type=int, help="앞에서부터 이 장수만 쓴다(시험용)")

    c = sub.add_parser("merge", help="COCO 자료 여러 개를 폴더별로 합친다")
    c.add_argument("--out", type=Path, required=True)
    c.add_argument("--repeat", action="append", default=[], help="자료이름=횟수. train에서만 되풀이한다")
    c.add_argument("sources", nargs="+", type=Path)

    d = sub.add_parser("pack", help="Kaggle에 올릴 zip(ours/와 coco.py)을 만든다")
    d.add_argument("--ours", type=Path, required=True)
    d.add_argument("--out", type=Path, required=True)

    args = ap.parse_args(argv)
    if args.cmd == "scenes":
        result = scenes_to_coco(parse_split(args.split), args.out, args.include_drafts)
    elif args.cmd == "mact0":
        mapping = dict(kv.split("=") for kv in args.map.split(",") if kv)
        bad = [v for v in mapping.values() if v not in CLASSES]
        if bad:
            raise SystemExit(f"우리 종류가 아니다: {bad}")
        result = mact0_to_coco(args.raw, args.split, args.out, mapping, args.max_occlusion,
                               args.min_side, args.limit)
    elif args.cmd == "pack":
        result = pack(args.ours, args.out)
    else:
        result = merge(args.sources, args.out, {k: int(v) for k, v in (r.split("=") for r in args.repeat)})
    text = json.dumps(result, ensure_ascii=False, indent=1)
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
