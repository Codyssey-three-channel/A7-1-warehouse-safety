#!/usr/bin/env python3
"""데이터셋 라벨 매핑·병합 CLI (YOLO & AI-Hub 510 JSON -> 통합 6클래스 YOLO, Q7/Q37/Q42).

핵심 규칙:
- 통합 클래스(manifest.json): 0=person, 1=cardboard_box, 2=wood_crate,
  3=fire_extinguisher, 4=jerrycan, 5=hand_cart
- AI-Hub 「물류창고 내 작업 안전(dataSetSn=510)」 공식 JSON 구조 지원:
  - `"Raw data Info."`: `resolution: [W, H]`, `location_ID`, `situation_ID`
  - `"Learning data info."`: `annotation: [{class_id, type: "box"|"polygon", coord: [...]}]`
  - 기본 매핑: WO-01/WO-02→person, WO-05/WO-06/WO-07→hand_cart,
    SO-03→cardboard_box, SO-12→fire_extinguisher
  - 옵션: `--include-aihub-group-boxes` (SO-02 포함), `--aihub-situations UC-18,UC-20`,
    `--max-aihub-images N`
  - `location_ID` 기반 결정론적 `train`/`val` 그룹 분할 (동일 창고 프레임 유출 방지)
- 공개 데이터셋·합성 데이터셋은 **절대 `test` 분할에 배정하지 않음** (`train`/`val` 전용).
- `test` 평가셋은 `--real-eval-dir` (직접 촬영 실촬영 데이터) 경로로만 별도 주입한다.
- SHA-256 중복 제거 및 `image-search/` 참고 전용 폴더 즉시 차단.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop scripts/dataset/remap_and_merge.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def normalize_label(name: str) -> str:
    return re.sub(r"[\s_\-]+", " ", name.strip().lower())


def build_alias_lookup(
    manifest: dict[str, Any],
    *,
    include_aihub_group_boxes: bool = False,
) -> tuple[list[str], dict[str, int]]:
    canonical: list[str] = manifest["canonical_classes"]
    class_to_id = {name: idx for idx, name in enumerate(canonical)}
    lookup: dict[str, int] = {}
    for target_name, aliases in manifest["class_aliases"].items():
        if target_name not in class_to_id:
            raise ValueError(f"class_aliases에 알 수 없는 canonical 클래스: {target_name}")
        target_id = class_to_id[target_name]
        lookup[normalize_label(target_name)] = target_id
        for alias in aliases:
            lookup[normalize_label(alias)] = target_id

    if include_aihub_group_boxes:
        for opt_alias, cfg in manifest.get("optional_aihub_aliases", {}).items():
            target_name = cfg["target_class"]
            if target_name in class_to_id:
                lookup[normalize_label(opt_alias)] = class_to_id[target_name]

    return canonical, lookup


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_yolo_data_names(dataset_dir: Path) -> dict[int, str]:
    """외부 PyYAML 없이 Roboflow `data.yaml`의 `names:` 블록을 단순 파싱."""
    yaml_path = dataset_dir / "data.yaml"
    if not yaml_path.exists():
        raise FileNotFoundError(f"data.yaml을 찾을 수 없습니다: {yaml_path}")
    text = yaml_path.read_text(encoding="utf-8")

    m_inline = re.search(r"(?m)^names\s*:\s*\[([^\]]+)\]", text)
    if m_inline:
        raw_items = [x.strip().strip("'\"") for x in m_inline.group(1).split(",") if x.strip()]
        return {idx: name for idx, name in enumerate(raw_items)}

    names: dict[int, str] = {}
    in_names = False
    list_idx = 0
    for line in text.splitlines():
        if re.match(r"^names\s*:\s*$", line):
            in_names = True
            continue
        if in_names:
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if not line.startswith((" ", "\t")):
                break
            m_list = re.match(r"^\s*-\s*(.+)$", line)
            m_map = re.match(r"^\s*(\d+)\s*:\s*(.+)$", line)
            if m_list:
                names[list_idx] = m_list.group(1).strip().strip("'\"")
                list_idx += 1
            elif m_map:
                names[int(m_map.group(1))] = m_map.group(2).strip().strip("'\"")
    if not names:
        raise ValueError(f"data.yaml에서 names 목록을 파싱하지 못했습니다: {yaml_path}")
    return names


def clamp_norm_bbox(xc: float, yc: float, w: float, h: float) -> tuple[float, float, float, float] | None:
    x1 = max(0.0, min(1.0, xc - w / 2.0))
    y1 = max(0.0, min(1.0, yc - h / 2.0))
    x2 = max(0.0, min(1.0, xc + w / 2.0))
    y2 = max(0.0, min(1.0, yc + h / 2.0))
    nw, nh = x2 - x1, y2 - y1
    if nw <= 0.0 or nh <= 0.0:
        return None
    return ((x1 + x2) / 2.0, (y1 + y2) / 2.0, nw, nh)


def _xywh_px_to_yolo(
    x: float, y: float, bw: float, bh: float, width: float, height: float
) -> tuple[float, float, float, float] | None:
    return clamp_norm_bbox(
        (x + bw / 2.0) / width,
        (y + bh / 2.0) / height,
        bw / width,
        bh / height,
    )


def _polygon_px_to_yolo(
    pts: list[Any], width: float, height: float
) -> tuple[float, float, float, float] | None:
    if len(pts) < 6:
        return None
    xs = [float(pts[i]) for i in range(0, len(pts) - 1, 2)]
    ys = [float(pts[i]) for i in range(1, len(pts), 2)]
    if not xs or not ys:
        return None
    x1, x2, y1, y2 = min(xs), max(xs), min(ys), max(ys)
    return clamp_norm_bbox(
        ((x1 + x2) / 2.0) / width,
        ((y1 + y2) / 2.0) / height,
        (x2 - x1) / width,
        (y2 - y1) / height,
    )


def parse_aihub_annotations(
    json_path: Path,
    lookup: dict[str, int],
    dropped_classes: collections.Counter[str],
    *,
    allowed_situations: set[str] | None = None,
) -> tuple[list[tuple[int, float, float, float, float]], dict[str, Any], str | None]:
    """AI-Hub 510 공식 JSON(및 일반 COCO형 JSON fallback) 파싱.

    반환: (yolo_rows, meta_info, skip_or_error_reason)
    """
    data = json.loads(json_path.read_text(encoding="utf-8"))
    meta_info: dict[str, Any] = {
        "location_id": None,
        "situation_id": None,
        "situation_description": None,
        "process_id": None,
        "raw_class_ids": [],
    }

    # --- A) AI-Hub dataSetSn=510 공식 스키마 ---
    raw_info = data.get("Raw data Info.")
    learn_info = data.get("Learning data info.")
    if isinstance(raw_info, dict) and isinstance(learn_info, dict):
        res = raw_info.get("resolution")
        if not (isinstance(res, list) and len(res) == 2 and res[0] and res[1]):
            return [], meta_info, f"missing_resolution:{json_path.name}"
        width, height = float(res[0]), float(res[1])
        location_id = raw_info.get("location_ID")
        situation_id = raw_info.get("situation_ID")
        meta_info = {
            "location_id": str(location_id) if location_id else None,
            "situation_id": str(situation_id).upper() if situation_id else None,
            "situation_description": raw_info.get("situation_description"),
            "process_id": str(raw_info.get("process_ID")).upper() if raw_info.get("process_ID") else None,
            "raw_class_ids": [],
        }
        if allowed_situations and meta_info["situation_id"] not in allowed_situations:
            return [], meta_info, "filtered_situation"

        raw_class_ids_seen: list[str] = []
        yolo_rows: list[tuple[int, float, float, float, float]] = []
        for ann in learn_info.get("annotation", []):
            if not isinstance(ann, dict):
                continue
            raw_cls = ann.get("class_id") or ann.get("class_ID") or ann.get("class_name")
            if not raw_cls:
                dropped_classes["<missing_class>"] += 1
                continue
            raw_cls_str = str(raw_cls)
            raw_cls_upper = raw_cls_str.upper()
            if raw_cls_upper not in raw_class_ids_seen:
                raw_class_ids_seen.append(raw_cls_upper)
            mapped_id = lookup.get(normalize_label(raw_cls_str))
            if mapped_id is None:
                dropped_classes[raw_cls_str] += 1
                continue
            ann_type = str(ann.get("type", "")).strip().lower()
            coord = ann.get("coord")
            norm = None
            if ann_type == "box" and isinstance(coord, list) and len(coord) == 4:
                x, y, bw, bh = map(float, coord)
                norm = _xywh_px_to_yolo(x, y, bw, bh, width, height)
            elif ann_type == "polygon" and isinstance(coord, list):
                norm = _polygon_px_to_yolo(coord, width, height)
            elif isinstance(ann.get("bbox"), list) and len(ann["bbox"]) == 4:
                x, y, bw, bh = map(float, ann["bbox"])
                norm = _xywh_px_to_yolo(x, y, bw, bh, width, height)
            if norm:
                yolo_rows.append((mapped_id, *norm))
        meta_info["raw_class_ids"] = raw_class_ids_seen
        return yolo_rows, meta_info, None

    # --- B) 일반 AI-Hub / COCO 스타일 Fallback ---
    width_opt: float | None = None
    height_opt: float | None = None
    if isinstance(data.get("image"), dict):
        width_opt = data["image"].get("width")
        height_opt = data["image"].get("height")
    elif isinstance(data.get("images"), list) and data["images"]:
        width_opt = data["images"][0].get("width")
        height_opt = data["images"][0].get("height")
    elif isinstance(data.get("resolution"), (list, tuple)) and len(data["resolution"]) == 2:
        width_opt, height_opt = data["resolution"][0], data["resolution"][1]

    if not width_opt or not height_opt:
        return [], meta_info, f"missing_image_size:{json_path.name}"
    width, height = float(width_opt), float(height_opt)

    cat_map: dict[Any, str] = {}
    for cat in data.get("categories", []):
        if isinstance(cat, dict) and "id" in cat and "name" in cat:
            cat_map[cat["id"]] = str(cat["name"])

    yolo_rows = []
    for ann in data.get("annotations", []):
        if not isinstance(ann, dict):
            continue
        raw_name = (
            ann.get("class_name")
            or ann.get("class_id")
            or ann.get("category_name")
            or ann.get("name")
        )
        if not raw_name and ann.get("category_id") in cat_map:
            raw_name = cat_map[ann["category_id"]]
        if not raw_name:
            dropped_classes["<missing_class>"] += 1
            continue
        mapped_id = lookup.get(normalize_label(str(raw_name)))
        if mapped_id is None:
            dropped_classes[str(raw_name)] += 1
            continue

        box = ann.get("bbox") or ann.get("box")
        if isinstance(box, list) and len(box) == 4:
            x, y, bw, bh = map(float, box)
            norm = _xywh_px_to_yolo(x, y, bw, bh, width, height)
            if norm:
                yolo_rows.append((mapped_id, *norm))
        elif isinstance(ann.get("polygon"), list):
            norm = _polygon_px_to_yolo(ann["polygon"], width, height)
            if norm:
                yolo_rows.append((mapped_id, *norm))
    return yolo_rows, meta_info, None


def assert_not_reference_dir(path: Path) -> None:
    resolved_parts = {p.lower() for p in path.resolve().parts}
    if "image-search" in resolved_parts:
        raise ValueError(
            f"저작권 참고 전용 폴더(image-search/) 데이터는 병합·학습·평가에 사용할 수 없습니다: {path}"
        )


def deterministic_split(key: str, val_ratio: float) -> str:
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    bucket = int(digest[:8], 16) / 0xFFFFFFFF
    return "val" if bucket < val_ratio else "train"


def write_yolo_label(out_label: Path, rows: list[tuple[int, float, float, float, float]]) -> None:
    out_label.parent.mkdir(parents=True, exist_ok=True)
    content = "\n".join(f"{cid} {xc:.6f} {yc:.6f} {w:.6f} {h:.6f}" for cid, xc, yc, w, h in rows)
    out_label.write_text(content + ("\n" if content else ""), encoding="utf-8")


def write_dataset_yaml(out_dir: Path, canonical: list[str]) -> Path:
    lines = [
        f"path: {out_dir.resolve().as_posix()}",
        "train: train/images",
        "val: val/images",
        "test: test/images",
        f"nc: {len(canonical)}",
        "names:",
    ]
    for idx, name in enumerate(canonical):
        lines.append(f"  {idx}: {name}")
    yaml_path = out_dir / "dataset.yaml"
    yaml_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return yaml_path


def process_yolo_dir(
    src_dir: Path,
    *,
    dataset_id: str,
    origin: str,
    is_synthetic: bool,
    license_name: str,
    capture_group: str | None,
    force_split: str | None,
    val_ratio: float,
    lookup: dict[str, int],
    out_dir: Path,
    seen_hashes: dict[str, str],
    records: list[dict[str, Any]],
    dropped_classes: collections.Counter[str],
    class_counts: dict[str, collections.Counter[int]],
    errors: list[str],
) -> None:
    assert_not_reference_dir(src_dir)
    if is_synthetic and force_split == "test":
        raise ValueError("Q7 위반: is_synthetic=true 데이터는 test 분할로 병합할 수 없습니다.")
    if origin == "public" and force_split == "test":
        raise ValueError("Q7 위반: 공개 데이터셋(origin=public)은 test 분할로 병합할 수 없습니다.")

    src_names = parse_yolo_data_names(src_dir)
    split_candidates = [
        ("train", "train"),
        ("valid", "val"),
        ("val", "val"),
        ("test", "train"),  # 공개/합성 원본 test 폴더는 train으로 흡수 (Q7)
    ]
    if force_split == "test":
        split_candidates = [("train", "test"), ("valid", "test"), ("val", "test"), ("test", "test")]
        if (src_dir / "images").exists():
            split_candidates.append(("", "test"))

    found_any = False
    for sub, target_split_default in split_candidates:
        base = src_dir / sub if sub else src_dir
        img_dir = base / "images"
        lbl_dir = base / "labels"
        if not img_dir.exists():
            continue
        found_any = True
        for img_path in sorted(img_dir.rglob("*")):
            if not (img_path.is_file() and img_path.suffix.lower() in IMAGE_EXTS):
                continue
            digest = sha256_file(img_path)
            if digest in seen_hashes:
                continue
            target_split = force_split if force_split else target_split_default
            if target_split not in ("train", "val", "test"):
                target_split = deterministic_split(digest, val_ratio)
            if (is_synthetic or origin == "public") and target_split == "test":
                target_split = "train"

            rel_lbl = img_path.relative_to(img_dir).with_suffix(".txt")
            lbl_path = lbl_dir / rel_lbl
            rows: list[tuple[int, float, float, float, float]] = []
            if lbl_path.exists():
                for lineno, line in enumerate(lbl_path.read_text(encoding="utf-8").splitlines(), 1):
                    line = line.strip()
                    if not line:
                        continue
                    parts = line.split()
                    if len(parts) < 5:
                        errors.append(f"malformed_label:{lbl_path.name}:{lineno}")
                        continue
                    try:
                        raw_cid = int(float(parts[0]))
                        xc, yc, bw, bh = map(float, parts[1:5])
                    except ValueError:
                        errors.append(f"non_numeric_label:{lbl_path.name}:{lineno}")
                        continue
                    raw_name = src_names.get(raw_cid)
                    if raw_name is None:
                        dropped_classes[f"<unknown_id:{raw_cid}>"] += 1
                        continue
                    mapped_id = lookup.get(normalize_label(raw_name))
                    if mapped_id is None:
                        dropped_classes[raw_name] += 1
                        continue
                    norm = clamp_norm_bbox(xc, yc, bw, bh)
                    if norm is None:
                        errors.append(f"invalid_bbox:{lbl_path.name}:{lineno}")
                        continue
                    rows.append((mapped_id, *norm))
                    class_counts[target_split][mapped_id] += 1

            sample_id = f"{dataset_id}_{digest[:12]}"
            dest_img = out_dir / target_split / "images" / f"{sample_id}{img_path.suffix.lower()}"
            dest_lbl = out_dir / target_split / "labels" / f"{sample_id}.txt"
            dest_img.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(img_path, dest_img)
            write_yolo_label(dest_lbl, rows)

            seen_hashes[digest] = target_split
            records.append(
                {
                    "sample_id": sample_id,
                    "sha256": digest,
                    "split": target_split,
                    "image_rel_path": dest_img.relative_to(out_dir).as_posix(),
                    "label_rel_path": dest_lbl.relative_to(out_dir).as_posix(),
                    "source_dataset": dataset_id,
                    "source_path": img_path.as_posix(),
                    "origin": origin,
                    "is_synthetic": is_synthetic,
                    "license": license_name,
                    "capture_group": capture_group,
                    "box_count": len(rows),
                }
            )
    if not found_any:
        errors.append(f"no_split_images_found:{src_dir}")


def process_aihub_dir(
    src_dir: Path,
    *,
    dataset_id: str,
    license_name: str,
    val_ratio: float,
    lookup: dict[str, int],
    out_dir: Path,
    seen_hashes: dict[str, str],
    records: list[dict[str, Any]],
    dropped_classes: collections.Counter[str],
    class_counts: dict[str, collections.Counter[int]],
    errors: list[str],
    allowed_situations: set[str] | None = None,
    keep_empty_situations: set[str] | None = None,
    situation_counts: collections.Counter[str] | None = None,
    so22_candidates: list[dict[str, Any]] | None = None,
    max_images: int | None = None,
) -> None:
    assert_not_reference_dir(src_dir)
    json_by_stem: dict[str, Path] = {
        p.stem: p for p in src_dir.rglob("*.json") if p.name != "source_meta.json"
    }
    added = 0
    for img_path in sorted(src_dir.rglob("*")):
        if max_images is not None and added >= max_images:
            break
        if not (img_path.is_file() and img_path.suffix.lower() in IMAGE_EXTS):
            continue
        jpath = json_by_stem.get(img_path.stem)
        if jpath is None:
            continue
        digest = sha256_file(img_path)
        if digest in seen_hashes:
            continue
        rows, meta_info, reason = parse_aihub_annotations(
            jpath,
            lookup,
            dropped_classes,
            allowed_situations=allowed_situations,
        )
        if reason == "filtered_situation":
            continue
        if reason:
            errors.append(reason)
            continue

        sit_id = meta_info.get("situation_id")
        raw_ids = meta_info.get("raw_class_ids") or []
        if so22_candidates is not None and "SO-22" in raw_ids:
            so22_candidates.append(
                {
                    "stem": img_path.stem,
                    "source_path": img_path.as_posix(),
                    "json_path": jpath.as_posix(),
                    "location_id": meta_info.get("location_id"),
                    "situation_id": sit_id,
                    "raw_class_ids": raw_ids,
                }
            )

        is_negative_bg = False
        if not rows:
            if keep_empty_situations and sit_id in keep_empty_situations:
                is_negative_bg = True
            else:
                continue

        # 동일 창고(location_ID) 프레임이 train/val 양쪽에 섞이지 않도록 그룹 분할
        loc_id = meta_info.get("location_id")
        capture_group = f"aihub_{loc_id}" if loc_id else None
        split_key = f"loc:{loc_id}" if loc_id else digest
        target_split = deterministic_split(split_key, val_ratio)  # Q7: train/val only

        for cid, *_ in rows:
            class_counts[target_split][cid] += 1
        if situation_counts is not None and sit_id:
            situation_counts[sit_id] += 1

        sample_id = f"{dataset_id}_{digest[:12]}"
        dest_img = out_dir / target_split / "images" / f"{sample_id}{img_path.suffix.lower()}"
        dest_lbl = out_dir / target_split / "labels" / f"{sample_id}.txt"
        dest_img.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(img_path, dest_img)
        write_yolo_label(dest_lbl, rows)

        seen_hashes[digest] = target_split
        records.append(
            {
                "sample_id": sample_id,
                "sha256": digest,
                "split": target_split,
                "image_rel_path": dest_img.relative_to(out_dir).as_posix(),
                "label_rel_path": dest_lbl.relative_to(out_dir).as_posix(),
                "source_dataset": dataset_id,
                "source_path": img_path.as_posix(),
                "origin": "public",
                "is_synthetic": False,
                "license": license_name,
                "capture_group": capture_group,
                "situation_id": sit_id,
                "is_negative_background": is_negative_bg,
                "box_count": len(rows),
            }
        )
        added += 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="라벨 매핑·병합 도구 (Q7/Q37/Q42)")
    parser.add_argument("--manifest", type=Path, default=Path(__file__).with_name("manifest.json"))
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--synthetic-dir", type=Path, default=None, help="합성 데이터셋 폴더(train 전용)")
    parser.add_argument("--real-eval-dir", type=Path, default=None, help="직접 촬영 평가셋 폴더(test 전용)")
    parser.add_argument(
        "--real-eval-group",
        default="lab_warehouse_eval",
        help="직접 촬영 평가셋의 장소/시간 분리 그룹 태그 (예: site_roomB_2026-12-25)",
    )
    parser.add_argument("--out-dir", type=Path, default=Path("data/processed"))
    parser.add_argument("--val-ratio", type=float, default=0.15, help="AI-Hub location_ID 분할 시 val 비율")
    parser.add_argument(
        "--include-aihub-group-boxes",
        action="store_true",
        help="AI-Hub SO-02(적재물류 그룹)를 cardboard_box에 포함 (기본: 제외)",
    )
    parser.add_argument(
        "--aihub-situations",
        default=None,
        help="AI-Hub situation_ID 필터 (쉼표 구분, 예: UA-02,UA-04,UC-18,UC-19,UC-20)",
    )
    parser.add_argument(
        "--keep-empty-for-situations",
        default=None,
        help="매핑 객체가 0개인 음성(배경) 프레임을 빈 라벨(.txt)로 보존할 AI-Hub situation_ID 목록 (예: UC-18)",
    )
    parser.add_argument(
        "--max-aihub-images",
        type=int,
        default=None,
        help="AI-Hub 최대 병합 이미지 수 제한 (베이스라인 경량 실험용)",
    )
    args = parser.parse_args(argv)

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    canonical, lookup = build_alias_lookup(
        manifest, include_aihub_group_boxes=args.include_aihub_group_boxes
    )
    allowed_situations: set[str] | None = None
    if args.aihub_situations:
        allowed_situations = {s.strip().upper() for s in args.aihub_situations.split(",") if s.strip()}
    keep_empty_situations: set[str] | None = None
    if args.keep_empty_for_situations:
        keep_empty_situations = {
            s.strip().upper() for s in args.keep_empty_for_situations.split(",") if s.strip()
        }

    args.out_dir.mkdir(parents=True, exist_ok=True)
    for split in ("train", "val", "test"):
        (args.out_dir / split / "images").mkdir(parents=True, exist_ok=True)
        (args.out_dir / split / "labels").mkdir(parents=True, exist_ok=True)

    seen_hashes: dict[str, str] = {}
    records: list[dict[str, Any]] = []
    dropped_classes: collections.Counter[str] = collections.Counter()
    situation_counts: collections.Counter[str] = collections.Counter()
    so22_candidates: list[dict[str, Any]] = []
    class_counts: dict[str, collections.Counter[int]] = {
        "train": collections.Counter(),
        "val": collections.Counter(),
        "test": collections.Counter(),
    }
    errors: list[str] = []

    for entry in manifest["datasets"]:
        src = args.raw_dir / entry["id"]
        if not src.exists():
            print(f"[SKIP] 미존재: {src}")
            continue
        if entry["expected_format"] in ("aihub_json", "aihub_510_json"):
            process_aihub_dir(
                src,
                dataset_id=entry["id"],
                license_name=entry["license"],
                val_ratio=args.val_ratio,
                lookup=lookup,
                out_dir=args.out_dir,
                seen_hashes=seen_hashes,
                records=records,
                dropped_classes=dropped_classes,
                class_counts=class_counts,
                errors=errors,
                allowed_situations=allowed_situations,
                keep_empty_situations=keep_empty_situations,
                situation_counts=situation_counts,
                so22_candidates=so22_candidates,
                max_images=args.max_aihub_images,
            )
        else:
            process_yolo_dir(
                src,
                dataset_id=entry["id"],
                origin="public",
                is_synthetic=False,
                license_name=entry["license"],
                capture_group=None,
                force_split=None,
                val_ratio=args.val_ratio,
                lookup=lookup,
                out_dir=args.out_dir,
                seen_hashes=seen_hashes,
                records=records,
                dropped_classes=dropped_classes,
                class_counts=class_counts,
                errors=errors,
            )

    if args.synthetic_dir is not None:
        if not args.synthetic_dir.exists():
            print(f"[ERROR] 합성 폴더 없음: {args.synthetic_dir}", file=sys.stderr)
            return 1
        process_yolo_dir(
            args.synthetic_dir,
            dataset_id="synthetic_custom",
            origin="synthetic",
            is_synthetic=True,
            license_name="internal_synthetic",
            capture_group="synthetic",
            force_split="train",
            val_ratio=0.0,
            lookup=lookup,
            out_dir=args.out_dir,
            seen_hashes=seen_hashes,
            records=records,
            dropped_classes=dropped_classes,
            class_counts=class_counts,
            errors=errors,
        )

    if args.real_eval_dir is not None:
        if not args.real_eval_dir.exists():
            print(f"[ERROR] 실촬영 평가셋 폴더 없음: {args.real_eval_dir}", file=sys.stderr)
            return 1
        process_yolo_dir(
            args.real_eval_dir,
            dataset_id="real_capture_eval",
            origin="real_capture",
            is_synthetic=False,
            license_name="internal_capture",
            capture_group=args.real_eval_group,
            force_split="test",
            val_ratio=0.0,
            lookup=lookup,
            out_dir=args.out_dir,
            seen_hashes=seen_hashes,
            records=records,
            dropped_classes=dropped_classes,
            class_counts=class_counts,
            errors=errors,
        )

    yaml_path = write_dataset_yaml(args.out_dir, canonical)
    manifest_out = args.out_dir / "manifest_records.jsonl"
    manifest_out.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + ("\n" if records else ""),
        encoding="utf-8",
    )

    so22_out = None
    if so22_candidates:
        so22_path = args.out_dir / "review_candidates_so22.jsonl"
        so22_path.write_text(
            "\n".join(json.dumps(c, ensure_ascii=False) for c in so22_candidates) + "\n",
            encoding="utf-8",
        )
        so22_out = so22_path.as_posix()

    negative_bg_count = sum(1 for r in records if r.get("is_negative_background"))
    split_image_counts = dict(collections.Counter(r["split"] for r in records))
    report = {
        "total_images": len(records),
        "split_image_counts": split_image_counts,
        "negative_background_count": negative_bg_count,
        "class_box_counts": {
            sp: {canonical[cid]: cnt for cid, cnt in sorted(counter.items())}
            for sp, counter in class_counts.items()
        },
        "aihub_situation_counts": dict(situation_counts.most_common()),
        "dropped_classes": dict(dropped_classes.most_common()),
        "include_aihub_group_boxes": args.include_aihub_group_boxes,
        "aihub_situations_filter": sorted(allowed_situations) if allowed_situations else None,
        "keep_empty_for_situations": sorted(keep_empty_situations) if keep_empty_situations else None,
        "review_candidates": {
            "SO-22_count": len(so22_candidates),
            "SO-22_jsonl": so22_out,
        },
        "error_count": len(errors),
        "errors_sample": errors[:50],
        "dataset_yaml": yaml_path.as_posix(),
        "manifest_records": manifest_out.as_posix(),
    }
    report_path = args.out_dir / "remap_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[OK] 병합 완료: 총 {len(records)}장 | 분할={split_image_counts}")
    print(f"     dataset.yaml    : {yaml_path}")
    print(f"     manifest_records: {manifest_out}")
    print(f"     remap_report    : {report_path}")
    if dropped_classes:
        print(f"     미매핑 제외 클래스(상위 10): {dropped_classes.most_common(10)}")
    if errors:
        print(f"[WARN] 파싱 경고/오류 {len(errors)}건 (remap_report.json 확인)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
