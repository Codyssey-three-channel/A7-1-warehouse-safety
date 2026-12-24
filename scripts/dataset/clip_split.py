#!/usr/bin/env python3
"""학습과 검증이 같은 촬영분을 나눠 갖지 않도록 AI-Hub 사진 목록을 다시 나눈다.

사진을 옮기거나 복사하지 않고 목록 파일(train.txt, val.txt)과 dataset.yaml만 만든다.

  1) 이미 학습한 모델을 다시 채점할 때: 학습에 없던 촬영분의 검증 사진만 고른다
     clip_split.py --dataset <폴더> --output <새 폴더>
  2) 다음 학습을 준비할 때: 정한 장소를 통째로 검증으로 뺀다. 거르기 전 데이터에 쓴다
     clip_split.py --dataset <폴더> --output <새 폴더> --holdout-places G03,F02
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

from validate_splits import clip_of


def split_by_clip(records: list[dict]) -> dict[str, list[dict]]:
    """검증 사진 중 학습에 없던 촬영분만 남긴다."""
    train = [r for r in records if r["split"] == "train"]
    seen = {clip_of(r["sample_id"]) for r in train}
    return {"train": train, "val": [r for r in records if r["split"] == "val" and clip_of(r["sample_id"]) not in seen]}


def split_by_place(records: list[dict], places: set[str]) -> dict[str, list[dict]]:
    """정한 장소의 사진은 모두 검증, 나머지는 모두 학습. test는 건드리지 않는다."""
    pool = [r for r in records if r["split"] in ("train", "val")]
    known = {r["capture_group"].removeprefix("aihub_") for r in pool}
    if places - known:
        raise ValueError(f"없는 장소입니다: {sorted(places - known)}. 있는 장소: {sorted(known)}")
    out: dict[str, list[dict]] = {"train": [], "val": []}
    for r in pool:
        out["val" if r["capture_group"].removeprefix("aihub_") in places else "train"].append(r)
    return out


def summarize(dataset: Path, rows: list[dict], names: list[str]) -> dict:
    objects: collections.Counter = collections.Counter()
    clips: dict[str, set[str]] = collections.defaultdict(set)
    for r in rows:
        for line in (dataset / r["split"] / "labels" / f"{r['sample_id']}.txt").read_text(encoding="utf-8").splitlines():
            if line.strip():
                name = names[int(line.split()[0])]
                objects[name] += 1
                clips[name].add(clip_of(r["sample_id"]))
    return {
        "photos": len(rows),
        "clips": len({clip_of(r["sample_id"]) for r in rows}),
        "places": len({r["capture_group"] for r in rows}),
        "objects": {n: {"count": objects[n], "clips": len(clips[n])} for n in names},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", type=Path, required=True, help="dataset.yaml과 manifest_records.jsonl이 있는 폴더")
    parser.add_argument("--output", type=Path, required=True, help="목록을 쓸 새 폴더")
    parser.add_argument("--holdout-places", default="", help="검증으로 뺄 장소. 예: G03,F02")
    args = parser.parse_args(argv)

    import yaml

    dataset = args.dataset.resolve(strict=True)
    names = yaml.safe_load((dataset / "dataset.yaml").read_text(encoding="utf-8"))["names"]
    names = [names[k] for k in sorted(names)] if isinstance(names, dict) else names
    lines = (dataset / "manifest_records.jsonl").read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines if line.strip()]
    places = {p.strip() for p in args.holdout_places.split(",") if p.strip()}
    split = split_by_place(records, places) if places else split_by_clip(records)

    args.output.mkdir(parents=True, exist_ok=False)
    for name, rows in split.items():
        images = [dataset / r["split"] / "images" / (r["sample_id"] + Path(r["source_path"]).suffix.lower()) for r in rows]
        (args.output / f"{name}.txt").write_text("".join(f"{p.as_posix()}\n" for p in images), encoding="utf-8")
    config = {"path": args.output.resolve().as_posix(), "train": "train.txt", "val": "val.txt", "names": dict(enumerate(names))}
    (args.output / "dataset.yaml").write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    report = {name: summarize(dataset, rows, names) for name, rows in split.items()}
    (args.output / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
