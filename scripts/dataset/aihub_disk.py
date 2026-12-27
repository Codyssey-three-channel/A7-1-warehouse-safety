#!/usr/bin/env python3
"""AI-Hub 510 학습 사진을 외장 디스크에 한 번만 담아 두고, 어느 컴퓨터에 꽂아도 바로 쓰게 한다 (docs/colab_training_guide.md 3절).

  담기 (전에 쓰던 PC에서):  python scripts/dataset/aihub_disk.py copy --disk E:\\ --from C:\\A7-1\\data\\filtered_dataset
  담기 (새로 받기):         python scripts/dataset/aihub_disk.py get --disk /Volumes/A7 --selection <학습 재현 자료의 dataset 폴더>
  꽂을 때마다:              python scripts/dataset/aihub_disk.py check --disk /Volumes/A7

멈추면 같은 명령을 다시 실행한다. 이미 담은 것은 건너뛴다. AI-Hub 사진은 국내의 컴퓨터에서만 쓴다. 코랩과 Kaggle에는 올리지 않는다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 새로 만들었다. 받기와 바꾸기는 aihub_labels.py, aihub_selected.py, prepare_selected.py, restore_selected_training_data.py를 부른다.
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAMES = ["person", "cardboard_box", "wood_crate", "fire_extinguisher", "jerrycan", "hand_cart"]
EXPECTED = {"train": 12040, "val": 4840}  # YOLO26s와 RF-DETR이 배운 사진
NEED_GB = 200  # 묶음 4개를 받으면 109GB쯤이고, 푸는 동안 자리가 더 든다


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def rows(dataset: Path) -> list[dict]:
    return [json.loads(line) for line in (dataset / "manifest_records.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]


def files(dataset: Path, row: dict) -> tuple[Path, Path]:
    """기록 한 줄의 (사진, 라벨)."""
    stem = row["sample_id"]
    if Path(stem).name != stem or row["split"] not in ("train", "val", "test"):
        raise SystemExit(f"이상한 이름이 들어 있다: {stem}")
    base = dataset / row["split"]
    return base / "images" / (stem + Path(row["source_path"]).suffix.lower()), base / "labels" / f"{stem}.txt"


def copy(source: Path, target: Path) -> None:
    """사진마다 기록의 SHA-256과 맞춰 보며 옮긴다. 이미 옮긴 것은 건너뛴다."""
    todo = rows(source)
    size = sum(files(source, r)[0].stat().st_size for r in todo)
    done = sum(p.stat().st_size for p in target.glob("*/images/[!.]*")) if target.exists() else 0
    parent = next(p for p in (target, *target.parents) if p.exists())
    if shutil.disk_usage(parent).free < size - done + 5 * 1024**3:
        raise SystemExit(f"디스크에 자리가 모자란다. 사진만 {size / 1e9:.0f}GB다")
    for n, row in enumerate(todo, 1):
        for old, new in zip(files(source, row), files(target, row)):
            if new.exists() and new.stat().st_size == old.stat().st_size:
                continue
            new.parent.mkdir(parents=True, exist_ok=True)
            part = new.with_name(new.name + ".part")
            shutil.copyfile(old, part)
            part.replace(new)
        if n % 1000 == 0:
            print(f"{n}/{len(todo)}장", flush=True)
    for name in ("filter_audit.json", "manifest_records.jsonl"):
        if (source / name).exists():
            shutil.copyfile(source / name, target / name)


def write_yaml(dataset: Path) -> None:
    """꽂은 컴퓨터마다 경로가 다르므로(E:, /Volumes/...) 지금 경로로 다시 적는다."""
    lines = [f"path: {json.dumps(dataset.as_posix(), ensure_ascii=False)}", "train: train/images", "val: val/images", "test: test/images", f"nc: {len(NAMES)}", "names:"]
    (dataset / "dataset.yaml").write_text("\n".join(lines + [f"  {i}: {n}" for i, n in enumerate(NAMES)]) + "\n", encoding="utf-8")


def check(dataset: Path, quick: bool = False, expected: dict[str, int] = EXPECTED) -> None:
    if not (dataset / "manifest_records.jsonl").exists():
        raise SystemExit(f"{dataset}에 다 담기지 않았다. copy나 get을 먼저 끝낸다")
    # 맥은 외장 디스크(exFAT)에 "._이름" 파일을 만든다. 사진으로 잘못 읽히므로 치운다
    junk = [p for split in ("train", "val", "test") for p in (dataset / split).glob("*/._*")]
    for p in junk:
        p.unlink()
    todo, bad = rows(dataset), []
    for n, row in enumerate(todo, 1):
        image, label = files(dataset, row)
        if not image.is_file() or not label.is_file() or (not quick and sha256(image) != row["sha256"]):
            bad.append(image.name)
        if n % 2000 == 0:
            print(f"{n}/{len(todo)}장 확인", flush=True)
    counts = {s: sum(1 for p in (dataset / s / "images").glob("*") if not p.name.startswith(".")) for s in expected}
    if bad or counts != expected:
        raise SystemExit(f"맞지 않다. 없거나 깨진 것 {len(bad)}장 {bad[:3]}, 사진 수 {counts} (맞는 수 {expected})")
    write_yaml(dataset)
    print(f"맞다: 학습 {counts['train']}장, 검증 {counts['val']}장\n--dataset 에 적을 폴더: {dataset}")


def run(*command: object) -> None:
    code = subprocess.run([sys.executable, "-X", "utf8", *map(str, command)], cwd=HERE.parents[1]).returncode
    if code:
        raise SystemExit(f"멈췄다 (코드 {code}). 위의 오류를 본 뒤 같은 명령을 다시 실행한다")


def get(disk: Path, selection: Path, dataset: Path) -> None:
    """AI-Hub에서 받아 지난 학습과 같은 사진만 고른다. 키는 메모리에만 두고 화면, 파일, 명령줄에 남기지 않는다."""
    if not (selection / "integrity.json").exists():
        raise SystemExit(f"{selection}에 integrity.json이 없다. 학습 재현 자료(압축 파일)를 푼 뒤 그 안의 dataset 폴더를 적는다")
    index, full = disk / "aihub510_index", disk / "aihub510_full"
    reports = sorted(p.parent for p in index.glob("selected_*/report/summary.csv"))
    names = ("VS_11", "VS_02", "TS_02", "TS_11")
    if not reports or any(not (reports[-1] / f"{n}.zip").exists() for n in names):
        free = shutil.disk_usage(disk).free / 1e9
        if not reports and free < NEED_GB:
            raise SystemExit(f"디스크 여유가 {free:.0f}GB다. {NEED_GB}GB 넘게 비운다")
        import aihub_labels
        import aihub_selected

        key = getpass.getpass("AI-Hub API 키 (화면에 보이지 않는다) > ").strip()
        aihub_labels.ROOT = index
        if not reports:
            aihub_labels.run("2", key)
            reports = sorted(p.parent for p in index.glob("selected_*/report/summary.csv"))
        aihub_selected.getpass.getpass = lambda *_: key  # 두 번 묻지 않게 한다
        sys.argv = ["aihub_selected.py", str(reports[-1])]
        aihub_selected.main()
    if not (full / "dataset.yaml").exists():
        if full.exists():  # 이 도구가 바꾸다 멈춘 폴더다. 받은 묶음은 index에 그대로 있다
            print("바꾸다 멈춘 것을 지우고 다시 바꾼다", flush=True)
            shutil.rmtree(full)
        run(HERE / "prepare_selected.py", reports[-1], "--output", full)
    if (dataset / "RESTORE_STATUS.json").exists() or (dataset / "test").exists():  # copy는 test 폴더를 만들지 않는다
        print("고르다 멈춘 것을 지우고 다시 고른다", flush=True)
        shutil.rmtree(dataset)
    if dataset.exists() and any(dataset.iterdir()):
        raise SystemExit(f"옮기다 멈춘 폴더로 보인다. copy(--old)를 다시 하거나, 지운 뒤 다시 한다: {dataset}")
    if dataset.exists():
        dataset.rmdir()
    run(HERE / "restore_selected_training_data.py", "--source", full, "--selection", selection, "--output", dataset)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("copy", "get", "check"))
    ap.add_argument("--disk", type=Path, required=True, help="외장 디스크의 폴더")
    ap.add_argument("--from", dest="source", type=Path, help="copy: 전에 쓰던 filtered_dataset 폴더")
    ap.add_argument("--selection", type=Path, help="get: 학습 재현 자료의 dataset 폴더")
    ap.add_argument("--quick", action="store_true", help="check: 사진이 있는지만 보고 내용은 읽지 않는다")
    a = ap.parse_args(argv)
    if not a.disk.is_dir():
        raise SystemExit(f"디스크를 찾지 못했다: {a.disk}")
    disk = a.disk.resolve()
    dataset = disk / "filtered_dataset"
    if a.step == "copy":
        if not a.source:
            ap.error("--from이 필요하다")
        copy(a.source.resolve(strict=True), dataset)
    elif a.step == "get" and not (dataset / "manifest_records.jsonl").exists():
        if not a.selection:
            ap.error("--selection이 필요하다")
        get(disk, a.selection.resolve(strict=True), dataset)
    check(dataset, a.quick and a.step == "check")
    return 0


if __name__ == "__main__":
    sys.exit(main())
