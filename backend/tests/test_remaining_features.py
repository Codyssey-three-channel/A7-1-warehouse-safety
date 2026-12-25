"""사진에서 물건 윤곽 찾기(B8), 기록 삭제(B3), 사업장 추가(C3), 알림 발송(A7)."""

from __future__ import annotations

import datetime as dt
import json
import socket
import ssl
import subprocess
import threading
from email import message_from_string, policy
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from sqlalchemy import func, select

from app.core import config as cfg_mod
from app.core.security import utcnow
from app.models import Camera, Event, EventStateHistory, EvidenceAsset, Inspection, NotificationDelivery, ObjectProfile, Site, TrainingRecord, User, Zone
from app.services import adapters
from app.services.record_retention import purge_old_records
from tests.conftest import get_demo_user_headers
from tests.mocks.drives import MockSegmenterDriver
from tests.test_alert_confirm import INSIDE, OUT, Rig, db  # noqa: F401

# ---- B8 윤곽 제안 ----


def photo_of(client, headers) -> str:
    return next(z for z in (client.get(f"/api/v1/zones/{z['id']}", headers=headers).json() for z in client.get("/api/v1/zones", headers=headers).json()) if z["latest_raw_asset_id"])["latest_raw_asset_id"]


def test_outline_is_made_from_the_photo_on_screen(demo_client):
    headers = get_demo_user_headers(demo_client, "manager@local")
    url, body = "/api/v1/objects/segment-preview", {"asset_id": photo_of(demo_client, headers), "point_x": 100, "point_y": 100}
    seg = MockSegmenterDriver()
    adapters.set_segmenter_adapter(seg)
    try:
        r = demo_client.post(url, headers=headers, json=body)
        assert r.status_code == 200 and len(r.json()["polygon"]) == 4 and r.json()["is_mock"] is True
        assert seg.calls == [(*adapters.image_size(demo_client.get(f"/api/v1/assets/{body['asset_id']}/content", headers=headers).content), (100.0, 100.0))]
        assert demo_client.post(url, headers=headers, json={**body, "asset_id": "없는 사진"}).status_code == 404
        assert demo_client.post(url, headers=headers, json={**body, "point_x": 99999}).status_code == 422
        seg.segment_from_point = lambda image, point: []
        assert demo_client.post(url, headers=headers, json=body).status_code == 422
    finally:
        adapters.reset_adapters()


# ---- B3 기록 삭제 ----


def closed_event(db, rig, *, years: float) -> Event:  # noqa: F811
    """years년 전에 끝난 알림. 그때의 점검 기록도 같은 날짜로 옮긴다."""
    at = utcnow() - dt.timedelta(days=365 * years)
    ev = rig.events()[-1]
    ev.action_status, ev.resolved_at = "RESOLVED", at
    db.flush()
    for h in db.scalars(select(EventStateHistory).where(EventStateHistory.event_id == ev.id)):
        h.changed_at = at
    for i in db.scalars(select(Inspection).where(Inspection.camera_id == rig.cam.id)):
        i.captured_at = at
        db.get(EvidenceAsset, i.raw_asset_id).deleted_at = at
    db.flush()
    return ev


def left(db, rig, ev) -> tuple[int, int]:  # noqa: F811
    db.expire_all()
    return (
        db.scalar(select(func.count()).select_from(Event).where(Event.id == ev)),
        db.scalar(select(func.count()).select_from(Inspection).where(Inspection.camera_id == rig.cam.id)),
    )


@pytest.mark.parametrize(("years", "hazardous", "kept"), [(2.9, False, True), (3.1, False, False), (3.1, True, True), (5.1, True, False)])
def test_closed_records_are_deleted_after_their_term(db, years, hazardous, kept):  # noqa: F811
    rig = Rig(db, obj={"is_hazardous": hazardous})
    for _ in range(3):
        rig.shoot(OUT)
    ev = closed_event(db, rig, years=years)
    db.add(TrainingRecord(site_id=ev.site_id, related_event_id=ev.id, target_group="전원", trained_at=utcnow(), summary="교육"))
    db.flush()
    event_id, assets = ev.id, set(db.scalars(select(Inspection.raw_asset_id).where(Inspection.camera_id == rig.cam.id)))
    out = purge_old_records(db, rig.cam.site_id)
    assert left(db, rig, event_id) == ((1, 3) if kept else (0, 0))
    assert out["deleted_events"] == (0 if kept else 1)
    if not kept:
        assert not db.scalar(select(func.count()).select_from(NotificationDelivery).where(NotificationDelivery.event_id == event_id))
        assert not db.scalar(select(func.count()).select_from(EvidenceAsset).where(EvidenceAsset.id.in_(assets)))
        assert db.scalar(select(func.count()).select_from(TrainingRecord).where(TrainingRecord.summary == "교육")) == 1  # 교육 기록은 남는다


def test_open_alert_is_never_deleted(db):  # noqa: F811
    rig = Rig(db)
    for _ in range(3):
        rig.shoot(OUT)
    ev = closed_event(db, rig, years=9)
    ev.action_status, ev.resolved_at = "ALERT_OPEN", None
    db.flush()
    purge_old_records(db, rig.cam.site_id)
    assert left(db, rig, ev.id) == (1, 1)  # 알림이 가리키는 점검은 함께 남는다


@pytest.mark.parametrize("name", ["RECORD_RETENTION_DAYS", "HAZMAT_RECORD_RETENTION_DAYS"])
def test_record_term_cannot_be_shortened(monkeypatch, name):
    monkeypatch.setenv(name, "30")
    with pytest.raises(ValueError, match=name):
        cfg_mod.Settings()


# ---- C3 사업장 추가 ----


def test_new_site_is_separate_and_usable(db, demo_client):  # noqa: F811
    admin = get_demo_user_headers(demo_client, "admin@local")
    body = {"site_name": "제2공장", "admin_name": "새 관리자", "admin_email": "new@site2.example", "admin_password": "long-enough-password"}
    assert demo_client.post("/api/v1/sites", headers=get_demo_user_headers(demo_client, "manager@local"), json=body).status_code == 403
    made = demo_client.post("/api/v1/sites", headers=admin, json=body)
    assert made.status_code == 201
    assert demo_client.post("/api/v1/sites", headers=admin, json={**body, "site_name": "제3공장"}).status_code == 409
    assert db.scalar(select(func.count()).select_from(Site).where(Site.name == "제3공장")) == 0

    token = demo_client.post("/api/v1/auth/login", json={"email": body["admin_email"], "password": body["admin_password"]}).json()["access_token"]
    new = {"Authorization": f"Bearer {token}"}
    assert [u["email"] for u in demo_client.get("/api/v1/users", headers=new).json()] == [body["admin_email"]]
    for path in ("zones", "cameras", "events?tab=all", "facilities"):
        assert demo_client.get(f"/api/v1/{path}", headers=new).json() == []
    assert len(demo_client.get("/api/v1/approvals/templates", headers=new).json()) == len(demo_client.get("/api/v1/approvals/templates", headers=admin).json())
    assert len(demo_client.get("/api/v1/notification-policies", headers=new).json()) == 3
    old_zone = db.scalar(select(Zone.id))
    assert demo_client.get(f"/api/v1/zones/{old_zone}", headers=new).status_code == 404
    assert body["admin_email"] not in [u["email"] for u in demo_client.get("/api/v1/users", headers=admin).json()]


# ---- A7 메일과 메신저: 진짜 연결로 이 컴퓨터 안의 서버에 보낸다 ----


@pytest.fixture()
def tls(tmp_path, monkeypatch):
    cert, key = tmp_path / "c.pem", tmp_path / "k.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost", "-keyout", key, "-out", cert], check=True, capture_output=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    monkeypatch.setenv("SSL_CERT_FILE", str(cert))
    return context


def smtp_server(context: ssl.SSLContext, *, starttls: bool, offer_tls: bool = True) -> tuple[int, list[str]]:
    """편지 한 통을 받는 작은 메일 서버. 받은 줄을 모아 돌려준다."""
    server, lines = socket.create_server(("127.0.0.1", 0)), []

    def serve() -> None:
        conn, _ = server.accept()
        conn = conn if starttls else context.wrap_socket(conn, server_side=True)
        stream, in_body = conn.makefile("rwb"), False

        def say(text: str) -> None:
            stream.write(text.encode() + b"\r\n")
            stream.flush()

        say("220 test")
        while raw := stream.readline():
            line = raw.decode().rstrip()
            lines.append(line)
            word = line.split(" ")[0].upper()
            if in_body:
                in_body = line != "."
                if not in_body:
                    say("250 ok")
            elif word == "EHLO":
                secure = isinstance(conn, ssl.SSLSocket)
                say("250-test\r\n250 AUTH PLAIN" if secure else "250-test\r\n250 STARTTLS" if offer_tls else "250 test")
            elif word == "STARTTLS":
                say("220 go")
                conn = context.wrap_socket(conn, server_side=True)
                stream = conn.makefile("rwb")
            elif word == "DATA":
                in_body = True
                say("354 go")
            elif word == "QUIT":
                return say("221 bye")
            else:
                say("235 ok" if word == "AUTH" else "250 ok")

    threading.Thread(target=serve, daemon=True).start()
    return server.getsockname()[1], lines


def notifier_env(monkeypatch, **env) -> None:
    for k, v in env.items():
        monkeypatch.setenv(k, str(v))
    cfg_mod.get_settings.cache_clear()


@pytest.mark.parametrize("starttls", [False, True])
def test_mail_is_really_sent_over_tls(monkeypatch, tls, starttls):
    port, lines = smtp_server(tls, starttls=starttls)
    if not starttls:  # 465번 포트는 시험에서 열 수 없어 465로 다루게만 한다
        real = adapters.smtplib.SMTP_SSL
        monkeypatch.setattr(adapters.smtplib, "SMTP_SSL", lambda host, _port, **kw: real(host, port, **kw))
    notifier_env(monkeypatch, SMTP_HOST="localhost", SMTP_PORT=port if starttls else 465, SMTP_USER="u", SMTP_PASSWORD="p", SMTP_FROM="safety@example.com")
    assert adapters.DefaultNotifierDriver().send("SMTP", "처리되지 않은 알림 2건", "비상구가 막힘", to=["a@example.com", "b@example.com"]) == ("SENT", None)
    assert [ln for ln in lines if ln.upper().startswith("RCPT")] == ["rcpt TO:<a@example.com>", "rcpt TO:<b@example.com>"]
    mail = message_from_string("\n".join(lines[lines.index("data") + 1 : lines.index(".")]), policy=policy.default)  # 본문은 base64
    assert (mail["Subject"], mail["To"]) == ("처리되지 않은 알림 2건", "a@example.com, b@example.com")
    assert mail.get_content().strip() == "비상구가 막힘"


def test_mail_is_not_sent_without_encryption(monkeypatch, tls):
    port, lines = smtp_server(tls, starttls=True, offer_tls=False)
    notifier_env(monkeypatch, SMTP_HOST="localhost", SMTP_PORT=port, SMTP_USER="u", SMTP_PASSWORD="p", SMTP_FROM="safety@example.com")
    assert adapters.DefaultNotifierDriver().send("SMTP", "제목", "본문", to=["a@example.com"])[0] == "FAILED"
    assert not any(ln.upper().startswith(("AUTH", "MAIL")) for ln in lines)


def test_company_mail_server_with_its_own_certificate(monkeypatch, tls, tmp_path):
    monkeypatch.delenv("SSL_CERT_FILE")
    env = {"SMTP_HOST": "localhost", "SMTP_USER": "u", "SMTP_PASSWORD": "p", "SMTP_FROM": "safety@example.com"}
    port, lines = smtp_server(tls, starttls=True)
    notifier_env(monkeypatch, SMTP_PORT=port, **env)
    assert adapters.DefaultNotifierDriver().send("SMTP", "제목", "본문", to=["a@example.com"])[0] == "FAILED"  # 모르는 인증서
    port, lines = smtp_server(tls, starttls=False)
    notifier_env(monkeypatch, SMTP_PORT=port, SMTP_SECURITY="ssl", SMTP_CA_FILE=tmp_path / "c.pem", **env)
    assert adapters.DefaultNotifierDriver().send("SMTP", "제목", "본문", to=["a@example.com"]) == ("SENT", None)


def test_company_relay_without_encryption_never_gets_a_password(monkeypatch, tls):
    port, lines = smtp_server(tls, starttls=True, offer_tls=False)
    notifier_env(monkeypatch, SMTP_HOST="localhost", SMTP_PORT=port, SMTP_USER="u", SMTP_PASSWORD="p", SMTP_FROM="safety@example.com", SMTP_SECURITY="none")
    assert "로그인하지 않습니다" in adapters.DefaultNotifierDriver().send("SMTP", "제목", "본문", to=["a@example.com"])[1]
    assert not lines
    notifier_env(monkeypatch, SMTP_USER="", SMTP_PASSWORD="")
    assert adapters.DefaultNotifierDriver().send("SMTP", "제목", "본문", to=["a@example.com"]) == ("SENT", None)
    assert not any(ln.upper().startswith("AUTH") for ln in lines)


def test_messenger_webhook_gets_the_message(monkeypatch):
    got = []

    class Hook(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            assert "urllib" not in self.headers["User-Agent"]
            got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Hook)
    threading.Thread(target=server.handle_request, daemon=True).start()
    notifier_env(monkeypatch, SLACK_WEBHOOK_URL=f"http://127.0.0.1:{server.server_port}/hook")
    assert adapters.DefaultNotifierDriver().send("SLACK", "우선 확인", "비상구가 막힘")[0] == "SENT"
    assert got == [{"text": "*우선 확인*\n비상구가 막힘"}]
