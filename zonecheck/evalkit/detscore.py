"""물건 탐지를 상자 정답(boxes.json)으로 채점한다. 질문 4·5(종류, 개수)를 맡을 탐지를 견주는 데 쓴다. ref: D-08

정답은 장면 폴더의 boxes.json에서 저장소 주인이 확정한 사진(status=confirmed)만 쓴다. 예측은 같은 폴더의
pred.<모델>.json이다(tools/label/boxes.py). 같은 사진, 같은 규칙으로 모델끼리 견준다.

    uv run python -m zonecheck.evalkit.detscore data/scenes/gen-01-ais --pred grounding-dino-tiny-onnx/model

세는 것(사진 단위, 종류마다)
- 놓침: 정답 상자 가운데 같은 종류의 예측과 IoU가 기준 이상으로 짝지어지지 않은 것 / 정답 상자 수
- 헛잡음: 예측 상자 가운데 짝이 없는 것 / 예측 상자 수
- 개수 맞음: (사진, 종류)마다 예측 개수가 정답 개수와 같은 비율. 정답과 예측이 모두 0인 짝은 세지 않는다
  (어느 사진에나 대부분의 종류가 없어서, 세면 비율이 저절로 높아진다)

짝짓기는 확신이 높은 예측부터 IoU가 가장 큰 정답과 하나씩 묶는다(COCO의 방식과 같다).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from zonecheck.evalkit.scoring import Rate

CLASSES = ["box", "drum", "cart", "pallet"]  # tools/label/boxes.py와 같다
IOU = 0.5  # 짝으로 볼 겹침 기준(COCO AP50과 같다)


def iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def match(truth: list, pred: list, thr: float = IOU) -> tuple[int, int, int]:
    """한 사진, 한 종류의 (맞힘, 놓침, 헛잡음)."""
    pred = sorted(pred, key=lambda p: -p.get("score", 1.0))
    used = [False] * len(truth)
    tp = 0
    for p in pred:
        best, best_i = thr, -1
        for i, t in enumerate(truth):
            if not used[i]:
                v = iou(p["xyxy"], t["xyxy"])
                if v >= best:
                    best, best_i = v, i
        if best_i >= 0:
            used[best_i] = True
            tp += 1
    return tp, len(truth) - tp, len(pred) - tp


@dataclass
class ClassTally:
    tp: int = 0
    miss: int = 0
    false: int = 0
    count_ok: int = 0
    count_n: int = 0

    def to_dict(self) -> dict:
        return {"miss": Rate(self.miss, self.tp + self.miss).to_dict(),
                "false_detection": Rate(self.false, self.tp + self.false).to_dict(),
                "count_correct": Rate(self.count_ok, self.count_n).to_dict()}


@dataclass
class DetReport:
    model: str
    threshold: float
    images: int = 0
    scenes: list = field(default_factory=list)
    per_class: dict = field(default_factory=lambda: defaultdict(ClassTally))
    missing_pred: list = field(default_factory=list)

    def total(self) -> ClassTally:
        t = ClassTally()
        for c in self.per_class.values():
            t.tp, t.miss, t.false = t.tp + c.tp, t.miss + c.miss, t.false + c.false
            t.count_ok, t.count_n = t.count_ok + c.count_ok, t.count_n + c.count_n
        return t

    def to_dict(self) -> dict:
        return {"model": self.model, "score_threshold": self.threshold, "iou": IOU, "images": self.images,
                "scenes": self.scenes, "missing_pred": self.missing_pred,
                "per_class": {c: self.per_class[c].to_dict() for c in CLASSES if c in self.per_class},
                "all": self.total().to_dict()}

    def text(self) -> str:
        lines = [f"모델 {self.model} · 확신 {self.threshold} 이상 · IoU {IOU} · 사진 {self.images}장 "
                 f"({', '.join(self.scenes)})"]
        if self.missing_pred:
            lines.append(f"예측이 없는 사진 {len(self.missing_pred)}장은 빼고 셌다")
        lines.append("종류      놓침                 헛잡음               개수 맞음")
        rows = [(c, self.per_class[c]) for c in CLASSES if c in self.per_class] + [("전체", self.total())]
        for name, t in rows:
            d = t.to_dict()
            lines.append(f"{name:<8}" + "".join(f"  {_fmt(d[k]):<19}" for k in ("miss", "false_detection", "count_correct")))
        return "\n".join(lines)


def _fmt(r: dict) -> str:
    if not r["n"]:
        return "—"
    lo, hi = r["ci95"]
    return f"{r['rate']:.0%} ({r['k']}/{r['n']}) [{lo:.0%}–{hi:.0%}]"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"images": {}}


def score_scenes(scenes: list[Path], model: str, threshold: float = 0.3, include_drafts: bool = False) -> DetReport:
    rep = DetReport(model=model, threshold=threshold)
    pred_file = "pred." + model.replace("/", "_") + ".json"
    for scene in scenes:
        truth = _load(scene / "boxes.json")["images"]
        pred = _load(scene / pred_file)["images"]
        used = False
        for name, entry in sorted(truth.items()):
            if entry.get("status") != "confirmed" and not include_drafts:
                continue
            if name not in pred:
                rep.missing_pred.append(f"{scene.name}/{name}")
                continue
            used = True
            rep.images += 1
            boxes_p = [b for b in pred[name]["boxes"] if b.get("score", 1.0) >= threshold]
            for c in CLASSES:
                t = [b for b in entry["boxes"] if b["cls"] == c]
                p = [b for b in boxes_p if b["cls"] == c]
                if not t and not p:
                    continue
                tally = rep.per_class[c]
                tp, miss, false = match(t, p)
                tally.tp, tally.miss, tally.false = tally.tp + tp, tally.miss + miss, tally.false + false
                tally.count_n += 1
                tally.count_ok += len(t) == len(p)
        if used:
            rep.scenes.append(scene.name)
    return rep


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m zonecheck.evalkit.detscore", description=__doc__.splitlines()[0])
    ap.add_argument("scenes", nargs="+", type=Path)
    ap.add_argument("--pred", required=True, help="예측을 낸 모델 이름(pred.<이름>.json의 '/'는 '_')")
    ap.add_argument("--threshold", type=float, default=0.3, help="이 확신 이상인 예측만 센다")
    ap.add_argument("--include-drafts", action="store_true",
                    help="확정하지 않은 초안도 정답으로 센다(도구 시험용. 숫자로 보고하지 않는다)")
    ap.add_argument("--json", type=Path, help="결과를 이 파일에도 쓴다")
    args = ap.parse_args(argv)
    rep = score_scenes(args.scenes, args.pred, args.threshold, args.include_drafts)
    sys.stdout.buffer.write((rep.text() + "\n").encode("utf-8"))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(rep.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
