#!/usr/bin/env python3
"""구역 판정 정확도와 변화 감지 게이트의 효과를 잰다.

  # 1) 구역 판정: 합성 장면 + 이상적인 탐지 결과(기하 판정 자체의 오류만 본다)
  python scripts/bench/eval_zone_judgment.py judge --scenes 1000
  # 탐지기가 물체를 놓치거나 박스가 흔들릴 때
  python scripts/bench/eval_zone_judgment.py judge --scenes 1000 --box-jitter 0.05 --miss-rate 0.05

  # 2) 실제 사진 + 설정된 실제 탐지기(DETECTOR_BACKEND). 형식은 docs/change_gate_and_zone_accuracy.md
  python scripts/bench/eval_zone_judgment.py photos --manifest q40.jsonl --report-out runs/yolov8n.json
  # 탐지기 대신 정답 네모로 판정 계산만 재기, 걸침으로 보는 폭(cm)을 바꿔 가며 재기
  python scripts/bench/eval_zone_judgment.py photos --manifest q40.jsonl --true-boxes boxes.jsonl --tolerance 0 5 10 15 20
  # 신뢰도를 바꿔 가며 재기. 신뢰도를 고르는 사진은 평가 사진과 달라야 한다
  python scripts/bench/eval_zone_judgment.py photos --manifest train.jsonl --confidence 0.05 0.1 0.2 0.3 0.4
  # 모델마다 만든 결과를 나란히 본다
  python scripts/bench/eval_zone_judgment.py compare runs/*.json

  # 3) 바닥과 색이 비슷한 물체를 게이트가 놓치는 한계
  python scripts/bench/eval_zone_judgment.py sensitivity --pairs 100

  # 4) 변화 감지 게이트: 추론 생략률과 그 때문에 틀린 판정
  python scripts/bench/eval_zone_judgment.py gate --sequences 6 --frames 40

  # 5) 변화 감지 게이트: 매초 정답이 있는 3D 평가 영상에서 건너뛴 사진과 그때 놓친 변화(약 3분)
  python scripts/bench/eval_zone_judgment.py videos docs/assets/eval_videos

합성 장면의 숫자는 현장 성능이 아니다. mAP나 현장 Recall로 인용하지 않는다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - cheol zonecheck/evalkit/scoring.py (커밋 dd4f949): 정답과 비교해 채점하기.

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (str(ROOT / "backend"), str(ROOT / "scripts" / "bench")):
    if p not in sys.path:
        sys.path.insert(0, p)

import numpy as np  # noqa: E402

import zone_scenes as zs  # noqa: E402
from app.services.change_gate import compare_frames  # noqa: E402
from app.services.geometry import compute_homography, evaluate_zone_detections  # noqa: E402

ALARM = {"VIOLATION_CANDIDATE", "ABSENCE_CANDIDATE", "OVER_QUANTITY", "WRONG_ITEM"}


def ratio(k: int, n: int) -> str:
    """비율과 Wilson 95% 구간."""
    if n == 0:
        return "- (0/0)"
    z, p = 1.96, k / n
    mid, half, den = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)), 1 + z * z / n
    return f"{p:.1%} ({k}/{n}, 95% {max(0, mid - half) / den:.1%}~{(mid + half) / den:.1%})"


def summarize(pairs: list[tuple[str, str, str]]) -> dict[str, dict]:
    """(규칙, 정답, 판정) -> 규칙별 놓침·헛경보·혼동표. BOUNDARY('걸침')는 위반이 아니므로 경보로 세지 않는다."""
    out: dict[str, dict] = {}
    for rule in sorted({r for r, _, _ in pairs}):
        rows = [(t, v) for r, t, v in pairs if r == rule]
        bad, ok = [v for t, v in rows if t in ALARM], [v for t, v in rows if t not in ALARM]
        out[rule] = {
            "missed": sum(v not in ALARM for v in bad),
            "should_alarm": len(bad),
            "false_alarm": sum(v in ALARM for v in ok),
            "should_not_alarm": len(ok),
            "confusion": {f"{t} -> {v}": n for (t, v), n in sorted(Counter(rows).items())},
        }
    return out


def print_summary(summary: dict[str, dict]) -> None:
    for rule, s in summary.items():
        print(f"\n[{rule}]")
        print(f"  놓침   {ratio(s['missed'], s['should_alarm'])}")
        print(f"  헛경보 {ratio(s['false_alarm'], s['should_not_alarm'])}")
        for k, n in s["confusion"].items():
            print(f"    정답 -> 판정: {k}: {n}")


def judge(scene: zs.Scene, detections: list[dict], priority: bool = False) -> list[str]:
    # 보정 순서(좌상, 우상, 우하, 좌하)와 크기만 맞추면 cm 거리는 좌표 원점과 무관하다
    pts = [scene.project(*p) for p in [(-200, 700), (200, 700), (200, 250), (-200, 250)]]
    matrix, _ = compute_homography(pts, 400.0, 450.0)
    return [
        evaluate_zone_detections(
            rule_type=z.rule_type,
            zone_polygon_px=scene.zone_px(z),
            target_classes=[z.target],
            detections=detections,
            homography_matrix=matrix,
            safety_margin_cm=z.safety_margin_cm,
            boundary_tolerance_cm=z.boundary_tolerance_cm,
            expected_qty=z.expected_qty,
            is_priority_safety=priority,
        )["verdict"]
        for z in scene.zones
    ]


def _judge_scene(job: tuple[int, float, float, bool]) -> list[tuple[str, str, str]]:
    seed, jitter, miss, priority = job
    scene = zs.random_scene(seed)
    rng = np.random.default_rng(seed + 10_000_000)
    dets = []
    for d in zs.visible_boxes(scene):
        if rng.random() < miss:
            continue
        x1, y1, x2, y2 = d["bbox_xyxy"]
        e = rng.normal(0, jitter, 4) * [x2 - x1, y2 - y1, x2 - x1, y2 - y1]
        dets.append({**d, "bbox_xyxy": [x1 + e[0], y1 + e[1], x2 + e[2], y2 + e[3]]})
    return [(z.rule_type, zs.truth(z, scene.boxes), v) for z, v in zip(scene.zones, judge(scene, dets, priority))]


# ---- 게이트 ----

CONDITIONS = {
    "고정(잡음만)": {},
    "하루 밝기·색온도 변화": {"drift": True},
    "움직이는 햇빛 띠": {"shadow": True},
    "카메라 흔들림 ±2px": {"shake": 2},
    "바닥과 비슷한 색 물체": {"low_contrast": True},
}


def _gate_sequence(job: tuple[str, int, int, float, int]) -> dict:
    """5분 간격 프레임을 차례로 넣는다. 탐지기는 이상적이라고 가정해 게이트가 만든 오류만 센다."""
    name, seed, frames, activity, max_reuse = job
    cond = CONDITIONS[name]
    rng = np.random.default_rng(seed + 500)
    scene = zs.random_scene(seed)
    if cond.get("low_contrast"):
        scene.boxes = [zs.make_box(rng, b.cls, b.x, b.y, low_contrast_floor=scene.floor) for b in scene.boxes]
    out = Counter()
    anchor = anchor_dets = None
    age = 0
    for i in range(frames):
        if rng.random() < activity:  # 물체 하나가 들어오거나 나가거나 옮겨진다
            old = scene.boxes
            if old and rng.random() < 0.5:
                scene.boxes = [b for b in old if b is not old[rng.integers(len(old))]]
            else:
                x1, y1, x2, y2 = scene.zones[rng.integers(3)].rect
                cls = ["cardboard_box", "hand_cart", "jerrycan"][rng.integers(3)]
                floor = scene.floor if cond.get("low_contrast") else None
                scene.boxes = [*old, zs.make_box(rng, cls, rng.uniform(x1, x2), rng.uniform(y1, y2), low_contrast_floor=floor)]
        phase = 2 * math.pi * i / 288
        frame = zs.render(
            scene,
            noise_seed=seed * 1000 + i,
            gain=1 + 0.3 * math.sin(phase) if cond.get("drift") else 1.0,
            warmth=0.05 * math.sin(phase) if cond.get("drift") else 0.0,
            shift=tuple(int(v) for v in rng.integers(-cond["shake"], cond["shake"] + 1, 2)) if cond.get("shake") else (0, 0),
            shadow_x=(i * 25) % 1280 if cond.get("shadow") else None,
        )
        out["frames"] += 1
        same = bool(anchor) and age < max_reuse and compare_frames(anchor, frame).unchanged
        # 다른 물체에 다 가려 탐지 결과가 그대로인 변화는 탐지기를 돌려도 모르므로 세지 않는다
        dets = zs.visible_boxes(scene)
        changed_since_anchor = anchor is not None and anchor_dets != dets
        out["changed"] += changed_since_anchor
        if same:
            age += 1
            out["skipped"] += 1
            if changed_since_anchor:
                out["stale"] += 1
                out["wrong_verdict"] += judge(scene, anchor_dets) != judge(scene, dets)
        else:
            anchor, anchor_dets, age = frame, dets, 0
    return {"condition": name, **out}


CONTRASTS = (4, 8, 12, 16, 24)


def _sensitivity(seed: int) -> list[tuple[int, bool]]:
    """빈 바닥에 말통 크기 물체 하나를 놓은 한 쌍. 바닥과의 밝기 차이마다 게이트가 놓치는지 본다."""
    rng = np.random.default_rng(seed + 900)
    scene = zs.random_scene(seed)
    scene.boxes = []
    before = zs.render(scene, noise_seed=seed)
    x1, y1, x2, y2 = scene.zones[0].rect
    box = zs.make_box(rng, "jerrycan", rng.uniform(x1, x2), rng.uniform(y1, y2))
    out = []
    for delta in CONTRASTS:
        # 윗면이 바닥보다 delta만큼 밝고, 옆면 음영도 바닥색 근처가 되게 균일한 색으로 그린다
        scene.boxes = [box]
        box.color = tuple(v + delta for v in scene.floor)
        out.append((delta, compare_frames(before, zs.render(scene, noise_seed=seed + 1, flat=True)).unchanged))
    return out


def same_objects(a: list[dict], b: list[dict]) -> bool:
    """물건과 사람이 그대로인가. 종류가 같고 절반 넘게 겹치는 것끼리 하나씩 짝지어지는지 본다."""
    from app.services.inspection_service import _same_detections

    return _same_detections(a, b)


def _gate_video(job: tuple[Path, bool]) -> dict:
    """영상에서 1초마다 한 장씩 본다. 건너뛴 사진의 정답이 비교 기준의 정답과 다르면 놓친 변화다."""
    import cv2

    cv2.setNumThreads(1)
    path, noisy = job
    truth = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    cap, rng = cv2.VideoCapture(str(path)), np.random.default_rng(0)
    out = {"video": path.stem, "photos": 0, "skipped": 0, "changes": 0, "missed": 0}
    anchor: tuple[bytes, list[dict]] | None = None
    before = None
    for sec in range(truth["seconds"]):
        cap.set(cv2.CAP_PROP_POS_FRAMES, round(sec * truth["fps"]))
        ok, img = cap.read()
        if not ok:
            break
        if noisy:
            img = (img * (1 + 0.06 * math.sin(sec / 40)) + rng.normal(0, 3, img.shape)).clip(0, 255).astype("uint8")
        photo, objects = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes(), truth["objects_every_sec"][sec]["objects"]
        out["photos"] += 1
        out["changes"] += before is not None and not same_objects(before, objects)
        before = objects
        if anchor and compare_frames(anchor[0], photo).unchanged:
            out["skipped"] += 1
            out["missed"] += not same_objects(anchor[1], objects)
        else:
            anchor = (photo, objects)
    cap.release()
    return out


# ---- 실제 사진 ----


def look_at_photos(manifest: Path) -> tuple[str, list[tuple[dict, list | None]], Callable]:
    """(모델 이름, 사진마다 (목록의 줄, 찾은 물건), 모델이 배우지 않은 물건을 알려 주는 함수). 볼 수 없는 사진은 찾은 물건이 None이다."""
    from app.services.change_gate import closest_light
    from app.services.zone_inspector import CannotInspect, get_zone_inspector

    row: dict = {}

    def reference() -> bytes | None:  # 여러 장이면 서버와 똑같이 밝기가 가장 비슷한 것을 고른다
        names = row.get("reference") or []
        return closest_light([(manifest.parent / n).read_bytes() for n in ([names] if isinstance(names, str) else names)], (manifest.parent / row["image"]).read_bytes())

    inspector = get_zone_inspector(reference)
    if "mock" in inspector.model_id:
        raise SystemExit("모의 탐지기로는 정확도를 재지 않습니다. DETECTOR_BACKEND와 DETECTOR_WEIGHTS_PATH를 지정하세요.")
    seen: list[tuple[dict, list | None]] = []
    for row in read_manifest(manifest):
        try:
            seen.append((row, inspector.look((manifest.parent / row["image"]).read_bytes())))
        except CannotInspect as exc:
            print(f"{row['image']}: 볼 수 없음({exc.code})", file=sys.stderr)
            seen.append((row, None))
    return f"{inspector.model_id} {inspector.model_version} 신뢰도 {inspector.confidence}", seen, inspector.cannot_find


def read_manifest(manifest: Path) -> list[dict]:
    rows = [json.loads(line) for line in manifest.read_text(encoding="utf-8").splitlines() if line.strip()]
    for row in rows:
        for z in row["zones"]:
            if z["expected_verdict"] not in ALARM | {"NORMAL", "BOUNDARY"}:
                raise SystemExit(f"{row['image']}: 알 수 없는 expected_verdict {z['expected_verdict']!r}")
    return rows


def true_boxes(manifest: Path, boxes: Path) -> list[tuple[dict, list | None]]:
    """탐지기 대신 정답 네모를 쓴다. 탐지가 완벽할 때 판정 계산만의 오류를 본다. boxes는 합성 사진 도구가 쓰는 boxes.jsonl이다."""
    found: dict[str, list] = {}
    for line in boxes.read_text(encoding="utf-8").splitlines():
        b = json.loads(line)
        x, y = b["x_px"], b["y_px"]
        found.setdefault(b["image"], []).append({"class_name": b["label"], "confidence": 1.0, "bbox_xyxy": [x, y, x + b["w_px"], y + b["h_px"]], "mask_polygon": None})
    return [(row, found.get(Path(row["image"]).name, [])) for row in read_manifest(manifest)]


def judge_photos(seen: list[tuple[dict, list | None]], cannot_find=lambda spec: set(), tolerance_cm: float | None = None) -> list[tuple[str, str, str, str]]:
    """(규칙, 정답, 판정, 대상 물건) 목록. 볼 수 없다고 한 사진의 판정은 UNVERIFIABLE이다. tolerance_cm을 주면 걸침으로 보는 폭을 바꿔 잰다."""
    from app.services.zone_inspector import ZoneSpec
    from app.services.zone_inspector import judge as judge_zone

    out = []
    for row, dets in seen:
        for z in row["zones"]:
            spec = ZoneSpec(
                rule_type=z["rule_type"],
                polygon=[tuple(p) for p in z["polygon"]],
                target_classes=z["target_classes"],
                homography=row.get("homography"),
                safety_margin_cm=z["safety_margin_cm"],
                boundary_tolerance_cm=z["boundary_tolerance_cm"] if tolerance_cm is None else tolerance_cm,
                expected_qty=z.get("expected_qty"),
                max_qty=z.get("max_qty"),
                check_other_items=z.get("check_other_items", False),
                is_priority=z.get("is_priority", False),
            )
            verdict = "UNVERIFIABLE" if dets is None else judge_zone(dets, spec).verdict
            if verdict in ("NORMAL", "ABSENCE_CANDIDATE") and cannot_find(spec):
                verdict = "UNVERIFIABLE"  # 배우지 않은 물건. 실제 점검과 같은 처리
            out.append((z["rule_type"], z["expected_verdict"], verdict, "+".join(z["target_classes"])))
    return out


def sweep_confidence(seen: list[tuple[dict, list | None]], cannot_find, levels: list[float]) -> dict[str, dict]:
    """신뢰도를 바꿔 가며 잰다. 배우지 않은 물건의 구역은 신뢰도와 상관없이 볼 수 없으므로 뺀다."""
    from app.services.zone_inspector import ZoneSpec

    rows = [({**row, "zones": [z for z in row["zones"] if not cannot_find(ZoneSpec(z["rule_type"], [], z["target_classes"]))]}, dets) for row, dets in seen]
    out = {}
    for level in levels:
        kept = [(row, None if dets is None else [d for d in dets if d["confidence"] >= level]) for row, dets in rows]
        judged = judge_photos(kept)
        s = summarize([r[:3] for r in judged])
        total = {k: sum(v[k] for v in s.values()) for k in ("missed", "should_alarm", "false_alarm", "should_not_alarm")}
        # 놓침과 헛경보의 비율을 같은 무게로 더한다. 작을수록 좋다
        total["error"] = round(sum(total[k] / total[n] if total[n] else 0 for k, n in (("missed", "should_alarm"), ("false_alarm", "should_not_alarm"))), 4)
        # 비워 둘 곳에 놓인 물건을 놓친 수. 어떤 물건을 못 보는지 여기서 드러난다
        left = {item: summarize([r[:3] for r in judged if r[0] == "KEEP_OUT" and r[3] == item]).get("KEEP_OUT") for item in sorted({r[3] for r in judged})}
        out[f"{level:g}"] = {**total, "rules": s, "keep_out_missed": {item: [v["missed"], v["should_alarm"]] for item, v in left.items() if v}}
    return out


def print_comparison(reports: list[dict]) -> None:
    for rule in sorted({r for rep in reports for r in rep["rules"]}):
        print(f"\n[{rule}]")
        for rep in reports:
            s = rep["rules"].get(rule)
            if s:
                print(f"  {rep['model']}\n    놓침   {ratio(s['missed'], s['should_alarm'])}\n    헛경보 {ratio(s['false_alarm'], s['should_not_alarm'])}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    j = sub.add_parser("judge")
    j.add_argument("--scenes", type=int, default=1000)
    j.add_argument("--start", type=int, default=0)
    j.add_argument("--box-jitter", type=float, default=0.0, help="박스 변마다 크기 대비 표준편차")
    j.add_argument("--miss-rate", type=float, default=0.0, help="탐지기가 물체를 놓칠 확률")
    j.add_argument("--priority", action="store_true", help="모든 구역을 중요 구역으로 판정")
    g = sub.add_parser("gate")
    g.add_argument("--sequences", type=int, default=6)
    g.add_argument("--frames", type=int, default=40)
    g.add_argument("--start", type=int, default=0)
    g.add_argument("--activity", type=float, default=0.1, help="프레임마다 물체가 바뀔 확률")
    g.add_argument("--max-reuse", type=int, default=6, help="연속 재사용 한도(프레임)")
    se = sub.add_parser("sensitivity")
    se.add_argument("--pairs", type=int, default=100)
    se.add_argument("--start", type=int, default=0)
    ph = sub.add_parser("photos")
    ph.add_argument("--manifest", type=Path, required=True)
    ph.add_argument("--true-boxes", type=Path, help="탐지기 대신 쓸 정답 네모(합성 사진의 boxes.jsonl)")
    ph.add_argument("--tolerance", type=float, nargs="+", help="걸침으로 보는 폭(cm)을 이 값들로 바꿔 가며 정해진 자리의 판정을 센다")
    ph.add_argument("--confidence", type=float, nargs="+", help="신뢰도를 이 값들로 바꿔 가며 잰다. 배운 물건의 구역만 센다")
    vi = sub.add_parser("videos")
    vi.add_argument("folder", type=Path)
    vi.add_argument("--noise", action="store_true", help="센서 잡음과 천천히 바뀌는 밝기를 더한다")
    for s in (j, g, se, ph, vi):
        s.add_argument("--report-out", type=Path)
    cmp_ = sub.add_parser("compare")
    cmp_.add_argument("reports", type=Path, nargs="+")
    a = ap.parse_args(argv)

    if a.cmd == "compare":
        print_comparison([json.loads(p.read_text(encoding="utf-8")) for p in a.reports])
        return 0

    if a.cmd == "photos":
        if a.confidence:
            if a.true_boxes or os.environ.get("ZONE_INSPECTOR", "").lower() == "reference":
                ap.error("--confidence는 탐지 모델만 쓸 때 잰다")
            os.environ["DETECTOR_CONF_THRESHOLD"] = str(min(a.confidence))  # 가장 낮은 값으로 한 번만 찾고 거른다
        if a.true_boxes:
            model, seen, cannot_find = "정답 네모 (탐지기 없음)", true_boxes(a.manifest, a.true_boxes), lambda spec: set()
        else:
            model, seen, cannot_find = look_at_photos(a.manifest)
        rows = judge_photos(seen, cannot_find)
        items = {item: summarize([r[:3] for r in rows if r[3] == item]) for item in sorted({r[3] for r in rows})}
        report = {"model": model, "rules": summarize([r[:3] for r in rows]), "items": items}
        print(model)
        print_summary(report["rules"])
        if a.confidence:
            report["confidence"] = sweep_confidence(seen, cannot_find, a.confidence)
            print("\n신뢰도를 바꿨을 때 (배운 물건의 구역만)")
            for level, t in report["confidence"].items():
                print(f"  {level:>5}: 놓침 {ratio(t['missed'], t['should_alarm'])}, 헛경보 {ratio(t['false_alarm'], t['should_not_alarm'])}, 합 {t['error']:.3f}")
                print("         비워 둘 곳에서 놓침: " + ", ".join(f"{item} {k}/{n}" for item, (k, n) in t["keep_out_missed"].items()))
        if a.tolerance:
            report["tolerance_cm"] = {}
            print("\n정해진 자리(KEEP_IN)에서 걸침으로 보는 폭을 바꿨을 때")
            for cm in a.tolerance:
                got = Counter((t, v) for rule, t, v, _ in judge_photos(seen, cannot_find, cm) if rule == "KEEP_IN" and t in ("NORMAL", "BOUNDARY", "VIOLATION_CANDIDATE"))
                report["tolerance_cm"][f"{cm:g}"] = {f"{t} -> {v}": n for (t, v), n in sorted(got.items())}
                print(f"  {cm:g}cm: " + ", ".join(f"{k} {n}" for k, n in report["tolerance_cm"][f"{cm:g}"].items()))
    else:
        with ProcessPoolExecutor(max_workers=max(1, (os.cpu_count() or 2) - 1)) as pool:
            if a.cmd == "judge":
                jobs = [(s, a.box_jitter, a.miss_rate, a.priority) for s in range(a.start, a.start + a.scenes)]
                report = summarize([p for rows in pool.map(_judge_scene, jobs, chunksize=16) for p in rows])
                print(f"{'중요' if a.priority else '일반'} 구역 기준, 합성 장면 {a.scenes}개, 박스 흔들림 {a.box_jitter:.0%}, 탐지 놓침 {a.miss_rate:.0%}")
                print_summary(report)
            elif a.cmd == "videos":
                report = {r.pop("video"): r for r in pool.map(_gate_video, [(p, a.noise) for p in sorted(a.folder.glob("*.mp4"))])}
                total = {k: sum(r[k] for r in report.values()) for k in ("photos", "skipped", "changes", "missed")}
                for name, r in [*report.items(), ("모두", total)]:
                    print(f"{name:24} 사진 {r['photos']:5} 건너뜀 {r['skipped']:5} 바뀐 순간 {r['changes']:4} 놓침 {r['missed']}")
            elif a.cmd == "sensitivity":
                rows = [r for rs in pool.map(_sensitivity, range(a.start, a.start + a.pairs)) for r in rs]
                report = {d: {"missed": sum(m for k, m in rows if k == d), "pairs": a.pairs} for d in CONTRASTS}
                print("말통 크기 물체가 새로 놓였는데 '변화 없음'이라고 한 비율 (바닥과의 밝기 차이, 0~255)")
                for d, r in report.items():
                    print(f"  {d:>3}: {ratio(r['missed'], r['pairs'])}")
            else:
                jobs = [(c, s, a.frames, a.activity, a.max_reuse) for c in CONDITIONS for s in range(a.start, a.start + a.sequences)]
                report = {c: Counter() for c in CONDITIONS}
                for r in pool.map(_gate_sequence, jobs):
                    report[r.pop("condition")].update(r)
                print(f"조건마다 {a.sequences}개 x {a.frames}프레임, 변화 확률 {a.activity:.0%}, 연속 재사용 한도 {a.max_reuse}")
                for c, r in report.items():
                    print(f"\n[{c}]\n  추론 생략      {ratio(r['skipped'], r['frames'])}")
                    print(f"  놓친 변화      {ratio(r['stale'], r['changed'])}")
                    print(f"  틀린 구역 판정 {ratio(r['wrong_verdict'], r['frames'])}")
    if a.report_out:
        a.report_out.parent.mkdir(parents=True, exist_ok=True)
        a.report_out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
