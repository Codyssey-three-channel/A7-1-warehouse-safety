"""판정 부품을 장면 묶음으로 재는 명령.

    uv run python -m zonecheck.evalkit --split practice --count 40
    uv run python -m zonecheck.evalkit --scenes data/scenes --judge bottom-edge
    uv run python -m zonecheck.evalkit --scenes data/scenes --judge bottom-edge --pred grounding-dino-tiny

`--pred`는 장면 폴더에 저장된 예측(pred.<모델>*.json)을 탐지 결과로 꽂아 질문 4·5까지 본다. ref: D-08의 결정 4번

연습용 시드의 결과만 보고 조정한다. 평가용 시드(--split evaluation)는 조정을 끝낸 뒤 숫자를 낼 때만 쓴다
(docs/evaluation.md, AGENTS.md의 '평가용 자료로 조정하지 않는다').
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from zonecheck.evalkit.dataset import load_scenes
from zonecheck.evalkit.scoring import score
from zonecheck.evalkit.synthetic import iter_scenes
from zonecheck.judge.aligned import AlignedFilter
from zonecheck.judge.detect import Detection, DetectionJudge, StoredDetector, photo_key
from zonecheck.judge.floor import BottomEdgeJudge, ScreenJudge
from zonecheck.judge.inspector import BasicInspector

JUDGES = {"bottom-edge": BottomEdgeJudge, "screen": ScreenJudge}


def stored_predictions(root: Path, model: str) -> StoredDetector:
    """scene.json이 있는 장면 폴더들의 예측 파일을 모아 저장된 탐지로 만든다. 예측이 없는 장면이 있으면 멈춘다."""
    root = Path(root)
    folders = [root] if (root / "scene.json").is_file() else sorted(f.parent for f in root.glob("*/scene.json"))
    photos: dict[str, list[Detection]] = {}
    for folder in folders:
        files = sorted(folder.glob(f"pred.{model}*.json"))
        if len(files) != 1:
            raise ValueError(f"{folder}: pred.{model}*.json이 하나여야 하는데 {len(files)}개다")
        for name, photo in json.loads(files[0].read_text(encoding="utf-8"))["images"].items():
            image = cv2.imdecode(np.fromfile(str(folder / name), dtype=np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                raise ValueError(f"사진을 읽지 못했다: {folder / name}")
            photos[photo_key(image)] = [Detection(b["cls"], tuple(b["xyxy"]), b["score"]) for b in photo["boxes"]]
    return StoredDetector(model, photos)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m zonecheck.evalkit", description="판정 부품을 장면 묶음으로 잰다")
    p.add_argument("--split", choices=("practice", "evaluation"), default="practice", help="합성 장면의 시드 묶음")
    p.add_argument("--count", type=int, default=40, help="합성 장면 수")
    p.add_argument("--start", type=int, default=0, help="시드 묶음에서 몇 번째부터")
    p.add_argument("--scenes", help="합성 장면 대신 읽을 장면 폴더(안에 scene.json이 든 폴더들)")
    p.add_argument("--judge", default="bottom-edge,screen", help="쉼표로 나눈 판정 자리 이름: " + ", ".join(JUDGES))
    p.add_argument("--pred", help="장면 폴더에 저장된 예측의 모델 이름. --scenes와 함께 쓴다")
    p.add_argument("--out", help="결과를 쓸 폴더. 비우면 화면에만 낸다")
    a = p.parse_args(argv)

    names = [n.strip() for n in a.judge.split(",") if n.strip()]
    unknown = [n for n in names if n not in JUDGES]
    if unknown:
        p.error(f"모르는 판정 자리: {', '.join(unknown)}")

    if a.pred and not a.scenes:
        p.error("--pred는 --scenes와 함께 쓴다")
    try:
        items = DetectionJudge(stored_predictions(Path(a.scenes), a.pred)) if a.pred else None
    except (OSError, ValueError) as error:
        p.error(str(error))

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows 기본 인코딩은 en-dash를 못 쓴다

    if a.scenes:
        data = f"장면 폴더 {a.scenes}"
    else:
        data = f"합성 장면, {a.split} 시드의 {a.start}번째부터 {a.count}개"
    head = [f"자료: {data}", f"잰 때: {datetime.now():%Y-%m-%d %H:%M}"]
    if not a.scenes and a.split == "evaluation":
        head.append("평가용 시드다. 이 결과를 보고 부품이나 임계값을 고치지 않는다.")

    parts = ["\n".join(head)]
    dicts = {}
    for name in names:
        scenes = load_scenes(a.scenes) if a.scenes else iter_scenes(a.split, a.count, start=a.start)
        inspector = BasicInspector(AlignedFilter(), JUDGES[name](), items)
        report = score(inspector, scenes)
        parts.append(f"# 판정 자리: {name}\n\n{report.to_text()}")
        dicts[name] = report.to_dict(with_rows=True)
    text = "\n\n".join(parts) + "\n"
    print(text)

    if a.out:
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        (out / f"eval-{stamp}.md").write_text(text, encoding="utf-8")
        (out / f"eval-{stamp}.json").write_text(json.dumps(dicts, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"저장: {out / f'eval-{stamp}.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
