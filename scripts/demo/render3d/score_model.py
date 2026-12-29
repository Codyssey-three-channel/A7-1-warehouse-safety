#!/usr/bin/env python3
"""학습 모델이 3D 평가 영상을 어떻게 보는지 정답과 견준다. 서버와 같은 판정 코드를 쓴다.

  DETECTOR_BACKEND=rfdetr DETECTOR_WEIGHTS_PATH=models/rfdetr_small_best_2026-12-29.pth \\
    python scripts/demo/render3d/score_model.py <영상 폴더> [--out 결과.json]

영상마다 10초에 한 장씩 뽑아 두 방식으로 판정한다.
- detector:  모델이 찾은 물건만 쓴다 (서버 기본값)
- reference: 영상 첫 화면을 기준 사진으로 삼아 달라진 바닥도 본다 (ZONE_INSPECTOR=reference)

합성 영상이라 실제 현장의 정확도로 읽으면 안 된다. 시연이 어디까지 되는지 보는 도구다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
from judge_truth import zone_spec  # backend 경로도 함께 잡힌다

from app.core.config import get_settings
from app.services.adapters import get_detector_adapter
from app.services.zone_inspector import CannotInspect, DetectorInspector, ReferenceInspector, judge

STEP = 10


def frames(video: Path, seconds: int):
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS)
    for t in range(0, seconds, STEP):
        cap.set(cv2.CAP_PROP_POS_FRAMES, round(t * fps))
        ok, img = cap.read()
        if not ok:
            raise RuntimeError(f"{video.name}: {t}초 화면을 읽지 못했습니다.")
        yield t, cv2.imencode(".jpg", img)[1].tobytes()
    cap.release()


def label(result) -> str:
    return result.verdict + (f":{result.absence_subtype}" if result.absence_subtype else "")


def overlap(a, b) -> float:
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - w * h)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("videos", type=Path)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    detector, conf = get_detector_adapter(), get_settings().detector_confidence
    if detector.model_id.startswith("mock"):
        ap.error("DETECTOR_BACKEND와 DETECTOR_WEIGHTS_PATH를 정하세요. 모의 탐지기로는 채점할 수 없습니다.")
    found: dict[str, list[int]] = {}
    rows = []
    for f in sorted(a.videos.glob("*.mp4")):
        truth = json.loads(f.with_suffix(".json").read_text(encoding="utf-8"))
        spec, dark = zone_spec(truth), truth["video"].startswith("uc07")
        first: list[bytes] = []
        inspectors = {"detector": DetectorInspector(detector, conf), "reference": ReferenceInspector(detector, conf, lambda: first[0])}
        blind_at = [e["at_sec"] for e in truth["events"][-2:]] if truth["video"].startswith("uc07-1") else [truth["events"][-1]["at_sec"], truth["seconds"]]
        blind_from, blind_to = blind_at
        row = {"key": truth["video"], "frames": 0, "detector": 0, "reference": 0, "detail": []}
        for t, photo in frames(f, truth["seconds"]):
            first.append(photo)
            real = truth["objects_every_sec"][t]["objects"]
            blind = dark and blind_from <= t < blind_to
            want = "점검 불가" if blind else label(judge([{**o, "confidence": 1.0, "mask_polygon": None} for o in real], spec))
            got = {}
            for name, ins in inspectors.items():
                try:
                    seen = ins.look(photo)
                    result = judge(seen, spec)  # 배우지 않은 물건은 안 보여도 "정상"이나 "없음"이라 하지 않는다 (서버와 같다)
                    unsure = result.verdict in ("NORMAL", "ABSENCE_CANDIDATE") and ins.cannot_find(spec)
                    got[name] = "점검 불가(배우지 않은 물건)" if unsure else label(result)
                    if name == "detector" and not dark:
                        for o in real:
                            hit = any(s["class_name"] == o["class_name"] and overlap(s["bbox_xyxy"], o["bbox_xyxy"]) >= 0.5 for s in seen)
                            c = found.setdefault(o["class_name"], [0, 0])
                            c[0] += hit
                            c[1] += 1
                except CannotInspect as e:
                    got[name] = f"점검 불가({e.code})"
                row[name] += got[name].startswith("점검 불가(") if blind else got[name] == want
            row["frames"] += 1
            row["detail"].append({"at_sec": t, "truth": want, **got})
        rows.append(row)
        print(f"{row['key']:26} 정답과 같은 판정: detector {row['detector']}/{row['frames']}  reference {row['reference']}/{row['frames']}", flush=True)
    print("모델이 찾은 물건:", {k: f"{h}/{n}" for k, (h, n) in sorted(found.items())})
    if a.out:
        a.out.write_text(json.dumps({"model": detector.model_version, "found": found, "videos": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
