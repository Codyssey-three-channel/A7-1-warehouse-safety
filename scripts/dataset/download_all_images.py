#!/usr/bin/env python3
"""지금 저장소에 있는 모든 이미지를 한 번에 내려받는다.

이 저장소(`A7-1-warehouse-safety`)에 들어 있는 이미지는 전부 GitHub에 있다.
파일을 하나씩 찾지 않고 이 스크립트 한 번이면 전부 받아 `manifest.json`(해시 목록)과 함께 묶는다.

기본 동작(원격 다운로드):

    python3 scripts/dataset/download_all_images.py

- GitHub `main` 브랜치에서 이미지 전부를 받아 `downloaded_images/`에 저장한다.
- 저장소(zip) 하나만 통째로 받는 게 아니라, 이미지 목록만 골라 사진 바이트만 받는다
  (영상 16편 약 80MB는 건드리지 않는다).
- 이 파일 하나만 다른 폴더로 복사해 실행해도 된다(표준 라이브러리만 쓴다).

자주 쓰는 형태:

    # zip 파일 하나로
    python3 scripts/dataset/download_all_images.py --zip training_images.zip

    # 학습·데모·평가 장면 사진만 (화면 캡처 제외, 38장)
    python3 scripts/dataset/download_all_images.py --scope training

    # 이미 클론한 저장소에서 지금 있는 파일을 복사(오프라인)
    python3 scripts/dataset/download_all_images.py --source local

    # 목록만 본다(아무것도 쓰지 않는다)
    python3 scripts/dataset/download_all_images.py --list

    # 다른 브랜치·저장소에서 받기
    python3 scripts/dataset/download_all_images.py --repo owner/repo --ref main

범위(--scope):
    all      전부 (기본값. 지금은 53장: 데모 장면 14 + 가상 기준 7 + 평가 영상 썸네일 17
             + 용어집 예시 2 + 화면 캡처 13)
    training demo_frames + virtual_refs + eval_videos 썸네일 (38장)
    demo     demo_frames + virtual_refs (21장)
    eval     eval_videos 썸네일만 (17장)
    docs     용어집 예시 + 화면 캡처 (15장)
    --include <경로> 를 몇 번 더 주면 그 아래 이미지도 함께 받는다.

주의:
- 이 스크립트는 *이 저장소에 있는* 이미지만 받는다. 진짜 대규모 학습셋(AI-Hub 510 선별본,
  Roboflow 공개셋, 비공개 저장소 A7-1-models의 팀 사진)은 저장소에 없으므로
  `download_datasets.py` / `get_all_photos.py`를 쓴다(아래 README 6절 참고).
- `--source local --include-local-data`는 Git에 없는 `data/` 아래 사진까지 복사한다.
  AI-Hub 원본은 재배포 금지이므로 남에게 넘기지 않는다.
- GitHub 토큰이 필요하면 환경변수 `GITHUB_TOKEN`(또는 `GH_TOKEN`)으로만 넣는다.
  비공개 저장소는 로그인이 된 `gh` CLI가 있으면 자동으로 쓴다(`--method gh`).
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 새로 만들었다. gh로 zipball을 받는 방식은 get_all_photos.py의 gh_download()를 따랐다.
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Callable, Iterable

DEFAULT_REPO = "Codyssey-three-channel/A7-1-warehouse-safety"
DEFAULT_REF = "main"
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".avif"}
SKIP_DIRS = {".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "node_modules", "dist", ".pytest_cache", ".mypy_cache"}
LOCAL_DATA_DIRS = ("data/raw", "data/processed", "data/synthetic", "data/q40", "data/kaggle", "data/real_eval", "data/live_check", "data/demo_assets")
CATEGORY_PREFIXES: tuple[tuple[str, str], ...] = (
    ("backend/app/demo_frames", "demo_frames"),
    ("backend/app/virtual_refs", "virtual_refs"),
    ("docs/assets/eval_videos", "eval_videos"),
    ("docs/assets/screens", "screens"),
    ("docs/assets", "glossary"),
    ("data/", "local_data"),
)
SCOPES: dict[str, set[str] | None] = {
    "all": None,  # None = 분류 전부
    "training": {"demo_frames", "virtual_refs", "eval_videos"},
    "demo": {"demo_frames", "virtual_refs"},
    "eval": {"eval_videos"},
    "docs": {"glossary", "screens"},
}
REPO_RE = re.compile(r"^[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+$")


@dataclass
class ImageEntry:
    """받을 이미지 한 장. 원본 경로(저장소 기준)와 읽는 법만 들고 있다."""

    rel_path: str  # 저장소 기준 POSIX 경로 (예: backend/app/demo_frames/bay_normal.jpg)
    category: str
    opener: Callable[[], BinaryIO] = field(repr=False)
    size: int | None = None  # 아는 경우만 (목록 표시·빠른 건너뜀용)


def category_for(rel_path: str) -> str:
    for prefix, name in CATEGORY_PREFIXES:
        base = prefix.rstrip("/")
        if rel_path == base or rel_path.startswith(base + "/"):
            return name
    return "other"


def is_image(rel_path: str) -> bool:
    name = rel_path.rsplit("/", 1)[-1]
    if name.startswith("._") or name.startswith("."):
        return False
    return PurePosixPath(rel_path).suffix.lower() in IMAGE_EXTS


def safe_rel_path(rel_path: str) -> PurePosixPath:
    """zip·원격 목록의 경로가 바깥으로 새지 않는지 본다."""
    path = PurePosixPath(rel_path)
    if path.is_absolute() or any(part in ("..", "") or "\\" in part or ":" in part for part in path.parts):
        raise ValueError(f"이상한 경로가 들어 있다: {rel_path}")
    return path


def selected_categories(scopes: Iterable[str], include_local_data: bool) -> tuple[set[str] | None, bool]:
    """(분류 집합 또는 None=all, local_data 포함 여부)를 돌려준다.

    local_data(data/ 아래 Git에 없는 사진)는 all이어도 기본으로 넣지 않고
    --include-local-data를 줄 때만 넣는다(용량이 크고 AI-Hub 원본이 섞일 수 있다).
    """
    picked: set[str] = set()
    for scope in scopes:
        cats = SCOPES[scope]
        if cats is None:
            return None, include_local_data
        picked |= cats
    return picked, include_local_data


def _included_by_prefix(rel_path: str, includes: Iterable[str]) -> bool:
    return any(rel_path == p or rel_path.startswith(p.rstrip("/") + "/") for p in includes)


def entry_allowed(entry: ImageEntry, categories: set[str] | None, includes: list[str], allow_local_data: bool = False) -> bool:
    if entry.category == "local_data":
        return allow_local_data or _included_by_prefix(entry.rel_path, includes)
    if categories is None or entry.category in categories:
        return True
    return _included_by_prefix(entry.rel_path, includes)


def filter_entries(
    entries: list[ImageEntry], categories: set[str] | None, includes: list[str], allow_local_data: bool = False
) -> list[ImageEntry]:
    return sorted((e for e in entries if entry_allowed(e, categories, includes, allow_local_data)), key=lambda e: e.rel_path)


def sha256_stream(src: BinaryIO, dst: BinaryIO | None = None) -> tuple[str, int]:
    h = hashlib.sha256()
    total = 0
    while True:
        chunk = src.read(1024 * 1024)
        if not chunk:
            break
        h.update(chunk)
        total += len(chunk)
        if dst is not None:
            dst.write(chunk)
    return h.hexdigest(), total


def sha256_file(path: Path) -> str:
    with path.open("rb") as f:
        digest, _ = sha256_stream(f)
    return digest


def human_bytes(n: int) -> str:
    value = float(n)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{value:.1f}{unit}" if unit != "B" else f"{n}B"
        value /= 1024
    return f"{n}B"


def print_listing(entries: list[ImageEntry]) -> None:
    counts = Counter(e.category for e in entries)
    sizes: dict[str, int] = defaultdict(int)
    known = True
    for e in entries:
        if e.size is None:
            known = False
        else:
            sizes[e.category] += e.size
    total = sum(e.size or 0 for e in entries)
    print(f"이미지 {len(entries)}장" + (f" · {human_bytes(total)} ({total:,} bytes)" if known else " · 용량 미상"))
    for name in sorted(counts):
        extra = f" · {human_bytes(sizes[name])}" if known else ""
        print(f"  {name:<14} {counts[name]:>4}장{extra}")
    for e in entries:
        print(f"  {e.rel_path}")


# ---------------------------------------------------------------- 로컬 수집

def default_root() -> Path:
    here = Path(__file__).resolve()
    candidates = [here.parents[2]] if len(here.parents) > 2 else []
    candidates.append(Path.cwd())
    for cand in candidates:
        if (cand / "backend").is_dir() or (cand / ".git").exists():
            return cand
    return candidates[0]


def _local_entry(root: Path, path: Path, rel: str) -> ImageEntry:
    def opener(p: Path = path) -> BinaryIO:
        return p.open("rb")

    try:
        size = path.stat().st_size
    except OSError:
        size = None
    return ImageEntry(rel_path=rel, category=category_for(rel), opener=opener, size=size)


def _walk_images(base: Path, rel_root: Path, exclude: Path | None, skip_data: bool = False) -> list[ImageEntry]:
    out: list[ImageEntry] = []
    if not base.is_dir():
        return out
    for dirpath, dirnames, filenames in os.walk(base):
        current = Path(dirpath)
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        if skip_data and current == rel_root and "data" in dirnames:
            dirnames.remove("data")  # data/는 --include-local-data일 때만 따로 넣는다
        if exclude is not None and current.resolve() == exclude:
            dirnames[:] = []
            continue
        if exclude is not None and current.resolve() == exclude.parent and exclude.name in dirnames:
            # 출력 폴더가 이 폴더 바로 아래일 때 내려가지 않는다(방금 받은 복사본 재수집 방지).
            dirnames.remove(exclude.name)
        for name in filenames:
            path = current / name
            if exclude is not None and path.resolve() == exclude:
                continue
            rel = path.relative_to(rel_root).as_posix() if path.is_relative_to(rel_root) else str(path)
            if is_image(rel):
                out.append(_local_entry(rel_root, path, rel))
    return out


def collect_local(root: Path, tracked_only: bool, include_local_data: bool, exclude: Path | None) -> list[ImageEntry]:
    entries: dict[str, ImageEntry] = {}
    found_by_git = False
    if (root / ".git").exists():
        cmd = ["git", "-C", str(root), "ls-files", "-c", "--exclude-standard"]
        if not tracked_only:
            cmd.insert(4, "-o")
        proc = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
        if proc.returncode == 0:
            found_by_git = True
            for line in proc.stdout.splitlines():
                rel = line.strip()
                if not rel or not is_image(rel) or rel == "data" or rel.startswith("data/"):
                    continue  # data/는 --include-local-data일 때만 따로 넣는다
                path = root.joinpath(*PurePosixPath(rel).parts)
                if exclude is not None and path.resolve() == exclude:
                    continue
                if exclude is not None and path.resolve().is_relative_to(exclude):
                    continue
                if path.is_file():
                    entries[rel] = _local_entry(root, path, rel)
    if not found_by_git:
        for entry in _walk_images(root, root, exclude, skip_data=True):
            entries[entry.rel_path] = entry
    if include_local_data:
        warned = False
        for sub in LOCAL_DATA_DIRS:
            base = root / sub
            if base.is_dir():
                if not warned:
                    print("[경고] --include-local-data: data/ 아래 사진까지 복사한다. AI-Hub 원본은 재배포 금지이다.")
                    warned = True
                for entry in _walk_images(base, root, exclude):
                    entry.category = "local_data"
                    entries[entry.rel_path] = entry
    return sorted(entries.values(), key=lambda e: e.rel_path)


# ---------------------------------------------------------------- 원격 수집

def detect_repo(root: Path) -> str:
    proc = subprocess.run(["git", "-C", str(root), "remote", "get-url", "origin"], capture_output=True, encoding="utf-8", errors="replace")
    if proc.returncode == 0:
        url = proc.stdout.strip()
        m = re.search(r"github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?$", url)
        if m:
            return f"{m.group(1)}/{m.group(2)}"
    return DEFAULT_REPO


def github_token() -> str:
    return os.environ.get("GITHUB_TOKEN", "").strip() or os.environ.get("GH_TOKEN", "").strip()


def _http_get(url: str, timeout: int, accept: str | None = None, token: str = "") -> BinaryIO:
    headers = {"User-Agent": "A7-1-download-all-images", "Accept": accept or "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 (GitHub 고정 호스트)


def collect_remote_api(repo: str, ref: str, timeout: int) -> list[ImageEntry]:
    token = github_token()
    tree_url = f"https://api.github.com/repos/{repo}/git/trees/{urllib.parse.quote(ref, safe='')}" "?recursive=1"
    with _http_get(tree_url, timeout, token=token) as resp:
        tree = json.load(resp)
    if tree.get("truncated"):
        print("[경고] GitHub 트리 응답이 잘렸다. 일부 이미지가 빠질 수 있다.")
    entries: list[ImageEntry] = []
    for node in tree.get("tree", []):
        if node.get("type") != "blob":
            continue
        rel = node.get("path", "")
        if not rel or not is_image(rel):
            continue
        safe_rel_path(rel)
        raw_url = f"https://raw.githubusercontent.com/{repo}/{urllib.parse.quote(ref, safe='/')}/{urllib.parse.quote(rel, safe='/')}"

        def opener(url: str = raw_url, tok: str = token, to: int = timeout) -> BinaryIO:
            return _http_get(url, to, accept="application/octet-stream", token=tok)

        entries.append(ImageEntry(rel_path=rel, category=category_for(rel), opener=opener, size=node.get("size")))
    if not entries:
        raise RuntimeError(f"{repo}@{ref} 트리에서 이미지를 찾지 못했다")
    return entries


def _entries_from_zip(zip_path: Path) -> list[ImageEntry]:
    with zipfile.ZipFile(zip_path) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        names = [i.filename for i in infos]
    # GitHub zipball은 맨 바깥에 폴더 하나(<repo>-<branch>/)가 있다. 전부가 같은 첫 폴더일 때만 벗긴다.
    strip = ""
    if names:
        firsts = {n.split("/", 1)[0] for n in names if "/" in n}
        if len(firsts) == 1 and all("/" in n for n in names):
            strip = firsts.pop() + "/"
    entries: list[ImageEntry] = []
    for info in infos:
        arc = info.filename[len(strip):] if strip else info.filename
        if not arc or not is_image(arc):
            continue
        safe_rel_path(arc)
        target_name = info.filename

        def opener(p: str = str(zip_path), n: str = target_name) -> BinaryIO:
            zf = zipfile.ZipFile(p)
            # ZipFile을 연 채로 돌려줘야 읽을 수 있다. _ZipStream이 읽는 쪽에서 닫아준다.
            return _ZipStream(zf, n)

        entries.append(ImageEntry(rel_path=arc, category=category_for(arc), opener=opener, size=info.file_size))
    if not entries:
        raise RuntimeError(f"{zip_path.name}에서 이미지를 찾지 못했다")
    return entries


class _ZipStream:
    """연 ZipFile을 함께 닫는 스트림 래퍼."""

    def __init__(self, zf: zipfile.ZipFile, name: str) -> None:
        self._zf = zf
        self._stream = zf.open(name)

    def read(self, size: int = -1) -> bytes:
        return self._stream.read(size)

    def close(self) -> None:
        self._stream.close()
        self._zf.close()

    def __enter__(self) -> "_ZipStream":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _download_to_temp(url: str, timeout: int, token: str = "") -> Path:
    tmp = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
    tmp_path = Path(tmp.name)
    try:
        with _http_get(url, timeout, accept="application/octet-stream", token=token) as resp, tmp as out:
            shutil.copyfileobj(resp, out, length=1024 * 1024)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    if not zipfile.is_zipfile(tmp_path):
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(f"zip이 아니다: {url}")
    return tmp_path


def collect_remote_archive(repo: str, ref: str, timeout: int) -> tuple[list[ImageEntry], Callable[[], None]]:
    url = f"https://github.com/{repo}/archive/{urllib.parse.quote(ref, safe='/')}.zip"
    zip_path = _download_to_temp(url, timeout, token=github_token())

    def cleanup() -> None:
        zip_path.unlink(missing_ok=True)

    try:
        return _entries_from_zip(zip_path), cleanup
    except BaseException:
        cleanup()
        raise


def collect_remote_gh(repo: str, ref: str, timeout: int) -> tuple[list[ImageEntry], Callable[[], None]]:
    if not shutil.which("gh"):
        raise RuntimeError("gh CLI가 없다")
    tmp = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
    zip_path = Path(tmp.name)
    tmp.close()
    try:
        with zip_path.open("wb") as out:
            # Accept 헤더를 붙이면 구형 gh가 415를 돌려준다. zipball은 헤더 없이도 zip을 돌려준다.
            proc = subprocess.run(
                ["gh", "api", f"repos/{repo}/zipball/{ref}"],
                stdout=out, stderr=subprocess.PIPE, encoding="utf-8", errors="replace", timeout=timeout * 10,
            )
        if proc.returncode != 0 or not zipfile.is_zipfile(zip_path):
            raise RuntimeError(f"gh zipball 실패(코드 {proc.returncode}): {(proc.stderr or '').strip()[:200]}")
        entries = _entries_from_zip(zip_path)
    except BaseException:
        zip_path.unlink(missing_ok=True)
        raise

    def cleanup() -> None:
        zip_path.unlink(missing_ok=True)

    return entries, cleanup


def remote_method_order(method: str) -> list[str]:
    """auto면 api(가벼움) → gh(로그인됨) → archive(공개 zip) 순. 하나만 고르면 그 방식만 쓴다."""
    return ["api", "gh", "archive"] if method == "auto" else [method]


def collect_remote(repo: str, ref: str, method: str, timeout: int) -> tuple[list[ImageEntry], Callable[[], None], str]:
    """auto면 api(가벼움) → gh(로그인됨) → archive(공개 zip) 순으로 시도한다."""
    order = remote_method_order(method)
    errors: list[str] = []
    for name in order:
        try:
            if name == "api":
                return collect_remote_api(repo, ref, timeout), (lambda: None), "api"
            if name == "gh":
                entries, cleanup = collect_remote_gh(repo, ref, timeout)
                return entries, cleanup, "gh"
            entries, cleanup = collect_remote_archive(repo, ref, timeout)
            return entries, cleanup, "archive"
        except Exception as exc:
            if len(order) == 1:
                raise  # 단일 방식이면 호출한 쪽(main)이 경고하고 다음 방식을 고른다
            errors.append(f"{name}: {exc}")
            print(f"[경고] {name} 방식으로 받지 못했다: {exc}", file=sys.stderr)
    raise RuntimeError("원격에서 받지 못했다 (" + "; ".join(errors) + "). gh 로그인 또는 GITHUB_TOKEN을 확인한다")


# ---------------------------------------------------------------- 쓰기

def _previous_hashes(output: Path | None) -> dict[str, str]:
    if output is None:
        return {}
    manifest = output / "manifest.json"
    if not manifest.is_file():
        return {}
    try:
        rows = json.loads(manifest.read_text(encoding="utf-8")).get("files", [])
        return {str(r["path"]): str(r["sha256"]) for r in rows}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def write_entries(
    entries: list[ImageEntry],
    *,
    output: Path | None,
    zip_path: Path | None,
    force: bool,
    source_meta: dict,
    scopes: list[str],
    quiet: bool = False,
) -> dict:
    prev_hashes = _previous_hashes(output)
    files_meta: list[dict] = []
    groups: dict[str, dict[str, int]] = defaultdict(lambda: {"count": 0, "bytes": 0})
    downloaded = skipped = 0
    zip_out: zipfile.ZipFile | None = None
    if zip_path is not None:
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        zip_out = zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED)
    try:
        for entry in entries:
            rel = safe_rel_path(entry.rel_path).as_posix()
            dest = output.joinpath(*PurePosixPath(rel).parts) if output is not None else None

            # 빠른 경로: 지난 manifest의 해시와 지금 파일이 같으면 다시 받지 않는다(폴더 복사 전용).
            # zip을 함께 만들 때는 zip에 내용을 넣어야 하므로 이 길을 타지 않는다.
            if (
                dest is not None
                and zip_out is None
                and not force
                and entry.size is not None
                and dest.is_file()
                and dest.stat().st_size == entry.size
            ):
                old_hash = prev_hashes.get(rel)
                if old_hash and sha256_file(dest) == old_hash:
                    files_meta.append({"path": rel, "category": entry.category, "size_bytes": entry.size, "sha256": old_hash})
                    groups[entry.category]["count"] += 1
                    groups[entry.category]["bytes"] += entry.size
                    skipped += 1
                    continue

            # 본경로: 스트림 1회로 해시·파일·zip을 동시에 처리한다.
            part: Path | None = None
            if dest is not None:
                dest.parent.mkdir(parents=True, exist_ok=True)
                part = dest.with_name(dest.name + ".part")
            h = hashlib.sha256()
            total = 0
            try:
                with entry.opener() as src:
                    part_file = part.open("wb") if part is not None else None
                    zip_file = zip_out.open(rel, mode="w", force_zip64=True) if zip_out is not None else None
                    try:
                        while True:
                            chunk = src.read(1024 * 1024)
                            if not chunk:
                                break
                            h.update(chunk)
                            total += len(chunk)
                            if part_file is not None:
                                part_file.write(chunk)
                            if zip_file is not None:
                                zip_file.write(chunk)
                    finally:
                        if part_file is not None:
                            part_file.close()
                        if zip_file is not None:
                            zip_file.close()
            except BaseException:
                if part is not None:
                    part.unlink(missing_ok=True)
                raise
            digest = h.hexdigest()
            if dest is not None and part is not None:
                if dest.is_file() and not force and sha256_file(dest) == digest:
                    part.unlink(missing_ok=True)
                    skipped += 1
                else:
                    part.replace(dest)
                    downloaded += 1
            elif zip_out is not None:
                downloaded += 1
            files_meta.append({"path": rel, "category": entry.category, "size_bytes": total, "sha256": digest})
            groups[entry.category]["count"] += 1
            groups[entry.category]["bytes"] += total
            if not quiet:
                print(f"  [{entry.category}] {rel} ({human_bytes(total)})")
    finally:
        if zip_out is not None:
            zip_out.close()
    manifest = {
        "schema_version": "1.0",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source": source_meta,
        "scopes": scopes,
        "image_count": len(files_meta),
        "total_bytes": sum(f["size_bytes"] for f in files_meta),
        "groups": dict(sorted(groups.items())),
        "files": files_meta,
        "downloaded": downloaded,
        "skipped_unchanged": skipped,
    }
    manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    if output is not None:
        output.mkdir(parents=True, exist_ok=True)
        (output / "manifest.json").write_text(manifest_text, encoding="utf-8")
    if zip_path is not None:
        with zipfile.ZipFile(zip_path, "a", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", manifest_text)
    return manifest


# ---------------------------------------------------------------- 본문

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=("remote", "local"), default="remote", help="remote=GitHub에서 받기(기본), local=이미 클론한 저장소에서 복사")
    ap.add_argument("--local", action="store_true", help="--source local과 같다")
    ap.add_argument("--root", type=Path, default=None, help="local일 때 저장소 폴더 (기본: 스크립트 위치에서 자동)")
    ap.add_argument("--repo", default=None, help=f"GitHub 저장소 owner/repo (기본: 원격 저장소에서 자동, 없으면 {DEFAULT_REPO})")
    ap.add_argument("--ref", "--branch", dest="ref", default=DEFAULT_REF, help=f"브랜치·태그·커밋 (기본: {DEFAULT_REF})")
    ap.add_argument("--method", choices=("auto", "api", "gh", "archive"), default="auto", help="원격 방식 (기본 auto: api→gh→archive)")
    ap.add_argument("--scope", action="append", default=[], help="all|training|demo|eval|docs (쉼표로 여러 개 가능, 반복 가능, 기본 all)")
    ap.add_argument("--include", action="append", default=[], help="이 경로 아래 이미지도 추가로 받는다 (반복 가능)")
    ap.add_argument("--include-local-data", action="store_true", help="local일 때 Git에 없는 data/ 아래 사진까지 복사")
    ap.add_argument("--tracked-only", action="store_true", help="local일 때 Git에 올라간 파일만 (새로 찍은 미추적 사진 제외)")
    ap.add_argument("--output", type=Path, default=Path("downloaded_images"), help="받을 폴더 (기본: downloaded_images)")
    ap.add_argument("--zip", type=Path, default=None, help="폴더 복사 대신(또는 함께) 이 zip 파일 하나로도 만든다")
    ap.add_argument("--no-output", action="store_true", help="폴더에는 쓰지 않고 --zip만 만든다")
    ap.add_argument("--force", action="store_true", help="같은 파일이 있어도 다시 받고, 기존 zip을 덮어쓴다")
    ap.add_argument("--list", action="store_true", help="목록만 출력하고 아무것도 쓰지 않는다")
    ap.add_argument("--timeout", type=int, default=120, help="통신 제한 시간(초, 기본 120)")
    ap.add_argument("--quiet", action="store_true", help="파일별 출력을 줄인다")
    return ap


def parse_scopes(values: list[str]) -> list[str]:
    out: list[str] = []
    for value in values:
        for name in value.split(","):
            name = name.strip()
            if not name:
                continue
            if name not in SCOPES:
                raise SystemExit(f"알 수 없는 --scope: {name!r} (가능: {', '.join(SCOPES)})")
            if name not in out:
                out.append(name)
    return out or ["all"]


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.local:
        args.source = "local"
    scopes = parse_scopes(args.scope)
    includes = [p.strip().strip("/") for p in args.include if p.strip()]
    categories, allow_local_data = selected_categories(scopes, args.include_local_data and args.source == "local")

    if args.zip is not None and args.zip.exists() and not args.force and not args.list:
        print(f"[ERROR] zip이 이미 있다: {args.zip} (--force를 주면 덮어쓴다)", file=sys.stderr)
        return 2
    if args.no_output and args.zip is None and not args.list:
        print("[ERROR] --no-output을 쓰려면 --zip도 지정한다.", file=sys.stderr)
        return 2

    root = (args.root or default_root()).resolve()
    output = None if args.no_output else args.output
    source_meta: dict = {"mode": args.source}
    manifest: dict | None = None

    if args.source == "local":
        attempts: list[str] = ["local"]
    else:
        repo = args.repo or detect_repo(root)
        if not REPO_RE.fullmatch(repo):
            print(f"[ERROR] --repo 형식이 올바르지 않다: {repo!r} (예: owner/repo)", file=sys.stderr)
            return 2
        if not root.is_dir():
            root = Path.cwd()
        source_meta.update({"repo": repo, "ref": args.ref})
        attempts = remote_method_order(args.method)

    # 원격은 방식을 바꿔 가며 다시 시도한다. api 목록은 받았는데 사진 본문(raw) 호스트가
    # 막혀 있을 수 있어서, 실패가 목록이 아니라 쓰기 중에 나도 다음 방식으로 넘어간다.
    # 이미 받은 파일은 해시가 같으면 건너뛰므로 다시 해도 이어서 받는다.
    for index, attempt in enumerate(attempts):
        cleanup: Callable[[], None] = lambda: None
        try:
            if attempt == "local":
                if not root.is_dir():
                    print(f"[ERROR] 저장소 폴더가 없다: {root}", file=sys.stderr)
                    return 2
                exclude = None if (args.no_output or args.list) else (Path.cwd() / args.output).resolve()
                source_meta.update({"root": str(root), "tracked_only": args.tracked_only, "include_local_data": args.include_local_data})
                print(f"[1/2] 로컬 저장소에서 찾는다: {root}")
                all_entries = collect_local(root, args.tracked_only, args.include_local_data, exclude)
            else:
                print(f"[1/2] 원격 목록을 확인한다: {repo}@{args.ref} (방식 {attempt})")
                all_entries, cleanup, used_method = collect_remote(repo, args.ref, attempt, args.timeout)
                source_meta["method"] = used_method
            entries = filter_entries(all_entries, categories, includes, allow_local_data)
        except (RuntimeError, ValueError, OSError, urllib.error.URLError) as exc:
            cleanup()
            if index + 1 < len(attempts):
                print(f"[경고] {attempt} 방식으로 받지 못했다: {exc} — 다음 방식으로 다시 시도한다.", file=sys.stderr)
                continue
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2

        try:
            if not entries:
                cleanup()
                print("[ERROR] 조건에 맞는 이미지가 없다. --scope를 넓히거나 --list로 전체 목록을 본다.", file=sys.stderr)
                return 2
            if args.list:
                print_listing(entries)
                cleanup()
                return 0
            print(f"[2/2] 받는다: 이미지 {len(entries)}장" + (f" → {output}/" if output else "") + (f" + {args.zip}" if args.zip else ""))
            manifest = write_entries(entries, output=output, zip_path=args.zip, force=args.force, source_meta=source_meta, scopes=scopes, quiet=args.quiet)
            cleanup()
            break
        except (OSError, ValueError, urllib.error.URLError, zipfile.BadZipFile) as exc:
            cleanup()
            if index + 1 < len(attempts):
                print(f"[경고] {attempt} 방식으로 받던 중 실패했다: {exc} — 다음 방식으로 다시 시도한다.", file=sys.stderr)
                continue
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2

    if manifest is None:  # pragma: no cover - 위 루프가 항상 return하거나 manifest를 채운다
        print("[ERROR] 받지 못했다.", file=sys.stderr)
        return 2
    print(f"끝났다. 이미지 {manifest['image_count']}장 · {human_bytes(manifest['total_bytes'])}"
          f" (새로 받음 {manifest['downloaded']} · 같은 파일 건너뜀 {manifest['skipped_unchanged']})")
    for name, info in manifest["groups"].items():
        print(f"  {name:<14} {info['count']:>4}장 · {human_bytes(info['bytes'])}")
    if output is not None:
        print(f"목록: {output / 'manifest.json'}")
    if args.zip is not None:
        print(f"zip: {args.zip} (안의 manifest.json에 해시 목록이 있다)")
    return 0

if __name__ == "__main__":
    if sys.version_info < (3, 11):
        sys.exit("파이썬 3.11 이상이 필요하다")
    sys.exit(main())
