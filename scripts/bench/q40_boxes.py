#!/usr/bin/env python3
"""평가 사진에 물건의 위치(네모)를 표시하고, 탐지 모델을 채점할 자료로 바꾼다.

  python scripts/bench/q40_boxes.py draw data/q40       # 브라우저에서 네모를 그린다. data/q40/boxes.json에 저장
  python scripts/bench/q40_boxes.py build data/q40      # 검사하고 data/q40/detection/dataset.yaml을 만든다

- 사진 목록은 labels.csv의 image 칸에서 읽는다. 사진은 이 컴퓨터 밖으로 나가지 않는다.
- 모델이 그린 초안은 쓰지 않는다. 초안을 그린 모델에 유리한 정답이 되기 때문이다.
- 채점은 scripts/training/score_detectors.py --split test 로 한다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.

from __future__ import annotations

import argparse
import json
import math
import mimetypes
import shutil
import sys
import webbrowser
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from q40_manifest import read_rows, turned  # noqa: E402

# 번호는 학습 자료(scripts/dataset/manifest.json의 canonical_classes)와 같은 순서다
CLASSES = {
    "person": "사람",
    "cardboard_box": "종이 상자",
    "wood_crate": "나무 상자",
    "fire_extinguisher": "소화기",
    "jerrycan": "말통",
    "hand_cart": "대차",
}
MIN_SIDE = 4  # 이보다 작은 네모는 잘못 누른 것으로 본다


def photo_names(root: Path) -> list[str]:
    return list(dict.fromkeys(r["image"] for r in read_rows(root) if r["image"]))


def load(root: Path) -> dict[str, dict]:
    path = root / "boxes.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def clean(entry: dict, size: tuple[int, int]) -> dict:
    """화면에서 받은 값을 검사해 저장할 모양으로 바꾼다. 네모는 사진 안으로 자른다."""
    boxes = []
    for b in entry["boxes"]:
        if b["cls"] not in CLASSES:
            raise ValueError(f"모르는 물건입니다: {b['cls']}")
        x1, y1, x2, y2 = (float(v) for v in b["box"])
        if not all(map(math.isfinite, (x1, y1, x2, y2))):
            raise ValueError(f"좌표가 숫자가 아닙니다: {b['box']}")
        box = [round(max(0.0, x1), 1), round(max(0.0, y1), 1), round(min(float(size[0]), x2), 1), round(min(float(size[1]), y2), 1)]
        if not (box[2] - box[0] >= MIN_SIDE and box[3] - box[1] >= MIN_SIDE):
            raise ValueError(f"네모가 너무 작거나 사진 밖에 있습니다: {b['box']}")
        boxes.append({"cls": b["cls"], "box": box})
    return {"done": bool(entry["done"]), "boxes": boxes}


def make_server(root: Path, port: int) -> ThreadingHTTPServer:
    names, lock = photo_names(root), Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def reply(self, code: int, body: bytes, kind: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def fail(self, code: int, text: str) -> None:
            self.reply(code, text.encode(), "text/plain; charset=utf-8")

        def photo(self) -> str | None:
            """주소 끝의 번호로만 사진을 고른다. 파일 이름을 받지 않으므로 다른 파일은 열 수 없다."""
            n = self.path.rsplit("/", 1)[-1]
            return names[int(n)] if n.isascii() and n.isdigit() and int(n) < len(names) else None

        def local(self) -> bool:
            """다른 웹사이트가 이 서버를 부르지 못하게 한다."""
            if self.headers.get("Host", "").rsplit(":", 1)[0] in ("127.0.0.1", "localhost"):
                return True
            self.fail(403, "이 컴퓨터에서만 열 수 있습니다")
            return False

        def do_GET(self) -> None:
            if not self.local():
                return
            if self.path == "/":
                self.reply(200, Path(__file__).with_suffix(".html").read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/state":
                saved = load(root)
                photos = [{"name": n, **saved.get(n, {"done": False, "boxes": []})} for n in names]
                self.reply(200, json.dumps({"classes": CLASSES, "photos": photos}, ensure_ascii=False).encode(), "application/json")
            elif self.path.startswith("/photo/") and (name := self.photo()):
                self.reply(200, (root / name).read_bytes(), mimetypes.guess_type(name)[0] or "image/jpeg")
            else:
                self.fail(404, "없습니다")

        def do_PUT(self) -> None:
            if not self.local():
                return
            name = self.photo()
            if not self.path.startswith("/boxes/") or not name:
                return self.fail(404, "없습니다")
            try:
                entry = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                with Image.open(root / name) as im:
                    entry = clean(entry, im.size)
            except (ValueError, KeyError, TypeError) as exc:
                return self.fail(400, str(exc))
            with lock:
                saved = load(root)
                saved[name] = entry
                tmp = root / "boxes.json.tmp"  # 저장하다 꺼져도 앞의 내용이 남는다
                tmp.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
                tmp.replace(root / "boxes.json")
            self.reply(200, b"{}", "application/json")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def photo_problems(root: Path) -> list[str]:
    out = []
    for name in photo_names(root):
        if not (root / name).is_file():
            out.append(f"{name}: 사진 파일이 없습니다")
        elif turned(root / name):
            out.append(f"{name}: 회전 정보가 있는 사진입니다. q40_manifest.py upright를 먼저 실행하세요")
    return out


def disagreements(root: Path, saved: dict[str, dict]) -> list[str]:
    """구역 정답(checked)과 네모의 물건이 서로 맞지 않는 사진. 어느 한쪽이 틀렸다."""
    spots = json.loads((root / "spots.json").read_text(encoding="utf-8"))
    out = []
    for row in read_rows(root):
        zone = spots.get(row["spot"], {}).get("zones", {}).get(row["zone"])
        entry = saved.get(row["image"])
        if not zone or not entry or not entry["done"]:
            continue
        count = sum(b["cls"] in zone["target_classes"] for b in entry["boxes"])
        checked, needed = row["checked"].replace(" ", ""), 0
        if checked in ("이탈", "걸침"):
            needed = 1
        elif checked in ("정상", "초과") and zone["rule_type"] == "ABSENCE_WATCH":
            needed = (zone.get("expected_qty") or 1) + (checked == "초과")
        if count < needed:
            out.append(f"{row['image']}, {row['zone']}: 정답은 '{checked}'인데 규칙의 물건을 {count}개만 그렸습니다 (적어도 {needed}개)")
    return out


def build(root: Path) -> tuple[list[str], Counter]:
    """(고칠 것, 물건별 수). 고칠 것이 없을 때만 detection 폴더를 만든다."""
    saved, names = load(root), photo_names(root)
    errors = photo_problems(root) or [f"{n}: 아직 다 그리지 않았습니다" for n in names if not saved.get(n, {}).get("done")]
    errors += disagreements(root, saved)
    if errors or not names:
        return errors or ["labels.csv에 사진이 없습니다"], Counter()
    scene = {r["image"]: f"{r['spot']}-{r['scene']}".replace("/", "-").replace("\\", "-") for r in read_rows(root)}
    out, ids, counts = root / "detection", list(CLASSES), Counter()
    if out.exists():
        shutil.rmtree(out)  # 이 도구가 만든 폴더다. 지운 사진이 남지 않게 새로 만든다
    for kind in ("images", "labels"):
        (out / "test" / kind).mkdir(parents=True)
    for n, name in enumerate(names):
        stem = f"{scene[name]}_{n:04d}"  # 마지막 _ 앞이 같으면 채점할 때 같은 촬영분으로 묶인다
        with Image.open(root / name) as im:
            w, h = im.size
        shutil.copyfile(root / name, out / "test/images" / (stem + Path(name).suffix.lower()))
        rows = []
        for b in saved[name]["boxes"]:
            x1, y1, x2, y2 = b["box"]
            rows.append(f"{ids.index(b['cls'])} {(x1 + x2) / 2 / w:.6f} {(y1 + y2) / 2 / h:.6f} {(x2 - x1) / w:.6f} {(y2 - y1) / h:.6f}\n")
            counts[b["cls"]] += 1
        (out / "test/labels" / f"{stem}.txt").write_text("".join(rows), encoding="utf-8")
    (out / "dataset.yaml").write_text(f"test: test/images\nnames: {json.dumps(ids)}\n", encoding="utf-8")
    return [], counts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["draw", "build"])
    ap.add_argument("folder", type=Path)
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args(argv)
    if a.cmd == "draw":
        if problems := photo_problems(a.folder):
            print("\n".join(problems), file=sys.stderr)
            return 1
        server = make_server(a.folder, a.port)
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"{url} 에서 그립니다. 끝나면 Ctrl+C를 누르세요. 그린 것은 바로 저장됩니다.", flush=True)
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        return 0
    errors, counts = build(a.folder)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"{a.folder / 'detection' / 'dataset.yaml'}: 사진 {len(photo_names(a.folder))}장")
    for cls, label in CLASSES.items():
        print(f"  {label}({cls}): {counts[cls]}개" + ("" if counts[cls] else " (재지 못함)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
