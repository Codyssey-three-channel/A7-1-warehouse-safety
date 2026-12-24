"""기본 시연의 카메라 화면. 3D 평가 영상(docs/eval_videos_3d.md)의 한 장면과, 그 장면의 정답 위치를 준다.

모의 탐지기는 사진을 보지 못하므로 정답 위치를 탐지 결과로 넣는다. 정확도를 보여 주는 값이 아니다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/api/demo.py, backend/app/services/scene_renderer.py (커밋 12d669b): 시연 버튼의 시나리오. 그림 대신 영상의 장면을 쓴다.

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.core.config import get_settings

APP = Path(__file__).parents[1]
DATA: dict[str, Any] = json.loads((APP / "demo_scenes.json").read_text(encoding="utf-8"))
CAMERA_KEYS = {"CAM-01": "exit", "CAM-02": "tools", "CAM-03": "bay"}  # 카메라 이름의 앞부분 -> 장면의 카메라
HARD_TO_SEE = {"exit_carrying": 0.34}  # 사람 몸에 가려 물건을 확신하지 못하는 장면


def demo_frame(scene: str) -> bytes:
    return (APP / "demo_frames" / f"{scene}.jpg").read_bytes()


def demo_detections(scene: str) -> list[dict[str, Any]]:
    return [
        {**o, "confidence": 0.95 if o["class_name"] == "person" else HARD_TO_SEE.get(scene, 0.92), "mask_polygon": None}
        for o in DATA["scenes"][scene]["objects"]
    ]


def scene_for(camera_name: str, scene: str) -> str | None:
    """엣지가 보낸 scene 이름을 장면으로 바꾼다. 'normal'은 그 카메라의 정상 화면이다."""
    key = next((v for k, v in CAMERA_KEYS.items() if k in camera_name), "exit")
    name = f"{key}_normal" if scene == "normal" else scene
    return name if name in DATA["scenes"] else None


def video_path(name: str) -> Path | None:
    """시연 영상 파일. 정해 둔 이름만 받는다. 파일이 없는 곳에서는 화면이 사진으로 대신한다."""
    known = {c["video"] for c in DATA["cameras"].values()} | {s["video"] for s in DATA["scenes"].values()}
    folder = get_settings().demo_video_dir
    path = (Path(folder) if folder else APP.parents[1] / "docs/assets/eval_videos") / name
    return path if name in known and path.is_file() else None
