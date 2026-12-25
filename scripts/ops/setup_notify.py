#!/usr/bin/env python3
"""메신저와 메일 값을 물어 .env.notify에 적고, 시험 글을 한 번 보낸다. 저장소 폴더에서 실행한다.

  .venv/bin/python scripts/ops/setup_notify.py             메신저와 메일을 차례로 묻는다. 엔터만 치면 건너뛴다
  .venv/bin/python scripts/ops/setup_notify.py --test      적어 둔 값으로 다시 보내 본다

비밀 값은 입력할 때 보이지 않고, .env.notify는 Git에 올라가지 않는다. 핸드폰 시험(scripts/demo/phone_test.py)이 이 값을 읽는다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import getpass
import os
import re
import ssl
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
FILE = ROOT / ".env.notify"
MAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def webhook_url(text: str) -> str:
    """Slack이나 Discord의 웹훅 주소. Discord는 뒤에 /slack을 붙이면 Slack과 같은 글을 받는다."""
    text = text.strip()
    parts = urlsplit(text)
    if parts.scheme == "https" and parts.hostname == "hooks.slack.com" and parts.path.startswith("/services/"):
        return text
    if parts.scheme == "https" and parts.hostname in ("discord.com", "discordapp.com") and parts.path.startswith("/api/webhooks/"):
        return text if parts.path.endswith("/slack") else text.rstrip("/") + "/slack"
    raise ValueError("https://hooks.slack.com/services/ 또는 https://discord.com/api/webhooks/ 로 시작하는 주소가 아닙니다.")


def read_values(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    pairs = (line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines() if "=" in line and not line.startswith("#"))
    return {k: v for k, v in pairs}


def write_values(path: Path, values: dict[str, str]) -> None:
    if bad := [k for k, v in values.items() if "\n" in v or "\r" in v]:
        raise ValueError(f"줄바꿈이 들어 있습니다: {', '.join(bad)}")
    path.touch(mode=0o600, exist_ok=True)
    path.chmod(0o600)
    path.write_text("# 알림 시험 값. Git에 올리지 않는다. 다시 만들기: scripts/ops/setup_notify.py\n" + "".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")


def ca_env() -> dict[str, str]:
    """맥에 python.org 파이썬을 깔면 인증서 목록이 비어 있어 모든 암호화 연결이 실패한다. 그때만 certifi의 목록을 쓴다."""
    paths = ssl.get_default_verify_paths()
    if os.environ.get("SSL_CERT_FILE") or paths.cafile or (paths.capath and any(Path(paths.capath).iterdir())):
        return {}
    try:
        import certifi
    except ImportError:
        return {}
    return {"SSL_CERT_FILE": certifi.where()}


def ask_gmail(old: dict[str, str]) -> dict[str, str]:
    """회사 메일 서버가 아직 없을 때 시험만 한다. 로그인, 보내는 주소, 받을 주소가 모두 같은 지메일이다."""
    user = input("지메일 주소 (시험 메일도 이 주소로 옵니다): ").strip()
    if not MAIL.fullmatch(user):
        raise ValueError("메일 주소를 다시 확인하세요.")
    password = getpass.getpass("앱 비밀번호 16자리 (보이지 않습니다, 그대로 두려면 엔터): ").replace(" ", "") or old.get("SMTP_PASSWORD", "")
    if len(password) != 16:
        raise ValueError("앱 비밀번호는 16자리입니다. 지메일 로그인 비밀번호가 아니라 https://myaccount.google.com/apppasswords 에서 만든 것을 넣으세요.")
    return {"SMTP_HOST": "smtp.gmail.com", "SMTP_PORT": "587", "SMTP_SECURITY": "auto", "SMTP_CA_FILE": "", "SMTP_USER": user, "SMTP_PASSWORD": password, "SMTP_FROM": user, "SMTP_TEST_TO": user}


def ask_mail(old: dict[str, str]) -> dict[str, str]:
    """회사 메일 서버의 값. 서버 관리자에게 물어 넣는다."""
    host = input("회사 메일 서버(SMTP) 주소. 지메일로 시험하려면 gmail (건너뛰려면 엔터): ").strip()
    if not host:
        return {}
    if host.lower() in ("gmail", "smtp.gmail.com"):
        return ask_gmail(old)
    port = input("포트 [587]: ").strip() or "587"
    security = input("암호화 auto, ssl, starttls, none [auto]: ").strip().lower() or "auto"
    if not port.isdecimal() or security not in ("auto", "ssl", "starttls", "none"):
        raise ValueError("포트는 숫자, 암호화는 auto, ssl, starttls, none 가운데 하나입니다.")
    ca = "" if security == "none" else input("회사 자체 인증서면 CA 파일 경로 (아니면 엔터): ").strip()
    if ca and not Path(ca).expanduser().is_file():
        raise ValueError(f"CA 파일이 없습니다: {ca}")
    user = "" if security == "none" else input("로그인 이름 (로그인이 없으면 엔터): ").strip()
    password = ""
    if user and not (password := getpass.getpass("비밀번호 (보이지 않습니다, 그대로 두려면 엔터): ") or old.get("SMTP_PASSWORD", "")):
        raise ValueError("비밀번호가 비었습니다.")
    sender, to = input("보내는 주소: ").strip(), input("시험 메일을 받을 주소: ").strip()
    if not MAIL.fullmatch(sender) or not MAIL.fullmatch(to):
        raise ValueError("메일 주소를 다시 확인하세요.")
    return {"SMTP_HOST": host, "SMTP_PORT": port, "SMTP_SECURITY": security, "SMTP_CA_FILE": str(Path(ca).expanduser().resolve()) if ca else "", "SMTP_USER": user, "SMTP_PASSWORD": password, "SMTP_FROM": sender, "SMTP_TEST_TO": to}


def send_test(values: dict[str, str]) -> int:
    os.environ.update(ca_env() | values)
    sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "scripts" / "ops")]
    import check_notify

    args = (["--slack"] if values.get("SLACK_WEBHOOK_URL") else []) + (["--mail", values["SMTP_TEST_TO"]] if values.get("SMTP_TEST_TO") else [])
    if not args:
        print("적어 둔 값이 없습니다.")
        return 1
    return check_notify.main(args)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--test", action="store_true", help="묻지 않고, 적어 둔 값으로 시험 글만 보낸다")
    a = ap.parse_args(argv)
    values = read_values(FILE)
    if not a.test:
        try:
            if url := getpass.getpass("Slack이나 Discord 웹훅 주소 (보이지 않습니다, 건너뛰려면 엔터): ").strip():
                values["SLACK_WEBHOOK_URL"] = webhook_url(url)
                write_values(FILE, values)  # 메일에서 잘못 적어도 다시 묻지 않게
            values |= ask_mail(values)
            write_values(FILE, values)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
        print(f"{FILE.name}에 적었습니다. 시험 글을 보냅니다.")
    return send_test(values)


if __name__ == "__main__":
    raise SystemExit(main())
