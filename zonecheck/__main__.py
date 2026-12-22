"""명령줄에서 서비스를 켠다. ref: D-12의 결정 1·6번

    uv run python -m zonecheck serve                         사진 없이 서버만 뜬다(화면에서 재생을 시작할 수 있다)
    uv run python -m zonecheck serve --bundle 폴더 --speed 60    사진 묶음을 배속 시계로 흘려 넣는다
    uv run python -m zonecheck serve --watch 폴더               새 사진이 떨어지는 폴더를 시스템 시계로 지켜본다

설정은 환경 변수 `ZONECHECK_<이름>`으로도 바꿀 수 있다(`zonecheck/service/settings.py`). 명령줄이 우선이다.
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m zonecheck", description="작업장 안전 구역 점검 서비스")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="서버와 점검 루프를 켠다")
    serve.add_argument("--bundle", type=Path, help="재생할 사진 묶음 폴더(촬영 시각이 든 파일 이름, timetable.csv, 또는 scene.json)")
    serve.add_argument("--speed", type=float, help="재생 배속(기본은 설정값). 60이면 1초에 1분이 흐른다")
    serve.add_argument("--import-scene", action="store_true", help="묶음이 장면 폴더면 그 구역과 기준 사진을 먼저 등록한다")
    serve.add_argument("--watch", type=Path, help="새 사진이 떨어지는 폴더. 원본은 지우지 않는다")
    serve.add_argument("--detections", type=Path, help="미리 계산한 탐지 결과 파일. 지정석의 종류와 개수도 본다")
    serve.add_argument("--data", type=Path, help="자료 폴더(데이터베이스, 기준 사진, 증거 사진). 기본은 runs/")
    serve.add_argument("--host", help="접속 주소. 기본 127.0.0.1은 이 PC에서만 접속된다")
    serve.add_argument("--port", type=int, help="포트")
    serve.add_argument("--lock", action="store_true", default=None, help="등록·삭제와 재생 조작을 잠근다(시연판)")
    return parser


def serve(args: argparse.Namespace) -> int:
    import uvicorn

    from zonecheck.service.app import create_app
    from zonecheck.service.clock import SystemClock
    from zonecheck.service.ingest import FolderWatcher
    from zonecheck.service.settings import ServiceSettings

    if args.bundle and args.watch:
        print("--bundle과 --watch는 함께 쓸 수 없습니다.", file=sys.stderr)
        return 2
    try:
        settings = ServiceSettings.from_env(
            data_dir=args.data, host=args.host, port=args.port, replay_speed=args.speed, lock_registration=args.lock,
            detections_file=args.detections,
        )
        # 폴더를 지켜볼 때는 시스템 시계로 돈다. 그 밖에는 루프가 고른다(재생으로 채운 자료 폴더는 가상 시각에서 잇는다).
        app = create_app(settings, clock=SystemClock() if args.watch else None)
        loop = app.state.loop
        if args.bundle:
            if args.import_scene:
                loop.import_scene(args.bundle)
            for warning in loop.start_replay(args.bundle, args.speed):
                print(f"알림: {warning}")
        elif args.watch:
            loop.set_source(FolderWatcher(args.watch))
    except ValueError as error:
        print(f"시작하지 못했습니다: {error}", file=sys.stderr)
        return 2
    print(f"자료 폴더: {settings.data_dir}")
    print(f"화면: http://{settings.host}:{settings.port}/")
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="info")
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args = _parser().parse_args(argv)
    if args.command == "serve":
        return serve(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
