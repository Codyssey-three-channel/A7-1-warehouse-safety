"""등록한 모습으로 물건을 얼마나 찾는지 합성 사진으로 잰다 (통합 명세 5.11절).

사진 묶음(boxes.jsonl과 images/)에서 물건을 골라 그 자리의 타원 안쪽을 '등록한 모습'으로 삼고 두 가지를 센다.
- 같은 면: 그 사진을 옮기고 돌리고 밝기를 바꾼 사진에서 제자리에 찾는가
- 다른 자리: 같은 물건이 다른 자리와 각도로 놓인 사진에서 찾는가
- 헛것: 그 물건이 없는 사진에서 찾았다고 하는가
- 개수: 그 물건이 없는 사진에 같은 면을 2, 3, 5개 붙이면 몇 개를 찾는가. 더 많이 찾으면 따로 센다

    python scripts/dataset/eval_registered_look.py 사진폴더 --part 0/3 --out part0.json   # 나눠서 함께 돌린다
    python scripts/dataset/eval_registered_look.py --sum part*.json
"""

from __future__ import annotations

import argparse
import io
import json
import math
import random
import sys
import zlib
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

# 이름: (오른쪽, 아래, 도는 각도, 배율, 밝기)
SAME_FACE = {
    "같은 자리, 어둡게": (0, 0, 0, 1.0, 0.6),
    "조금 옮기고 5도 돌림": (50, 20, 5, 1.05, 0.8),
    "15도 돌리고 1.3배": (60, -20, 15, 1.3, 1.25),
    "0.6배로 멀리": (0, 0, 0, 0.6, 1.0),
}


def outline(b: dict, fill: float = 0.92) -> list[list[float]]:
    """물건의 네모 안에 드는 타원. 사람이 딴 윤곽 대신 쓴다."""
    at = [2 * math.pi * i / 24 for i in range(24)]
    return [[b["x_px"] + b["w_px"] * (0.5 + fill / 2 * math.cos(t)), b["y_px"] + b["h_px"] * (0.5 + fill / 2 * math.sin(t))] for t in at]


def layout_of(image: str) -> str:
    return image.rsplit("_", 1)[0]


def split(rows: list[dict], half: str) -> list[dict]:
    """값을 고르는 반(tune)과 결과를 내는 반(report). 한 배치의 사진은 한쪽에만 있다."""
    return [r for r in rows if (zlib.crc32(layout_of(r["image"]).encode()) % 2 == 1) == (half == "report")]


def summarize(results: list[dict]) -> list[str]:
    lines = []
    for case in dict.fromkeys(r["case"] for r in results):
        groups = defaultdict(list)
        for r in results:
            if r["case"] == case:
                groups["전체"].append(r["found"])
                groups[r["label"]].append(r["found"])
        lines.append(f"{case}: " + ", ".join(f"{k} {sum(v)}/{len(v)}" for k, v in groups.items()))
    return lines


def count_copies(image: Any, look: bytes, noise: Any, note: Callable[[str, bool], None]) -> None:
    """같은 면을 겹치지 않게 붙이고 센다. 조금씩 다르게 돌리고 크기를 바꾼다."""
    import numpy as np
    from app.services.registered_look import add_registered
    from PIL import Image

    face = Image.open(io.BytesIO(look)).convert("RGBA")
    h, w = image.shape[:2]
    for n in (2, 3, 5):
        photo, cell = Image.fromarray(image).convert("RGBA"), w // n
        size = min(1.0, 0.85 * cell / max(face.size), 0.85 * h / max(face.size))
        for i in range(n):
            scale = size * float(noise.uniform(0.85, 1.0))
            turned = face.resize([max(8, round(v * scale)) for v in face.size], Image.BICUBIC).rotate(float(noise.uniform(-8, 8)), Image.BICUBIC, expand=True)
            photo.alpha_composite(turned, (max(0, cell * i + (cell - turned.width) // 2), max(0, int(noise.uniform(0.2, 0.9) * (h - turned.height)))))
        a = np.asarray(photo.convert("RGB"), dtype=np.float32) + noise.normal(0, 4, image.shape)
        buf = io.BytesIO()
        Image.fromarray(a.clip(0, 255).astype("uint8")).save(buf, "JPEG", quality=90)
        got = len(add_registered([], buf.getvalue(), [("x", look)]))
        for i in range(n):
            note(f"똑같은 {n}개에서 찾은 개수", i < got)
        note(f"똑같은 {n}개인데 더 많이 셈", got > n)


def measure(folder: Path, per_label: int, part: int, parts: int, half: str = "report") -> list[dict]:
    import cv2
    import numpy as np
    from app.services.registered_look import _overlap, add_registered, cut_out, feature_count
    from PIL import Image

    cv2.setNumThreads(1)
    rows = split([json.loads(line) for line in open(folder / "boxes.jsonl", encoding="utf-8")], half)
    by_image, by_label = defaultdict(list), defaultdict(list)
    for r in rows:
        by_image[r["image"]].append(r)
        if r["hidden"] < 0.1:
            by_label[r["label"]].append(r)
    where = next(folder.rglob(rows[0]["image"])).parent
    picker = random.Random(0)
    picked = [r for label in sorted(by_label) for r in picker.sample(by_label[label], min(per_label, len(by_label[label])))]
    noise, out = np.random.default_rng(part), []

    def note(b: dict, case: str, found: bool, features: int) -> None:
        out.append({"label": b["label"], "case": case, "found": bool(found), "features": features})

    def box(b: dict) -> list[float]:
        return [b["x_px"], b["y_px"], b["x_px"] + b["w_px"], b["y_px"] + b["h_px"]]

    for i, b in enumerate(picked):
        others = [m for m in by_image if layout_of(m) != layout_of(b["image"])]
        placed = [m for m in others if any(c["shape"] == b["shape"] and c["hidden"] < 0.1 for c in by_image[m])]
        absent = [m for m in others if not any(c["shape"] == b["shape"] for c in by_image[m])]
        placed = picker.sample(placed, min(3, len(placed)))
        # 바탕이 같은 사진에서 헛것이 가장 잘 나온다. 같은 장소의 빈 사진을 먼저 고른다
        here = {m for m in absent if by_image[m][0]["place"] == b["place"]}
        absent = sorted(picker.sample(absent, len(absent)), key=lambda m: m not in here)[:5]
        if i % parts != part:
            continue
        photo = (where / b["image"]).read_bytes()
        look = cut_out(photo, outline(b))
        features, image = feature_count(look), np.asarray(Image.open(io.BytesIO(photo)).convert("RGB"))
        h, w = image.shape[:2]
        for case, (dx, dy, turn, scale, light) in SAME_FACE.items():
            move = cv2.getRotationMatrix2D((b["x_px"] + b["w_px"] / 2, b["y_px"] + b["h_px"] / 2), turn, scale)
            move[:, 2] += (dx, dy)
            to = np.array(outline(b)) @ move[:, :2].T + move[:, 2]
            if np.ptp(np.clip(to, 0, (w, h)), axis=0).prod() < 0.8 * np.ptp(to, axis=0).prod():
                continue  # 사진 밖으로 나갔다
            a = 255 * (cv2.warpAffine(image, move, (w, h), borderMode=cv2.BORDER_REPLICATE) / 255.0) ** (1 / light) + noise.normal(0, 4, image.shape)
            buf = io.BytesIO()
            Image.fromarray(a.clip(0, 255).astype("uint8")).save(buf, "JPEG", quality=90)
            hit = add_registered([], buf.getvalue(), [("x", look)])
            note(b, case, hit and _overlap(hit[0]["bbox_xyxy"], [*to.min(0), *to.max(0)]) > 0.5, features)
        for m in placed:
            hit = add_registered([], (where / m).read_bytes(), [("x", look)])
            note(b, "다른 자리와 각도", hit and any(_overlap(hit[0]["bbox_xyxy"], box(c)) > 0.3 for c in by_image[m] if c["shape"] == b["shape"]), features)
        if absent:
            count_copies(np.asarray(Image.open(io.BytesIO((where / absent[0]).read_bytes())).convert("RGB")), look, noise, lambda case, ok: note(b, case, ok, features))
        for m in absent:
            note(b, "헛것 (같은 장소)" if m in here else "헛것 (다른 장소)", add_registered([], (where / m).read_bytes(), [("x", look)]), features)
    return out


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("folder", type=Path, nargs="?")
    p.add_argument("--per-label", type=int, default=20)
    p.add_argument("--half", choices=("tune", "report"), default="report", help="값을 고를 때는 tune, 결과를 낼 때는 report")
    p.add_argument("--part", default="0/1", help="나눠 돌릴 때 몇 번째인지. 예: 0/3")
    p.add_argument("--out", type=Path)
    p.add_argument("--sum", type=Path, nargs="+", help="나눠 돌린 결과를 합친다")
    a = p.parse_args()
    if a.sum:
        results = [r for f in a.sum for r in json.loads(f.read_text(encoding="utf-8"))]
    elif a.folder:
        part, parts = (int(v) for v in a.part.split("/"))
        results = measure(a.folder, a.per_label, part, parts, a.half)
    else:
        p.error("사진 폴더나 --sum이 필요합니다.")
    if a.out:
        a.out.write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")
    print("\n".join(summarize(results)))


if __name__ == "__main__":
    main()
