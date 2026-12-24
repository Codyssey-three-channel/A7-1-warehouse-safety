"""Keep only 510 images that match the selected label IDs."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop scripts/dataset/aihub_selected.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
import csv
import argparse
import getpass
import http.client
import json
import re
import shutil
import sys
import tarfile
import tempfile
import time
import urllib.error
import zipfile
from pathlib import Path

from aihub_labels import ROOT, TARGET, open_bundle


def fetch(report, row, key):
    label, source, number = row[:3]
    if not re.fullmatch(r"[TV]L_(0[1-9]|1[01])", label):
        raise ValueError("label")
    n = int(label[-2:])
    if source != label.replace("L", "S") or int(number) != (62636 if label.startswith("T") else 62669) + n:
        raise ValueError("filekey")
    output = report / (source + ".zip")
    wanted = {}
    with zipfile.ZipFile(report / (label + ".zip")) as labels:
        for item in labels.infolist():
            doc = json.loads(labels.read(item))
            code = doc["Raw data Info."]["situation_ID"]
            name = doc["Source data Info."]["source_data_ID"]
            if code not in TARGET or not re.fullmatch(r"[a-zA-Z0-9_-]+", name) or name in wanted:
                raise ValueError("unexpected label or duplicate ID")
            wanted[name] = code
    if not wanted:
        return
    if output.exists():
        with zipfile.ZipFile(output) as existing:
            actual = {Path(p).stem: Path(p).parent.as_posix() for p in existing.namelist()}
            if actual != wanted or len(existing.infolist()) != len(wanted):
                raise ValueError("incomplete local ZIP")
        return
    print(source, number, len(wanted), flush=True)
    with tempfile.TemporaryDirectory(dir=report) as tmp:
        path = Path(tmp) / "source.zip"
        parts = {}
        with open_bundle([int(number)], key) as response, tarfile.open(fileobj=response, mode="r|", bufsize=1048576) as tar:
            for item in tar:
                if not item.isfile():
                    continue
                match = re.fullmatch(source + r"_.*\.zip(?:\.part(\d+))?", Path(item.name).name, re.I)
                if not match:
                    raise ValueError("unexpected archive")
                part = int(match.group(1) or 0)
                if part in parts or shutil.disk_usage(tmp).free < item.size + 8 * 1024**3:
                    raise OSError("duplicate or insufficient space")
                parts[part] = Path(tmp) / str(part)
                with parts[part].open("xb") as f:
                    shutil.copyfileobj(tar.extractfile(item), f, 1048576)
                print(source, "part", part, flush=True)
        # Append in numeric order, releasing each temporary fragment immediately.
        if not parts:
            raise ValueError("empty response")
        parts.pop(min(parts)).rename(path)
        with path.open("ab") as merged:
            for part in sorted(parts):
                with parts[part].open("rb") as f:
                    shutil.copyfileobj(f, merged, 1048576)
                parts[part].unlink()
        result = Path(tmp) / "selected.zip"
        with zipfile.ZipFile(path, metadata_encoding="cp949") as src, zipfile.ZipFile(result, "x") as dst:
            for item in src.infolist():
                file = Path(item.filename)
                if file.suffix.lower() not in (".jpg", ".jpeg", ".png") or file.stem not in wanted:
                    continue
                if shutil.disk_usage(tmp).free < item.file_size + 4 * 1024**3:
                    raise OSError("space")
                code = wanted.pop(file.stem)
                dst.writestr(code + "/" + file.name, src.read(item))
        if wanted:
            raise ValueError("missing image IDs")
        result.rename(output)
        print(source, "OK", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    parser.add_argument("--only", choices=["TS_11", "TS_02", "VS_11", "VS_02"])
    args = parser.parse_args()
    key = (getpass.getpass("AI-Hub API key: ") if sys.stdin.isatty() else sys.stdin.readline()).strip()
    report = args.report
    with (report / "summary.csv").open(encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))[1:]
    bundles = {row[1] for row in rows}
    full = {f"{prefix}_{i:02}" for prefix in ("VS", "TS") for i in range(1, 12)}
    if (bundles not in (full, {"VS_11", "TS_11"}) or len(rows) != len(bundles)
            or any(int(row[-1]) for row in rows) or (args.only and args.only not in bundles)):
        raise ValueError("incomplete label index")
    for row in sorted(rows, key=lambda r: (r[0][0] == "T", r[0][-2:] != "11")):
        if args.only and row[1] != args.only:
            continue
        for attempt in range(3):
            try:
                fetch(report, row, key)
                break
            except urllib.error.HTTPError:
                raise
            except (http.client.IncompleteRead, ConnectionError, TimeoutError, tarfile.ReadError):
                if attempt == 2:
                    raise
                print(row[1], "retry", attempt + 1, flush=True)
                time.sleep(15 * (attempt + 1))
    print("DONE", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(type(exc).__name__)
