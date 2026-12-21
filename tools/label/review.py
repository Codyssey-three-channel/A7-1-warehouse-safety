"""상자 정답의 확인 화면. 저장소 주인이 초안을 고치고 확정한다(D-08 결정 4번).

이 PC에서만 열리는 작은 웹 서버다. 사진과 정답은 밖으로 나가지 않는다.

    uv run python tools/label/review.py --port 8770
    uv run python tools/label/review.py --root data/scenes --only gen-01-ais gen-08-ais
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boxes as store  # noqa: E402

HERE = Path(__file__).resolve().parent


class Box(BaseModel):
    cls: str
    xyxy: list[float]
    score: float | None = None


class Entry(BaseModel):
    status: str
    boxes: list[Box]


def make_app(root: Path, only: list[str] | None) -> FastAPI:
    app = FastAPI(title="상자 정답 확인")

    def scene_dir(name: str) -> Path:
        path = (root / name).resolve()
        if path.parent != root.resolve() or not path.is_dir() or (only and name not in only):
            raise HTTPException(404, "장면이 없다")
        return path

    @app.get("/", response_class=HTMLResponse)
    def page() -> str:
        return (HERE / "review.html").read_text(encoding="utf-8")

    @app.get("/api/scenes")
    def scenes() -> list[dict]:
        out = []
        for d in sorted(p for p in root.iterdir() if p.is_dir()):
            if only and d.name not in only:
                continue
            photos = store.photos_in(d)
            if not photos:
                continue
            data = store.load(d)
            done = sum(data["images"].get(p.name, {}).get("status") == "confirmed" for p in photos)
            out.append({"name": d.name, "photos": len(photos), "confirmed": done})
        return out

    @app.get("/api/scene/{name}")
    def scene(name: str) -> dict:
        d = scene_dir(name)
        data = store.load(d)
        photos = [p.name for p in store.photos_in(d)]
        return {"classes": store.CLASSES, "photos": photos, "images": data["images"]}

    @app.get("/img/{name}/{file}")
    def image(name: str, file: str) -> FileResponse:
        d = scene_dir(name)
        path = d / file
        if path.name != file or path not in store.photos_in(d):
            raise HTTPException(404, "사진이 없다")
        return FileResponse(path)

    @app.put("/api/scene/{name}/{file}")
    def put(name: str, file: str, entry: Entry) -> dict:
        d = scene_dir(name)
        if file not in {p.name for p in store.photos_in(d)}:
            raise HTTPException(404, "사진이 없다")
        if entry.status not in ("draft", "confirmed"):
            raise HTTPException(400, "status는 draft 또는 confirmed")
        for b in entry.boxes:
            if b.cls not in store.CLASSES or len(b.xyxy) != 4:
                raise HTTPException(400, f"잘못된 상자: {b}")
        data = store.load(d)
        old = data["images"].get(file, {})
        data["images"][file] = {
            "status": entry.status,
            "drafted_by": old.get("drafted_by"),
            "boxes": [b.model_dump(exclude_none=True) for b in entry.boxes],
        }
        if entry.status == "confirmed":
            data["images"][file]["confirmed_by"] = "feelosophysics"
        store.save(d, data)
        return {"ok": True}

    return app


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=Path("data/scenes"))
    ap.add_argument("--only", nargs="*", help="보여 줄 장면 폴더 이름. 빼면 전부")
    ap.add_argument("--port", type=int, default=8770)
    args = ap.parse_args()
    uvicorn.run(make_app(args.root, args.only), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
