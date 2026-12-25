#!/usr/bin/env python3
"""합성 사진의 구역 판정 정답을 만든다. eval_zone_judgment.py photos가 읽는 q40.jsonl과 같은 모양이다.

  python scripts/dataset/synth/eval_manifest.py data/synthetic/judge --out data/synthetic/judge/q40.jsonl

정답은 물건이 바닥에 닿은 자리(cm)에서 계산한다. 서버의 판정 코드(geometry.py)를 쓰지 않아야 그 코드의 틀림도 잡힌다.
그 카메라에서 안 보이는 물건 때문에 정답이 갈리는 구역은 뺀다. 여기서 잰 점수는 현장 성능이 아니다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT / "backend")]
import plan  # noqa: E402

MARGIN_CM, TOLERANCE_CM = 50, 10  # 평가 사진 안내의 비상구 앞 구역과 같은 값
X, Y = plan.ZONE[0] * 100, plan.ZONE[1] * 100


def zones_for(floor: dict, seen: set[int]) -> list[dict]:
    """사진 한 장에서 물을 수 있는 구역들과 정답."""
    items = [i for i in floor["items"] if i["label"] and i["points_cm"]]
    base = {"polygon": floor["zone_px"], "safety_margin_cm": 0, "boundary_tolerance_cm": TOLERANCE_CM}
    out = []

    def add(rule: str, label: str, verdict: str, **more) -> None:
        out.append({**base, "rule_type": rule, "target_classes": [label], "expected_verdict": verdict, **more})

    for label in plan.JUDGE_ITEMS:
        mine = [i for i in items if i["label"] == label]
        near = [i for i in mine if plan.gap_cm(i["points_cm"]) < MARGIN_CM]
        if not near or any(i["item"] in seen for i in near):  # 비워 둘 곳
            add("KEEP_OUT", label, "VIOLATION_CANDIDATE" if near else "NORMAL", safety_margin_cm=MARGIN_CM, is_priority=True)
        if any(i["item"] not in seen for i in mine):
            continue
        where = [plan.verdict_of(i["points_cm"]) for i in mine]
        if mine:  # 정해진 자리
            add("KEEP_IN", label, next((v for v in ("VIOLATION_CANDIDATE", "BOUNDARY") if v in where), "NORMAL"))
        if "BOUNDARY" not in where:  # 있어야 할 곳
            add("ABSENCE_WATCH", label, "NORMAL" if "NORMAL" in where else "ABSENCE_CANDIDATE", expected_qty=1)
        if len(mine) > 1 and set(where) == {"NORMAL"}:  # 정해진 수보다 많음. 수량은 있어야 할 곳 규칙이 센다 (B7)
            add("ABSENCE_WATCH", label, "OVER_QUANTITY", expected_qty=1, max_qty=len(mine) - 1)
        others = [i for i in items if i["label"] != label and i["item"] in seen and plan.verdict_of(i["points_cm"]) == "NORMAL"]
        if others and set(where) <= {"NORMAL"}:  # 다른 물건
            add("KEEP_IN", label, "WRONG_ITEM", check_other_items=True)
    return out


def build(folder: Path, out_dir: Path) -> list[dict]:
    from app.services.geometry import compute_homography  # 픽셀을 cm로 바꾸는 값은 현장에서도 이 함수로 넣는다

    seen = defaultdict(set)
    for line in (folder / "boxes.jsonl").read_text(encoding="utf-8").splitlines():
        b = json.loads(line)
        seen[b["image"]].add(b["item"])
    split = json.loads((folder / "photos.jsonl").read_text(encoding="utf-8").splitlines()[0])["split"]
    rows = []
    for line in (folder / "floor.jsonl").read_text(encoding="utf-8").splitlines():
        f = json.loads(line)
        matrix, _ = compute_homography([tuple(p) for p in f["zone_px"]], X * 2, Y * 2)
        rows.append({"image": Path(os.path.relpath(folder / split / "images" / f["image"], out_dir)).as_posix(), "spot": f["place"], "scene": f"{'+'.join(f['labels'])}/{f['place']}/{f['layout']}",
                     "is_synthetic": True, "homography": matrix, "zones": zones_for(f, seen[f["image"]])})
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folders", type=Path, nargs="+")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    rows = [r for f in a.folders for r in build(f, a.out.parent)]
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    scenes, count = defaultdict(set), Counter()
    for r in rows:
        for z in r["zones"]:
            key = (z["rule_type"], z["expected_verdict"])
            scenes[key].add(r["scene"])
            count[key] += 1
    print(f"사진 {len(rows)}장, 배치 {len({r['scene'] for r in rows})}번")
    for key in sorted(count):
        print(f"  {key[0]:14} {key[1]:20} 배치 {len(scenes[key]):3}번, 구역 {count[key]}개")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
