#!/usr/bin/env python3
"""핸드폰 카메라 시험을 한 번에 켠다. 서버와 화면을 켜고, 핸드폰 주소를 묻고, 끝나면 결과를 적는다. 저장소 폴더에서 실행한다.

  .venv/bin/python scripts/demo/phone_test.py            시작. 끝낼 때는 Ctrl+C
  .venv/bin/python scripts/demo/phone_test.py --report   지난 시험의 결과만 다시 본다

윈도우에서는 .venv/bin/python 대신 .venv\\Scripts\\python을 쓴다.
핸드폰에는 RTSP 서버 앱을 켜 둔다 (docs/phone_camera.md 1절). 메일과 메신저까지 보려면 먼저 scripts/ops/setup_notify.py를 돌린다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts" / "demo"), str(ROOT / "scripts" / "ops")]
from setup_notify import FILE as NOTIFY, ca_env, read_values  # noqa: E402
from virtual_nvr import port_is_open, server_is_up  # noqa: E402

WEIGHTS = ROOT / "models" / "rfdetr_small_best_2026-12-29.pth"
DB = ROOT / "data" / "live_cameras.db"
OUT = ROOT / "data" / "live_check"
API, SCREEN = 8000, 5173
WINDOWS = os.name == "nt"
PYTHON = r".venv\Scripts\python" if WINDOWS else ".venv/bin/python"
STEPS = """
아래를 차례로 해 보세요. 시각은 프로그램이 적습니다.
처음 켤 때 메신저와 메일로 오는 비상구, 소화기, 말통 알림은 시연용이라 무시합니다.
  1. 1분 기다린다             화면(http://localhost:5173, 박안전으로 로그인)의 '실제 카메라 시험'에 사진이 10초마다 들어온다
  2. 가운데에 종이상자를 놓는다  30초쯤 뒤 '우선 확인' 알림. 설정했으면 메신저와 메일도 온다
  3. 상자를 치운다
  4. 앱을 2분 끈다             90초 뒤 '확인 필요' 알림. 다시 켜면 이어진다
  5. 렌즈를 11분 가린다         10분 뒤 '확인 필요' 알림
"""


def problems() -> list[str]:
    """빠진 준비물과 고치는 명령."""
    out = []
    if missing := [m for m in ("uvicorn", "cv2", "rfdetr") if importlib.util.find_spec(m) is None]:
        out.append(f"{', '.join(missing)}이(가) 없습니다: {PYTHON} -m pip install -r backend/requirements.txt -r backend/requirements-detector.txt")
    if not WEIGHTS.is_file():
        out.append(f"모델이 없습니다. 비공개 저장소 A7-1-models의 릴리스 training-rfdetr-all-photos에서 00096_model__checkpoint_best_total.pth를 받아 이름을 바꿔 {WEIGHTS.relative_to(ROOT)}에 넣으세요.")
    if not shutil.which("npm"):
        out.append("npm이 없습니다: " + ("winget install OpenJS.NodeJS.LTS (설치한 뒤 창을 새로 연다)" if WINDOWS else "brew install node"))
    elif not (ROOT / "frontend" / "node_modules").is_dir():
        out.append("화면 준비가 안 됐습니다: npm --prefix frontend ci")
    out += [f"{p}번 포트를 이미 쓰고 있습니다. 켜 둔 서버나 화면을 끄세요." for p in (API, SCREEN) if port_is_open(p)]
    return out


def server_env() -> dict[str, str]:
    return {
        **os.environ, **ca_env(), **read_values(NOTIFY),
        "DEMO_LIVE_CAMERAS": "true", "DETECTOR_BACKEND": "rfdetr", "DETECTOR_WEIGHTS_PATH": str(WEIGHTS),
        "FACE_MODEL_PATH": str(ROOT / "models" / "face_detection_yunet_2023mar.onnx"), "DATABASE_URL": f"sqlite:///{DB}",
        "LOCAL_STORAGE_DIR": str(ROOT / "data" / "storage" / "live_cameras"), "PYTHONPATH": str(ROOT / "backend"), "PYTHONUTF8": "1",
    }


def stop(p: subprocess.Popen) -> None:
    """그 프로그램이 띄운 것까지 함께 끈다. npm은 화면을 따로 띄운다."""
    if WINDOWS:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        return
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass


def report(db: Path, since: str = "") -> str:
    """핸드폰 카메라에서 있었던 일. 주소와 사진은 적지 않는다. since는 DB에 적힌 모양의 UTC 시각이다."""
    def when(text: str) -> str:
        return dt.datetime.fromisoformat(text).replace(tzinfo=dt.timezone.utc).astimezone().strftime("%m-%d %H:%M:%S")

    with sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True) as conn:
        good, lost, first, last = conn.execute(
            "SELECT COALESCE(SUM(is_available),0), COALESCE(SUM(1-is_available),0), MIN(captured_at), MAX(captured_at) FROM inspections WHERE camera_id='live-phone' AND captured_at>=?", (since,)).fetchone()
        events = conn.execute("SELECT e.id, e.opened_at, e.alert_level, e.title FROM events e JOIN zones z ON z.id=e.zone_id WHERE z.camera_id='live-phone' AND e.opened_at>=? ORDER BY e.opened_at", (since,)).fetchall()
        sent = {e[0]: conn.execute("SELECT channel, status, error_message FROM notification_deliveries WHERE event_id=? ORDER BY sent_at", (e[0],)).fetchall() for e in events}
    if not first:
        return "핸드폰 사진이 한 장도 들어오지 않았습니다."
    names = {"SSE": "화면", "SLACK": "메신저", "SMTP": "메일"}
    states = {"SENT": "보냄", "MOCK_SENT": "설정 안 함", "FAILED": "실패"}
    lines = [f"핸드폰 카메라 시험 ({when(first)} ~ {when(last)})", f"- 들어온 사진 {good}장, 끊긴 점검 {lost}번", f"- 알림 {len(events)}건"]
    for key, opened, level, title in events:
        lines.append(f"  - {when(opened)} [{ {'PRIORITY': '우선 확인', 'NEEDS_REVIEW': '확인 필요', 'CAUTION': '주의'}.get(level, level)}] {title}")
        lines += [f"      {names.get(c, c)}: {states.get(s, s)}" + (f" ({why})" if s == "FAILED" and why else "") for c, s, why in dict.fromkeys(sent[key])]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args(argv)
    if a.report:
        print(report(DB) if DB.is_file() else "아직 시험한 적이 없습니다.")
        return 0
    if wrong := problems():
        print("먼저 아래를 준비하세요.\n" + "\n".join(f"- {w}" for w in wrong), file=sys.stderr)
        return 1
    if not NOTIFY.is_file():
        print("메신저와 메일은 설정하지 않아 화면 알림만 봅니다. (설정: " + PYTHON + " scripts/ops/setup_notify.py)")
    OUT.mkdir(parents=True, exist_ok=True)
    since = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    running: list[subprocess.Popen] = []
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    with (OUT / "server.log").open("w", encoding="utf-8") as log:
        try:
            print("서버와 화면을 켭니다. 처음에는 1분쯤 걸립니다.", flush=True)
            running.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(API)], cwd=ROOT, env=server_env(), stdout=log, stderr=log, start_new_session=True))
            running.append(subprocess.Popen([shutil.which("npm"), "run", "dev"], cwd=ROOT / "frontend", stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True))
            until = time.time() + 120
            while not (server_is_up(f"http://127.0.0.1:{API}/api/v1/edge/ingest") and port_is_open(SCREEN)):
                if time.time() > until or any(p.poll() is not None for p in running):
                    log.flush()
                    print("켜지 못했습니다.\n" + (OUT / "server.log").read_text(encoding="utf-8", errors="replace")[-1200:], file=sys.stderr)
                    return 1
                time.sleep(1)
            print(STEPS, flush=True)
            code = subprocess.run([sys.executable, str(ROOT / "scripts" / "demo" / "live_cameras.py"), "--phone"], cwd=ROOT).returncode
        except KeyboardInterrupt:
            code = 0
        finally:
            for p in running:
                stop(p)
            for p in running:
                p.wait()
    words = report(DB, since) if DB.is_file() else "서버가 기록을 남기지 못했습니다."
    (OUT / "phone_result.txt").write_text(words + "\n", encoding="utf-8")
    print(f"\n{words}\n\n결과 파일: {OUT / 'phone_result.txt'}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
