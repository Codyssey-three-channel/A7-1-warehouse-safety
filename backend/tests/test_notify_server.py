"""시험 서버(scripts/ops/notify_test_server.py)로 메일과 메신저를 실제로 주고받아 본다 (A7)."""

from __future__ import annotations

import importlib.util
import json
import smtplib
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.services.adapters import send_notification
from tests.conftest import get_demo_user_headers

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "ops" / "notify_test_server.py"
_SPEC = importlib.util.spec_from_file_location("notify_test_server", _PATH)
tool = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(tool)


@pytest.fixture()
def server(monkeypatch, demo_client):
    with tool.NotifyTestServer() as s:
        for key, value in s.env.items():
            monkeypatch.setenv(key, value)
        get_settings.cache_clear()
        yield s
    monkeypatch.undo()
    get_settings.cache_clear()


def test_mail_and_messenger_arrive_as_text(server):
    body = "출입구 앞에 상자 2개\n.점으로 시작하는 줄"
    assert send_notification("SMTP", "[우선 확인] 소화기 앞 막힘", body, to=["a@site.test", "b@site.test"]) == ("SENT", None)
    assert send_notification("SLACK", "[우선 확인] 소화기 앞 막힘", body)[0] == "SENT"
    slack, mail = server.inbox.items
    assert mail["to"] == "a@site.test, b@site.test" and slack["kind"] == "메신저"
    for got in (mail, slack):
        assert got["title"] == "[우선 확인] 소화기 앞 막힘" and got["body"].strip() == body and got["extra"] == []
    base = server.env["SLACK_WEBHOOK_URL"].removesuffix("/slack")
    with urllib.request.urlopen(base + "/messages", timeout=5) as r:
        assert len(json.load(r)) == 2
    with urllib.request.urlopen(base, timeout=5) as r:
        assert "소화기 앞 막힘" in r.read().decode()


def test_unencrypted_mail_and_broken_messages_are_refused(server):
    with smtplib.SMTP("localhost", int(server.env["SMTP_PORT"]), timeout=5) as s, pytest.raises(smtplib.SMTPException):
        s.sendmail("a@site.test", ["b@site.test"], "hi")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(server.env["SLACK_WEBHOOK_URL"], data=b'{"blocks": []}', timeout=5)
    assert e.value.code == 400 and server.inbox.items == []


def test_untrusted_certificate_is_not_sent(server, monkeypatch):
    monkeypatch.delenv("SSL_CERT_FILE")
    status, detail = send_notification("SMTP", "제목", "내용", to=["a@site.test"])
    assert status == "FAILED" and "CERTIFICATE_VERIFY_FAILED" in detail and server.inbox.items == []


def test_attachment_is_pointed_out():
    from email.message import EmailMessage

    msg = EmailMessage()
    msg["Subject"] = "사진"
    msg.set_content("글")
    msg.add_attachment(b"x", maintype="image", subtype="jpeg", filename="a.jpg")
    box = tool.Inbox()
    box.add_mail(["a@site.test"], msg.as_bytes())
    assert box.items[0]["extra"] == ["a.jpg"] and "a.jpg" in tool.page(box.items)


def test_alert_mail_says_where_and_goes_to_the_zone_owner(server, demo_client):
    """시연 시나리오를 눌러 알림이 구역 주 담당자의 메일까지 가는지 본다."""
    headers = get_demo_user_headers(demo_client, "manager@local")
    assert demo_client.post("/api/v1/demo/run/UC-04", headers=headers).json()["events_created"]
    mail = next(m for m in server.inbox.items if m["kind"] == "메일")
    slack = next(m for m in server.inbox.items if m["kind"] == "메신저")
    assert mail["to"] == "assignee@local" and mail["title"].startswith("[우선 확인] ")
    for got in (mail, slack):
        assert got["body"].startswith("구역: ") and "\n발생: " in got["body"] and got["extra"] == []


def test_check_notify_mails_each_person_separately(server, capsys):
    """받는 사람끼리 서로의 주소가 보이지 않게 한 사람씩 보낸다."""
    spec = importlib.util.spec_from_file_location("check_notify", _PATH.with_name("check_notify.py"))
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    assert check.main(["--mail", "a@site.test", "b@site.test"]) == 0
    assert sorted(m["to"] for m in server.inbox.items) == ["a@site.test", "b@site.test"]
    assert check.main(["--mail", "long.name@site.test"]) == 0
    out = capsys.readouterr().out
    assert "lo***@site.test" in out and "long.name" not in out


def test_refused_address_is_masked_in_the_record(monkeypatch):
    def refuse(*_):
        raise smtplib.SMTPRecipientsRefused({"long.name@site.test": (550, b"5.1.1 <long.name@site.test> unknown")})

    monkeypatch.setenv("SMTP_HOST", "mail.site.test")
    monkeypatch.setenv("SMTP_FROM", "safety@site.test")
    monkeypatch.setattr("app.services.adapters._open_smtp", refuse)
    get_settings.cache_clear()
    status, detail = send_notification("SMTP", "제목", "내용", to=["long.name@site.test"])
    get_settings.cache_clear()
    assert status == "FAILED" and "long.name" not in detail and "lo***@site.test" in detail
