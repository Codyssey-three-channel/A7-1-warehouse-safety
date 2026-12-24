#!/usr/bin/env python3
"""구조가 다른 탐지 모델들을 같은 사진, 같은 정답, 같은 계산으로 채점한다.

  score_detectors.py --data <dataset.yaml> --output <새 폴더> ^
      --model yolo26s=<best.pt>@0.25 --model rfdetr=<checkpoint_best_total.pth>@0.50

.pt는 YOLO, .pth는 RF-DETR로 연다. @ 뒤는 그 모델의 신뢰도 기준이다.
신뢰도의 뜻이 모델마다 달라서, 첫 모델과 헛것 수를 맞췄을 때의 놓침도 함께 낸다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dataset"))
from to_coco import build_coco, class_names, list_images, object_counts  # noqa: E402
from validate_splits import clip_of  # noqa: E402

LOW = 0.001  # mAP를 계산하려면 신뢰도가 낮은 것까지 받아야 한다. Ultralytics의 검증과 같은 값
MATCH_IOU = 0.5


def iou(a: list[float], b: list[float]) -> float:
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    inter = max(0.0, w) * max(0.0, h)
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter) if inter else 0.0


def match(truth: list[tuple[int, list[float]]], found: list[dict]) -> tuple[Counter, Counter]:
    """사진 한 장에서 물건별 (놓침, 헛것). 신뢰도가 높은 것부터 정답 하나와 짝짓는다."""
    left = list(truth)
    extra: Counter = Counter()
    for f in sorted(found, key=lambda f: -f["score"]):
        best = max((t for t in left if t[0] == f["cls"]), key=lambda t: iou(t[1], f["box"]), default=None)
        if best is not None and iou(best[1], f["box"]) >= MATCH_IOU:
            left.remove(best)
        else:
            extra[f["cls"]] += 1
    return Counter(t[0] for t in left), extra


def count_errors(truth: list[list], preds: list[list[dict]], conf: float) -> list[tuple[Counter, Counter]]:
    return [match(t, [f for f in p if f["score"] >= conf]) for t, p in zip(truth, preds)]


def total(errors: list[tuple[Counter, Counter]], which: int) -> int:
    return sum(sum(e[which].values()) for e in errors)


def conf_for_extras(truth: list[list], preds: list[list[dict]], limit: int) -> float:
    """헛것이 limit개를 넘지 않는 가장 낮은 신뢰도 기준 (0.01 단위)."""
    lo, hi = 1, 100
    while lo < hi:
        mid = (lo + hi) // 2
        if total(count_errors(truth, preds, mid / 100), 1) <= limit:
            hi = mid
        else:
            lo = mid + 1
    return lo / 100


def miss_difference(clips: list[str], a: list[int], b: list[int], rounds: int = 2000) -> tuple[int, int, int]:
    """b의 놓침 - a의 놓침과 95% 범위. 같은 촬영분의 사진은 서로 비슷하므로 촬영분 단위로 다시 뽑는다."""
    by_clip: dict[str, int] = defaultdict(int)
    for clip, x, y in zip(clips, a, b):
        by_clip[clip] += y - x
    values, rng = list(by_clip.values()), random.Random(0)
    sums = sorted(sum(rng.choices(values, k=len(values))) for _ in range(rounds))
    return sum(values), sums[int(rounds * 0.025)], sums[int(rounds * 0.975)]


def per_object(names: list[str], counts: dict[str, int], errors: list[tuple[Counter, Counter]]) -> dict[str, dict]:
    missed, extra = (sum((e[k] for e in errors), Counter()) for k in (0, 1))
    return {n: {"objects": counts[n], "missed": missed[i], "extra": extra[i]} for i, n in enumerate(names)}


def average_precision(coco: dict, preds: list[list[dict]]) -> dict:
    import numpy as np
    from pycocotools.coco import COCO
    from pycocotools.cocoeval import COCOeval

    rows = [{"image_id": i, "category_id": f["cls"], "score": f["score"],
             "bbox": [f["box"][0], f["box"][1], f["box"][2] - f["box"][0], f["box"][3] - f["box"][1]]}
            for i, p in enumerate(preds) for f in p]
    names = {c["id"]: c["name"] for c in coco["categories"]}
    if not rows:
        return {"map50": 0.0, "map50_95": 0.0, "per_class": {n: None for n in names.values()}}
    gt = COCO()
    gt.dataset = coco
    gt.createIndex()
    ev = COCOeval(gt, gt.loadRes(rows), "bbox")
    ev.evaluate()
    ev.accumulate()
    p = ev.eval["precision"][:, :, :, 0, -1]  # (IoU, 재현율, 물건). 정답이 없는 물건은 -1

    def mean(x) -> float | None:
        return round(float(np.mean(x[x > -1])), 4) if (x > -1).any() else None

    return {"map50": mean(p[0]), "map50_95": mean(p),
            "per_class": {names[c]: mean(p[:, :, k]) for k, c in enumerate(ev.params.catIds)}}


def load_model(weights: Path, names: list[str], device: str):
    """사진 경로를 받아 찾은 물건을 돌려주는 함수. 서비스(adapters.py)와 같은 방법으로 부른다."""
    from PIL import Image

    if weights.suffix == ".pt":
        from ultralytics import YOLO

        yolo = YOLO(str(weights))
        ids = {i: names.index(n) for i, n in yolo.names.items() if n in names}

        def run(path: Path) -> list[dict]:
            r = yolo.predict(Image.open(path).convert("RGB"), conf=LOW, device=device, verbose=False)[0].boxes
            return [{"cls": ids[int(c)], "score": float(s), "box": [float(v) for v in b]}
                    for c, s, b in zip(r.cls, r.conf, r.xyxy) if int(c) in ids]
        return run
    if weights.suffix == ".pth":
        from rfdetr import RFDETRSmall

        rf = RFDETRSmall(pretrain_weights=str(weights), device=device)
        if not set(names) & set(rf.class_names):
            raise ValueError(f"모델의 물건 이름이 자료와 다릅니다: {rf.class_names}")

        def run(path: Path) -> list[dict]:
            r = rf.predict(Image.open(path).convert("RGB"), threshold=LOW, include_source_image=False)
            return [{"cls": names.index(str(n)), "score": float(s), "box": [float(v) for v in b]}
                    for n, s, b in zip(r.data.get("class_name", []), r.confidence, r.xyxy) if str(n) in names]
        return run
    raise ValueError(f".pt(YOLO)나 .pth(RF-DETR)만 채점합니다: {weights}")


def to_markdown(report: dict) -> str:
    models = report["models"]
    first = models[0]["name"]
    lines = ["# 모델 비교", "", f"사진 {report['photos']}장, 촬영분 {report['clips']}개. 네모가 {MATCH_IOU:.0%} 이상 겹치면 맞힌 것으로 센다.", "",
             "| 모델 | 신뢰도 기준 | mAP50 | mAP50-95 | 놓침 | 헛것 | 사진 한 장 |", "|---|---:|---:|---:|---:|---:|---:|"]
    lines += [f"| {m['name']} | {m['conf']} | {m['map50']:.1%} | {m['map50_95']:.1%} | {m['missed']} | {m['extra']} | {m['ms']}ms |" for m in models]
    lines += ["", "## 물건별 놓침과 헛것", "", "모델마다 자기 신뢰도 기준을 썼다. 배우지 않은 물건은 모두 놓친 것으로 나온다.", "",
              "| 모델 | 물건 | 정답 | 놓침 | 놓침 비율 | 헛것 | mAP50-95 |", "|---|---|---:|---:|---:|---:|---:|"]
    for m in models:
        for name, c in m["per_object"].items():
            n, ap = c["objects"], m["per_class"].get(name)
            cells = [str(c["missed"]), f"{c['missed'] / n:.1%}"] if n else ["재지 못함", "-"]
            lines.append(f"| {m['name']} | {name} | {n} | {' | '.join(cells)} | {c['extra']} | {'-' if ap is None else f'{ap:.1%}'} |")
    if len(models) == 1:
        return "\n".join(lines) + "\n"
    lines += ["", f"## 헛것 수를 {first}에 맞췄을 때의 놓침", "",
              "신뢰도의 뜻이 모델마다 달라 이 표로 비교하는 것이 가장 공정하다. **차이의 범위가 0을 사이에 두면 우열을 말할 수 없다.**", "",
              f"| 물건 | 정답 | {' | '.join(f'''{m['name']} ({m['fair_conf']})''' for m in models)} |", "|---|---:|" + "---:|" * len(models)]
    for name, count in report["objects"].items():
        cells = [str(m["fair_missed"][name]) if count else "재지 못함" for m in models]
        lines.append(f"| {name} | {count} | {' | '.join(cells)} |")
    lines += ["", f"| {first}보다 더 놓친 수 | 차이 | 95% 범위 |", "|---|---:|---:|"]
    for m in models[1:]:
        for label, key in (("전체", "all"), ("사람", "person")):
            if key in m["difference"]:
                d, lo, hi = m["difference"][key]
                lines.append(f"| {m['name']}, {label} | {d:+d} | {lo:+d} ~ {hi:+d} |")
    if report["clips"] < 10:
        lines += ["", "> 촬영분이 10개보다 적어 95% 범위도 믿기 어렵다."]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, required=True, help="두 모델 모두 학습하지 않은 사진의 dataset.yaml")
    parser.add_argument("--split", default="val")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", action="append", required=True, metavar="이름=파일@신뢰도")
    parser.add_argument("--device", default="cuda", help="cuda 또는 cpu")
    args = parser.parse_args(argv)

    specs = []
    for text in args.model:
        name, rest = text.split("=", 1)
        path, conf = rest.rsplit("@", 1)
        specs.append((name, Path(path).resolve(strict=True), float(conf)))

    data = args.data.resolve(strict=True)
    names, images = class_names(data), list_images(data, args.split)
    coco = build_coco(images, names)
    truth: list[list] = [[] for _ in images]
    for a in coco["annotations"]:
        x, y, w, h = a["bbox"]
        truth[a["image_id"]].append((a["category_id"], [x, y, x + w, y + h]))
    clips = [clip_of(p.stem) for p in images]
    args.output.mkdir(parents=True, exist_ok=False)

    report: dict = {"data": str(data), "photos": len(images), "clips": len(set(clips)), "objects": object_counts(coco), "models": []}
    base: list = []
    for name, weights, conf in specs:
        run = load_model(weights, names, args.device)
        for _ in range(3):
            run(images[0])  # 처음 몇 번은 느리므로 시간에서 뺀다
        preds, times = [], []
        for i, path in enumerate(images, 1):
            t = time.perf_counter()
            preds.append(run(path))
            times.append((time.perf_counter() - t) * 1000)
            if i % 200 == 0:
                print(f"{name}: {i}/{len(images)}", flush=True)
        (args.output / f"{name}.predictions.json").write_text(json.dumps(preds), encoding="utf-8")
        errors = count_errors(truth, preds, conf)
        if not base:
            limit, fair_conf = total(errors, 1), conf
        else:
            fair_conf = conf_for_extras(truth, preds, limit)
        fair = count_errors(truth, preds, fair_conf)
        missed = sum((e[0] for e in fair), Counter())
        per_photo = {"all": [sum(e[0].values()) for e in fair]}
        if report["objects"].get("person"):
            per_photo["person"] = [e[0][names.index("person")] for e in fair]
        base = base or [per_photo]
        report["models"].append({
            "name": name, "weights": str(weights), "conf": conf, **average_precision(coco, preds),
            "per_object": per_object(names, report["objects"], errors),
            "missed": total(errors, 0), "extra": total(errors, 1), "ms": round(statistics.median(times)),
            "fair_conf": fair_conf, "fair_extra": total(fair, 1),
            "fair_missed": {n: missed[i] for i, n in enumerate(names)},
            "difference": {k: miss_difference(clips, base[0][k], v) for k, v in per_photo.items()},
        })
    (args.output / "scores.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    text = to_markdown(report)
    (args.output / "scores.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
