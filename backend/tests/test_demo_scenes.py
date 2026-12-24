"""기본 시연이 3D 평가 영상의 장면을 쓰는지 본다."""

from __future__ import annotations

import io

from PIL import Image

from app.services.demo_scenes import DATA, demo_frame, video_path
from conftest import get_demo_user_headers


def test_every_scene_has_frame_and_video():
    for name, scene in DATA["scenes"].items():
        assert Image.open(io.BytesIO(demo_frame(name))).size == (1280, 720)
        assert video_path(scene["video"]), scene["video"]
    for s in DATA["scenarios"].values():
        assert s["start_sec"] < DATA["scenes"][s["scene"]]["at_sec"]


def test_demo_camera_list_and_video(demo_client):
    body = demo_client.get("/api/v1/demo/cameras").json()
    assert [c["name"] for c in body["cameras"]] == ["CAM-01", "CAM-02", "CAM-03"]
    video = body["scenarios"]["UC-01"]["video"]
    r = demo_client.get(f"/api/v1/demo/videos/{video}", headers={"Range": "bytes=0-99"})  # 영상의 중간부터 틀려면 필요하다
    assert r.status_code == 206 and len(r.content) == 100
    for bad in ("uc07-1_blackout.mp4", "..%2F..%2F.env", "none.mp4"):
        assert demo_client.get(f"/api/v1/demo/videos/{bad}").status_code == 404


def test_missing_video_folder_is_404_not_error(demo_client, monkeypatch, tmp_path):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "demo_video_dir", str(tmp_path))
    assert demo_client.get("/api/v1/demo/videos/uc01-1_exit_box.mp4").status_code == 404


def test_seeded_cameras_start_from_video_scenes(demo_client):
    headers = get_demo_user_headers(demo_client, "safety@local")
    cams = demo_client.get("/api/v1/cameras", headers=headers).json()
    assert [c["name"][:6] for c in sorted(cams, key=lambda c: c["name"])] == ["CAM-01", "CAM-02", "CAM-03"]
    events = demo_client.get("/api/v1/events?tab=action_required", headers=headers).json()
    assert {"비상구-통로-01", "말통존-02", "소화기존-03"} <= {e["zone_name"] for e in events}


def test_videos_are_not_served_in_production(prod_client):
    assert prod_client.get("/api/v1/demo/videos/uc01-1_exit_box.mp4").status_code == 404
    assert prod_client.get("/api/v1/demo/cameras").status_code == 404
