"""TDD 테스트: Edge edge_outbox 로컬 버퍼·우선순위 FIFO·백오프·flush (T-EDGE-01 ~ T-EDGE-04)."""

from __future__ import annotations

import datetime as dt
import http.server
import json
import threading
from pathlib import Path

from edge.edge_agent import BACKOFF_SCHEDULE_SEC, EdgeOutbox, make_idempotency_key


def test_t_edge_01_priority_fifo_eviction_rows_and_bytes(tmp_path: Path):
    ob = EdgeOutbox(tmp_path / "ob1.db", max_bytes=200, max_rows=3)
    t0 = dt.datetime(2026, 12, 20, 0, 0, tzinfo=dt.timezone.utc)
    ob.enqueue(camera_id="c1", captured_at=t0, payload={"n": 1}, frame_bytes=b"a" * 50, asset_local_path="1.png", priority=0)
    ob.enqueue(camera_id="c1", captured_at=t0 + dt.timedelta(seconds=1), payload={"n": 2}, frame_bytes=b"b" * 50, asset_local_path="2.png", priority=1)
    ob.enqueue(camera_id="c1", captured_at=t0 + dt.timedelta(seconds=2), payload={"n": 3}, frame_bytes=b"c" * 50, asset_local_path="3.png", priority=0)
    ob.enqueue(camera_id="c1", captured_at=t0 + dt.timedelta(seconds=3), payload={"n": 4}, frame_bytes=b"d" * 50, asset_local_path="4.png", priority=0)

    ready = ob.list_ready(now_ts=1e12)
    ns = [json.loads(r["payload_json"])["n"] for r in ready]
    assert 2 in ns  # priority=1 보존
    assert 1 not in ns  # 가장 오래된 저우선 제거
    assert len(ready) <= 3


def test_t_edge_02_idempotency_key_deterministic():
    ts = dt.datetime(2026, 12, 20, 1, 2, 3, tzinfo=dt.timezone.utc)
    assert make_idempotency_key("cam1", ts, b"xyz") == make_idempotency_key("cam1", ts, b"xyz")
    assert make_idempotency_key("cam1", ts, b"xyz") != make_idempotency_key("cam1", ts, b"xyZ")


def test_t_edge_03_backoff_schedule(tmp_path: Path):
    ob = EdgeOutbox(tmp_path / "ob2.db")
    k = ob.enqueue(camera_id="c1", captured_at=dt.datetime.now(dt.timezone.utc), payload={}, frame_bytes=b"x")
    base = 1000.0
    for expected in (*BACKOFF_SCHEDULE_SEC, BACKOFF_SCHEDULE_SEC[-1]):
        rc = ob.mark_failed(k, now_ts=base)
        assert rc >= 1
        assert ob.list_ready(now_ts=base + expected - 0.1) == []
        assert len(ob.list_ready(now_ts=base + expected + 0.1)) == 1


def test_t_edge_04_flush_success_and_failure(tmp_path: Path):
    received = []
    status_to_return = {"code": 200}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            ln = int(self.headers.get("Content-Length", "0"))
            received.append(json.loads(self.rfile.read(ln)))
            self.send_response(status_to_return["code"])
            self.end_headers()

        def log_message(self, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        ob = EdgeOutbox(tmp_path / "ob3.db")
        ob.enqueue(camera_id="c1", captured_at=dt.datetime.now(dt.timezone.utc), payload={"ok": True}, frame_bytes=b"1")
        status_to_return["code"] = 500
        res_fail = ob.flush(f"http://127.0.0.1:{port}/api/v1/edge/ingest", "tok")
        assert res_fail == {"sent": 0, "failed": 1, "pending": 1}

        # retry_at 리셋 후 200 성공
        ob2 = EdgeOutbox(tmp_path / "ob4.db")
        ob2.enqueue(camera_id="c1", captured_at=dt.datetime.now(dt.timezone.utc), payload={"ok": True}, frame_bytes=b"2")
        status_to_return["code"] = 200
        res_ok = ob2.flush(f"http://127.0.0.1:{port}/api/v1/edge/ingest", "tok")
        assert res_ok == {"sent": 1, "failed": 0, "pending": 0}
        assert len(received) == 2
    finally:
        srv.shutdown()


def test_rtsp_loop_reconnects_for_every_shot(tmp_path, monkeypatch):
    """연결을 연 채로 두면 버퍼의 지난 프레임을 찍는다. 끊긴 뒤에도 다음 촬영에서 다시 연결해야 한다."""
    import sys
    import types

    from edge import edge_agent

    opened, released = [], []

    class FakeCapture:
        def __init__(self, url):
            opened.append(url)

        def read(self):
            return (False, None) if len(opened) == 2 else (True, types.SimpleNamespace(shape=(4, 4, 3)))

        def release(self):
            released.append(1)

    encoded = types.SimpleNamespace(tobytes=lambda: b"jpg")
    monkeypatch.setitem(sys.modules, "cv2", types.SimpleNamespace(VideoCapture=FakeCapture, imencode=lambda ext, f: (True, encoded)))
    monkeypatch.setattr(edge_agent.time, "sleep", lambda s: None)
    monkeypatch.setattr(edge_agent.EdgeOutbox, "flush", lambda self, *a, **k: {})
    out = edge_agent.capture_rtsp_loop(
        rtsp_url="rtsp://x", camera_id="c", outbox=edge_agent.EdgeOutbox(tmp_path / "o.db"), ingest_url="u", edge_token="t", max_frames=2
    )
    assert (out["captured"], out["failed_reads"], len(opened), len(released)) == (2, 1, 3, 3)
