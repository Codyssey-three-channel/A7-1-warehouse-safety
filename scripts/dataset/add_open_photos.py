#!/usr/bin/env python3
"""학습 목록에 말통, 소화기, 나무상자의 공개 사진을 더한다. 사진을 옮기지 않고 목록만 새로 만든다.

  1) A7-1-models 저장소에서 photos-로 시작하는 폴더를 모두 받는다
  2) clip_split.py로 장소를 나눈 목록을 만든다
  3) add_open_photos.py --base <2의 폴더> --photos <사진 폴더> <사진 폴더> ... --output <새 폴더>
  4) train_yolo.py --data <새 폴더>/dataset.yaml

검증 목록(val.txt)은 그대로 둔다. 사진을 더하기 전 모델과 같은 사진으로 비교하기 위해서다.
더한 물건은 open_val.yaml로 따로 잰다.
합성 사진(synth/render.py가 만든 것)은 --synthetic으로 준다. 반복까지 셈해 학습 사진의 30%를 넘으면 멈춘다.
팔레트 사진은 나무상자가 아니라는 것을 가르치는 데 쓴다. 헷갈리는지는 check_pallet_confusion.py로 잰다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def check_photos(folder: Path) -> dict[str, list[Path]]:
    """받은 사진이 기록과 같은지, 라벨이 빠지지 않았는지 본다."""
    out: dict[str, list[Path]] = {"train": [], "val": []}
    for line in (folder / "photos.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r["split"] not in out:
            raise ValueError(f"학습에 쓰지 않는 사진입니다({r['split']}): {r['file']}. 합성 평가용은 학습에 넣지 않습니다.")
        image = folder / r["split"] / "images" / r["file"]
        label = folder / r["split"] / "labels" / f"{image.stem}.txt"
        if not image.is_file() or not label.is_file():
            raise ValueError(f"사진이나 라벨이 없습니다: {image.name}. 폴더를 다시 받으세요.")
        if hashlib.sha256(image.read_bytes()).hexdigest() != r["sha256"]:
            raise ValueError(f"사진이 기록과 다릅니다: {image.name}. 폴더를 다시 받으세요.")
        out[r["split"]].append(image)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", type=Path, required=True, help="clip_split.py가 만든 폴더")
    parser.add_argument("--photos", type=Path, nargs="+", default=[], help="받은 사진 폴더. 여러 개를 줄 수 있다")
    parser.add_argument("--synthetic", type=Path, nargs="+", default=[], help="합성 사진 폴더. 여러 개를 줄 수 있다")
    parser.add_argument("--synthetic-repeat", type=int, default=1, help="합성 사진을 몇 번씩 보여 줄지")
    parser.add_argument("--max-synthetic", type=float, default=0.30, help="학습 사진에서 합성이 차지할 수 있는 가장 큰 비율")
    parser.add_argument("--output", type=Path, required=True, help="목록을 쓸 새 폴더")
    parser.add_argument("--repeat", type=int, default=10, help="공개 사진을 몇 번씩 보여 줄지. 창고 사진 수만 장에 묻히지 않게 한다")
    args = parser.parse_args(argv)
    if args.repeat < 1 or args.synthetic_repeat < 1:
        parser.error("--repeat과 --synthetic-repeat은 1 이상이어야 합니다.")
    if not args.photos and not args.synthetic:
        parser.error("--photos나 --synthetic으로 더할 사진을 주세요.")

    import yaml

    base = args.base.resolve(strict=True)
    names = {int(k): v for k, v in yaml.safe_load((base / "dataset.yaml").read_text(encoding="utf-8"))["names"].items()}
    added: dict[str, list[Path]] = {"train": [], "val": []}
    synthetic: list[Path] = []
    for photos in [*args.photos, *args.synthetic]:
        made = photos in args.synthetic
        photos = photos.resolve(strict=True)
        given = dict(enumerate(yaml.safe_load((photos / "data.yaml").read_text(encoding="utf-8"))["names"]))
        if names != given:
            raise ValueError(f"물건 이름이나 순서가 다릅니다. 창고 사진: {names}, 공개 사진: {given}")
        for split, files in check_photos(photos).items():
            if made and split == "val":
                if files:
                    raise ValueError("합성 사진은 검증에 넣지 않습니다.")
            elif made:
                synthetic += files
            else:
                added[split] += files


    def write(name: str, lines: list[str]) -> None:
        (args.output / name).write_text("".join(f"{x}\n" for x in lines), encoding="utf-8")

    def listed(name: str) -> list[str]:
        return [x for x in (base / name).read_text(encoding="utf-8").splitlines() if x.strip()]

    warehouse, val = listed("train.txt"), listed("val.txt")
    train = warehouse + [p.as_posix() for p in added["train"]] * args.repeat
    extra = [p.as_posix() for p in synthetic] * args.synthetic_repeat
    share = len(extra) / max(1, len(train) + len(extra))
    if share > args.max_synthetic:
        raise ValueError(f"합성 사진이 {share:.0%}입니다. {args.max_synthetic:.0%}를 넘지 않게 --synthetic-repeat이나 장수를 줄이세요.")
    args.output.mkdir(parents=True, exist_ok=False)
    write("train.txt", train + extra)
    write("val.txt", val)
    write("open_val.txt", [p.as_posix() for p in added["val"]])
    for file, target in (("dataset.yaml", "val.txt"), ("open_val.yaml", "open_val.txt")):
        config = {"path": args.output.resolve().as_posix(), "train": "train.txt", "val": target, "names": names}
        (args.output / file).write_text(yaml.safe_dump(config, sort_keys=False, allow_unicode=True), encoding="utf-8")
    print(f"학습: 창고 {len(warehouse):,}장 + 공개 {len(added['train'])}장을 {args.repeat}번씩 + 합성 {len(synthetic):,}장을 {args.synthetic_repeat}번씩({share:.0%}). 검증: 창고 {len(val):,}장, 공개 {len(added['val'])}장(open_val.yaml)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
