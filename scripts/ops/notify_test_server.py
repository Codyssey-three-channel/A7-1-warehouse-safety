#!/usr/bin/env python3
"""메일과 메신저를 받아 보는 시험 서버. 밖으로 보내지 않고 이 PC에서만 받는다. 설치할 것이 없다(openssl 명령만 쓴다).

  1) python scripts/ops/notify_test_server.py          화면에 나온 export 줄을 복사한다
  2) 서버를 켤 창에 붙여 넣고 백엔드를 켠다
  3) http://127.0.0.1:8025 에서 받은 글을 본다

메일은 운영과 같이 STARTTLS로 암호화해 받는다. 받은 글은 끄면 사라진다.
실제 메일 서버와 Slack으로 가는지는 check_notify.py로 따로 확인한다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import socketserver
import ssl
import subprocess
import tempfile
import threading
from email import message_from_bytes, policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOST = "127.0.0.1"
MAX_BYTES = 5_000_000
KEEP = 200


def make_certificate(folder: Path) -> tuple[Path, Path]:
    """이 PC에서만 믿는 하루짜리 인증서를 만든다."""
    cert, key, conf = folder / "cert.pem", folder / "key.pem", folder / "openssl.cnf"
    conf.write_text(
        "[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n[dn]\nCN=localhost\n"
        "[ext]\nsubjectAltName=DNS:localhost,IP:127.0.0.1\nbasicConstraints=critical,CA:TRUE\nkeyUsage=critical,digitalSignature,keyCertSign\n",
        encoding="utf-8",
    )
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-config", conf, "-keyout", key, "-out", cert], check=True, capture_output=True)
    return cert, key


class Inbox:
    """받은 글. 새 글이 앞에 온다."""

    def __init__(self) -> None:
        self.items: list[dict] = []

    def add(self, kind: str, to: str, title: str, body: str, extra: list[str]) -> None:
        now = dt.datetime.now().strftime("%H:%M:%S")
        self.items = [{"time": now, "kind": kind, "to": to, "title": title, "body": body, "extra": extra}, *self.items][:KEEP]

    def add_mail(self, to: list[str], raw: bytes) -> None:
        msg = message_from_bytes(raw, policy=policy.default)
        text = msg.get_body(("plain",))
        # 글자가 아닌 것(사진 등)이 붙어 있으면 이름을 적어 눈에 띄게 한다
        extra = [p.get_filename() or p.get_content_type() for p in msg.walk() if not p.is_multipart() and p is not text]
        self.add("메일", ", ".join(to), str(msg["Subject"] or ""), text.get_content() if text else "", extra)

    def add_slack(self, raw: bytes) -> None:
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get("text"), str):
            raise ValueError("text가 없습니다")
        title, _, body = data["text"].partition("\n")
        self.add("메신저", "정해 둔 방", title.strip("*"), body, sorted(set(data) - {"text"}))


def smtp_handler(inbox: Inbox, tls: ssl.SSLContext) -> type[socketserver.StreamRequestHandler]:
    class Handler(socketserver.StreamRequestHandler):
        timeout = 30

        def say(self, line: str) -> None:
            self.wfile.write(line.encode() + b"\r\n")

        def handle(self) -> None:
            secure, to = False, []
            self.say("220 localhost test mail server")
            while line := self.rfile.readline(2000):
                text = line.decode("utf-8", "replace").strip()
                cmd = text.split(" ")[0].upper()
                if cmd in ("EHLO", "HELO"):
                    self.say("250 localhost" if secure else "250-localhost\r\n250 STARTTLS")
                elif cmd == "STARTTLS" and not secure:
                    self.say("220 ready")
                    self.request = self.connection = tls.wrap_socket(self.connection, server_side=True)
                    self.rfile, self.wfile, secure = self.connection.makefile("rb"), self.connection.makefile("wb", 0), True
                elif cmd == "QUIT":
                    self.say("221 bye")
                    return
                elif cmd in ("NOOP", "RSET"):
                    to = []
                    self.say("250 ok")
                elif not secure:
                    self.say("530 STARTTLS first")  # 운영 메일 서버처럼 암호화하지 않은 메일은 받지 않는다
                elif cmd == "MAIL":
                    to = []
                    self.say("250 ok")
                elif cmd == "RCPT":
                    to.append(text.partition(":")[2].split(">")[0].strip(" <"))
                    self.say("250 ok")
                elif cmd == "DATA" and to:
                    self.say("354 go")
                    raw = b""
                    while (row := self.rfile.readline()) not in (b".\r\n", b""):
                        raw += row[1:] if row.startswith(b".") else row
                        if len(raw) > MAX_BYTES:
                            return
                    inbox.add_mail(to, raw)
                    self.say("250 received")
                else:
                    self.say("502 not supported")

    return Handler


def page(items: list[dict]) -> str:
    def e(v: str) -> str:
        return html.escape(v)

    rows = "".join(
        f"<article><small>{e(i['time'])} · {e(i['kind'])} · 받는 곳: {e(i['to'])}</small><h2>{e(i['title'])}</h2><pre>{e(i['body'])}</pre>"
        f"{'<p class=warn>글자 말고 붙은 것: ' + e(', '.join(i['extra'])) + '</p>' if i['extra'] else ''}</article>"
        for i in items
    )
    return (
        "<!doctype html><html lang=ko><meta charset=utf-8><meta http-equiv=refresh content=5><title>받은 알림 (시험)</title>"
        "<style>body{font:15px/1.6 system-ui,sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem;color:#1e293b;background:#f8fafc}"
        "article{background:#fff;border:1px solid #cbd5e1;border-radius:8px;padding:12px 16px;margin:12px 0}h1{font-size:1.3rem}h2{font-size:1rem;margin:4px 0}"
        "small{color:#475569}pre{white-space:pre-wrap;font:inherit;margin:0}.warn{color:#b91c1c;font-weight:bold}</style>"
        f"<h1>받은 알림 {len(items)}건 (시험 서버)</h1>{rows or '<p>아직 받은 것이 없습니다.</p>'}</html>"
    )


def web_handler(inbox: Inbox) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def reply(self, code: int, body: str, kind: str = "text/plain") -> None:
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self.path == "/messages":
                self.reply(200, json.dumps(inbox.items, ensure_ascii=False), "application/json")
            else:
                self.reply(200, page(inbox.items), "text/html")

        def do_POST(self) -> None:
            size = int(self.headers.get("Content-Length") or 0)
            if self.path != "/slack" or not 0 < size <= MAX_BYTES:
                return self.reply(404, "not found")
            try:
                inbox.add_slack(self.rfile.read(size))
            except ValueError:
                return self.reply(400, "invalid_payload")
            self.reply(200, "ok")

        def log_message(self, *_: object) -> None:
            pass

    return Handler


class NotifyTestServer:
    """with로 켜고 끈다. 포트를 0으로 주면 빈 포트를 고른다."""

    def __init__(self, mail_port: int = 0, web_port: int = 0) -> None:
        self.inbox = Inbox()
        self._folder = tempfile.TemporaryDirectory(prefix="notify-test-")
        self.cert, key = make_certificate(Path(self._folder.name))
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(self.cert, key)
        self.mail = socketserver.ThreadingTCPServer((HOST, mail_port), smtp_handler(self.inbox, tls))
        self.web = ThreadingHTTPServer((HOST, web_port), web_handler(self.inbox))
        self.mail.daemon_threads = True

    @property
    def env(self) -> dict[str, str]:
        return {
            "SMTP_HOST": "localhost",
            "SMTP_PORT": str(self.mail.server_address[1]),
            "SMTP_USER": "",
            "SMTP_PASSWORD": "",
            "SMTP_FROM": "safety-test@localhost",
            "SLACK_WEBHOOK_URL": f"http://{HOST}:{self.web.server_address[1]}/slack",
            "SSL_CERT_FILE": str(self.cert),
        }

    def __enter__(self) -> NotifyTestServer:
        for server in (self.mail, self.web):
            threading.Thread(target=server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        for server in (self.mail, self.web):
            server.shutdown()
            server.server_close()
        self._folder.cleanup()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mail-port", type=int, default=2587)
    parser.add_argument("--web-port", type=int, default=8025)
    args = parser.parse_args()
    with NotifyTestServer(args.mail_port, args.web_port) as server:
        print("백엔드를 켤 창에 아래를 붙여 넣으세요. 이 창을 닫으면 시험 서버도 꺼집니다.\n")
        print("\n".join(f"export {k}='{v}'" for k, v in server.env.items()))
        print("\nSSL_CERT_FILE은 이 시험에만 씁니다. 그 창에서는 다른 https 주소에 연결되지 않을 수 있습니다.")
        print(f"받은 글 보기: http://{HOST}:{args.web_port}", flush=True)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            print("\n껐습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
