"""Prepare each finished 510 bundle, keeping the official train/val split."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop scripts/dataset/prepare_selected.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
import hashlib
import io
import json
import shutil
import sys
import time
import zipfile
from collections import Counter
from pathlib import Path

from PIL import Image
from aihub_labels import ROOT, TARGET
from remap_and_merge import (build_alias_lookup, parse_aihub_annotations,
                             write_dataset_yaml, write_yolo_label)

OUT = ROOT.parents[1] / "processed" / "aihub510_selected"
EXPECTED = {"VS_11": 2702, "VS_02": 2138, "TS_02": 14079, "TS_11": 20164}


def convert(report, bundle, names, lookup, seen, records):
    split = "val" if bundle.startswith("V") else "train"
    base = OUT / split
    for sub in ("images", "labels"):
        (base / sub).mkdir(parents=True, exist_ok=True)
    stats, classes, dropped = Counter(), Counter(), Counter()
    with zipfile.ZipFile(report / (bundle + ".zip")) as images, zipfile.ZipFile(
        report / (bundle.replace("S", "L") + ".zip")
    ) as labels:
        files = {Path(n).stem: n for n in images.namelist()}
        if len(files) != EXPECTED[bundle] or len(labels.infolist()) != len(files):
            raise ValueError("unexpected counts " + bundle)
        for entry in labels.namelist():
            doc = json.loads(labels.read(entry))
            stem = doc["Source data Info."]["source_data_ID"]
            raw = doc["Raw data Info."]
            code = raw["situation_ID"]
            item = files.pop(stem)
            if code not in TARGET or item.split("/")[0] != code:
                raise ValueError(stem)
            data = images.read(item)
            with Image.open(io.BytesIO(data)) as im:
                if list(im.size) != raw["resolution"]:
                    raise ValueError("resolution " + stem)
                im.verify()
            stats["matched"] += 1
            rows, _, error = parse_aihub_annotations(zipfile.Path(labels, entry), lookup, dropped)
            if error:
                raise ValueError(error)
            if not rows and code != "UC-18":
                stats["no_target"] += 1
                continue
            digest = hashlib.sha256(data).digest()
            if digest in seen:
                stats["duplicate"] += 1
                continue
            seen.add(digest)
            if stats["kept"] % 100 == 0 and shutil.disk_usage(base).free < 8 * 1024**3:
                raise OSError("low disk space")
            (base / "images" / Path(item).name).write_bytes(data)
            write_yolo_label(base / "labels" / (stem + ".txt"), rows)
            records.write(json.dumps({
                "sample_id": stem, "split": split, "origin": "public",
                "source_dataset": "aihub_warehouse_510", "is_synthetic": False,
                "source_path": bundle + ".zip/" + item, "sha256": digest.hex(),
                "capture_group": "aihub_" + raw["location_ID"], "situation_id": code,
            }) + "\n")
            stats["kept"] += 1
            if not rows:
                stats["background"] += 1
            classes.update(names[r[0]] for r in rows)
    result = dict(counts=stats, objects=classes, unmapped=dropped)
    (OUT / (bundle + ".json")).write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(bundle, dict(stats), dict(classes), flush=True)


def main(args):
    report = args.report.resolve(strict=True)
    bundles = getattr(args, 'bundles', None) or list(EXPECTED)
    if not args.wait:
        for name in bundles:
            if not (report / (name + ".zip")).is_file():
                sys.exit("Missing bundle " + name)
    manifest = json.loads(Path(__file__).with_name("manifest.json").read_text(encoding="utf-8"))
    names, lookup = build_alias_lookup(manifest)
    seen = set()
    if OUT.exists() and any(OUT.iterdir()):
        sys.exit("Output directory is not empty. Choose a fresh --output directory.")
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "manifest_records.jsonl").open("x", encoding="utf-8") as records:
        for name in bundles:
            while not (report / (name + ".zip")).is_file():
                if not args.wait:
                    sys.exit("Missing bundle " + name)
                time.sleep(30)
            convert(report, name, names, lookup, seen, records)
            records.flush()
    write_dataset_yaml(OUT, names)
    print("DONE", flush=True)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    parser.add_argument("--wait", action="store_true")
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument('--bundles', nargs='+', choices=list(EXPECTED), help='예비 학습용 완료 묶음 선택 (val을 먼저 지정)')
    args = parser.parse_args()
    OUT = args.output
    main(args)
