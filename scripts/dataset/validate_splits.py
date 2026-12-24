#!/usr/bin/env python3
"""train / val / test 혼입·무결성 검증 게이트 (Q7, Q40, Q42).

종료 코드:
- 0: 모든 검증 통과
- 1: 위반 사항 1건 이상 발견 (학습/평가 실행 중단 필수)

검사 항목:
1. chk_no_synthetic_in_test         : test 분할 내 is_synthetic=true 차단
2. chk_no_public_in_test            : test 분할 내 origin=public 차단 (옵션 예외 가능)
3. chk_no_reference_images_leaked   : image-search/ 참고 이미지 혼입 차단
4. chk_no_exact_duplicate_across_splits : 분할 간 동일 SHA-256 중복 유출 차단
5. chk_location_time_group_separation   : test와 train/val 간 동일 capture_group 중복 차단
6. chk_label_integrity              : 클래스 ID 범위(0..nc-1) 및 YOLO 정규화 bbox 검증
7. chk_no_near_duplicate_across_splits  : Pillow 설치 시 64-bit dHash 근사 중복 검사(해밍거리 <= threshold)
"""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop scripts/dataset/validate_splits.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import argparse
import collections
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def try_dhash(image_path: Path) -> int | None:
    """Pillow가 설치되어 있고 유효한 이미지일 때만 64-bit difference hash 계산."""
    try:
        from PIL import Image, UnidentifiedImageError  # type: ignore[import-not-found]
    except ImportError:
        return None
    try:
        with Image.open(image_path) as img:
            gray = img.convert("L").resize((9, 8))
            px = list(gray.getdata())
    except (UnidentifiedImageError, OSError, ValueError):
        return None
    bits = 0
    for row in range(8):
        for col in range(8):
            left = px[row * 9 + col]
            right = px[row * 9 + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    return bits


def hamming_distance(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def load_records(manifest_records_path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if not manifest_records_path.exists():
        return records
    for line in manifest_records_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            records.append(json.loads(line))
    return records


def validate_yolo_label_file(lbl_path: Path, num_classes: int) -> list[str]:
    issues: list[str] = []
    if not lbl_path.exists():
        return issues  # 배경(무객체) 이미지 허용
    for lineno, line in enumerate(lbl_path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) != 5:
            issues.append(f"{lbl_path.as_posix()}:{lineno}: expected 5 fields, got {len(parts)}")
            continue
        try:
            cid = int(parts[0])
            xc, yc, bw, bh = map(float, parts[1:5])
        except ValueError:
            issues.append(f"{lbl_path.as_posix()}:{lineno}: non-numeric value")
            continue
        if not (0 <= cid < num_classes):
            issues.append(f"{lbl_path.as_posix()}:{lineno}: class_id {cid} out of range 0..{num_classes - 1}")
        if not (0.0 <= xc <= 1.0 and 0.0 <= yc <= 1.0 and 0.0 < bw <= 1.0 and 0.0 < bh <= 1.0):
            issues.append(f"{lbl_path.as_posix()}:{lineno}: invalid bbox ({xc}, {yc}, {bw}, {bh})")
    return issues


def clip_of(sample_id: str) -> str:
    """사진 이름에서 장면 번호를 떼면 촬영분이 남는다. L-211211_G18_C_UA-04_001_0106 → L-211211_G18_C_UA-04_001"""
    return sample_id.rsplit("_", 1)[0]


def run_validation(
    dataset_dir: Path,
    *,
    num_classes: int,
    allow_public_test: bool = False,
    dhash_threshold: int = 4,
    require_test_non_empty: bool = False,
    workers: int = 1,
) -> dict[str, Any]:
    violations: list[dict[str, str]] = []
    warnings: list[str] = []

    records_path = dataset_dir / "manifest_records.jsonl"
    records = load_records(records_path)
    if not records_path.exists():
        warnings.append("manifest_records.jsonl 없음 — 파일시스템 기반 중복/라벨 검증만 수행")

    # 1~3 & 5) 메타데이터 기반 검증
    groups_by_split: dict[str, set[str]] = collections.defaultdict(set)
    for rec in records:
        sp = rec.get("split", "")
        sid = rec.get("sample_id", "?")
        src_path = str(rec.get("source_path", "")).lower().replace("\\", "/")
        if "image-search/" in src_path or src_path.endswith("/image-search"):
            violations.append(
                {"check": "chk_no_reference_images_leaked", "detail": f"{sid}: {src_path}"}
            )
        if sp == "test" and bool(rec.get("is_synthetic", False)):
            violations.append(
                {"check": "chk_no_synthetic_in_test", "detail": f"{sid} ({rec.get('source_dataset')})"}
            )
        if sp == "test" and rec.get("origin") == "public":
            if allow_public_test:
                warnings.append(f"[OVERRIDE] public sample in test: {sid}")
            else:
                violations.append(
                    {"check": "chk_no_public_in_test", "detail": f"{sid} ({rec.get('source_dataset')})"}
                )
        grp = rec.get("capture_group")
        if grp:
            groups_by_split[sp].add(str(grp))

    # AI-Hub가 나눠 준 train/val은 같은 촬영분을 나눠 갖는다. 그 점수는 처음 보는 장소의 점수가 아니다
    aihub = [r for r in records if str(r.get("source_dataset", "")).startswith("aihub")]
    train_clips = {clip_of(r["sample_id"]) for r in aihub if r.get("split") == "train"}
    val_rows = [r for r in aihub if r.get("split") == "val"]
    shared = sum(clip_of(r["sample_id"]) in train_clips for r in val_rows)
    if shared:
        warnings.append(f"val {len(val_rows)}장 중 {shared}장이 train과 같은 촬영분입니다. scripts/dataset/clip_split.py로 다시 나누세요")

    # 장소/시간 그룹 중복 체크 (test vs train/val)
    test_groups = groups_by_split.get("test", set())
    trainval_groups = groups_by_split.get("train", set()) | groups_by_split.get("val", set())
    overlap_groups = sorted(test_groups & trainval_groups)
    for grp in overlap_groups:
        violations.append(
            {
                "check": "chk_location_time_group_separation",
                "detail": f"capture_group '{grp}' 가 test와 train/val에 동시 존재",
            }
        )

    # 4, 6, 7) 실제 디스크 이미지/라벨 스캔
    hash_to_splits: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    dhashes_by_split: dict[str, list[tuple[str, int]]] = collections.defaultdict(list)
    split_counts: dict[str, int] = {}
    pil_checked = False

    for sp in ("train", "val", "test"):
        img_dir = dataset_dir / sp / "images"
        lbl_dir = dataset_dir / sp / "labels"
        if not img_dir.exists():
            split_counts[sp] = 0
            continue
        imgs = [p for p in sorted(img_dir.rglob("*")) if p.is_file() and p.suffix.lower() in IMAGE_EXTS]
        split_counts[sp] = len(imgs)
        def inspect(img_path):
            rel_lbl = img_path.relative_to(img_dir).with_suffix(".txt")
            return sha256_file(img_path), validate_yolo_label_file(lbl_dir / rel_lbl, num_classes), try_dhash(img_path)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for img_path, (digest, issues, dh) in zip(imgs, pool.map(inspect, imgs)):
                hash_to_splits[digest].append((sp, img_path.relative_to(dataset_dir).as_posix()))
                for issue in issues:
                    violations.append({"check": "chk_label_integrity", "detail": issue})
                if dh is not None:
                    pil_checked = True
                    dhashes_by_split[sp].append((img_path.relative_to(dataset_dir).as_posix(), dh))

    if require_test_non_empty and split_counts.get("test", 0) == 0:
        violations.append(
            {"check": "chk_test_non_empty", "detail": "test 평가셋이 비어 있습니다 (직접 촬영본 필요)"}
        )

    for digest, entries in hash_to_splits.items():
        splits = {sp for sp, _ in entries}
        if len(splits) > 1:
            detail = ", ".join(f"{sp}:{path}" for sp, path in entries)
            violations.append(
                {
                    "check": "chk_no_exact_duplicate_across_splits",
                    "detail": f"sha256={digest[:12]} 중복 유출 -> {detail}",
                }
            )

    if pil_checked:
        split_names = ("train", "val", "test")
        for i, sp_a in enumerate(split_names):
            for sp_b in split_names[i + 1 :]:
                for path_a, ha in dhashes_by_split.get(sp_a, []):
                    for path_b, hb in dhashes_by_split.get(sp_b, []):
                        dist = hamming_distance(ha, hb)
                        if dist <= dhash_threshold:
                            violations.append(
                                {
                                    "check": "chk_no_near_duplicate_across_splits",
                                    "detail": f"dHash dist={dist}: {path_a} <-> {path_b}",
                                }
                            )
    else:
        warnings.append("Pillow 미설치로 근사 중복(dHash) 검사를 건너뜀 (pip install Pillow 권장)")

    return {
        "passed": len(violations) == 0,
        "dataset_dir": dataset_dir.as_posix(),
        "split_counts": split_counts,
        "record_count": len(records),
        "violation_count": len(violations),
        "violations": violations,
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="train/val/test 혼입 및 라벨 무결성 검증 (Q7)")
    parser.add_argument("--dataset-dir", type=Path, default=Path("data/processed"))
    parser.add_argument("--manifest", type=Path, default=Path(__file__).with_name("manifest.json"))
    parser.add_argument("--allow-public-test", action="store_true", help="디버그 전용 예외 플래그")
    parser.add_argument("--dhash-threshold", type=int, default=4)
    parser.add_argument("--require-test-non-empty", action="store_true")
    parser.add_argument("--report-out", type=Path, default=None)
    parser.add_argument('--workers', type=int, default=1, help='Bounded image-check threads; checks and ordering stay identical')
    args = parser.parse_args(argv)

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    num_classes = len(manifest["canonical_classes"])
    result = run_validation(
        args.dataset_dir,
        num_classes=num_classes,
        allow_public_test=args.allow_public_test,
        dhash_threshold=args.dhash_threshold,
        require_test_non_empty=args.require_test_non_empty,
        workers=args.workers,
    )

    if args.report_out:
        args.report_out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"[{'PASS' if result['passed'] else 'FAIL'}] split_counts={result['split_counts']} "
        f"| violations={result['violation_count']}"
    )
    for w in result["warnings"]:
        print(f"  [WARN] {w}")
    for v in result["violations"][:50]:
        print(f"  [VIOLATION] {v['check']}: {v['detail']}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
