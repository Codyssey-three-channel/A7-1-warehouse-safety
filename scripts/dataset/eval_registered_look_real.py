"""등록한 모습으로 물건을 얼마나 찾는지 실제 사진으로 잰다 (통합 명세 5.11절).

BOP 형식(https://bop.felk.cvut.cz)의 공개 사진을 쓴다. 같은 물건을 여러 장소에서 찍었고 물건마다 자리와 방향이 적혀 있다.
한 장소의 사진에서 물건을 오려 '등록한 모습'으로 삼고, 다른 장소의 사진에서 찾는다.
- 보는 방향의 차이로 나눠 센다. 방향의 차이가 작으면 같은 면이다
- 같은 자리: 등록한 사진과 같은 장소에서 빛이나 카메라만 달라진 사진에서 찾는다
- 그 물건이 없는 사진에서 찾았다고 하면 헛것, 있는데 엉뚱한 자리를 가리키면 엉뚱한 자리로 센다
- 똑같은 여러 개: 똑같은 물건이 둘 이상 있는 사진에서 몇 개를 찾고, 실제보다 많이 세는지 본다
- 여러 면: 한 장소만 빼고 나머지 장소의 모습을 5개까지 등록한 뒤, 뺀 장소에서 찾는다

    python scripts/dataset/eval_registered_look_real.py 폴더 --part 0/4 --out part0.json   # 폴더/장소/rgb, mask_visib, scene_gt*.json
    python scripts/dataset/eval_registered_look_real.py --sum part*.json
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

WIDTH = 1280  # 카메라 사진의 권장 크기. 이보다 크면 줄여서 잰다
STEPS = (15, 30, 45, 60)
SHOWN = 0.9  # 이만큼 보이는 물건만 센다


def view_angle(a: dict, b: dict) -> float:
    """두 사진에서 물건을 본 방향의 차이(도). 0이면 같은 면을 똑바로 보았다. 사진 안에서 도는 것은 넣지 않는다."""
    import numpy as np

    def eye(o: dict) -> Any:
        v = -np.array(o["cam_R_m2c"]).reshape(3, 3).T @ np.array(o["cam_t_m2c"])
        return v / np.linalg.norm(v)

    return float(np.degrees(np.arccos(np.clip(eye(a) @ eye(b), -1, 1))))


def band(angle: float) -> str:
    low = 0
    for high in STEPS:
        if angle <= high:
            return f"{low}~{high}도"
        low = high
    return f"{low}도 넘게"


def load(folder: Path) -> list[dict]:
    """받아 둔 사진마다 {scene, path, objects}"""
    out = []
    for scene in sorted(p.parent for p in folder.rglob("scene_gt.json")):
        gt, info = (json.loads((scene / n).read_text(encoding="utf-8")) for n in ("scene_gt.json", "scene_gt_info.json"))
        for path in sorted((scene / "rgb").glob("*")):
            key = str(int(path.stem))
            if key not in gt:
                continue  # 정답이 적히지 않은 사진
            objects = [{**o, **i, "mask": scene / "mask_visib" / f"{path.stem}_{n:06d}.png"} for n, (o, i) in enumerate(zip(gt[key], info[key]))]
            out.append({"scene": scene.name, "path": path, "objects": objects})
    return out


def pick_looks(photos: list[dict]) -> dict[int, list[dict]]:
    """물건마다, 장소마다 가장 크게 다 보이는 사진 하나"""
    best: dict[tuple[int, str], dict] = {}
    for p in photos:
        for o in p["objects"]:
            key = (o["obj_id"], p["scene"])
            if o["visib_fract"] >= SHOWN and o["px_count_visib"] > best.get(key, {"px_count_visib": 0})["px_count_visib"]:
                best[key] = {**o, "scene": p["scene"], "path": p["path"]}
    looks = defaultdict(list)
    for (obj, _), o in sorted(best.items()):
        looks[obj].append(o)
    return looks


def cut(o: dict) -> bytes:
    """적혀 있는 윤곽으로 오린다. 사람이 딴 윤곽 대신 쓴다."""
    import cv2
    from app.services.registered_look import cut_out
    from PIL import Image

    photo = Image.open(o["path"]).convert("RGB")
    scale = min(1.0, WIDTH / photo.width)
    photo = photo.resize((round(photo.width * scale), round(photo.height * scale)))
    contours, _ = cv2.findContours(cv2.imread(str(o["mask"]), 0), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    buf = io.BytesIO()
    photo.save(buf, "PNG")
    return cut_out(buf.getvalue(), (max(contours, key=cv2.contourArea)[:, 0] * scale).tolist())


def measure(folder: Path, part: int, parts: int) -> list[dict]:
    import cv2
    import numpy as np
    from app.services import registered_look as rl
    from PIL import Image

    cv2.setNumThreads(1)
    photos, out = load(folder), []
    looks = pick_looks(photos)
    ready = {id(o): rl._look_features(cut(o)) for group in looks.values() for o in group}
    for n, p in enumerate(photos):
        if n % parts != part:
            continue
        gray = Image.open(p["path"]).convert("L")
        scale = min(1.0, WIDTH / gray.width)
        gray = np.asarray(gray.resize((round(gray.width * scale), round(gray.height * scale))))
        scene, size = rl._extract(gray, None, rl._SCENE_FEATURES), (gray.shape[1], gray.shape[0])
        for obj, group in looks.items():
            here = [o for o in p["objects"] if o["obj_id"] == obj and o["visib_fract"] > 0]
            boxes = [[v * scale for v in (x, y, x + w, y + h)] for x, y, w, h in (o["bbox_visib"] for o in here)]
            clear = [o for o in here if o["visib_fract"] >= SHOWN]
            for look in group if len(here) >= 2 else []:  # 똑같은 물건이 여러 개인 사진
                if look["path"] == p["path"]:
                    continue
                hits = [[*s.min(0), *s.max(0)] for s, _ in rl._locate(ready[id(look)], scene, size)]
                row = {"object": obj, "features": len(ready[id(look)].points)}
                facing = [any(rl._overlap(h, b) > 0.3 for h in hits) for o, b in zip(here, boxes) if o["visib_fract"] >= SHOWN and view_angle(look, o) <= 30]
                out += [{**row, "case": "똑같은 여러 개, 30도 안의 것을 찾음", "found": f} for f in facing]
                if len(facing) >= 2:
                    out.append({**row, "case": "똑같은 여러 개, 둘 다 30도 안일 때 둘 다 찾음", "found": all(facing)})
                out.append({**row, "case": "똑같은 여러 개, 실제보다 많이 셈", "found": len(hits) > len(here)})
            right = wrong = used = 0
            nearest = 180.0
            for look in group:  # 등록한 때와 같은 자리에서 빛이나 카메라만 달라진 사진
                if look["scene"] == p["scene"] and look["path"] != p["path"] and len(here) == 1 and clear:
                    hits = [[*s.min(0), *s.max(0)] for s, _ in rl._locate(ready[id(look)], scene, size)]
                    out.append({"object": obj, "features": len(ready[id(look)].points), "case": f"같은 자리, 방향 차이 {band(view_angle(look, here[0]))}", "found": any(rl._overlap(h, boxes[0]) > 0.3 for h in hits)})
            for look in (g for g in group if g["scene"] != p["scene"]):
                f = ready[id(look)]
                hits = [[*s.min(0), *s.max(0)] for s, _ in rl._locate(f, scene, size)]
                good = sum(any(rl._overlap(h, b) > 0.3 for b in boxes) for h in hits)
                row = {"object": obj, "features": len(f.points)}
                if not here:
                    out.append({**row, "case": "헛것 (없는 사진)", "found": bool(hits)})
                else:
                    out.append({**row, "case": "엉뚱한 자리", "found": len(hits) > good})
                    if len(here) == 1 and clear:
                        angle = view_angle(look, here[0])
                        out.append({**row, "case": f"방향 차이 {band(angle)}", "found": good > 0})
                        nearest = min(nearest, angle)
                if used < rl.MAX_LOOKS:
                    used, right, wrong = used + 1, right + good, wrong + len(hits) - good
            if used >= 2 and len(here) == 1 and clear:
                out.append({"object": obj, "features": 0, "case": "여러 면을 등록", "found": right > 0})
                if nearest <= 30:
                    out.append({"object": obj, "features": 0, "case": "여러 면을 등록, 30도 안의 면이 있음", "found": right > 0})
            if used >= 2 and not here:
                out.append({"object": obj, "features": 0, "case": "여러 면을 등록, 헛것", "found": wrong > 0})
    return out


def summarize(results: list[dict], names: dict[int, str]) -> list[str]:
    lines = []
    for case in sorted({r["case"] for r in results}):
        rows = [r for r in results if r["case"] == case]
        enough = [r["found"] for r in rows if r["features"] >= 50]
        line = f"{case}: {sum(r['found'] for r in rows)}/{len(rows)}"
        if enough and len(enough) < len(rows):
            line += f" (특징점 50개 이상인 모습 {sum(enough)}/{len(enough)})"
        lines.append(line)
    lines.append("물건마다, 방향 차이 30도까지:")
    by = defaultdict(list)
    for r in results:
        if r["case"] in (f"방향 차이 {band(1)}", f"방향 차이 {band(20)}"):
            by[r["object"]].append(r["found"])
    lines += [f"  {names.get(k, k)} {sum(v)}/{len(v)}" for k, v in sorted(by.items(), key=lambda kv: -sum(kv[1]) / len(kv[1]))]
    return lines


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("folder", type=Path, nargs="?")
    p.add_argument("--part", default="0/1", help="나눠 돌릴 때 몇 번째인지. 예: 0/4")
    p.add_argument("--out", type=Path)
    p.add_argument("--sum", type=Path, nargs="+", help="나눠 돌린 결과를 합친다")
    p.add_argument("--names", type=Path, help='물건 번호의 이름. {"1": "상자"}')
    a = p.parse_args()
    if a.sum:
        results = [r for f in a.sum for r in json.loads(f.read_text(encoding="utf-8"))]
    elif a.folder:
        part, parts = (int(v) for v in a.part.split("/"))
        results = measure(a.folder, part, parts)
    else:
        p.error("사진 폴더나 --sum이 필요합니다.")
    if a.out:
        a.out.write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")
    names = {int(k): v for k, v in json.loads(a.names.read_text(encoding="utf-8")).items()} if a.names else {}
    print("\n".join(summarize(results, names)))


if __name__ == "__main__":
    main()
