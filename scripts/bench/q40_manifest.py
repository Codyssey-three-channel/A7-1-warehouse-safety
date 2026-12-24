#!/usr/bin/env python3
"""평가 사진의 정답표를 검사하고 q40.jsonl로 바꾼다. 찍은 사람과 정답을 확인하는 사람이 다르다.

  python scripts/bench/q40_manifest.py template data/q40      # spots.json, labels.csv 틀을 만든다
  python scripts/bench/q40_manifest.py upright data/q40       # 휴대폰의 회전 정보가 있는 사진을 바로 세운다
  python scripts/bench/q40_manifest.py build data/q40         # 검사하고 data/q40/q40.jsonl을 만든다

- 찍은 사람: 사진을 넣고 spots.json, labels.csv의 image·spot·scene·zone·intended(의도한 상태)를 채운다.
- 확인하는 사람: intended를 보지 않고 checked를 채운다. 모델 결과도 보지 않는다.
- 둘이 다르면 만들지 않는다. 함께 사진을 보고 checked를 고치고 note에 이유를 적는다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.services.geometry import compute_homography  # noqa: E402

LABELS = {
    "정상": "NORMAL",
    "걸침": "BOUNDARY",
    "이탈": "VIOLATION_CANDIDATE",
    "부족": "ABSENCE_CANDIDATE",
    "초과": "OVER_QUANTITY",
    "다른물건": "WRONG_ITEM",
}
COLUMNS = ["image", "spot", "scene", "zone", "intended", "checked", "note"]
NEEDED = 30  # 규칙마다 위반·정상 장면 수 (통합 명세 5.7절)
SPOTS_TEMPLATE = {
    "장소1": {
        "reference": "장소1_빈바닥.jpg",
        "floor_points_px": [[400, 260], [800, 260], [860, 610], [340, 610]],
        "floor_width_cm": 200,
        "floor_height_cm": 150,
        "zones": {
            "비상구 앞": {
                "rule_type": "KEEP_OUT",
                "polygon": [[400, 260], [800, 260], [860, 610], [340, 610]],
                "target_classes": ["cardboard_box", "hand_cart"],
                "safety_margin_cm": 50,
                "boundary_tolerance_cm": 10,
                "is_priority": True,
            }
        },
    }
}


def template(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    spots, labels = root / "spots.json", root / "labels.csv"
    if spots.exists() or labels.exists():
        raise SystemExit("spots.json 또는 labels.csv가 이미 있습니다. 덮어쓰지 않습니다.")
    spots.write_text(json.dumps(SPOTS_TEMPLATE, ensure_ascii=False, indent=2), encoding="utf-8")
    labels.write_text(",".join(COLUMNS) + "\n001.jpg,장소1,장면001,비상구 앞,이탈,,\n", encoding="utf-8-sig")  # 엑셀에서 한글이 깨지지 않게


def turned(path: Path) -> bool:
    """회전 정보(EXIF)가 있으면 프로그램마다 다른 방향으로 열려 좌표가 어긋난다."""
    with Image.open(path) as im:
        return im.getexif().get(0x0112, 1) != 1


def upright(root: Path) -> int:
    """돌아간 사진을 바로 세워 저장한다. 원본은 '원본' 폴더에 남긴다."""
    count = 0
    for path in sorted(p for p in root.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png"}):
        if not turned(path):
            continue
        keep = root / "원본" / path.name
        if keep.exists():
            raise SystemExit(f"원본이 이미 있습니다. 덮어쓰지 않습니다: {keep}")
        keep.parent.mkdir(exist_ok=True)
        path.rename(keep)
        with Image.open(keep) as im:
            ImageOps.exif_transpose(im).save(path, quality=95)
        count += 1
    return count


def read_rows(root: Path) -> list[dict[str, str]]:
    with (root / "labels.csv").open(encoding="utf-8-sig", newline="") as fh:
        return [{c: (raw.get(c) or "").strip() for c in COLUMNS} for raw in csv.DictReader(fh)]


def build(root: Path) -> tuple[list[dict], list[str], dict[str, dict[str, set[str]]]]:
    """(jsonl 줄, 고칠 것, 규칙별 장면)"""
    spots = json.loads((root / "spots.json").read_text(encoding="utf-8"))
    errors: list[str] = []
    photos: dict[str, dict] = {}
    seen: set[tuple[str, str]] = set()
    scenes: dict[str, dict[str, set[str]]] = defaultdict(lambda: {"위반": set(), "정상": set()})
    for n, row in enumerate(read_rows(root), 2):
        where = f"labels.csv {n}행({row['image']}, {row['zone']})"
        spot = spots.get(row["spot"])
        zone = spot and spot["zones"].get(row["zone"])
        checked = LABELS.get(row["checked"].replace(" ", ""))
        problem = None
        if not row["image"] or not (root / row["image"]).is_file():
            problem = "사진 파일이 없습니다"
        elif turned(root / row["image"]):
            problem = "회전 정보가 있는 사진입니다. upright를 먼저 실행하세요"
        elif not zone:
            problem = "spots.json에 없는 장소나 구역입니다"
        elif not row["scene"]:
            problem = "scene이 비어 있습니다. 연속으로 찍은 사진은 같은 이름을 씁니다"
        elif row["checked"] == "":
            problem = "정답 확인(checked)이 비어 있습니다"
        elif checked is None:
            problem = f"checked는 {', '.join(LABELS)} 중 하나여야 합니다"
        elif row["intended"].replace(" ", "") != row["checked"].replace(" ", "") and not row["note"]:
            problem = f"찍은 사람은 '{row['intended']}', 확인한 사람은 '{row['checked']}'입니다. 함께 보고 note에 이유를 적으세요"
        elif (row["image"], row["zone"]) in seen:
            problem = "같은 사진과 구역이 두 번 있습니다"
        elif photos.get(row["image"], {}).get("spot", row["spot"]) != row["spot"]:
            problem = "같은 사진의 장소가 서로 다릅니다"
        if problem:
            errors.append(f"{where}: {problem}")
            continue
        seen.add((row["image"], row["zone"]))
        if row["image"] not in photos:
            matrix, _ = compute_homography([tuple(p) for p in spot["floor_points_px"]], spot["floor_width_cm"], spot["floor_height_cm"])
            photos[row["image"]] = {"image": row["image"], "spot": row["spot"], "homography": matrix, "zones": []}
            if spot.get("reference"):
                photos[row["image"]]["reference"] = spot["reference"]
        photos[row["image"]]["zones"].append({"safety_margin_cm": 0, "boundary_tolerance_cm": 10, **zone, "expected_verdict": checked})
        if checked != "BOUNDARY":
            scenes[zone["rule_type"]]["정상" if checked == "NORMAL" else "위반"].add(f"{row['spot']}/{row['scene']}")
    for name, spot in spots.items():
        if spot.get("reference") and not (root / spot["reference"]).is_file():
            errors.append(f"spots.json {name}: 기준 사진이 없습니다: {spot['reference']}")
        elif spot.get("reference") and turned(root / spot["reference"]):
            errors.append(f"spots.json {name}: 기준 사진에 회전 정보가 있습니다. upright를 먼저 실행하세요")
    return list(photos.values()), errors, scenes


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["template", "upright", "build"])
    ap.add_argument("folder", type=Path)
    a = ap.parse_args(argv)
    if a.cmd == "template":
        template(a.folder)
        return 0
    if a.cmd == "upright":
        print(f"바로 세운 사진 {upright(a.folder)}장")
        return 0
    photos, errors, scenes = build(a.folder)
    for rule, s in sorted(scenes.items()):
        print(f"{rule}: 위반 {len(s['위반'])}/{NEEDED}장면, 정상 {len(s['정상'])}/{NEEDED}장면")
    if errors or not photos:
        print("\n".join(errors) or "사진이 없습니다.", file=sys.stderr)
        return 1
    out = a.folder / "q40.jsonl"
    out.write_text("".join(json.dumps(p, ensure_ascii=False) + "\n" for p in photos), encoding="utf-8")
    print(f"{out}: 사진 {len(photos)}장")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
