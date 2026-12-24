#!/usr/bin/env python3
"""3D 평가 영상에서 기본 시연에 쓸 장면을 뽑는다 (backend/app/demo_scenes.json, demo_frames/).

영상을 다시 만들었거나 다른 순간을 쓰고 싶을 때만 돌린다. ffmpeg이 있어야 한다.

  build_demo_scenes.py
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.

from __future__ import annotations

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VIDEOS = ROOT / "docs/assets/eval_videos"
APP = ROOT / "backend/app"
WIDTH, HEIGHT, SCALE = 1280, 720, 1280 / 1920

# 카메라 -> 평소에 되풀이해 트는 영상과 되풀이할 길이(초). 아무 일도 없는 앞부분이다
CAMERAS = {"exit": ("uc01-3_exit_normal", 14), "tools": ("uc05-1_cans_empty", 12), "bay": ("uc06-1_box_straddle", 12)}
# 장면 -> 카메라, 영상, 초
SCENES = {
    "exit_normal": ("exit", "uc01-3_exit_normal", 0),
    "exit_blocked": ("exit", "uc01-1_exit_box", 33),
    "exit_hazmat": ("exit", "uc03-2_hazmat_cleared", 28),
    "exit_cleared": ("exit", "uc03-2_hazmat_cleared", 103),
    "exit_carrying": ("exit", "uc01-1_exit_box", 23),
    "exit_person": ("exit", "uc01-3_exit_normal", 66),
    "tools_normal": ("tools", "uc05-1_cans_empty", 0),
    "tools_restored": ("tools", "uc05-2_cans_refilled", 98),
    "ext_low": ("tools", "uc04-1_ext_both_gone", 40),
    "ext_missing": ("tools", "uc04-1_ext_both_gone", 89),
    "cans_low": ("tools", "uc05-1_cans_empty", 28),
    "cans_empty": ("tools", "uc05-1_cans_empty", 91),
    "bay_normal": ("bay", "uc06-1_box_straddle", 0),
    "bay_straddle": ("bay", "uc06-1_box_straddle", 31),
}
# 시연 버튼 -> 장면, 영상을 틀기 시작하는 초
SCENARIOS = {
    "UC-01": ("exit_blocked", 21),
    "UC-03-HAZMAT": ("exit_hazmat", 15),
    "UC-03-CLEAR": ("exit_cleared", 91),
    "UC-04": ("ext_missing", 77),
    "UC-05-LOW": ("cans_low", 16),
    "UC-05-ZERO": ("cans_empty", 79),
    "UC-06": ("bay_straddle", 19),
    "UC-07": ("exit_carrying", 17),
    "CLEAR-CAM2": ("tools_restored", 86),
}
ZONES = {"exit": "uc01-1_exit_box", "extinguisher": "uc04-1_ext_both_gone", "jerrycan": "uc05-1_cans_empty", "material": "uc06-1_box_straddle"}


def scaled(values: list[float]) -> list[float]:
    return [round(v * SCALE, 1) for v in values]


def main() -> None:
    truth = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in VIDEOS.glob("*.json")}
    frames = APP / "demo_frames"
    frames.mkdir(exist_ok=True)
    scenes = {}
    for name, (camera, video, at) in SCENES.items():
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-ss", str(at), "-i", str(VIDEOS / f"{video}.mp4"), "-frames:v", "1",
             "-vf", f"scale={WIDTH}:{HEIGHT}", "-q:v", "3", str(frames / f"{name}.jpg")],
            check=True,
        )
        objects = next(o["objects"] for o in truth[video]["objects_every_sec"] if o["at_sec"] == at)
        scenes[name] = {
            "camera": camera, "video": f"{video}.mp4", "at_sec": at,
            "objects": [{"class_name": o["class_name"], "bbox_xyxy": scaled(o["bbox_xyxy"])} for o in objects],
        }
    out = {
        "cameras": {k: {"video": f"{v}.mp4", "until_sec": until} for k, (v, until) in CAMERAS.items()},
        "zones": {k: {"polygon": [scaled(p) for p in truth[v]["zone_polygon"]], "size_cm": truth[v]["zone_size_cm"]} for k, v in ZONES.items()},
        "scenes": scenes,
        "scenarios": {k: {"scene": s, "start_sec": start} for k, (s, start) in SCENARIOS.items()},
    }
    (APP / "demo_scenes.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"장면 {len(scenes)}개를 만들었다: {frames}")


if __name__ == "__main__":
    main()
