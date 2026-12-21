"""교육 과정이 지원하는 API의 이미지 모델로 학습용 지시문을 뽑는다.

키는 실행할 때마다 묻고(getpass, 화면에 찍히지 않음) 요청 머리에만 넣는다. 파일·기록·화면에 남기지 않는다.
이미지 생성 주소는 처음 실행할 때 묻고 runs/edu-api.local.json(git 밖)에 둔다. 주소도 기록에 남기지 않는다.
저장소 주인이 직접 연 PowerShell 창에서 실행한다(AGENTS.md). 에이전트가 화면을 읽는 앱 터미널에서는 돌리지 않는다.
요청 모양은 교육 과정 화면의 예제를 따른다. 응답의 이미지는 result.images[0].b64_json에 있다. ref: D-08

    uv run python tools/gen/edu_images.py --models gpt-image-2 imagen-4 --prompts T01 T02   # 모델 ID는 docs/generation.md
    uv run python tools/gen/edu_images.py --sizes 1536x1024 1024x1024   # 앞 크기가 거절되면 다음 크기
    uv run python tools/gen/edu_images.py --prompts T06-T25              # 범위로 줄 수 있다

결과는 runs/gen-train/edu/<실행 시각>/<모델>/<지시문>.png 와 같은 폴더의 run.json이다.
쓸 사진은 키 없이 장면 폴더로 옮긴다. 사진 한 장이 장면 폴더 하나(gen-<배경 번호>-<모델 약어>/before.png)가 되고,
docs/generation-log.csv에 한 줄씩 적힌다. 배경 번호는 지시문 번호를 따른다(T01 → gen-10). 이미 있는 폴더는 건너뛴다.

    uv run python tools/gen/edu_images.py --import-run runs/gen-train/edu/<실행 시각>
"""

from __future__ import annotations

import argparse
import base64
import concurrent.futures as cf
import csv
import getpass
import json
import struct
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "runs" / "edu-api.local.json"
PROMPTS = ROOT / "runs" / "gen-train" / "prompts.jsonl"
OUT = ROOT / "runs" / "gen-train" / "edu"
TIMEOUT = 300
SCENES = ROOT / "data" / "scenes"
LOG = ROOT / "docs" / "generation-log.csv"
FIRST_SCENE_NUMBER = 10  # tools/gen/train_prompts.py와 같아야 한다
MAKER = "feelosophysics"  # 저장소 주인이 실행한다
# 장면 폴더 이름 끝의 모델 약어. 새 모델을 쓰기 전에 여기와 docs/generation.md에 더한다
MODEL_CODES = {
    "gpt-image-2": "g2", "gpt-image-1.5": "g15", "gpt-image-1-mini": "g1m",
    "gemini-2.5-flash-image": "nb25", "imagen-4": "im4", "imagen-4-fast": "im4f", "imagen-4-ultra": "im4u",
}


def load_url() -> str:
    if CONFIG.exists():
        return json.loads(CONFIG.read_text(encoding="utf-8"))["image_url"]
    url = input("이미지 생성 주소(베이스 URL과 경로를 합친 전체 주소)를 붙여 넣고 Enter: ").strip()
    if not url.startswith("https://"):
        raise SystemExit("https:// 로 시작하는 주소여야 한다.")
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps({"image_url": url}), encoding="utf-8")
    print("주소를 runs/edu-api.local.json 에 저장했다(git 밖).")
    return url


def expand(ids: list[str]) -> list[str]:
    """'T06-T25'처럼 쓴 범위를 T06, T07, ..., T25로 푼다."""
    out = []
    for i in ids:
        a, _, b = i.partition("-")
        out += [f"T{n:02d}" for n in range(int(a[1:]), int(b[1:]) + 1)] if b else [i]
    return out


def load_prompts(ids: list[str]) -> dict[str, str]:
    rows = [json.loads(line) for line in PROMPTS.read_text(encoding="utf-8").splitlines() if line.strip()]
    found = {r["prompt_id"]: r["text"] for r in rows if r["prompt_id"] in ids and r["file"] == "before"}
    missing = [i for i in ids if i not in found]
    if missing:
        raise SystemExit(f"prompts.jsonl에 기준 사진 지시문이 없다: {missing}")
    return {i: found[i] for i in ids}


def image_size(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", data[16:24])
        return f"PNG {w}x{h}"
    if data[:2] == b"\xff\xd8":  # JPEG: SOF 표지를 찾는다
        i = 2
        while i < len(data) - 9:
            if data[i] != 0xFF:
                i += 1
                continue
            marker, length = data[i + 1], struct.unpack(">H", data[i + 2 : i + 4])[0]
            if marker in (0xC0, 0xC1, 0xC2):
                h, w = struct.unpack(">HH", data[i + 5 : i + 9])
                return f"JPEG {w}x{h}"
            i += 2 + length
        return "JPEG ?"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    return "unknown"


def clean(text: str, secrets: list[str]) -> str:
    """오류 본문에 주소나 키가 섞여 나와도 기록에 남지 않게 지운다."""
    parts = []
    for s in secrets:
        if s:
            parts.append(s)
            if "://" in s:  # 주소의 앞부분(호스트)만 되돌려 주는 오류도 있다
                host = s.split("/")[2]
                parts += [host, host.split(":")[0]]
    for s in sorted(parts, key=len, reverse=True):
        text = text.replace(s, "<hidden>")
    return text[:800]


def strip_images(obj):
    """응답에서 이미지 데이터만 빼고 나머지(사용량 등)는 남긴다."""
    if isinstance(obj, dict):
        return {k: ("<b64 생략>" if k == "b64_json" else strip_images(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [strip_images(v) for v in obj]
    return obj


def call(url: str, key: str, model: str, prompt: str, size: str) -> tuple[int, dict | None, str]:
    body = json.dumps({"model": model, "prompt": prompt, "size": size, "response_format": "b64_json"}).encode()
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            raw = r.read().decode("utf-8", "replace")
            return r.status, json.loads(raw), ""
    except urllib.error.HTTPError as e:
        return e.code, None, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        return 0, None, f"{type(e).__name__}: {e}"


def one(url: str, key: str, model: str, pid: str, prompt: str, sizes: list[str], folder: Path) -> list[dict]:
    """크기를 앞에서부터 시도한다. 받으면 멈추고, 실패하면 다음 크기로 간다. 키가 거절되면(401·403) 바로 멈춘다.
    교육 과정 API는 크기를 받지 않을 때도 503(media_provider_error)을 돌려줄 수 있어 4xx만 보지 않는다."""
    records = []
    for size in sizes:
        t0 = time.monotonic()
        status, resp, err = call(url, key, model, prompt, size)
        rec = {"model": model, "prompt": pid, "size": size, "status": status,
               "seconds": round(time.monotonic() - t0, 1)}
        if resp is not None:
            try:
                data = base64.b64decode(resp["result"]["images"][0]["b64_json"])
                path = folder / f"{pid}.png" if data[:4] == b"\x89PNG" else folder / f"{pid}.{image_size(data).split()[0].lower()}"
                path.write_bytes(data)
                rec |= {"file": path.resolve().relative_to(ROOT).as_posix(), "image": image_size(data),
                        "bytes": len(data), "response": strip_images(resp)}
            except (KeyError, IndexError, TypeError, ValueError) as e:
                rec |= {"error": f"응답 모양이 예상과 다르다: {type(e).__name__}", "response": strip_images(resp)}
        else:
            rec["error"] = clean(err, [url, key])
        records.append(rec)
        print(f"  {model:>18} {pid} {size:>9} → {status} {rec.get('image', rec.get('error', ''))[:120]} ({rec['seconds']}초)")
        if "file" in rec or status in (401, 403):
            break
    return records


def import_run(run: Path) -> None:
    """실행 기록에서 받은 사진을 장면 폴더로 옮기고 기록 표에 적는다. API를 부르지 않는다."""
    meta = json.loads((run / "run.json").read_text(encoding="utf-8"))
    with LOG.open(encoding="utf-8", newline="") as f:
        header = next(csv.reader(f))
    date = datetime.strptime(meta["started"][:8], "%Y%m%d").strftime("%Y-%m-%d")
    rows, skipped = [], []
    for r in meta["records"]:
        if "file" not in r:
            continue
        number = FIRST_SCENE_NUMBER + int(r["prompt"][1:]) - 1
        scene = SCENES / f"gen-{number:02d}-{MODEL_CODES[r['model']]}"
        src = ROOT / r["file"]
        if scene.exists():
            skipped.append(scene.name)
            continue
        scene.mkdir(parents=True)
        dst = scene / f"before{src.suffix}"
        dst.write_bytes(src.read_bytes())
        usage = (r.get("response") or {}).get("result", {}).get("usage", {})
        row = {"scene": scene.name, "file": dst.name, "split": "dev", "settings": "edu-1", "prompt": r["prompt"],
               "parent": "", "same_chat": "", "retries": "0", "format": r["image"], "maker": MAKER, "date": date,
               "notes": "", "model": r["model"], "seconds": str(r["seconds"]),
               "tokens": str(usage.get("totalTokens", ""))}
        rows.append([row[h] for h in header])
    with LOG.open("a", encoding="utf-8", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(rows)
    print(f"장면 폴더 {len(rows)}개를 만들고 기록 표에 적었다.", f"이미 있어 건너뜀: {skipped}" if skipped else "")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", nargs="+", default=["imagen-4", "imagen-4-ultra", "gpt-image-2", "gemini-2.5-flash-image"])
    ap.add_argument("--prompts", nargs="+", default=["T01", "T02", "T03", "T04", "T05"])
    ap.add_argument("--sizes", nargs="+", default=["1536x1024", "1024x1024"])
    ap.add_argument("--workers", type=int, default=3, help="동시에 보내는 요청 수")
    ap.add_argument("--import-run", type=Path, help="이 실행 기록의 사진을 장면 폴더로 옮긴다(API를 부르지 않음)")
    args = ap.parse_args()
    if args.import_run:
        return import_run(args.import_run)
    unknown = [m for m in args.models if m not in MODEL_CODES]
    if unknown:
        raise SystemExit(f"MODEL_CODES에 약어가 없는 모델: {unknown}")

    prompts = load_prompts(expand(args.prompts))
    url = load_url()
    key = getpass.getpass("교육 과정 API 키(입력이 화면에 보이지 않는다): ").strip()
    if not key:
        raise SystemExit("키가 비었다.")

    run = OUT / datetime.now().strftime("%Y%m%d-%H%M%S")
    for m in args.models:
        (run / m).mkdir(parents=True, exist_ok=True)
    print(f"{len(args.models)}개 모델 × {len(prompts)}개 지시문 → {run.relative_to(ROOT)}")

    jobs = [(m, pid) for pid in prompts for m in args.models]
    records: list[dict] = []
    with cf.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(one, url, key, m, pid, prompts[pid], args.sizes, run / m) for m, pid in jobs]
        for f in cf.as_completed(futs):
            records += f.result()
    del key

    records.sort(key=lambda r: (r["model"], r["prompt"], r["size"]))
    meta = {"started": run.name, "models": args.models, "prompts": list(prompts), "sizes": args.sizes,
            "records": records}
    (run / "run.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    ok = sum(1 for r in records if "file" in r)
    print(f"끝. 받은 사진 {ok}장. 기록: {(run / 'run.json').relative_to(ROOT)}")
    input("Enter를 누르면 닫힌다.")


if __name__ == "__main__":
    sys.exit(main())
