"""AI-Hub 510: download only label bundles and index situations locally."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop scripts/dataset/aihub_labels.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
import csv
import argparse
import getpass
import json
import re
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import urllib.error
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "data/raw/aihub510_index"
TARGET = "UC-20 UC-18 UC-19 UA-02 UA-04".split()


def open_bundle(ids, key=None):
    if key is None and not sys.stdin.isatty():
        raise ValueError("대화형 터미널 필요")
    if key is None:
        key = getpass.getpass("AI-Hub API 키 입력 (화면에 표시되지 않음) > ").strip()
    if not key or not key.isascii() or not key.isprintable():
        raise ValueError("키 형식 오류")
    url = "https://api.aihub.or.kr/down/0.6/510.do?fileSn=" + ",".join(map(str, ids))
    request = urllib.request.Request(url, headers={"apikey": key})
    # Never forward the key to a redirect destination.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    try:
        response = opener.open(request, timeout=180)
    except urllib.error.HTTPError as exc:
        location = exc.headers.get("Location", "")
        if exc.code != 302 or not location.startswith("https://stream.aihub.or.kr/"):
            raise
        exc.close()
        response = opener.open(location, timeout=180)
    return response


def download(ids, dest, key=None):
    with open_bundle(ids, key) as response, tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        if response.status != 200:
            raise ValueError("인증 또는 응답 오류")
        path = Path(tmp) / "labels.tar"
        with path.open("wb") as out:
            while chunk := response.read(1024 * 1024):
                if out.tell() + len(chunk) > 1200 * 1024**2:
                    raise ValueError("라벨 예상 용량 초과")
                out.write(chunk)
                print(f"\r수신 {out.tell() // 1024**2} MiB", end="", flush=True)
        print()
        with tarfile.open(path, "r:") as tar:
            if not any(re.search(r"[TV]L_\d\d_.*\.zip", m.name) for m in tar if m.isfile()):
                raise ValueError("라벨 없음")
        path.replace(dest)


def scan(path, folder):
    folder.mkdir()
    totals = Counter()
    with tarfile.open(path, "r:") as tar:
        groups = {}
        for member in tar:
            if not member.isfile():
                continue
            match = re.fullmatch(r"([TV])L_(\d\d)_.*\.zip(?:\.part(\d+))?", Path(member.name).name, re.I)
            if match:
                split, number, part = match.groups()
                groups.setdefault((split.upper(), int(number)), []).append((int(part or 0), member))
        if not groups:
            raise ValueError("라벨 없음")
        with (folder / "summary.csv").open("w", encoding="utf-8-sig", newline="") as out:
            summary = csv.writer(out)
            summary.writerow(["라벨", "원본", "원본 filekey", "전체 JSON", *TARGET, "미분류"])
            for (split, n), parts in sorted(groups.items()):
                label = f"{split}L_{n:02}"
                source = f"{split}S_{n:02}"
                filekey = (62636 if split == "T" else 62669) + n
                counts = Counter()
                print(label, "분석 중...", flush=True)
                with tempfile.TemporaryFile(dir=folder) as buf, (folder / (label + ".csv")).open(
                    "w", encoding="utf-8-sig", newline=""
                ) as index:
                    for _, member in sorted(parts, key=lambda p: p[0]):
                        shutil.copyfileobj(tar.extractfile(member), buf)
                    writer = csv.writer(index)
                    writer.writerow(["상황", "라벨 경로", "원본 filekey"])
                    with zipfile.ZipFile(buf, metadata_encoding="cp949") as archive, zipfile.ZipFile(
                        folder / (label + ".zip"), "x", zipfile.ZIP_DEFLATED
                    ) as selected:
                        for item in archive.infolist():
                            if not item.filename.lower().endswith(".json"):
                                continue
                            code = "미분류"
                            try:
                                if item.file_size <= 16 * 1024**2:
                                    raw = json.loads(archive.read(item))["Raw data Info."]
                                    value = str(raw["situation_ID"]).strip().upper()
                                    if re.fullmatch(r"[A-Z]{2}-\d+", value):
                                        code = value
                            except (KeyError, TypeError, ValueError, UnicodeError):
                                pass
                            counts[code] += 1
                            if code not in TARGET:
                                continue
                            selected.writestr(f"{code}/{counts[code]:07}.json", archive.read(item))
                            writer.writerow([code, "./" + item.filename, filekey])
                totals.update(counts)
                summary.writerow([label, source, filekey, counts.total(), *[counts[c] for c in TARGET], counts["미분류"]])
    print("전체 JSON", totals.total(), "미분류", totals["미분류"])
    if not totals.total() or totals["미분류"]:
        print("주의: 누락 또는 미분류 라벨이 있습니다. 원본 다운로드 전 형식을 확인하세요.")
    print(folder / "summary.csv")
    return totals


def main():
    global ROOT
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=ROOT, help='라벨 다운로드 및 report 저장 폴더')
    args = parser.parse_args()
    ROOT = args.root.resolve()
    ROOT.mkdir(parents=True, exist_ok=True)
    print("AI-Hub 510 라벨 전용 | 원본 이미지 제외")
    choice = input("1 화재만(약 89MB) / 2 전체 라벨(약 670MB) / Enter 종료 > ").strip()
    if choice not in ("1", "2"):
        return
    run(choice)


def run(choice, key=None):
    ROOT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        path = Path(tmp) / "labels.tar"
        download([62658, 62669] if choice == "1" else range(62648, 62670), path, key)
        scan(path, Path(tempfile.mkdtemp(prefix="selected_", dir=ROOT)) / "report")


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as err:
        sys.exit(f"HTTP {err.code} — API 키, 이용 승인, 국내망 및 서버 상태를 확인하세요.")
    except (KeyboardInterrupt, EOFError):
        sys.exit("취소했습니다.")
    except Exception as err:
        sys.exit(f"처리 중단 ({type(err).__name__}). 네트워크, 디스크 공간, 라벨 압축 형식을 확인하세요.")
