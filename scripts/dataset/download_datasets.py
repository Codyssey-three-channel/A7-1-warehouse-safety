#!/usr/bin/env python3
"""로컬 PC용 공개 데이터셋 다운로드 CLI (Roboflow + AI-Hub `aihubshell`, Q7/Q42).

원칙:
- API 키는 환경변수(`ROBOFLOW_API_KEY`, `AIHUB_API_KEY`)로만 읽으며 코드/로그/파일에 저장하지 않음.
- 기본 모드는 `--dry-run` (네트워크 호출 없음).
- 공개 데이터셋은 `allowed_splits=["train", "val"]`로만 태깅(`test` 혼입 금지).
- AI-Hub 「물류창고 내 작업 안전」(`datasetkey=510`, 522.61GB)는 국내 승인·국내 IP 환경에서
  `aihubshell -mode l` → `-filekey` 선택 다운로드 권장(디스크 2~3배 여유 필수).
"""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop scripts/dataset/download_datasets.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def load_manifest(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_source_meta(dataset_dir: Path, entry: dict[str, Any], resolved_version: int | None) -> Path:
    images: list[dict[str, Any]] = []
    for p in sorted(dataset_dir.rglob("*")):
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            images.append(
                {
                    "rel_path": p.relative_to(dataset_dir).as_posix(),
                    "sha256": sha256_file(p),
                    "size_bytes": p.stat().st_size,
                }
            )

    meta = {
        "dataset_id": entry["id"],
        "provider": entry["provider"],
        "datasetkey": entry.get("datasetkey"),
        "url": entry["url"],
        "license": entry["license"],
        "origin": entry["origin"],
        "is_synthetic": entry["is_synthetic"],
        "allowed_splits": ["train", "val"],  # Q7 하드 가드: 공개셋의 test 자동 배정 금지
        "resolved_version": resolved_version,
        "expected_format": entry["expected_format"],
        "downloaded_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "image_count": len(images),
        "images": images,
    }
    out = dataset_dir / "source_meta.json"
    out.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def parse_version_overrides(values: list[str]) -> dict[str, int]:
    overrides: dict[str, int] = {}
    for item in values:
        if "=" not in item:
            raise ValueError(f"--version 형식 오류: {item!r} (예: roboflow_jerrycans=2)")
        key, raw_ver = item.split("=", 1)
        overrides[key.strip()] = int(raw_ver.strip())
    return overrides


def build_aihubshell_list_cmd(datasetkey: int) -> list[str]:
    return ["aihubshell", "-mode", "l", "-datasetkey", str(datasetkey)]


def build_aihubshell_download_cmd(datasetkey: int, api_key: str, filekeys: str | None) -> list[str]:
    cmd = ["aihubshell", "-mode", "d", "-datasetkey", str(datasetkey)]
    if filekeys:
        cmd.extend(["-filekey", filekeys])
    cmd.extend(["-aihubapikey", api_key])
    return cmd


def print_plan(
    entries: list[dict[str, Any]],
    out_dir: Path,
    overrides: dict[str, int],
    aihub_filekeys: str | None,
) -> None:
    print("=== 다운로드 계획 (DRY RUN — 네트워크 호출 없음) ===")
    for entry in entries:
        ds_id = entry["id"]
        target = out_dir / ds_id
        print(f"\n[{ds_id}] {entry['title']}")
        print(f"  - URL     : {entry['url']}")
        print(f"  - License : {entry['license']}")
        print(f"  - Target  : {target}")
        print(f"  - Splits  : train / val 전용 (test 자동 배정 금지)")
        if entry["provider"] == "aihub":
            dkey = entry["datasetkey"]
            size_gb = entry.get("total_size_gb", "?")
            fk_hint = f" -filekey {aihub_filekeys}" if aihub_filekeys else " -filekey <KEY1,KEY2>"
            print(f"  - 전체용량: {size_gb} GB (병합/압축해제 시 2~3배 여유 공간 필요)")
            print("  - 1단계(파일목록/filekey 조회):")
            print(f"      aihubshell -mode l -datasetkey {dkey}")
            print("  - 2단계(선택 다운로드 권장, 국내 IP + 승인 완료 + AIHUB_API_KEY 환경변수):")
            print(f"      export AIHUB_API_KEY='<YOUR_KEY>'")
            print(f"      mkdir -p {target} && cd {target}")
            print(f"      aihubshell -mode d -datasetkey {dkey}{fk_hint} -aihubapikey \"$AIHUB_API_KEY\"")
            print(f"  - 3단계(메타 생성): python3 scripts/dataset/download_datasets.py --init-meta {ds_id}")
        else:
            ver = overrides.get(ds_id, entry.get("version"))
            ver_str = str(ver) if ver is not None else "<버전 번호 확인 후 --version " + ds_id + "=N>"
            print(f"  - Roboflow: workspace={entry['workspace']} project={entry['project']} version={ver_str}")
        print(f"  - 참고    : {entry['notes']}")


def download_roboflow_dataset(
    entry: dict[str, Any],
    target_dir: Path,
    version: int,
    api_key: str,
) -> None:
    try:
        from roboflow import Roboflow  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "roboflow 패키지가 없습니다. 로컬 PC에서 `pip install roboflow` 후 재실행하세요."
        ) from exc

    target_dir.mkdir(parents=True, exist_ok=True)
    rf = Roboflow(api_key=api_key)
    project = rf.workspace(entry["workspace"]).project(entry["project"])
    project.version(version).download(entry.get("export_format", "yolov8"), location=str(target_dir))
    meta_path = write_source_meta(target_dir, entry, version)
    print(f"[OK] {entry['id']} 다운로드 및 메타 생성 완료: {meta_path}")


def run_aihub_list(entry: dict[str, Any]) -> int:
    if shutil.which("aihubshell") is None:
        print(
            "[ERROR] aihubshell 명령을 찾을 수 없습니다.\n"
            "  설치: curl -o aihubshell https://api.aihub.or.kr/api/aihubshell.do && chmod +x aihubshell",
            file=sys.stderr,
        )
        return 2
    cmd = build_aihubshell_list_cmd(int(entry["datasetkey"]))
    return subprocess.run(cmd, check=False).returncode


def download_aihub_dataset(
    entry: dict[str, Any],
    target_dir: Path,
    api_key: str,
    filekeys: str | None,
    allow_full_download: bool,
) -> int:
    if shutil.which("aihubshell") is None:
        print(
            "[ERROR] aihubshell 명령을 찾을 수 없습니다.\n"
            "  설치: curl -o aihubshell https://api.aihub.or.kr/api/aihubshell.do && chmod +x aihubshell",
            file=sys.stderr,
        )
        return 2
    if not filekeys and not allow_full_download:
        print(
            f"[ERROR] {entry['id']} 전체 용량은 {entry.get('total_size_gb')} GB 입니다.\n"
            "  `--aihub-filekeys KEY1,KEY2` 로 선택 다운로드하거나,\n"
            "  전체 다운로드를 의도한 경우 `--allow-full-aihub` 를 명시하세요.",
            file=sys.stderr,
        )
        return 2

    target_dir.mkdir(parents=True, exist_ok=True)
    cmd = build_aihubshell_download_cmd(int(entry["datasetkey"]), api_key, filekeys)
    # 보안: API 키를 콘솔 로그에 노출하지 않음
    safe_preview = " ".join(["<REDACTED>" if tok == api_key else tok for tok in cmd])
    print(f"[RUN] cwd={target_dir} | {safe_preview}")
    rc = subprocess.run(cmd, cwd=target_dir, check=False).returncode
    if rc != 0:
        print(f"[ERROR] aihubshell 종료 코드 {rc} (국내 IP/이용승인/디스크 용량 확인)", file=sys.stderr)
        return rc
    meta_path = write_source_meta(target_dir, entry, None)
    print(f"[OK] {entry['id']} 다운로드 및 메타 생성 완료: {meta_path}")
    return 0


def select_entries(manifest: dict[str, Any], source: str) -> list[dict[str, Any]]:
    datasets = manifest["datasets"]
    if source == "all":
        return datasets
    if source == "all_roboflow":
        return [d for d in datasets if d["provider"] == "roboflow"]
    if source == "all_aihub":
        return [d for d in datasets if d["provider"] == "aihub"]
    matched = [d for d in datasets if d["id"] == source]
    if not matched:
        valid = ", ".join([d["id"] for d in datasets] + ["all_roboflow", "all_aihub", "all"])
        raise ValueError(f"알 수 없는 --source 값: {source!r} (가능: {valid})")
    return matched


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="공개 데이터셋 다운로드 도구 (로컬 PC 전용)")
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path(__file__).with_name("manifest.json"),
        help="manifest.json 경로",
    )
    parser.add_argument(
        "--source",
        default="all",
        help="데이터셋 ID, all_roboflow, all_aihub, 또는 all (기본: all)",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("data/raw"),
        help="다운로드 대상 루트 디렉터리 (기본: data/raw)",
    )
    parser.add_argument(
        "--version",
        action="append",
        default=[],
        help="Roboflow 버전 지정 (반복 가능, 예: --version roboflow_cart_detection=1)",
    )
    parser.add_argument(
        "--aihub-list",
        action="store_true",
        help="AI-Hub datasetkey=510 의 filekey 목록 조회 (aihubshell 필요)",
    )
    parser.add_argument(
        "--aihub-filekeys",
        default=None,
        help="AI-Hub 선택 다운로드할 filekey 목록 (쉼표 구분, 예: 111,222)",
    )
    parser.add_argument(
        "--allow-full-aihub",
        action="store_true",
        help="522.61GB 전체 AI-Hub 다운로드 명시 허용 (주의: 디스크 1.5TB+ 권장)",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="실제 다운로드 수행 (기본은 dry-run)",
    )
    parser.add_argument(
        "--confirm-licenses",
        action="store_true",
        help="라이선스·이용조건(AI-Hub 재배포 금지 / CC BY 4.0 등)을 확인했음을 명시",
    )
    parser.add_argument(
        "--init-meta",
        metavar="DATASET_ID",
        help="수동 다운로드(예: AI-Hub)한 폴더에 source_meta.json만 생성",
    )
    args = parser.parse_args(argv)

    manifest = load_manifest(args.manifest)
    overrides = parse_version_overrides(args.version)

    if args.init_meta:
        entry = select_entries(manifest, args.init_meta)[0]
        target = args.out_dir / entry["id"]
        if not target.exists():
            print(f"[ERROR] 폴더가 없습니다: {target}", file=sys.stderr)
            return 1
        meta_path = write_source_meta(target, entry, overrides.get(entry["id"], entry.get("version")))
        print(f"[OK] source_meta.json 생성 완료: {meta_path}")
        return 0

    entries = select_entries(manifest, args.source)

    if args.aihub_list:
        aihub_entries = [e for e in entries if e["provider"] == "aihub"]
        if not aihub_entries:
            print("[ERROR] 선택된 source에 AI-Hub 항목이 없습니다.", file=sys.stderr)
            return 2
        return run_aihub_list(aihub_entries[0])

    if not args.execute:
        print_plan(entries, args.out_dir, overrides, args.aihub_filekeys)
        print("\n실제 다운로드를 실행하려면 API 키 환경변수 설정 후")
        print("`--execute --confirm-licenses` 옵션을 추가하세요.")
        return 0

    if not args.confirm_licenses:
        print("[ERROR] --execute 사용 시 --confirm-licenses 플래그가 필요합니다.", file=sys.stderr)
        return 2

    # 1) AI-Hub 실행
    for entry in [e for e in entries if e["provider"] == "aihub"]:
        aihub_key = os.environ.get("AIHUB_API_KEY", "").strip()
        if not aihub_key:
            print(
                "[ERROR] AIHUB_API_KEY 환경변수가 비어 있습니다. "
                "예: `export AIHUB_API_KEY=...` (코드/파일에 직접 저장 금지)",
                file=sys.stderr,
            )
            return 2
        rc = download_aihub_dataset(
            entry,
            args.out_dir / entry["id"],
            aihub_key,
            args.aihub_filekeys,
            args.allow_full_aihub,
        )
        if rc != 0:
            return rc

    # 2) Roboflow 실행
    roboflow_entries = [e for e in entries if e["provider"] == "roboflow"]
    if roboflow_entries:
        rf_key = os.environ.get("ROBOFLOW_API_KEY", "").strip()
        if not rf_key:
            print(
                "[ERROR] ROBOFLOW_API_KEY 환경변수가 비어 있습니다. "
                "예: `export ROBOFLOW_API_KEY=...` (코드/파일에 직접 저장 금지)",
                file=sys.stderr,
            )
            return 2
        for entry in roboflow_entries:
            ds_id = entry["id"]
            version = overrides.get(ds_id, entry.get("version"))
            if version is None:
                print(
                    f"[SKIP] {ds_id}: 버전 번호 미지정. 페이지({entry['url']}) 확인 후 "
                    f"`--version {ds_id}=N`으로 재실행하세요."
                )
                continue
            download_roboflow_dataset(entry, args.out_dir / ds_id, int(version), rf_key)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
