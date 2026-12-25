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


def ask_mail(old: dict[str, str]) -> dict[str, str]:
    host = input("메일 서버 [smtp.resend.com, 지메일은 smtp.gmail.com, 건너뛰려면 -]: ").strip() or "smtp.resend.com"
    if host == "-":
        return {}
    user = "resend" if host == "smtp.resend.com" else input("로그인 이름(보통 메일 주소): ").strip()
    password = getpass.getpass("비밀번호나 API 키 (보이지 않습니다, 그대로 두려면 엔터): ").strip().replace(" ", "") or old.get("SMTP_PASSWORD", "")
    sender, to = input("보내는 주소: ").strip(), input("시험 메일을 받을 주소: ").strip()
    if not MAIL.fullmatch(sender) or not MAIL.fullmatch(to) or not password:
        raise ValueError("메일 주소와 비밀번호를 다시 확인하세요.")
    return {"SMTP_HOST": host, "SMTP_PORT": "465", "SMTP_USER": user, "SMTP_PASSWORD": password, "SMTP_FROM": sender, "SMTP_TEST_TO": to}


def send_test(values: dict[str, str]) -> int:
    os.environ.update(values)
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
            values |= ask_mail(values)
            write_values(FILE, values)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
        print(f"{FILE.name}에 적었습니다. 시험 글을 보냅니다.")
    return send_test(values)


if __name__ == "__main__":
    raise SystemExit(main())
