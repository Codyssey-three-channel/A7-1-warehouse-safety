#!/usr/bin/env python3
"""핸드폰, 아이맥 캠, 노트북 캠, IP CCTV를 실제 카메라로 붙여 시험한다. 끝낼 때는 Ctrl+C를 누른다.

  이 컴퓨터의 캠 이름 보기:  live_cameras.py --list
  영상이 오는지만 보기:      live_cameras.py --check --imac --phone
  시험:                      live_cameras.py --imac --phone --ipcam
  노트북에서 (서버는 아이맥): live_cameras.py --notebook --server http://아이맥주소:8000

핸드폰과 IP CCTV는 rtsp:// 주소를 물어본다. 주소는 화면과 명령 기록에 남지 않는다.
컴퓨터의 캠은 mediamtx와 ffmpeg로 RTSP로 바꿔 읽는다 (맥: brew install mediamtx ffmpeg).
서버는 DEMO_LIVE_CAMERAS=true로 켠다. 순서는 docs/live_cameras.md에 있다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import getpass
import json
import os
import platform
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from virtual_nvr import DEMO_TOKEN, ROOT, channel_is_ready, outbox_counts, port_is_open, server_config, server_env, server_is_up, wait_until

CAMERAS = json.loads((ROOT / "backend/app/live_cameras.json").read_text(encoding="utf-8"))
NAMES = {s["channel"]: s["camera"].split(" · ")[1] for s in CAMERAS}
IDS = {s["channel"]: s["camera_id"] for s in CAMERAS}
WEBCAMS, REMOTE = ("imac", "notebook"), ("phone", "ipcam")
SIZE = "1280x720"  # 구역 좌표의 기준 크기 (backend/app/live_cameras.json)
SHOTS = ROOT / "data" / "live_check"
# 따로 띄워 시간을 넘기면 끝낸다. 주소는 환경 변수로 넘겨 프로그램 목록에 비밀번호가 보이지 않게 한다
GRAB = "import cv2,os,sys; ok,f=cv2.VideoCapture(os.environ['RTSP_URL']).read(); sys.exit(3) if not ok else cv2.imwrite(sys.argv[1],f); print(f.shape[1],f.shape[0],round(float(f.mean())))"


def list_command(ffmpeg: str, system: str) -> list[str]:
    source = {"Darwin": ["-f", "avfoundation", "-list_devices", "true", "-i", ""], "Windows": ["-f", "dshow", "-list_devices", "true", "-i", "dummy"]}
    return [ffmpeg, "-hide_banner", *source.get(system, ["-sources", "v4l2"])]


def webcam_input(device: str, system: str) -> list[str]:
    """device는 --list에 나온 번호나 이름이다. 소리는 받지 않는다."""
    if system == "Darwin":
        return ["-f", "avfoundation", "-framerate", "30", "-video_size", SIZE, "-i", f"{device}:none"]
    if system == "Windows":
        if device.isdigit():
            raise ValueError("윈도우에서는 번호 대신 --list에 나온 캠 이름을 적으세요. 예: --notebook \"Integrated Camera\"")
        return ["-f", "dshow", "-video_size", SIZE, "-i", f"video={device}"]
    return ["-f", "v4l2", "-video_size", SIZE, "-i", f"/dev/video{device}" if device.isdigit() else device]


def webcam_command(ffmpeg: str, source: list[str], url: str) -> list[str]:
    """캠을 계속 켜 두고 RTSP로 내보낸다. 언제 접속해도 1초 안에 온전한 그림을 받는다."""
    return [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", *source,
        "-vf", "fps=10,format=yuv420p", "-an", "-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency", "-g", "10",
        "-f", "rtsp", "-rtsp_transport", "tcp", url,
    ]


def url_problem(url: str) -> str | None:
    try:
        parts = urllib.parse.urlsplit(url)
        parts.port  # noqa: B018 - 숫자가 아니면 오류를 낸다
    except ValueError:
        return "주소를 읽을 수 없습니다. 비밀번호에 #, /, @, : 같은 글자가 있으면 영문자와 숫자로 바꾸세요."
    if parts.scheme not in ("rtsp", "rtsps"):
        return "rtsp://로 시작하는 주소가 필요합니다. http:// 주소는 쓸 수 없습니다."
    return None if parts.hostname else "주소에 카메라의 IP가 없습니다."


def grab(url: str, output: Path, timeout_sec: float = 25) -> tuple[bool, str]:
    """한 장 찍어 저장한다. (성공했는지, 보여 줄 말)."""
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        done = subprocess.run([sys.executable, "-c", GRAB, str(output)], env={**os.environ, "RTSP_URL": url}, capture_output=True, text=True, timeout=timeout_sec)
    except subprocess.TimeoutExpired:
        return False, "응답이 없습니다. 핸드폰과 컴퓨터가 같은 네트워크(와이파이, 핫스팟, USB 테더링)인지, 앱이 켜져 있는지 보세요."
    if done.returncode:
        for sign, words in (("401", "계정이나 비밀번호가 다릅니다."), ("404", "주소의 뒷부분(경로)이 다릅니다."), ("refused", "앱이 꺼져 있거나 포트가 다릅니다."), ("No module named", "cv2가 없습니다. pip install opencv-python-headless")):
            if sign in done.stderr:
                return False, words
        return False, "영상을 읽지 못했습니다. 주소와 네트워크를 확인하세요."
    width, height, light = (int(v) for v in done.stdout.split())
    notes = [f"{width}x{height}"]
    if height > width:
        notes.append("세로 화면입니다. 가로로 돌리면 더 크게 보입니다")
    if light < 25:
        notes.append("거의 검은 화면입니다. 렌즈 덮개와 카메라 권한을 확인하세요")
    return True, ", ".join(notes)


def last_shot_failed(db: Path) -> bool:
    if not db.is_file():
        return False
    with sqlite3.connect(db) as conn:
        try:
            row = conn.execute("SELECT payload_json FROM edge_outbox ORDER BY captured_at DESC LIMIT 1").fetchone()
        except sqlite3.OperationalError:  # 표를 만드는 중
            return False
    return bool(row) and json.loads(row[0]).get("is_available") is False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help="이 컴퓨터에 달린 캠의 번호와 이름을 본다")
    parser.add_argument("--check", action="store_true", help="한 장씩 찍어 보기만 하고 서버로 보내지 않는다")
    for ch in WEBCAMS:
        parser.add_argument(f"--{ch}", nargs="?", const="0", metavar="번호", help=f"이 컴퓨터의 캠을 '{NAMES[ch]}'으로 붙인다 (기본 0번)")
    for ch in REMOTE:
        parser.add_argument(f"--{ch}", action="store_true", help=f"{NAMES[ch]}의 rtsp:// 주소를 물어보고 붙인다")
    parser.add_argument("--server", default="http://127.0.0.1:8000", help="중앙 서버 주소")
    parser.add_argument("--rtsp-port", type=int, default=8554)
    parser.add_argument("--hls-port", type=int, default=8888)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    system = platform.system()
    tools = {name: shutil.which(name) for name in ("ffmpeg", "mediamtx")}
    webcams = {ch: getattr(args, ch) for ch in WEBCAMS if getattr(args, ch) is not None}
    if missing := [n for n, path in tools.items() if not path and (webcams or (args.list and n == "ffmpeg"))]:
        print(f"{', '.join(missing)}이(가) 없습니다. 맥: brew install mediamtx ffmpeg", file=sys.stderr)
        return 1
    if args.list:
        # 목록을 보여 준 뒤 늘 오류로 끝난다. 정상이다
        print(subprocess.run(list_command(tools["ffmpeg"], system), capture_output=True, text=True, encoding="utf-8", errors="replace").stderr)
        return 0
    if not webcams and not args.phone and not args.ipcam:
        parser.error("붙일 카메라를 고르세요: --phone --imac --notebook --ipcam")
    if len(set(webcams.values())) < len(webcams):
        parser.error("같은 캠을 두 번 붙일 수 없습니다. 노트북 캠은 노트북에서 이 프로그램을 켜세요.")
    try:
        sources = {ch: webcam_input(device, system) for ch, device in webcams.items()}
    except ValueError as exc:
        parser.error(str(exc))
    ingest_url = args.server.rstrip("/") + "/api/v1/edge/ingest"
    if not args.check and not server_is_up(ingest_url):
        print(f"중앙 서버가 응답하지 않습니다: {args.server}\n서버를 먼저 켜세요 (docs/live_cameras.md).", file=sys.stderr)
        return 1
    if webcams and (used := [str(p) for p in (args.rtsp_port, args.hls_port) if port_is_open(p)]):
        print(f"{', '.join(used)}번 포트를 이미 쓰고 있습니다. 가상 NVR이나 이 프로그램이 켜져 있는지 확인하세요.", file=sys.stderr)
        return 1

    urls = {ch: f"rtsp://127.0.0.1:{args.rtsp_port}/{ch}" for ch in webcams}
    for ch in REMOTE:
        if getattr(args, ch):
            urls[ch] = getpass.getpass(f"{NAMES[ch]}의 rtsp:// 주소 (붙여 넣어도 보이지 않습니다): ").strip()
            if problem := url_problem(urls[ch]):
                print(f"{NAMES[ch]}: {problem}", file=sys.stderr)
                return 1

    signal.signal(signal.SIGINT, signal.default_int_handler)
    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.default_int_handler)
    running: dict[str, subprocess.Popen] = {}
    with tempfile.TemporaryDirectory(prefix="live_cameras_") as tmp:
        work = Path(tmp)
        log_path = work / "mediamtx.log"
        log = log_path.open("w", encoding="utf-8")
        try:
            if webcams:
                config = work / "mediamtx.yml"
                config.write_text(server_config(args.rtsp_port, args.hls_port), encoding="utf-8")
                running["영상 서버"] = subprocess.Popen([tools["mediamtx"], str(config)], cwd=work, env=server_env(), stdout=log, stderr=log, start_new_session=True)
                if not wait_until(lambda: port_is_open(args.rtsp_port), running, 10):
                    log.flush()
                    print("영상 서버를 켜지 못했습니다.\n" + log_path.read_text(encoding="utf-8", errors="replace")[-600:], file=sys.stderr)
                    return 1
                for ch in webcams:
                    running[NAMES[ch]] = subprocess.Popen(webcam_command(tools["ffmpeg"], sources[ch], urls[ch]), start_new_session=True)
                if not wait_until(lambda: all(channel_is_ready(args.rtsp_port, ch) for ch in webcams), running, 30):
                    print("캠을 켜지 못했습니다. --list로 번호를 확인하고, 맥은 시스템 설정 > 개인정보 보호 및 보안 > 카메라에서 터미널을 허용하세요.", file=sys.stderr)
                    return 1
                time.sleep(2)  # 켠 직후에는 화면이 어둡다
            good = []
            for ch, url in urls.items():
                ok, words = grab(url, SHOTS / f"{ch}.jpg")
                print(f"{'됨  ' if ok else '안 됨'} {NAMES[ch]}: {words}", flush=True)
                good += [ch] if ok else []
            print(f"찍은 사진: {SHOTS}")
            if args.check or not good:
                return 0 if len(good) == len(urls) else 1

            outboxes = {ch: work / f"edge_{ch}" / "outbox.db" for ch in good}
            for ch in good:
                env = {**os.environ, "CENTRAL_INGEST_URL": ingest_url, "EDGE_API_TOKEN": os.environ.get("EDGE_API_TOKEN") or DEMO_TOKEN, "RTSP_URL": urls[ch]}
                cmd = [sys.executable, str(ROOT / "edge/edge_agent.py"), "--stream", "--db", str(outboxes[ch]), "--camera-id", IDS[ch], "--interval-sec", "10", "--fit", SIZE]
                running[f"{NAMES[ch]} 엣지"] = subprocess.Popen(cmd, env=env, stderr=log, start_new_session=True)
            print("\n10초마다 찍어 보냅니다. 화면의 '실제 카메라 시험' 묶음에서 보세요. 끝내기: Ctrl+C\n", flush=True)
            told: set[str] = set()
            while True:
                time.sleep(10)
                for name, proc in list(running.items()):
                    if proc.poll() is not None and name not in told:
                        told.add(name)  # 캠 하나가 빠져도 나머지는 이어 간다
                        print(f"{name}이(가) 멈췄습니다 (종료 코드 {proc.returncode}). 다시 붙이려면 Ctrl+C로 끄고 새로 켜세요.", file=sys.stderr, flush=True)
                states = []
                for ch, db in outboxes.items():
                    sent, waiting = outbox_counts(db)
                    state = "끊김, 다시 붙는 중" if last_shot_failed(db) else "이어짐"
                    states.append(f"{NAMES[ch]} {state} · 보냄 {sent}" + (f" · 서버가 받지 않음 {waiting} (서버 창의 401·404를 보세요)" if waiting > 2 else ""))
                print(time.strftime("%H:%M:%S  ") + "  |  ".join(states), flush=True)
        except KeyboardInterrupt:
            print("\n끝냅니다.")
            return 0
        finally:
            for proc in running.values():
                proc.kill()
            for proc in running.values():
                proc.wait()
            log.close()


if __name__ == "__main__":
    raise SystemExit(main())
