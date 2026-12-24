#!/usr/bin/env python3
"""팔레트와 나무상자를 서로 헷갈리는지 잰다. 다시 학습한 모델은 쓰기 전에 이것을 통과해야 한다.

  check_pallet_confusion.py --weights <best.pt> --photos <photos-2026-12-24> <photos-pallet-crate-2026-12-24>

검증 사진만 쓴다. 통과 기준을 넘지 못하면 1로 끝난다.
- 팔레트를 상자로 본 비율: 팔레트 자리에 나무상자나 종이상자를 찾았다고 한 것
- 나무상자를 놓친 비율: 팔레트를 피하려다 나무상자까지 못 찾는지 함께 본다
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from score_detectors import iou  # noqa: E402

BOX_NAMES = ("wood_crate", "cardboard_box")


def corners(x: float, y: float, w: float, h: float) -> list[float]:
    return [x - w / 2, y - h / 2, x + w / 2, y + h / 2]


def on_pallet(box: list[float], pallet: list[float]) -> bool:
    """찾은 네모의 절반 넘게가 팔레트 안에 있고, 팔레트에 견줘 너무 작지 않다."""
    w, h = min(box[2], pallet[2]) - max(box[0], pallet[0]), min(box[3], pallet[3]) - max(box[1], pallet[1])
    inter, area = max(0.0, w) * max(0.0, h), (box[2] - box[0]) * (box[3] - box[1])
    return inter > area / 2 and inter > 0.1 * (pallet[2] - pallet[0]) * (pallet[3] - pallet[1])


def count(truth: list[tuple[str, list[float]]], pallets: list[list[float]], found: list[tuple[str, list[float]]]) -> dict[str, int]:
    """사진 한 장. found는 신뢰도가 높은 것부터 준다."""
    left = [t for t in truth if t[0] in BOX_NAMES]
    crates = sum(name == "wood_crate" for name, _ in left)
    wrong = []
    for name, box in found:
        if name not in BOX_NAMES:
            continue
        best = max((t for t in left if t[0] == name), key=lambda t: iou(t[1], box), default=None)
        if best is not None and iou(best[1], box) >= 0.5:
            left.remove(best)
        else:
            wrong.append((name, box))
    out = {"pallets": len(pallets), "crates": crates, "crates_missed": sum(name == "wood_crate" for name, _ in left)}
    for cls in BOX_NAMES:
        out[f"pallet_as_{cls}"] = sum(any(name == cls and on_pallet(box, p) for name, box in wrong) for p in pallets)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--photos", type=Path, nargs="+", required=True)
    parser.add_argument("--conf", type=float, default=0.25)
    parser.add_argument("--max-wrong", type=float, default=0.05, help="팔레트를 상자로 본 비율의 상한")
    parser.add_argument("--max-missed", type=float, default=0.3, help="나무상자를 놓친 비율의 상한")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)

    from ultralytics import YOLO

    model, total = YOLO(str(args.weights.resolve(strict=True))), {}
    for folder in args.photos:
        import yaml

        names = yaml.safe_load((folder / "data.yaml").read_text(encoding="utf-8"))["names"]
        listed = folder / "pallets.jsonl"
        pallets = {r["file"]: [corners(*b) for b in r["boxes"]] for r in map(json.loads, listed.read_text(encoding="utf-8").splitlines())} if listed.is_file() else {}
        for image in sorted((folder / "val" / "images").glob("*.jpg")):
            rows = [line.split() for line in (folder / "val" / "labels" / f"{image.stem}.txt").read_text(encoding="utf-8").splitlines() if line.strip()]
            truth = [(names[int(c)], corners(*map(float, b))) for c, *b in rows]
            if image.name not in pallets and not any(n == "wood_crate" for n, _ in truth):
                continue
            boxes = model.predict(str(image), conf=args.conf, verbose=False)[0].boxes
            order = boxes.conf.argsort(descending=True).tolist()
            found = [(model.names[int(boxes.cls[i])], boxes.xyxyn[i].tolist()) for i in order]
            for k, v in count(truth, pallets.get(image.name, []), found).items():
                total[k] = total.get(k, 0) + v
    if not total.get("pallets") or not total.get("crates"):
        raise ValueError("검증 사진에 팔레트나 나무상자가 없습니다. 두 사진 폴더를 모두 주세요.")
    wrong = {cls: total[f"pallet_as_{cls}"] / total["pallets"] for cls in BOX_NAMES}
    missed = total["crates_missed"] / total["crates"]
    ok = max(wrong.values()) <= args.max_wrong and missed <= args.max_missed
    print(f"팔레트 {total['pallets']}개 중 나무상자로 본 것 {total['pallet_as_wood_crate']}개({wrong['wood_crate']:.0%}), 종이상자로 본 것 {total['pallet_as_cardboard_box']}개({wrong['cardboard_box']:.0%})")
    print(f"나무상자 {total['crates']}개 중 놓친 것 {total['crates_missed']}개({missed:.0%})")
    print("통과" if ok else f"통과하지 못했습니다. 기준: 상자로 본 비율 {args.max_wrong:.0%} 이하, 놓친 비율 {args.max_missed:.0%} 이하")
    if args.output:
        args.output.write_text(json.dumps({**total, "passed": ok, "conf": args.conf}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
