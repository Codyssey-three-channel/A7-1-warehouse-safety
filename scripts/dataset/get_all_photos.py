#!/usr/bin/env python3
"""학습에 썼거나 쓰려고 모은 사진을 외장 SSD에 모두 받는다. 학습에 쓰기로 한 것은 자료 하나로 합친다.

  team_photos/       팀이 모은 사진(말통, 소화기, 나무상자, 손수레)
  extra_photos/      받아만 두는 사진. 학습 목록에는 넣지 않는다 (0802222의 합성 1,500장, Roboflow 공개 자료 6개,
                     SORDI Scene04 48,501장, --add로 더한 것)
  filtered_dataset/  AI-Hub 창고 사진

  python scripts/dataset/get_all_photos.py --disk /Volumes/A7 --selection <학습 재현 자료.zip>

멈추면 같은 명령을 다시 실행한다. 다 받은 것은 건너뛴다. 끝나면 <디스크>/all_photos/dataset.yaml 하나로 학습한다.
다른 컴퓨터에 꽂았을 때도 같은 명령을 한 번 실행한다. 사진을 확인하고 바뀐 경로를 고친다.

--add 이름=어디  다른 사진도 extra_photos/에 담는다. 폴더, zip, kaggle:계정/자료 가운데 하나. 여러 번 적을 수 있다
               예: --add my-photos=~/Pictures/warehouse
--skip-aihub   AI-Hub 사진은 받지 않는다
--skip-scene04 SORDI Scene04(9.6GB)는 받지 않는다
--skip-roboflow Roboflow 자료는 받지 않는다
--old          전에 쓰던 filtered_dataset이 있으면 AI-Hub에서 다시 받지 않고 옮긴다
--refresh      팀 사진을 새로 받는다 (저장소에 사진이 늘었을 때)

AI-Hub 사진은 국내의 컴퓨터에서만 쓴다. 이 디스크를 코랩, Kaggle, 구글 드라이브에 올리거나 다른 사람에게 넘기지 않는다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 새로 만들었다. 창고 사진은 aihub_disk.py, 합치기는 add_open_photos.py가 한다.
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import add_open_photos  # noqa: E402
import aihub_disk  # noqa: E402

REPO = "Codyssey-three-channel/A7-1-models"
SORDI = "synthetic-sordi-extinguisher-cart-2026-12-25"
MODELS_ZIP, SORDI_ZIP = "A7-1-models-main.zip", f"{SORDI}.zip"
WANTED = re.compile(r"photos-.+|synthetic-.+-(train|eval)-.+")  # 시험분(pilot)은 train과 겹쳐서 뺀다
SCENE04 = "sordi-ai/industrial-scene-04-dataset"  # 공개 자료(MIT). 로그인하지 않아도 받는다
# 0802222이 고른 공개 자료 (이슈 116). 모두 CC BY 4.0이라 쓸 때 출처를 적는다. 고르기 전의 원본이라 4,246장보다 많다
ROBOFLOW = {
    "roboflow-jerrycan": "vasanths-workspace-mdl7e/my-first-project-hfv3h",
    "roboflow-barrel": "hx-hezqh/barrel-detection-watkb",
    "roboflow-fire-extinguisher": "cv-projects-ab4ye/fire-extinguisher-8kk5k",
    "roboflow-warehouse": "edi-thy2v/warehouse-management-fermm",
    "roboflow-all-classes": "yolov8-kinetixpro-training/all-classes-aqwsn",
    "roboflow-obstacles": "stairs-ttqqp/obstacles-x27hl",
}
MADE_LISTS = ("dataset.yaml", "open_val.yaml", "train.txt", "val.txt", "open_val.txt")


def gh_ready() -> bool:
    """비공개 저장소를 읽을 수 있는지 본다. 로그인하지 않았으면 여기서 8글자 코드로 로그인하게 한다."""
    if not shutil.which("gh"):
        print("GitHub CLI(gh)가 없다. 깔고 창을 새로 연 뒤 다시 하면 여기서 로그인한다. 윈도우: winget install GitHub.cli, 맥: brew install gh")
        return False
    can_read = ["gh", "api", f"repos/{REPO}", "--silent"]
    if subprocess.run(can_read, capture_output=True).returncode == 0:
        return True
    if subprocess.run(["gh", "auth", "token"], capture_output=True).returncode == 0:
        print(f"GitHub에 로그인돼 있지만 {REPO}를 읽지 못했다. 이 저장소를 볼 수 있는 계정인지, 인터넷이 되는지 본다")
        return False
    print("GitHub에 로그인한다. 아래에 나오는 8글자 코드를 브라우저에 넣는다", flush=True)
    if subprocess.run(["gh", "auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--web"]).returncode:
        return False
    return subprocess.run(can_read, capture_output=True).returncode == 0


def gh_download(name: str, target: Path) -> bool:
    """비공개 저장소에서 바로 받는다."""
    if not gh_ready():
        return False
    path, header = f"repos/{REPO}/zipball/main", []
    if name == SORDI_ZIP:
        found = subprocess.run(["gh", "api", f"repos/{REPO}/releases/tags/{SORDI}"], capture_output=True, encoding="utf-8")
        if found.returncode:
            return False
        path = next((f"repos/{REPO}/releases/assets/{a['id']}" for a in json.loads(found.stdout)["assets"] if a["name"] == name), "")
        if not path:
            return False
        header = ["-H", "Accept: application/octet-stream"]
    print(f"GitHub에서 {name}을 받는다. 몇 분 걸린다", flush=True)
    part = target.with_name(target.name + ".part")
    with part.open("wb") as f:
        code = subprocess.run(["gh", "api", path, *header], stdout=f).returncode
    if code or not zipfile.is_zipfile(part):
        part.unlink()
        return False
    part.replace(target)
    return True


def find_download(name: str, downloads: Path) -> Path | None:
    """받아 둔 zip. 사파리는 받으면서 압축을 풀기 때문에 풀린 폴더도 본다."""
    for folder in (downloads, Path.home() / "Downloads"):
        if zipfile.is_zipfile(folder / name):
            return folder / name
        if (folder / Path(name).stem).is_dir():
            return folder / Path(name).stem
    return None


def fetch(name: str, downloads: Path) -> Path:
    found = find_download(name, downloads)
    if found:
        return found
    downloads.mkdir(parents=True, exist_ok=True)
    if gh_download(name, downloads / name):
        return downloads / name
    page = f"https://github.com/{REPO}/releases/tag/{SORDI}" if name == SORDI_ZIP else f"https://github.com/{REPO} 에서 Code → Download ZIP"
    raise SystemExit(f"{name}이 없다. 브라우저로 받아 {downloads}에 넣은 뒤 같은 명령을 다시 실행한다\n  {page}")


def photo_folders(source: Path) -> dict[str, list[tuple[PurePosixPath, object]]]:
    """zip이나 풀린 폴더에서 사진 폴더별로 (폴더 안의 경로, 읽을 것)을 모은다."""
    out: dict[str, list[tuple[PurePosixPath, object]]] = {}
    if source.is_dir():
        items = [(PurePosixPath(source.name, *p.relative_to(source).parts), p) for p in source.rglob("*") if p.is_file()]
    else:
        with zipfile.ZipFile(source) as z:
            items = [(PurePosixPath(i.filename), i) for i in z.infolist() if not i.is_dir()]
    for path, item in items:
        parts = path.parts
        at = 0 if parts[0] == SORDI else 1  # 저장소 zip은 맨 바깥에 폴더가 하나 더 있다
        if len(parts) < at + 2 or path.name.startswith("._"):
            continue
        name = parts[at]
        if name != SORDI and not WANTED.fullmatch(name) or at and name == SORDI:
            continue
        if path.is_absolute() or any(x == ".." or "\\" in x or ":" in x for x in parts):
            raise SystemExit(f"이상한 경로가 들어 있다: {path}")
        out.setdefault(name, []).append((PurePosixPath(*parts[at + 1:]), item))
    return out


def verify(folder: Path) -> dict[str, int]:
    """사진이 기록(photos.jsonl)과 같은지 본다. {나눔: 장수}"""
    counts: dict[str, int] = {}
    for line in (folder / "photos.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        image = folder / row["split"] / "images" / row["file"]
        if not image.is_file() or not (folder / row["split"] / "labels" / f"{image.stem}.txt").is_file():
            raise ValueError(f"사진이나 라벨이 없다: {folder.name}/{row['file']}")
        if hashlib.sha256(image.read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError(f"사진이 기록과 다르다: {folder.name}/{row['file']}")
        counts[row["split"]] = counts.get(row["split"], 0) + 1
    return counts


def unpack(source: Path, team: Path) -> list[str]:
    """사진 폴더만 푼다. 다른 이름으로 풀고 확인이 끝나면 이름을 바꾸므로 멈춰도 반쯤 풀린 폴더가 남지 않는다."""
    folders = photo_folders(source)
    archive = zipfile.ZipFile(source) if source.is_file() else None
    for name, entries in sorted(folders.items()):
        part, done = team / f"{name}.part", team / name
        shutil.rmtree(part, ignore_errors=True)
        for inside, item in entries:
            target = part.joinpath(*inside.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with (archive.open(item) if archive else item.open("rb")) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
        verify(part)
        if done.exists():
            shutil.rmtree(done)
        part.rename(done)
    if archive:
        archive.close()
    return sorted(folders)


def team_photos(disk: Path, refresh: bool = False) -> list[Path]:
    team, downloads, record = disk / "team_photos", disk / "downloads", disk / "team_photos" / "folders.json"
    if refresh:
        (downloads / MODELS_ZIP).unlink(missing_ok=True)
        record.unlink(missing_ok=True)
    if record.exists():
        try:
            names = json.loads(record.read_text(encoding="utf-8"))
            for name in names:
                verify(team / name)
            return [team / name for name in names]
        except (OSError, ValueError) as e:
            print(f"팀 사진을 다시 푼다: {e}", flush=True)
            record.unlink()
    sources = [fetch(name, downloads) for name in (MODELS_ZIP, SORDI_ZIP)]
    team.mkdir(parents=True, exist_ok=True)
    names = [name for source in sources for name in unpack(source, team)]
    if SORDI not in names or not any(n.startswith("photos-") for n in names):
        raise SystemExit(f"사진 폴더가 모자란다: {names}. 받은 zip이 맞는지 본다")
    record.write_text(json.dumps(names), encoding="utf-8")
    return [team / name for name in names]


def unpack_all(source: Path, target: Path) -> int:
    """zip이나 폴더를 통째로 담는다. 다른 이름으로 담고 끝나면 이름을 바꾸므로 멈춰도 반쯤 담긴 폴더가 남지 않는다. 사진 수를 돌려준다."""
    part = target.with_name(target.name + ".part")
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir(parents=True)
    if source.is_dir():
        shutil.copytree(source, part, dirs_exist_ok=True, ignore=shutil.ignore_patterns("._*", ".DS_Store"))
    else:
        with zipfile.ZipFile(source) as z:
            for info in z.infolist():
                inside = PurePosixPath(info.filename)
                if inside.is_absolute() or any(x == ".." or "\\" in x or ":" in x for x in inside.parts):
                    raise SystemExit(f"이상한 경로가 들어 있다: {info.filename}")
                if info.is_dir() or inside.name.startswith("._") or inside.parts[0] == "__MACOSX":
                    continue
                to = part.joinpath(*inside.parts)
                to.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, to.open("wb") as dst:  # 깨진 파일이면 여기서 멈춘다
                    shutil.copyfileobj(src, dst)
    shutil.rmtree(target, ignore_errors=True)
    part.rename(target)
    return photo_count(target)


def photo_count(folder: Path) -> int:
    return sum(p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".heic") for p in folder.rglob("*"))


def split_datasets(source: Path, extra: Path) -> list[str]:
    """저장소의 datasets/<이름>/dataset.zip.part00, part01, ...을 합쳐 푼다."""
    archive = zipfile.ZipFile(source) if source.is_file() else None
    paths = archive.namelist() if archive else [p.relative_to(source.parent).as_posix() for p in source.rglob("*.part*")]
    parts: dict[str, list[str]] = {}
    for path in sorted(paths):
        found = re.fullmatch(r"[^/]+/datasets/([\w.-]+)/dataset\.zip\.part\d+", path)
        if found and found[1].strip("."):
            parts.setdefault(found[1], []).append(path)
    for name, pieces in parts.items():
        whole = extra / f"{name}.zip.part"
        with whole.open("wb") as dst:
            for piece in pieces:
                with (archive.open(piece) if archive else (source.parent / piece).open("rb")) as src:
                    shutil.copyfileobj(src, dst)
        if not zipfile.is_zipfile(whole):
            raise SystemExit(f"{name}의 조각이 모자란다. --refresh를 붙여 다시 받는다")
        unpack_all(whole, extra / name)
        whole.unlink()
    if archive:
        archive.close()
    return sorted(parts)


def kaggle_zip(slug: str, downloads: Path) -> Path:
    """공개 자료는 curl로 이어받는다. 비공개 자료는 Kaggle CLI에 로그인돼 있어야 받는다."""
    if not re.fullmatch(r"[\w-]+/[\w-]+", slug):
        raise SystemExit(f"kaggle:계정/자료 모양으로 적는다: {slug}")
    done = downloads / f"{slug.split('/')[1]}.zip"
    if zipfile.is_zipfile(done):
        return done
    downloads.mkdir(parents=True, exist_ok=True)
    print(f"Kaggle에서 {slug}을 받는다", flush=True)
    part = done.with_name(done.name + ".part")
    if slug == SCENE04:
        code = subprocess.run(["curl", "-fL", "-C", "-", "--retry", "5", "-o", str(part), f"https://www.kaggle.com/api/v1/datasets/download/{slug}"]).returncode
        if zipfile.is_zipfile(part):
            part.replace(done)
        elif code == 0:  # 다 받았는데 zip이 아니다. 이어받지 않게 지운다
            part.unlink(missing_ok=True)
    elif shutil.which("kaggle"):
        subprocess.run(["kaggle", "datasets", "download", slug, "-p", str(downloads)])
    if not zipfile.is_zipfile(done):
        raise SystemExit(f"{slug}을 받지 못했다. 같은 명령을 다시 하거나, 브라우저로 받아 {done}에 둔다\n  https://www.kaggle.com/datasets/{slug}")
    return done


def roboflow_api(path: str, key: str) -> dict:
    """키는 명령줄에 보이지 않게 표준 입력으로 넘긴다."""
    done = subprocess.run(["curl", "-sS", "-m", "120", "-K", "-", f"https://api.roboflow.com/{path}"], input=f'header = "Authorization: Bearer {key}"\n', capture_output=True, encoding="utf-8")
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        answer = {"error": {"message": done.stderr.strip() or "답을 읽지 못했다"}}
    if "error" in answer:
        error = answer["error"]
        raise OSError(str(error.get("message") if isinstance(error, dict) else error).replace(key, "***"))
    return answer


def roboflow_zip(name: str, slug: str, downloads: Path, key: str) -> tuple[Path, str]:
    """가장 새 판을 YOLO 라벨과 함께 받는다. (zip, 판 번호)"""
    done = downloads / f"{name}.zip"
    if zipfile.is_zipfile(done):  # 브라우저로 받아 둔 것
        return done, "직접 받음"
    if not key:
        raise OSError("키를 적지 않았다")
    numbers = [str(v["id"]).rsplit("/", 1)[-1] for v in roboflow_api(slug, key).get("versions", [])]
    if not any(n.isdigit() for n in numbers):
        raise OSError("받을 수 있는 판이 없다")
    number = max(int(n) for n in numbers if n.isdigit())
    for _ in range(60):  # 처음 받는 형식은 서버가 묶는 데 몇 분 걸린다
        link = roboflow_api(f"{slug}/{number}/yolov8", key).get("export", {}).get("link")
        if link:
            break
        time.sleep(10)
    else:
        raise OSError("서버가 아직 묶고 있다. 잠시 뒤 다시 한다")
    downloads.mkdir(parents=True, exist_ok=True)
    part = done.with_name(done.name + ".part")
    subprocess.run(["curl", "-fL", "--retry", "5", "-o", str(part), link])
    if not zipfile.is_zipfile(part):
        part.unlink(missing_ok=True)
        raise OSError("받다가 끊겼다")
    part.replace(done)
    return done, str(number)


def roboflow_photos(extra: Path, downloads: Path) -> list[str]:
    """Roboflow 자료를 담는다. 하나가 안 되어도 나머지는 받는다. 못 받은 것의 까닭을 돌려준다."""
    todo = {n: s for n, s in ROBOFLOW.items() if not (extra / n).is_dir()}
    if not todo:
        return []
    key = os.environ.get("ROBOFLOW_API_KEY", "").strip()
    if not key and any(not zipfile.is_zipfile(downloads / f"{n}.zip") for n in todo):
        key = getpass.getpass("Roboflow API 키 (화면에 보이지 않는다. 없으면 엔터를 눌러 건너뛴다) > ").strip()
    missed = []
    for name, slug in todo.items():
        page = f"https://universe.roboflow.com/{slug}"
        try:
            print(f"{name}을 받는다", flush=True)
            source, number = roboflow_zip(name, slug, downloads, key)
        except OSError as e:
            missed.append(f"{name}: {e}. 브라우저로 받으려면 YOLOv8 zip을 {downloads / (name + '.zip')}에 둔다\n    {page}")
            continue
        unpack_all(source, extra / name)
        (extra / name / "SOURCE.txt").write_text(f"{page}\n판: {number}\n이용 조건: CC BY 4.0. 쓸 때 출처를 적는다\n", encoding="utf-8")
        source.unlink()
    return missed


def extra_photos(disk: Path, adds: dict[str, str], scene04: bool, refresh: bool = False) -> dict[str, int]:
    """학습 목록에는 넣지 않고 받아만 두는 사진. {폴더: 사진 수}"""
    extra, downloads = disk / "extra_photos", disk / "downloads"
    extra.mkdir(exist_ok=True)
    record = extra / "from_models.json"
    if refresh or not record.exists() or any(not (extra / n).is_dir() for n in json.loads(record.read_text(encoding="utf-8"))):
        record.write_text(json.dumps(split_datasets(fetch(MODELS_ZIP, downloads), extra)), encoding="utf-8")
    wanted = {**({"sordi-scene04": f"kaggle:{SCENE04}"} if scene04 else {}), **adds}
    for name, where in wanted.items():
        if (extra / name).is_dir():  # 다시 담으려면 이 폴더를 지운다
            continue
        if where.startswith("kaggle:"):
            source = kaggle_zip(where.removeprefix("kaggle:"), downloads)
        else:
            source = Path(where).expanduser().resolve()
            if not source.is_dir() and not zipfile.is_zipfile(source):
                raise SystemExit(f"폴더나 zip이 아니거나 없다: {source}")
        print(f"{name}을 담는다", flush=True)
        if not unpack_all(source, extra / name):
            print(f"  주의: {name}에 사진이 없다")
        if where.startswith("kaggle:"):
            source.unlink()  # 푼 사진과 같은 것이라 자리만 차지한다
    return {p.name: photo_count(p) for p in sorted(extra.iterdir()) if p.is_dir() and p.suffix != ".part"}


def selection_folder(given: Path | None, disk: Path) -> Path:
    """학습 재현 자료의 dataset 폴더. zip이면 디스크에 풀어 두어 다음에는 적지 않아도 된다."""
    kept = disk / "selection"
    if (kept / "integrity.json").exists():
        return kept
    if given is None:
        raise SystemExit("--selection에 학습 재현 자료(zip이나 그 안의 dataset 폴더)를 적는다. 지난 학습과 같은 사진을 고르는 데 쓴다")
    if given.is_dir():
        for folder in (given, given / "dataset"):
            if (folder / "integrity.json").exists():
                return folder.resolve()
        raise SystemExit(f"{given}에 integrity.json이 없다. 재현 자료의 dataset 폴더를 적는다")
    if not zipfile.is_zipfile(given):
        raise SystemExit(f"zip 파일이 아니거나 없다: {given}")
    part = disk / "selection.part"
    shutil.rmtree(part, ignore_errors=True)
    with zipfile.ZipFile(given) as z:
        root = next((n[: -len("integrity.json")] for n in z.namelist() if n.endswith("dataset/integrity.json")), None)
        if root is None:
            raise SystemExit(f"{given.name} 안에 dataset/integrity.json이 없다. 학습 재현 자료가 맞는지 본다")
        for info in z.infolist():
            if info.is_dir() or not info.filename.startswith(root):
                continue
            inside = PurePosixPath(info.filename[len(root):])
            if inside.is_absolute() or any(x == ".." or "\\" in x or ":" in x for x in inside.parts):
                raise SystemExit(f"이상한 경로가 들어 있다: {info.filename}")
            target = part.joinpath(*inside.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
    part.rename(kept)
    return kept


def merge(disk: Path, warehouse: Path, folders: list[Path], repeat: int) -> Path:
    """사진을 복사하지 않고 목록만 합친다. 학습과 검증의 창고 사진은 지난 학습과 같다. 합성이 30%를 넘으면 멈춘다."""
    base, out = disk / "warehouse_lists", disk / "all_photos"
    base.mkdir(exist_ok=True)
    for split in ("train", "val"):
        images = [aihub_disk.files(warehouse, r)[0] for r in aihub_disk.rows(warehouse) if r["split"] == split]
        (base / f"{split}.txt").write_text("".join(f"{p.as_posix()}\n" for p in sorted(images)), encoding="utf-8")
    shutil.copyfile(warehouse / "dataset.yaml", base / "dataset.yaml")
    if out.exists():
        for name in MADE_LISTS:
            (out / name).unlink(missing_ok=True)
        for junk in out.glob("._*"):
            junk.unlink()
        if any(out.iterdir()):
            raise SystemExit(f"{out}에 다른 파일이 있다. 다른 곳으로 옮긴 뒤 다시 한다")
        out.rmdir()
    public = [f for f in folders if f.name.startswith("photos-")]
    made = [f for f in folders if f.name.startswith("synthetic-") and "-eval-" not in f.name]
    add_open_photos.main(["--base", str(base), "--photos", *map(str, public), "--synthetic", *map(str, made), "--repeat", str(repeat), "--output", str(out)])
    return out / "dataset.yaml"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--disk", type=Path, required=True, help="외장 SSD의 폴더")
    ap.add_argument("--selection", type=Path, help="학습 재현 자료 zip, 또는 그 안의 dataset 폴더")
    ap.add_argument("--old", type=Path, help="전에 쓰던 filtered_dataset 폴더")
    ap.add_argument("--skip-aihub", action="store_true")
    ap.add_argument("--skip-scene04", action="store_true")
    ap.add_argument("--skip-roboflow", action="store_true")
    ap.add_argument("--add", action="append", default=[], metavar="이름=어디", help="함께 담을 다른 사진. 폴더, zip, kaggle:계정/자료")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--repeat", type=int, default=10, help="공개 사진을 몇 번씩 보여 줄지")
    ap.add_argument("--quick", action="store_true", help="창고 사진의 내용은 다시 확인하지 않는다")
    a = ap.parse_args(argv)
    try:  # 몇 시간 받은 뒤에 멈추지 않게 먼저 본다
        import PIL  # noqa: F401
        import yaml  # noqa: F401
    except ImportError as e:
        raise SystemExit(f"{e.name}이 없다. 먼저 실행한다: python -m pip install pillow pyyaml")
    adds = dict(x.split("=", 1) for x in a.add if "=" in x)
    if len(adds) != len(a.add) or any(not re.fullmatch(r"\w[\w-]*", n) or not w for n, w in adds.items()):
        ap.error("--add는 이름=어디 모양으로, 이름은 겹치지 않게 적는다. 이름에는 글자, 숫자, -, _만 쓴다")
    if not a.disk.is_dir():
        raise SystemExit(f"디스크를 찾지 못했다: {a.disk}")
    disk = a.disk.resolve()
    warehouse = disk / "filtered_dataset"
    ready = (warehouse / "manifest_records.jsonl").exists()
    selection = None if ready or a.old or a.skip_aihub else selection_folder(a.selection, disk)

    print("1/4 팀이 모은 사진", flush=True)
    folders = team_photos(disk, a.refresh)
    for folder in folders:
        print(f"  {folder.name}: {verify(folder)}")
    print("2/4 받아만 두는 사진 (학습 목록에는 넣지 않는다)", flush=True)
    (disk / "extra_photos").mkdir(exist_ok=True)
    missed = [] if a.skip_roboflow else roboflow_photos(disk / "extra_photos", disk / "downloads")
    for name, n in extra_photos(disk, adds, not a.skip_scene04, a.refresh).items():
        print(f"  {name}: {n:,}장")
    for why in missed:
        print(f"  받지 못한 것: {why}")
    if a.skip_aihub:
        print(f"AI-Hub 사진은 받지 않았다. 받은 것: {disk / 'team_photos'}, {disk / 'extra_photos'}")
        return 0
    print("3/4 AI-Hub 창고 사진", flush=True)
    if not ready:
        if a.old:
            aihub_disk.copy(a.old.resolve(strict=True), warehouse)
        else:
            aihub_disk.get(disk, selection, warehouse)
    aihub_disk.check(warehouse, a.quick)
    print("4/4 합치기", flush=True)
    print(f"끝났다. 학습에 쓸 파일: {merge(disk, warehouse, folders, a.repeat)}")
    return 0


if __name__ == "__main__":
    if sys.version_info < (3, 11):
        sys.exit("파이썬 3.11 이상이 필요하다")
    sys.exit(main())
