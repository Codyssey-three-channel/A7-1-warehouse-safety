#!/usr/bin/env python3
"""메일과 메신저가 실제로 가는지 확인한다. .env의 설정으로 시험 글을 한 번 보낸다. 비밀번호는 찍지 않고 메일 주소는 앞 두 글자만 보여 준다.

  PYTHONPATH=backend python scripts/ops/check_notify.py --mail 받을주소 [받을주소 ...]
  PYTHONPATH=backend python scripts/ops/check_notify.py --slack

저장소 폴더에서 실행한다. SENT가 나와도 메일은 스팸함까지 확인한다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse

from app.services.adapters import mask_mail, send_notification

TITLE, BODY = "[시험] 안전 점검 알림", "알림 연결을 확인하는 시험 글입니다. 조치할 것은 없습니다."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mail", metavar="주소", nargs="+", help="여러 개를 적으면 각자 따로 받는다")
    parser.add_argument("--slack", action="store_true")
    args = parser.parse_args(argv)
    if not (args.mail or args.slack):
        parser.error("--mail 주소 또는 --slack을 붙이세요.")
    ok = True
    for name, channel, to in [(f"메일 {mask_mail(to)}", "SMTP", [to]) for to in args.mail or []] + [("메신저", "SLACK", None)] * args.slack:
        status, detail = send_notification(channel, TITLE, BODY, to=to)
        ok &= status == "SENT"
        print(f"{name}: {'보냈습니다' if status == 'SENT' else '보내지 못했습니다'} ({status}{f', {detail}' if detail else ''})")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
