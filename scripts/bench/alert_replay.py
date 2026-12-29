#!/usr/bin/env python3
"""합성한 하루를 서버의 알림 코드에 흘려 헛알림, 늦음, 재알림을 센다 (A1, A4, B4, B9, 이슈 39).

  python scripts/bench/alert_replay.py                         # 현행 + 주기 10·30·60초 x N 2·3·5
  python scripts/bench/alert_replay.py --intervals 30 --n 2 3 4 --seed 7 --seeds 3
  python scripts/bench/alert_replay.py --remind-max 1 --priority-remind-sec 600 --out data/alert_replay.json

서버 코드를 그대로 부른다. 점검 수집(ingest_frame_and_evaluate: 연속 확정, 사건 합치기, 사용 중 시간), 볼 수 없음
(check_unseen), 재알림(run_reminders), 재발 조회(find_recurrences). 바꿔 끼우는 것은 탐지 결과, 사진 저장, 알림 전송뿐이다.
임시 SQLite를 쓰고 밖으로 아무것도 보내지 않는다.

설정
- 현행: 점검 주기 30초, 일반 금지 구역은 1분(3번), 지정석 빔은 30분, 중요 구역은 2번.
- N=k: 금지 구역의 연속 횟수와 중요 구역의 횟수(PRIORITY_CONFIRM_COUNT)를 k로 둔다. 일반 지정석의 30분은 시간 규칙이라 바꾸지 않는다.

가정 (서버 코드에 없는, 사람과 워커의 행동)
- 워커는 운영처럼 60초마다 재알림과 카메라 끊김을 본다. 끊긴 동안에는 사진이 아예 들어오지 않는다.
- '조치 후 복귀'만 확인을 누른다. 나머지는 아무도 누르지 않는다. 정상으로 돌아와 '사후 처리' 상태가 된 건은 10분 뒤 종결한다.
  확인과 종결은 API 처리기 대신 같은 상태값을 직접 적는다. 종결 결재는 거치지 않는다.

세는 법
- 알림: 머리말 없이 나간 알림(새 사건, 다시 열림, 등급 상향). 재알림과 상급자 알림은 따로 센다.
- 진짜: 지속 위반(problem)과 중요 구역의 긴 가려짐·끊김(unseen). 그 시간 안의 첫 알림까지가 '늦음'이고, 둘째부터는 '중복'이다.
- 헛알림: 그 밖의 때에 나간 알림. 원인은 가장 가까운 앞 사건의 종류로 적는다.
  '잠깐 이탈'은 구역 중요도와 상관없이 알릴 일이 아니라고 정했다. 중요 구역은 서버가 시간을 보지 않고 횟수만 보므로,
  여기서 헛알림으로 세는 것이 현장에서는 원하는 알림일 수 있다.

한계
- 합성이라 현장 성능이 아니다. 사건의 빈도와 길이는 정한 값이어서 헛알림 '수' 자체에는 뜻이 없고, 설정끼리 견주는 데만 쓴다.
- 깜빡임은 5~40초짜리 구간이다. 사진마다 따로 틀리는 실제 모델과 달라, 짧은 주기의 영향을 다르게 볼 수 있다.
- 탐지 상자, 가림, 조명, 카메라 이동, 구역 사이의 간섭, 상자 흔들림은 흉내 내지 않는다. 카메라 한 대에 구역 하나다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - scripts/demo/demo_day.py의 서버 코드 재사용 방식(탐지·저장·알림 바꿔 끼우기)을 따랐다.
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sys
import tempfile
from dataclasses import asdict, dataclass
from multiprocessing import get_context
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(Path(__file__).resolve().parent)]

from alert_scenarios import DAY, ZONES, Episode, ZoneSpec, generate, view_at  # noqa: E402

KST = dt.timezone(dt.timedelta(hours=9))
DATE = dt.date(2026, 1, 5)  # 지난 날짜여야 한다. 서버는 관측 시각을 지금보다 뒤로 두지 않는다
WORKER_SEC = 60
CLOSE_AFTER_SEC = 600
_PINNED = ("priority_confirm_count", "remind_max_count", "ack_no_action_min", "superior_repeat_min", "obscured_alert_sec", "ambiguous_low", "ambiguous_high", "min_box_area_px")

_POLYGON = [[100, 100], [600, 100], [600, 600], [100, 600]]
_INSIDE = ([150, 200, 300, 400], [350, 200, 500, 400])
_OUTSIDE = [800, 200, 950, 400]


@dataclass(frozen=True)
class Config:
    interval: int = 30
    n: int | None = None  # None이면 현행
    remind_max: int | None = None
    priority_remind_sec: int | None = None
    other_remind_sec: int | None = None

    @property
    def label(self) -> str:
        return f"{self.interval}초/" + ("현행" if self.n is None else f"N={self.n}")


def _detections(zone: ZoneSpec, view: str) -> list[dict[str, Any]]:
    """금지 구역은 위반이면 안에 상자, 지정석은 정상이면 안에 두 개."""
    if zone.rule_type == "KEEP_OUT":
        boxes = [_INSIDE[0]] if view == "bad" else [_OUTSIDE]
    else:
        boxes = [] if view == "bad" else list(_INSIDE)
    return [{"class_name": "cardboard_box", "confidence": 0.99, "bbox_xyxy": [float(v) for v in b], "mask_polygon": None} for b in boxes]


def replay(zone: ZoneSpec, episodes: list[Episode], config: Config) -> dict[str, Any]:
    """한 구역의 하루를 서버 코드로 돌린다. 환경 변수와 전역 어댑터를 바꾸므로 따로 띄운 프로세스에서 부른다."""
    with tempfile.TemporaryDirectory() as tmp:
        return _replay(zone, episodes, config, tmp)


def _replay(zone: ZoneSpec, episodes: list[Episode], config: Config, tmp: str) -> dict[str, Any]:
    os.environ.update(
        DATABASE_URL=f"sqlite:///{tmp}/day.db", LOCAL_STORAGE_DIR=f"{tmp}/st", APP_MODE="demo", APP_ENV="dev",
        FACE_BLUR_ENABLED="false", LLM_BACKEND="mock", CHANGE_GATE_MODE="off", SMTP_HOST="", SLACK_WEBHOOK_URL="",
    )
    from sqlalchemy import select

    from app.core import config as settings_mod
    from app.core import database
    from app.models import (
        Assignment, Base, Camera, Event, EventStateHistory, Facility, Line, NotificationPolicy, ObjectProfile,
        PlannedUse, Site, User, UserRole, Zone, ZoneRule,
    )
    from app.services import adapters, inspection_service, reminders, unseen
    from app.services.recurrence import find_recurrences
    from app.services.seed import add_default_policies
    from app.services.zone_inspector import CannotInspect

    # 개발자의 .env 값이 섞이지 않게 알림에 관한 값은 코드의 기본값으로 고정한다
    for name in _PINNED:
        os.environ[name.upper()] = str(settings_mod.Settings.model_fields[name].default)
    if config.n is not None:
        os.environ["PRIORITY_CONFIRM_COUNT"] = str(config.n)
    if config.remind_max is not None:
        os.environ["REMIND_MAX_COUNT"] = str(config.remind_max)
    settings_mod.get_settings.cache_clear()
    database.reconfigure_database(os.environ["DATABASE_URL"])

    class Eyes:
        model_id, model_version, confidence = "alert-replay", "1", 0.25

        def look(self, photo, *, hints=None):
            view = photo.decode()
            if view == "blind":
                raise CannotInspect("LOW_QUALITY")
            return _detections(zone, view)

        def cannot_find(self, spec):
            return set()

    class NoStorage:
        def save_bytes(self, key, data, *, bucket=None):
            return key, len(data), "0" * 64

        def read_bytes(self, key, *, bucket=None):
            return None

    class NoSend:
        def send(self, channel, title, message, *, to=None):
            return "SENT", None

    adapters.set_storage_driver(NoStorage())
    adapters.set_notifier_driver(NoSend())
    inspection_service.get_zone_inspector = lambda *_: Eyes()
    inspection_service.render_overlay = lambda *_, **__: b""
    Base.metadata.create_all(database.engine)

    midnight = dt.datetime.combine(DATE, dt.time(), KST).astimezone(dt.timezone.utc)
    moment = lambda sec: midnight + dt.timedelta(seconds=sec)  # noqa: E731
    clock = [0]
    alerts: list[dict[str, Any]] = []
    again = {"reminders": 0, "superior": 0}
    send = inspection_service.dispatch_notifications

    def count(db_, event, zone_, *, now=None, prefix="", recipients=None):
        if not prefix:
            kind = "unseen" if event.inspection_verdict in unseen.UNSEEN_VERDICTS else "problem"
            alerts.append({"at": clock[0], "kind": kind, "level": event.alert_level, "verdict": event.inspection_verdict})
        else:
            again["superior" if prefix == "상급자 알림" else "reminders"] += 1
        return send(db_, event, zone_, now=now or moment(clock[0]), prefix=prefix, recipients=recipients)

    inspection_service.dispatch_notifications = reminders.dispatch_notifications = count

    with database.SessionLocal() as db:
        site = Site(name="alert-replay")
        db.add(site)
        db.flush()
        add_default_policies(db, site.id)
        db.flush()
        for p in db.scalars(select(NotificationPolicy)):
            sec = config.priority_remind_sec if p.alert_level == "PRIORITY" else config.other_remind_sec
            p.remind_interval_sec = sec or p.remind_interval_sec
        users = {}
        for role in ("ZONE_ASSIGNEE", "SAFETY_OFFICER", "FIELD_MANAGER"):
            users[role] = User(site_id=site.id, email=f"{role.lower()}@replay.invalid", password_hash="-", name=role)
            db.add(users[role])
            db.flush()
            db.add(UserRole(user_id=users[role].id, role_code=role))
        facility = Facility(site_id=site.id, name="f")
        db.add(facility)
        db.flush()
        line = Line(site_id=site.id, facility_id=facility.id, name="l")
        db.add(line)
        db.flush()
        camera = Camera(site_id=site.id, line_id=line.id, name=f"cam-{zone.key}")
        db.add(camera)
        db.flush()
        area = Zone(site_id=site.id, line_id=line.id, camera_id=camera.id, name=zone.name, polygon_json=_POLYGON, is_priority_safety=zone.important)
        db.add(area)
        db.flush()
        violation_sec = 60 if config.n is None else (config.n - 1) * config.interval
        rule = ZoneRule(
            site_id=site.id, zone_id=area.id, rule_type=zone.rule_type, target_classes_json=["cardboard_box"],
            check_interval_sec=config.interval, violation_alert_sec=violation_sec, sustained_alert_sec=1800,
            cooldown_sec=0 if zone.important else 600,
        )
        db.add(rule)
        if zone.rule_type == "ABSENCE_WATCH":
            db.add(ObjectProfile(site_id=site.id, zone_id=area.id, label=zone.name, model_class_name="cardboard_box", expected_qty=2))
        db.add(Assignment(site_id=site.id, target_type="ZONE", target_id=area.id, user_id=users["ZONE_ASSIGNEE"].id, assignment_role="PRIMARY"))
        for e in episodes:
            if e.planned:
                db.add(PlannedUse(
                    site_id=site.id, zone_id=area.id, kind="UNDER_REPAIR" if zone.important else "IN_USE", target=zone.name,
                    substitute="대체품" if zone.important else "", starts_at=moment(e.planned[0]), ends_at=moment(e.planned[1]),
                    created_by=users["ZONE_ASSIGNEE"].id,
                ))
        db.commit()

        def move(event: Any, status: str, note: str) -> None:
            db.add(EventStateHistory(site_id=site.id, event_id=event.id, from_status=event.action_status, to_status=status, note=note, changed_at=moment(clock[0])))
            event.action_status = status

        acks = sorted(e.ack_at for e in episodes if e.ack_at is not None)
        for at in range(0, DAY, math.gcd(config.interval, WORKER_SEC)):
            clock[0], when = at, moment(at)
            if at % config.interval == 0:
                view = view_at(episodes, at)
                if view != "offline":
                    inspection_service.ingest_frame_and_evaluate(db, site_id=site.id, camera=camera, image_bytes=view.encode(), captured_at=when, idempotency_key=f"{zone.key}-{at}")
            if at % WORKER_SEC == 0:
                while acks and acks[0] <= at:
                    acks.pop(0)
                    for ev in db.scalars(select(Event).where(Event.action_status == "ALERT_OPEN")).all():
                        ev.acknowledged_at = when
                        move(ev, "ACKNOWLEDGED", "담당자 확인")
                for ev in db.scalars(select(Event).where(Event.action_status == "POST_ACTION_PENDING")).all():
                    since = db.scalars(select(EventStateHistory.changed_at).where(EventStateHistory.event_id == ev.id, EventStateHistory.to_status == "POST_ACTION_PENDING").order_by(EventStateHistory.changed_at.desc())).first()
                    if since and (when - since.replace(tzinfo=since.tzinfo or dt.timezone.utc)).total_seconds() >= CLOSE_AFTER_SEC:
                        ev.resolved_at = when
                        move(ev, "RESOLVED", "사후 처리 종결")
                db.flush()
                reminders.run_reminders(db, site.id, when)
                unseen.check_unseen(db, camera, when)
                db.flush()  # 세션이 자동으로 내보내지 않는다
            if at % 3600 == 0:
                db.commit()
        db.commit()
        events = db.scalars(select(Event)).all()
        recurrences = len(find_recurrences(db, list(events)))
        required = {"priority": int(os.environ["PRIORITY_CONFIRM_COUNT"]), "violation_sec": violation_sec}
    database.engine.dispose()
    return {"zone": zone.key, "config": config.label, "alerts": alerts, **again, "recurrences": recurrences, "required": required}


def score(episodes: list[Episode], alerts: list[dict[str, Any]], interval: int) -> dict[str, Any]:
    """알림을 시나리오의 정답과 견준다."""
    hit: dict[int, int] = {}
    false: dict[str, int] = {}
    duplicate = 0
    for a in alerts:
        i = next((i for i, e in enumerate(episodes) if e.expect == a["kind"] and e.start <= a["at"] <= e.end + interval), None)
        if i is None:
            before = [e for e in episodes if e.start <= a["at"]]
            cause = max(before, key=lambda e: e.start).kind if before else "normal"
            false[cause] = false.get(cause, 0) + 1
        elif i in hit:
            duplicate += 1
        else:
            hit[i] = a["at"] - episodes[i].start
    real = sum(1 for e in episodes if e.expect)
    return {"false": sum(false.values()), "false_by": false, "real": real, "found": len(hit), "missed": real - len(hit), "delays": sorted(hit.values()), "duplicate": duplicate}


def _job(job: tuple[str, int, Config]) -> dict[str, Any]:
    key, seed, config = job
    zone = next(z for z in ZONES if z.key == key)
    episodes = generate(zone, seed)
    day = replay(zone, episodes, config)
    return {**day, **score(episodes, day["alerts"], config.interval), "seed": seed, "settings": asdict(config)}


def run(configs: list[Config], seeds: list[int], zones: list[str], workers: int) -> list[dict[str, Any]]:
    jobs = [(z, s, c) for c in configs for s in seeds for z in zones]
    with get_context("spawn").Pool(min(workers, len(jobs)), maxtasksperchild=1) as pool:
        return pool.map(_job, jobs, chunksize=1)


def _mmss(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02}"


def _row(rows: list[dict[str, Any]]) -> str:
    total = {k: sum(r[k] for r in rows) for k in ("false", "found", "real", "duplicate", "reminders", "superior", "recurrences")}
    delays = [d for r in rows for d in r["delays"]]
    causes: dict[str, int] = {}
    for r in rows:
        for k, v in r["false_by"].items():
            causes[k] = causes.get(k, 0) + v
    why = ", ".join(f"{k} {v}" for k, v in sorted(causes.items(), key=lambda kv: (-kv[1], kv[0]))) or "-"
    late = f"{_mmss(sum(delays) / len(delays))} / {_mmss(max(delays))}" if delays else "-"
    return f"{total['false']} | {total['found']}/{total['real']} | {late} | {total['duplicate']} | {total['reminders']} | {total['superior']} | {total['recurrences']} | {why}"


def report(results: list[dict[str, Any]], configs: list[Config], zones: list[str]) -> str:
    head = "헛알림 | 진짜 알림 | 첫 알림까지 평균/최대(분:초) | 중복 | 재알림 | 상급자 | 재발 | 헛알림 원인 |"
    rule = "|---" * 10 + "|"
    out = ["### 전체 (구역 합계)", f"| 설정 | 구역 | {head}", rule]
    out += [f"| {c.label} | 전체 | {_row([r for r in results if r['config'] == c.label])} |" for c in configs]
    out += ["", "### 구역별", f"| 설정 | 구역 | {head}", rule]
    for c in configs:
        for z in ZONES:
            if z.key in zones:
                out.append(f"| {c.label} | {z.name} | {_row([r for r in results if r['config'] == c.label and r['zone'] == z.key])} |")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=39)
    ap.add_argument("--seeds", type=int, default=1, help="seed부터 이어지는 하루의 수")
    ap.add_argument("--intervals", type=int, nargs="+", default=[10, 30, 60], help="점검 주기(초)")
    ap.add_argument("--n", type=int, nargs="+", default=[2, 3, 5], help="연속 횟수. 2 이상")
    ap.add_argument("--zones", nargs="+", default=[z.key for z in ZONES], choices=[z.key for z in ZONES])
    ap.add_argument("--remind-max", type=int)
    ap.add_argument("--priority-remind-sec", type=int)
    ap.add_argument("--other-remind-sec", type=int)
    ap.add_argument("--no-baseline", action="store_true", help="30초 현행 줄을 빼고 돌린다")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--out", type=Path, help="알림 목록까지 담은 JSON")
    a = ap.parse_args(argv)
    if min(a.n) < 2 or min(a.intervals) < 1:
        ap.error("N은 2 이상(서버의 최솟값), 주기는 1초 이상입니다.")
    remind = {"remind_max": a.remind_max, "priority_remind_sec": a.priority_remind_sec, "other_remind_sec": a.other_remind_sec}
    configs = [] if a.no_baseline else [Config(30, None, **remind)]
    configs += [Config(i, n, **remind) for i in a.intervals for n in a.n]
    seeds = list(range(a.seed, a.seed + a.seeds))
    results = run(configs, seeds, a.zones, a.workers)
    print(f"합성 시나리오 seed={seeds}, 구역 {len(a.zones)}곳 x {len(seeds)}일. 현장 성능이 아닙니다.\n")
    print(report(results, configs, a.zones))
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
