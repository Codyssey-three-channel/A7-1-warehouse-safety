#!/usr/bin/env python3
"""평가 사진이나 3D 평가 영상을 CCTV처럼 틀어 주는 가상 NVR.

사진이면 시연용 촬영분 3개를 골라 RTSP 채널 3개(ch1~ch3)로, 영상이면 영상마다 채널 하나로 내보낸다.
채널마다 엣지 에이전트를 하나씩 붙인다.
엣지 에이전트는 실제 현장과 같은 방법으로 화면을 찍어 중앙 서버로 보낸다. 끝낼 때는 Ctrl+C를 누른다.

  시연:                    virtual_nvr.py --photos <데이터셋 폴더>
  3D 평가 영상:             virtual_nvr.py --videos <영상 폴더> --only uc01,5s-1
  다른 PC로 옮길 사진만 모으기: virtual_nvr.py --photos <데이터셋 폴더> --collect <새 폴더>

mediamtx와 ffmpeg가 필요하다 (맥: brew install mediamtx ffmpeg).
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCENES = json.loads((ROOT / "backend/app/virtual_cctv.json").read_text(encoding="utf-8"))
VIDEO_SCENES = json.loads((ROOT / "backend/app/virtual_videos.json").read_text(encoding="utf-8"))
DEMO_TOKEN = "dev-edge-token-change-in-production"  # backend/app/core/config.py의 시연용 기본값
WIDTH, HEIGHT = 1920, 1080  # 구역 좌표의 기준 크기


def frame_no(photo: Path) -> int:
    return int(photo.stem.rsplit("_", 1)[1])


def find_photos(folder: Path, scene: dict) -> list[Path]:
    """촬영분의 사진을 찍힌 순서대로. 같은 이름의 사진이 여러 곳에 있으면 하나만 쓴다."""
    found = {p.stem: p for p in folder.rglob(f"{scene['clip']}_*") if p.suffix.lower() in (".jpg", ".jpeg", ".png")}
    return sorted((p for p in found.values() if frame_no(p) >= scene["from_frame"]), key=frame_no)


def collect(photos: dict[str, list[Path]], output: Path) -> None:
    output.mkdir(parents=True, exist_ok=False)
    for files in photos.values():
        for p in files:
            shutil.copy2(p, output / p.name)


def server_config(rtsp_port: int, hls_port: int) -> str:
    """이 PC 안에서만 볼 수 있게 연다. 사진을 밖으로 내보내지 않는다."""
    return (
        f"rtspAddress: 127.0.0.1:{rtsp_port}\nrtspTransports: [tcp]\nhlsAddress: 127.0.0.1:{hls_port}\n"
        "rtmp: no\nwebrtc: no\nsrt: no\npaths:\n  all_others:\n"
    )


def server_env() -> dict[str, str]:
    """새 mediamtx는 MoQ를 기본으로 켜고 이 PC 밖에서도 접속을 받는다. 옛 버전은 설정 파일의 모르는 이름에 멈추므로 환경 변수로 끈다."""
    return {**os.environ, "MTX_MOQ": "no"}


def publish_command(ffmpeg: str, folder: Path, suffix: str, seconds: float, url: str) -> list[str]:
    """사진 한 장을 seconds초씩 되풀이해 튼다. 언제 접속해도 바로 읽히도록 모든 프레임을 온전한 그림으로 보낸다."""
    return [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
        "-re", "-f", "image2", "-loop", "1", "-framerate", str(1 / seconds), "-i", str(folder / f"%05d{suffix}"),
        "-vf", f"fps=5,scale={WIDTH}:{HEIGHT},setsar=1,format=yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency", "-crf", "20", "-g", "1",
        "-f", "rtsp", "-rtsp_transport", "tcp", url,
    ]


def find_videos(folder: Path, only: str) -> dict[str, Path]:
    """채널별 영상 파일. only는 채널 이름의 앞부분을 쉼표로 이은 것이다 (uc01은 uc01-1, uc01-2, …)."""
    wanted = tuple(w.strip().lower() for w in only.split(",") if w.strip())
    scenes = [s for s in VIDEO_SCENES if not wanted or s["channel"].startswith(wanted)]
    return {s["channel"]: folder / s["video"] for s in scenes if (folder / s["video"]).is_file()}


def replay_command(ffmpeg: str, video: Path, url: str) -> list[str]:
    """영상을 다시 압축하지 않고 끝없이 되풀이한다. 여러 편을 한꺼번에 틀어도 CPU를 거의 쓰지 않는다."""
    return [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-re", "-stream_loop", "-1", "-i", str(video),
        "-an", "-c:v", "copy", "-f", "rtsp", "-rtsp_transport", "tcp", url,
    ]


def outbox_counts(db: Path) -> tuple[int, int]:
    if not db.is_file():
        return 0, 0
    with sqlite3.connect(db) as conn:
        try:
            sent, waiting = conn.execute("SELECT COUNT(synced_at), COUNT(*) - COUNT(synced_at) FROM edge_outbox").fetchone()
        except sqlite3.OperationalError:  # 표를 만드는 중
            return 0, 0
    return sent, waiting


def port_is_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def channel_is_ready(port: int, channel: str) -> bool:
    """영상이 이 채널로 들어오기 시작했는지 RTSP로 물어본다."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2) as conn:
            conn.sendall(f"DESCRIBE rtsp://127.0.0.1:{port}/{channel} RTSP/1.0\r\nCSeq: 1\r\n\r\n".encode())
            return conn.recv(64).startswith(b"RTSP/1.0 200")
    except OSError:
        return False


def wait_until(ready, running: dict[str, subprocess.Popen], timeout_sec: float = 60) -> bool:
    """준비되면 True. 그 전에 프로그램 하나가 멈추거나 시간이 지나면 False."""
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline and all(p.poll() is None for p in running.values()):
        if ready():
            return True
        time.sleep(0.5)
    return False


def server_is_up(ingest_url: str) -> bool:
    try:
        with urllib.request.urlopen(ingest_url.split("/api/")[0] + "/healthz", timeout=5):
            return True
    except (urllib.error.URLError, OSError):
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--photos", type=Path, help="평가 사진이 있는 폴더. 하위 폴더까지 찾는다")
    source.add_argument("--videos", type=Path, help="3D 평가 영상(mp4)이 있는 폴더 (docs/eval_videos_3d.md)")
    parser.add_argument("--only", default="", help="--videos에서 틀 영상. 이름의 앞부분을 쉼표로 잇는다 (예: uc01,5s-1)")
    parser.add_argument("--collect", type=Path, help="영상을 틀지 않고 필요한 사진만 이 새 폴더로 복사한다")
    parser.add_argument("--seconds", type=float, default=5.0, help="사진 한 장을 보여 주는 시간(초)")
    parser.add_argument("--ingest-url", default=os.environ.get("CENTRAL_INGEST_URL", "http://127.0.0.1:8000/api/v1/edge/ingest"))
    parser.add_argument("--nvr-only", action="store_true", help="영상만 틀고 엣지 에이전트는 붙이지 않는다")
    parser.add_argument("--rtsp-port", type=int, default=8554)
    parser.add_argument("--hls-port", type=int, default=8888)
    args = parser.parse_args(argv)

    folder = args.photos or args.videos
    if not folder.is_dir():
        parser.error(f"폴더가 없습니다: {folder}")
    if args.seconds <= 0:
        parser.error("--seconds는 0보다 커야 합니다.")
    photos: dict[str, list[Path]] = {}
    videos: dict[str, Path] = {}
    if args.videos:
        if args.collect:
            parser.error("--collect는 --photos와 함께 씁니다.")
        videos = find_videos(args.videos, args.only)
        for s in VIDEO_SCENES:
            if s["channel"] in videos:
                print(f"{s['channel']}  {s['camera']}")
        if not videos:
            print("틀 영상이 없습니다. --only의 이름과 폴더를 확인하세요: docs/eval_videos_3d.md", file=sys.stderr)
            return 1
    else:
        photos = {s["channel"]: find_photos(args.photos, s) for s in SCENES}
        for s in SCENES:
            count = len(photos[s["channel"]])
            print(f"{s['channel']}  {s['camera']}: 사진 {count}장" + ("" if count else f"  ← 없음. 이름이 {s['clip']}_로 시작하는 사진이 필요합니다"))
        photos = {ch: files for ch, files in photos.items() if files}
        if not photos:
            print("이 폴더에 시연용 평가 사진이 없습니다. 사진 받는 법: docs/virtual_cctv.md", file=sys.stderr)
            return 1
    if args.collect:
        collect(photos, args.collect)
        print(f"{sum(map(len, photos.values()))}장을 {args.collect}에 복사했습니다. AI-Hub 사진이므로 Git이나 공개된 곳에 올리지 마세요.")
        return 0
    playing = [s for s in SCENES + VIDEO_SCENES if s["channel"] in photos or s["channel"] in videos]
    channels = [s["channel"] for s in playing]

    tools = {name: shutil.which(name) for name in ("mediamtx", "ffmpeg")}
    if missing := [name for name, path in tools.items() if not path]:
        print(f"{', '.join(missing)}이(가) 없습니다. 맥: brew install mediamtx ffmpeg", file=sys.stderr)
        return 1
    if not args.nvr_only and not server_is_up(args.ingest_url):
        print(f"중앙 서버가 응답하지 않습니다: {args.ingest_url}\n서버를 먼저 켜세요 (docs/virtual_cctv.md).", file=sys.stderr)
        return 1

    if used := [str(p) for p in (args.rtsp_port, args.hls_port) if port_is_open(p)]:
        print(f"{', '.join(used)}번 포트를 이미 쓰고 있습니다. 가상 NVR이 켜져 있는지 확인하세요.", file=sys.stderr)
        return 1

    # Ctrl+C는 이 프로그램만 받아 나머지를 정리한다. 창을 닫거나 kill해도 똑같이 정리한다
    signal.signal(signal.SIGINT, signal.default_int_handler)
    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.default_int_handler)
    env = {**os.environ, "CENTRAL_INGEST_URL": args.ingest_url, "EDGE_API_TOKEN": os.environ.get("EDGE_API_TOKEN") or DEMO_TOKEN}
    running: dict[str, subprocess.Popen] = {}
    with tempfile.TemporaryDirectory(prefix="virtual_nvr_") as tmp:
        work = Path(tmp)
        config = work / "mediamtx.yml"
        config.write_text(server_config(args.rtsp_port, args.hls_port), encoding="utf-8")
        outboxes = {ch: work / f"edge_{ch}" / "outbox.db" for ch in channels}
        log_path = work / "mediamtx.log"
        log = log_path.open("w", encoding="utf-8")
        try:
            # 버전에 따라 실행한 폴더에 인증서와 개인키를 만들므로 임시 폴더에서 돌린다
            running["가상 NVR"] = subprocess.Popen([tools["mediamtx"], str(config)], cwd=work, env=server_env(), stdout=log, stderr=log, start_new_session=True)
            if not wait_until(lambda: port_is_open(args.rtsp_port), running, 10):
                log.flush()
                print("가상 NVR을 켜지 못했습니다.\n" + log_path.read_text(encoding="utf-8", errors="replace")[-600:], file=sys.stderr)
                return 1
            for ch in channels:
                url = f"rtsp://127.0.0.1:{args.rtsp_port}/{ch}"
                if ch in videos:
                    running[f"{ch} 영상"] = subprocess.Popen(replay_command(tools["ffmpeg"], videos[ch], url), start_new_session=True)
                    continue
                folder = work / ch
                folder.mkdir()
                suffix = photos[ch][0].suffix
                files = [p for p in photos[ch] if p.suffix == suffix]
                for i, p in enumerate(files):
                    shutil.copy2(p, folder / f"{i:05d}{suffix}")
                running[f"{ch} 영상"] = subprocess.Popen(publish_command(tools["ffmpeg"], folder, suffix, args.seconds, url), start_new_session=True)
            if not wait_until(lambda: all(channel_is_ready(args.rtsp_port, ch) for ch in channels), running, 30 + 2 * args.seconds):
                print("영상을 틀지 못했습니다. 위의 ffmpeg 오류를 확인하세요.", file=sys.stderr)
                return 1
            for scene in playing:
                ch = scene["channel"]
                if not args.nvr_only:
                    cmd = [sys.executable, str(ROOT / "edge/edge_agent.py"), "--stream", "--db", str(outboxes[ch]),
                           "--rtsp-url", f"rtsp://127.0.0.1:{args.rtsp_port}/{ch}", "--camera-id", scene["camera_id"], "--interval-sec", "10"]
                    running[f"{ch} 엣지"] = subprocess.Popen(cmd, env=env, start_new_session=True)
            print("\n영상 보기: " + "  ".join(f"http://127.0.0.1:{args.hls_port}/{ch}" for ch in channels) + "\n끝내기: Ctrl+C\n", flush=True)
            while True:
                for _ in range(10):
                    for name, proc in running.items():
                        if proc.poll() is not None:
                            print(f"{name}이(가) 멈췄습니다 (종료 코드 {proc.returncode}). 위의 오류 내용을 확인하세요.", file=sys.stderr)
                            return 1
                    time.sleep(1)
                if not args.nvr_only:
                    counts = {ch: outbox_counts(db) for ch, db in outboxes.items()}
                    line = "  ".join(f"{ch} 보냄 {sent}장" + (f" (대기 {wait})" if wait > 1 else "") for ch, (sent, wait) in counts.items())
                    hint = f"  ← 서버가 받지 않습니다. 서버 창의 401(토큰)·404({'DEMO_VIRTUAL_VIDEOS' if videos else 'DEMO_VIRTUAL_CCTV'})를 확인하세요" if all(w > 2 for _, w in counts.values()) else ""
                    print(line + hint, flush=True)
        except KeyboardInterrupt:
            print("\n끝냅니다.")
            return 0
        finally:
            # 남길 것이 없는 프로그램들이라 바로 끝낸다. 사진 사본과 보관함은 임시 폴더와 함께 지워진다
            for proc in running.values():
                proc.kill()
            for proc in running.values():
                proc.wait()
            log.close()


if __name__ == "__main__":
    raise SystemExit(main())
