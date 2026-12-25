#!/usr/bin/env python3
"""현장 Edge 노드 수집·1차 추론·edge_outbox 로컬 버퍼 에이전트 (Q13, Q29, Q36).

특징:
- SQLite 기반 영속 `edge_outbox` (단절 시 store-and-forward, 복구 시 idempotent 재전송)
- 버퍼 상한 기본 2GB / 10,000건: 초과 시 저우선 RAW 이미지부터 FIFO 정리, PRIORITY 메타 보존
- 원본 프레임은 로컬에 두고 전송할 때 동봉한다. 보낸 뒤에도 24시간 두었다가 지운다 (통합 명세 5.8절)
- 촬영 주기는 중앙이 응답으로 알려 준 구역 점검 주기를 따른다
- NTP 시계 드리프트 측정을 위한 captured_at (UTC ISO-8601) 부여
"""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop edge/edge_agent.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import socket
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

DEFAULT_MAX_BYTES = 2 * 1024 * 1024 * 1024  # 2GB (Q36)
DEFAULT_MAX_ROWS = 10_000  # 10,000건 (Q36)
FRAME_KEEP_SEC = 24 * 3600
BACKOFF_SCHEDULE_SEC = (2, 5, 15, 60)
WATCHDOG_PING_SEC = 30.0  # safety-cv-edge.service의 WatchdogSec보다 짧아야 한다


def tell_alive() -> None:
    """systemd에 살아 있다고 알린다. 알리지 않으면 WatchdogSec마다 다시 켜진다. systemd로 켜지 않았으면 아무 일도 하지 않는다."""
    address = os.environ.get("NOTIFY_SOCKET", "")
    if not address:
        return
    if address.startswith("@"):
        address = "\0" + address[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.sendto(b"WATCHDOG=1", address)
    except OSError as exc:
        print(json.dumps({"level": "WARN", "event": "WATCHDOG_NOTIFY_FAILED", "error": str(exc)}))


def rest(seconds: float) -> None:
    """다음 촬영까지 쉰다. 점검 주기가 길어도 멈춘 것으로 보이지 않게 나눠 쉬며 알린다."""
    until = time.monotonic() + seconds
    while (left := until - time.monotonic()) > 0:
        tell_alive()
        time.sleep(min(left, WATCHDOG_PING_SEC))


def make_idempotency_key(camera_id: str, captured_at: dt.datetime, frame_bytes: bytes) -> str:
    ts_ms = int(captured_at.timestamp() * 1000)
    digest8 = hashlib.sha256(frame_bytes).hexdigest()[:8]
    return f"{camera_id}:{ts_ms}:{digest8}"


class EdgeOutbox:
    def __init__(
        self,
        db_path: Path,
        max_bytes: int = DEFAULT_MAX_BYTES,
        max_rows: int = DEFAULT_MAX_ROWS,
    ) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.max_bytes = max_bytes
        self.max_rows = max_rows
        self.central_interval_sec: float | None = None  # 중앙이 마지막으로 알려 준 촬영 주기
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        # SQLite's transaction context commits or rolls back but leaves the file open.
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.row_factory = sqlite3.Row
            yield conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS edge_outbox (
                    idempotency_key TEXT PRIMARY KEY,
                    camera_id TEXT NOT NULL,
                    captured_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    asset_local_path TEXT,
                    asset_size_bytes INTEGER NOT NULL DEFAULT 0,
                    priority INTEGER NOT NULL DEFAULT 0,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    next_retry_at REAL NOT NULL DEFAULT 0,
                    synced_at TEXT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_outbox_pending ON edge_outbox (synced_at, priority DESC, captured_at ASC)"
            )

    def enqueue(
        self,
        *,
        camera_id: str,
        captured_at: dt.datetime,
        payload: dict[str, Any],
        frame_bytes: bytes,
        asset_local_path: str | None = None,
        priority: int = 0,
    ) -> str:
        key = payload.get("idempotency_key") or make_idempotency_key(camera_id, captured_at, frame_bytes)
        payload = {**payload, "idempotency_key": key, "camera_id": camera_id, "captured_at": captured_at.isoformat()}
        asset_size = len(frame_bytes) if asset_local_path else 0
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO edge_outbox
                  (idempotency_key, camera_id, captured_at, payload_json, asset_local_path, asset_size_bytes, priority)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    key,
                    camera_id,
                    captured_at.isoformat(),
                    json.dumps(payload, ensure_ascii=False),
                    asset_local_path,
                    asset_size,
                    priority,
                ),
            )
            self._enforce_limits(conn)
        return key

    def _unlink_safe(self, local_path: str | None) -> None:
        if not local_path:
            return
        try:
            p = Path(local_path)
            if p.exists():
                p.unlink()
        except OSError:
            pass

    def save_frame(self, camera_id: str, captured_at: dt.datetime, frame_bytes: bytes) -> str:
        folder = self.db_path.parent / "frames"
        folder.mkdir(exist_ok=True)
        path = folder / f"{camera_id}_{int(captured_at.timestamp() * 1000)}.jpg"
        path.write_bytes(frame_bytes)
        return str(path)

    def purge_sent(self, now_ts: float | None = None) -> int:
        """보낸 지 24시간이 지난 원본과 기록을 지운다. 아직 못 보낸 것은 남긴다."""
        cutoff = dt.datetime.fromtimestamp((time.time() if now_ts is None else now_ts) - FRAME_KEEP_SEC, dt.timezone.utc).isoformat()
        with self._connect() as conn:
            old = conn.execute("SELECT idempotency_key, asset_local_path FROM edge_outbox WHERE synced_at < ?", (cutoff,)).fetchall()
            for row in old:
                self._unlink_safe(row["asset_local_path"])
                conn.execute("DELETE FROM edge_outbox WHERE idempotency_key = ?", (row["idempotency_key"],))
        return len(old)

    def _enforce_limits(self, conn: sqlite3.Connection) -> int:
        evicted = 0
        while True:
            row_count, total_bytes = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(asset_size_bytes), 0) FROM edge_outbox WHERE synced_at IS NULL"
            ).fetchone()
            if row_count <= self.max_rows and total_bytes <= self.max_bytes:
                break
            # 1) 용량 초과(max_bytes)이고 행 수는 여유가 있을 때: 저우선 첨부 이미지부터 정리하여 PRIORITY 메타 보존
            if total_bytes > self.max_bytes and row_count <= self.max_rows:
                low_with_asset = conn.execute(
                    """
                    SELECT idempotency_key, asset_local_path, priority FROM edge_outbox
                    WHERE synced_at IS NULL AND asset_size_bytes > 0
                    ORDER BY priority ASC, captured_at ASC
                    LIMIT 1
                    """
                ).fetchone()
                if low_with_asset is not None:
                    self._unlink_safe(low_with_asset["asset_local_path"])
                    if int(low_with_asset["priority"]) > 0:
                        conn.execute(
                            "UPDATE edge_outbox SET asset_local_path = NULL, asset_size_bytes = 0 WHERE idempotency_key = ?",
                            (low_with_asset["idempotency_key"],),
                        )
                    else:
                        conn.execute(
                            "DELETE FROM edge_outbox WHERE idempotency_key = ?",
                            (low_with_asset["idempotency_key"],),
                        )
                    evicted += 1
                    continue
            # 2) 행 수 초과 시: 저우선 행부터 FIFO 삭제 (로컬 첨부 파일도 함께 제거)
            victim = conn.execute(
                """
                SELECT idempotency_key, asset_local_path FROM edge_outbox
                WHERE synced_at IS NULL
                ORDER BY priority ASC, captured_at ASC
                LIMIT 1
                """
            ).fetchone()
            if victim is None:
                break
            self._unlink_safe(victim["asset_local_path"])
            conn.execute("DELETE FROM edge_outbox WHERE idempotency_key = ?", (victim["idempotency_key"],))
            evicted += 1
        return evicted

    def pending_count(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM edge_outbox WHERE synced_at IS NULL").fetchone()[0])

    def list_ready(self, now_ts: float | None = None, limit: int = 50) -> list[dict[str, Any]]:
        now_val = time.time() if now_ts is None else now_ts
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM edge_outbox
                WHERE synced_at IS NULL AND next_retry_at <= ?
                ORDER BY priority DESC, captured_at ASC
                LIMIT ?
                """,
                (now_val, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def mark_synced(self, idempotency_key: str) -> None:
        now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                "UPDATE edge_outbox SET synced_at = ? WHERE idempotency_key = ?",
                (now_iso, idempotency_key),
            )

    def mark_failed(self, idempotency_key: str, now_ts: float | None = None) -> int:
        now_val = time.time() if now_ts is None else now_ts
        with self._connect() as conn:
            row = conn.execute(
                "SELECT retry_count FROM edge_outbox WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            retry_count = (int(row["retry_count"]) if row else 0) + 1
            delay = BACKOFF_SCHEDULE_SEC[min(retry_count - 1, len(BACKOFF_SCHEDULE_SEC) - 1)]
            conn.execute(
                "UPDATE edge_outbox SET retry_count = ?, next_retry_at = ? WHERE idempotency_key = ?",
                (retry_count, now_val + delay, idempotency_key),
            )
            return retry_count

    def _build_outbound_body(self, row: dict[str, Any]) -> bytes:
        payload = json.loads(row["payload_json"])
        local_path = row.get("asset_local_path")
        if local_path and not payload.get("image_base64"):
            p = Path(local_path)
            if p.exists():
                payload["image_base64"] = base64.b64encode(p.read_bytes()).decode("ascii")
        return json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def _read_interval(self, body: bytes) -> None:
        try:
            value = float(json.loads(body)["capture_interval_sec"])
        except (ValueError, KeyError, TypeError):
            return  # 이미 받은 사진이거나 이전 버전의 중앙 서버
        if value >= 1:
            self.central_interval_sec = value

    def flush(
        self,
        ingest_url: str,
        edge_token: str,
        timeout_sec: float = 10.0,
        *,
        transport: Callable[[str, bytes, dict[str, str], float], int] | None = None,
    ) -> dict[str, int]:
        sent = 0
        failed = 0
        headers = {
            "Content-Type": "application/json",
            "X-Edge-Token": edge_token,
        }
        for row in self.list_ready():
            tell_alive()  # 중앙이 끊기면 한 건에 timeout_sec씩 걸린다
            body = self._build_outbound_body(row)
            try:
                if transport is not None:
                    status_code = transport(ingest_url, body, headers, timeout_sec)
                else:
                    req = urllib.request.Request(ingest_url, data=body, headers=headers, method="POST")
                    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                        status_code = int(resp.status)
                        self._read_interval(resp.read())
                if 200 <= status_code < 300:
                    self.mark_synced(row["idempotency_key"])
                    sent += 1
                else:
                    self.mark_failed(row["idempotency_key"])
                    failed += 1
            except (urllib.error.URLError, TimeoutError, OSError):
                self.mark_failed(row["idempotency_key"])
                failed += 1
        return {"sent": sent, "failed": failed, "pending": self.pending_count()}


def fit_frame(frame: Any, size: tuple[int, int]) -> Any:
    """비율을 지켜 size(가로, 세로)에 맞추고 남는 곳은 검게 채운다. 카메라마다 해상도가 달라도 구역 좌표가 맞는다."""
    import cv2  # type: ignore

    h, w = frame.shape[:2]
    if (w, h) == size:
        return frame
    scale = min(size[0] / w, size[1] / h)
    new_w, new_h = round(w * scale), round(h * scale)
    left, top = (size[0] - new_w) // 2, (size[1] - new_h) // 2
    small = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    return cv2.copyMakeBorder(small, top, size[1] - new_h - top, left, size[0] - new_w - left, cv2.BORDER_CONSTANT)


def frame_size(text: str) -> tuple[int, int]:
    w, h = (int(v) for v in text.lower().split("x"))
    if w < 1 or h < 1:
        raise ValueError("1280x720처럼 적으세요.")
    return w, h


def capture_rtsp_loop(
    *,
    rtsp_url: str,
    camera_id: str,
    outbox: EdgeOutbox,
    ingest_url: str,
    edge_token: str,
    interval_sec: float = 30.0,
    max_frames: int = 0,
    disk_warn_pct: float = 85.0,
    fit: tuple[int, int] | None = None,
) -> dict[str, int]:
    """실제 NVR/IP CCTV RTSP 스트림 캡처 → outbox 적재 → flush 루프 (opencv 미설치 시 fail-closed)."""
    if not rtsp_url:
        raise ValueError("RTSP_URL 이 비어 있습니다.")
    try:
        import cv2  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "opencv-python-headless 미설치: 현장 Edge RTSP 캡처를 위해 cv2 패키지를 설치하세요."
        ) from exc

    import shutil

    captured = 0
    failed_reads = 0

    def finish_shot(started: float) -> None:
        """보내고, 다음 촬영 시각까지 쉰다. 촬영과 전송에 걸린 시간은 주기에서 뺀다."""
        outbox.flush(ingest_url, edge_token)
        outbox.purge_sent()
        if max_frames <= 0 or captured < max_frames:
            rest((outbox.central_interval_sec or interval_sec) - (time.monotonic() - started))

    while max_frames <= 0 or captured < max_frames:
        started = time.monotonic()
        tell_alive()
        usage = shutil.disk_usage(outbox.db_path.parent)
        used_pct = (usage.used / usage.total) * 100.0 if usage.total else 0.0
        if used_pct >= disk_warn_pct:
            print(json.dumps({"level": "WARN", "event": "DISK_USAGE_HIGH", "used_pct": round(used_pct, 1)}))
        # 연결을 연 채로 쉬면 버퍼에 쌓인 지난 프레임을 읽는다. 매번 새로 연결해 지금 화면을 찍고, 끊겨도 다시 붙는다
        cap = cv2.VideoCapture(rtsp_url)
        try:
            ok, frame = cap.read()
        finally:
            cap.release()
        now = dt.datetime.now(dt.timezone.utc)
        if not ok or frame is None:
            failed_reads += 1
            outbox.enqueue(
                camera_id=camera_id,
                captured_at=now,
                payload={"is_available": False, "error_code": "RTSP_READ_FAILED"},
                frame_bytes=b"",
            )
            finish_shot(started)
            continue
        if fit:
            frame = fit_frame(frame, fit)
        enc_ok, buf = cv2.imencode(".jpg", frame)
        if not enc_ok:
            failed_reads += 1
            time.sleep(1.0)
            continue
        frame_bytes = buf.tobytes()
        outbox.enqueue(
            camera_id=camera_id,
            captured_at=now,
            payload={"source_resolution": f"{frame.shape[1]}x{frame.shape[0]}"},
            frame_bytes=frame_bytes,
            asset_local_path=outbox.save_frame(camera_id, now, frame_bytes),
            priority=0,
        )
        captured += 1
        finish_shot(started)
    return {"captured": captured, "failed_reads": failed_reads, "pending": outbox.pending_count()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Edge 노드 outbox 버퍼 및 전송기")
    parser.add_argument(
        "--db",
        type=Path,
        default=Path(os.environ.get("OUTBOX_DB_PATH", "./data/edge_outbox.db")),
    )
    parser.add_argument("--status", action="store_true", help="대기 건수 출력")
    parser.add_argument("--flush", action="store_true", help="중앙 /edge/ingest 로 재전송")
    parser.add_argument("--stream", action="store_true", help="실시간 RTSP 캡처 루프 실행 (opencv 필수)")
    parser.add_argument("--rtsp-url", default=os.environ.get("RTSP_URL", ""))
    parser.add_argument("--camera-id", default=os.environ.get("CAMERA_ID", "CAM-01"))
    parser.add_argument("--interval-sec", type=float, default=float(os.environ.get("CAPTURE_INTERVAL_SEC", "30")))
    parser.add_argument("--max-frames", type=int, default=0)
    parser.add_argument("--fit", type=frame_size, metavar="1280x720", help="사진을 이 크기에 맞춰 보낸다. 없으면 카메라의 크기 그대로")
    args = parser.parse_args(argv)

    outbox = EdgeOutbox(args.db)
    url = os.environ.get("CENTRAL_INGEST_URL", "http://127.0.0.1:8000/api/v1/edge/ingest")
    token = os.environ.get("EDGE_API_TOKEN", "")
    if args.stream:
        res = capture_rtsp_loop(
            rtsp_url=args.rtsp_url,
            camera_id=args.camera_id,
            outbox=outbox,
            ingest_url=url,
            edge_token=token,
            interval_sec=args.interval_sec,
            max_frames=args.max_frames,
            fit=args.fit,
        )
        print(json.dumps(res, ensure_ascii=False))
        return 0
    if args.flush:
        result = outbox.flush(url, token)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    print(json.dumps({"db": str(args.db), "pending": outbox.pending_count()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
