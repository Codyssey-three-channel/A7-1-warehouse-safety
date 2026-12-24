#!/usr/bin/env python3
"""학습된 PyTorch 가중치(.pt) -> ONNX 변환 + weights_sha256 매니페스트 생성기."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop scripts/training/export_onnx.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def build_export_manifest(weights_path: Path, onnx_path: Path, *, imgsz: int, opset: int) -> dict:
    return {
        "source_weights": str(weights_path),
        "source_sha256": sha256_file(weights_path),
        "onnx_path": str(onnx_path),
        "onnx_sha256": sha256_file(onnx_path),
        "imgsz": imgsz,
        "opset": opset,
        "requires_f15_approval": True,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="YOLO .pt -> ONNX 내보내기 및 SHA-256 매니페스트 생성")
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--opset", type=int, default=17)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    if args.dry_run:
        print(json.dumps({"mode": "dry_run", "weights": str(args.weights), "imgsz": args.imgsz, "opset": args.opset}, indent=2))
        return 0
    if not args.weights.exists():
        print(f"[ERROR] 가중치 파일 없음: {args.weights}", file=sys.stderr)
        return 2

    try:
        from ultralytics import YOLO  # type: ignore
    except ImportError:
        print("[ERROR] ultralytics 미설치: ONNX 변환을 위해 ultralytics/onnx 를 설치하세요.", file=sys.stderr)
        return 3

    model = YOLO(str(args.weights))
    exported = Path(model.export(format="onnx", imgsz=args.imgsz, opset=args.opset, simplify=True))
    manifest = build_export_manifest(args.weights, exported, imgsz=args.imgsz, opset=args.opset)
    manifest_path = exported.with_suffix(".manifest.json")
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
