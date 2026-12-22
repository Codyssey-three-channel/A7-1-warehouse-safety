#!/usr/bin/env python3
"""학습 폴더를 Kaggle 비공개 데이터셋으로 올릴 모양으로 묶는다. 올리지는 않는다.

- 사진을 긴 변 640px JPEG로 줄인다(라벨은 0~1 비율이라 그대로 쓴다). train과 val만 담는다.
- manifest_records.jsonl에 출처가 없는 사진, 직접 찍은 사진이 하나라도 있으면 멈춘다.
- AI-Hub 사진은 반출해도 된다는 근거 문서(--aihub-permission)가 있을 때만 담는다.
  이 프로그램은 문서가 있는지만 본다. 내용이 맞는지는 사람이 확인한다. docs/kaggle_training_guide.md 1절 참고
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

from PIL import Image

REPO = Path(__file__).resolve().parents[3]
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
SAFE_ORIGINS = {"public", "synthetic"}


class Refused(Exception):
    pass


def load_sources(dataset: Path) -> dict[str, dict]:
    path = dataset / "manifest_records.jsonl"
    if not path.is_file():
        raise Refused(f"출처 기록이 없습니다: {path}")
    records = (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
    return {r["sha256"]: r for r in records if r.get("sha256")}


def check(dataset: Path, *, aihub_allowed: bool) -> tuple[list[tuple[str, Path]], Counter]:
    """담을 (분할, 사진) 목록과 출처별 장수. 하나라도 문제가 있으면 아무것도 만들지 않는다."""
    sources, items, counts = load_sources(dataset), [], Counter()
    for split in ("train", "val"):
        for image in sorted((dataset / split / "images").glob("*")):
            if image.suffix.lower() not in IMAGE_EXTS:
                continue
            record = sources.get(hashlib.sha256(image.read_bytes()).hexdigest())
            if record is None:
                raise Refused(f"출처를 알 수 없는 사진입니다: {image}")
            if record.get("origin") not in SAFE_ORIGINS or record.get("split") == "test":
                raise Refused(f"밖으로 보낼 수 없는 사진입니다(직접 촬영본 또는 test): {image}")
            source = str(record.get("source_dataset", ""))
            # 다른 이름으로 병합했어도 원본 경로나 라이선스 칸에 남은 표시로 잡는다
            if "aihub" in re.sub(r"[-_ ]", "", json.dumps(record).lower()) and not aihub_allowed:
                raise Refused(f"AI-Hub 사진입니다: {image}. 반출 근거를 받은 뒤 --aihub-permission 으로 문서를 지정하세요.")
            items.append((split, image))
            counts[source] += 1
    if not items:
        raise Refused(f"담을 사진이 없습니다: {dataset}")
    return items, counts


def pack(dataset: Path, out: Path, *, kaggle_id: str, title: str, max_side: int = 640, aihub_permission: Path | None = None) -> dict:
    if out.exists() and any(out.iterdir()):
        raise Refused(f"출력 폴더가 비어 있지 않습니다: {out}")
    if aihub_permission is not None and not (aihub_permission.is_file() and aihub_permission.stat().st_size):
        raise Refused(f"근거 문서를 찾을 수 없습니다: {aihub_permission}")
    items, counts = check(dataset, aihub_allowed=aihub_permission is not None)
    names = [line.strip() for line in (dataset / "dataset.yaml").read_text(encoding="utf-8").splitlines() if not line.startswith("path:")]
    for split, image in items:
        for sub in ("images", "labels"):
            (out / split / sub).mkdir(parents=True, exist_ok=True)
        with Image.open(image) as im:
            im = im.convert("RGB")
            im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=90)
        target = out / split / "images" / f"{image.stem}.jpg"
        if target.exists():
            raise Refused(f"이름이 같은 사진이 둘 있습니다: {image.name}")
        target.write_bytes(buf.getvalue())
        label = dataset / split / "labels" / f"{image.stem}.txt"
        (out / split / "labels" / label.name).write_text(label.read_text(encoding="utf-8") if label.is_file() else "", encoding="utf-8")
    code = out / "code"
    code.mkdir()
    shutil.copy(REPO / "scripts/training/train_yolo.py", code)
    shutil.copy(REPO / "configs/train/baseline_6class.yaml", code)
    info = {
        "sources": counts,
        "images": Counter(split for split, _ in items),
        "max_side": max_side,
        "classes_yaml": "\n".join(f"  {n}" if n[:1].isdigit() else n for n in names if not n.startswith("test:")) + "\n",
        "manifest_sha256": hashlib.sha256((dataset / "manifest_records.jsonl").read_bytes()).hexdigest(),
        "aihub_permission_sha256": hashlib.sha256(aihub_permission.read_bytes()).hexdigest() if aihub_permission else None,
    }
    (out / "pack.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    meta = {"title": title, "id": kaggle_id, "licenses": [{"name": "other"}]}
    (out / "dataset-metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return info


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dataset", type=Path, help="dataset.yaml 과 manifest_records.jsonl 이 있는 폴더")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--kaggle-id", required=True, help="<캐글 사용자 이름>/<데이터셋 이름>")
    ap.add_argument("--title", default="safety cv train pack")
    ap.add_argument("--max-side", type=int, default=640)
    ap.add_argument("--aihub-permission", type=Path, help="AI-Hub 반출 근거 문서")
    a = ap.parse_args(argv)
    try:
        info = pack(a.dataset, a.out, kaggle_id=a.kaggle_id, title=a.title, max_side=a.max_side, aihub_permission=a.aihub_permission)
    except Refused as exc:
        print(f"[중단] {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"images": info["images"], "sources": info["sources"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
