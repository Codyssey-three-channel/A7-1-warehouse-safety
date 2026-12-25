#!/usr/bin/env python3
"""합성 사진의 구역 판정 정답을 만든다. eval_zone_judgment.py photos가 읽는 q40.jsonl과 같은 모양이다.

  python scripts/dataset/synth/eval_manifest.py data/synthetic/judge --out data/synthetic/judge/q40.jsonl
  기준 사진 비교도 잴 때: ... --reference data/synthetic/judge/reference --reference-light day

정답은 물건이 바닥에 닿은 자리(cm)에서 계산한다. 서버의 판정 코드(geometry.py)를 쓰지 않아야 그 코드의 틀림도 잡힌다.
그 카메라에서 안 보이는 물건 때문에 정답이 갈리는 구역은 뺀다. 여기서 잰 점수는 현장 성능이 아니다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import csv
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


def any_item_zone(floor: dict, seen: set[int]) -> list[dict]:
    """무엇이든 두면 안 되는 구역 하나. 헷갈리는 물건(라벨이 없는 것)도 물건으로 센다."""
    near = [i for i in floor["items"] if i["points_cm"] and plan.gap_cm(i["points_cm"]) < MARGIN_CM]
    if near and not any(not i["label"] or i["item"] in seen for i in near):  # 안 보이는 물건뿐이면 묻지 않는다
        return []
    return [{"polygon": floor["zone_px"], "safety_margin_cm": MARGIN_CM, "boundary_tolerance_cm": TOLERANCE_CM, "rule_type": "KEEP_OUT", "target_classes": [],
             "expected_verdict": "VIOLATION_CANDIDATE" if near else "NORMAL", "is_priority": True}]


def build(folder: Path, out_dir: Path, reference: Path | None = None, reference_light: str | list[str] = "day", ask=zones_for) -> list[dict]:
    from app.services.geometry import compute_homography  # 픽셀을 cm로 바꾸는 값은 현장에서도 이 함수로 넣는다

    floors = [json.loads(line) for line in (folder / "floor.jsonl").read_text(encoding="utf-8").splitlines()]
    known, seen, skipped = {f["image"] for f in floors}, defaultdict(set), set()
    for line in (folder / "boxes.jsonl").read_text(encoding="utf-8").splitlines():
        b = json.loads(line)
        if b["image"] in known:
            seen[b["image"]].add(b["item"])
        else:
            skipped.add(b["image"])
    if skipped:  # 바닥 위치를 적기 전의 도구로 그린 사진
        print(f"{folder}: 바닥 위치가 없는 사진 {len(skipped)}장을 뺐습니다", file=sys.stderr)
    split = json.loads((folder / "photos.jsonl").read_text(encoding="utf-8").splitlines()[0])["split"]
    lights = {r["image"]: r["light"] for r in csv.DictReader((folder / "photos.csv").read_text(encoding="utf-8").splitlines())} if reference else {}
    rows, empties = [], {}
    given = [reference_light] if isinstance(reference_light, str) else reference_light
    for f in floors:
        matrix, _ = compute_homography([tuple(p) for p in f["zone_px"]], X * 2, Y * 2)
        rows.append({"image": Path(os.path.relpath(folder / split / "images" / f["image"], out_dir)).as_posix(), "spot": f["place"], "scene": f"{'+'.join(f['labels'])}/{f['place']}/{f['layout']}",
                     "is_synthetic": True, "homography": matrix, "zones": ask(f, seen[f["image"]])})
        if reference:
            camera, names = Path(f["image"]).stem.rsplit("_", 1)[1], []
            for light in given:
                empty = reference / plan.reference_name(f["place"], lights[f["image"]] if light == "same" else light, int(camera))
                if not empty.is_file():
                    raise SystemExit(f"빈 바닥 사진이 없습니다: {empty}")
                names.append(Path(os.path.relpath(empty, out_dir)).as_posix())
            rows[-1]["reference"] = names if len(names) > 1 else names[0]
            if rows[-1]["zones"] and ask is any_item_zone and "same" not in given:
                empties[(f["place"], camera)] = rows[-1]
    for (place, camera), row in sorted(empties.items()):  # 아무것도 없는데 조명만 다른 사진. 헛경보를 본다
        for light in plan.LIGHTS:
            photo = reference / plan.reference_name(place, light, int(camera))
            if light not in given and photo.is_file():
                rows.append({**row, "image": Path(os.path.relpath(photo, out_dir)).as_posix(), "scene": f"empty/{place}/{light}", "zones": any_item_zone({"zone_px": row["zones"][0]["polygon"], "items": []}, set())})
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folders", type=Path, nargs="+")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--reference", type=Path, help="render.py --empty가 만든 빈 바닥 사진 폴더")
    ap.add_argument("--reference-light", choices=[*plan.LIGHTS, "same"], nargs="+", default=["day"], help="기준 사진의 조명. 카메라마다 한 장이면 day, 여러 장을 두면 day night처럼 적는다. 사진과 같은 조명이면 same")
    ap.add_argument("--any-item", action="store_true", help="물건마다 묻지 않고 '무엇이든 두면 안 되는 구역' 하나만 묻는다. 종류를 모르는 기준 사진 비교를 잴 때 쓴다")
    a = ap.parse_args(argv)
    rows = [r for f in a.folders for r in build(f, a.out.parent, a.reference, a.reference_light, any_item_zone if a.any_item else zones_for)]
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
