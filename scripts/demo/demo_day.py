#!/usr/bin/env python3
"""3D 평가 영상 16편을 하루치 기록으로 만들어 알림 횟수를 센다 (A1, A4, 이슈 39).

  DETECTOR_WEIGHTS_PATH=models/rfdetr_small_best_2026-12-29.pth \\
    python scripts/demo/demo_day.py docs/assets/eval_videos --out data/demo_day

- 카메라 16대가 00:00부터 23:59까지 30초마다 한 장씩 찍는다(카메라마다 2,880장).
- 영상의 사건은 카메라마다 하루에 한 번 일어난다. 08:00부터 40분 간격이다. 사건 전에는 첫 화면, 사건 뒤에는 마지막 화면이
  40분 이어지고 처음 화면으로 돌아온다.
- 판정, 확정, 알림, 재알림은 서버의 코드를 그대로 쓴다. 값도 현장과 같다(1분에 2번, 지정석이 비면 30분). 아무도 확인을 누르지 않는다.
- 정답 위치를 넣은 하루(truth)와 견주어 헛알림, 놓침, 늦은 시간을 센다.

합성 영상이고 같은 화면이 이어지므로 실제 현장의 알림 수로 읽으면 안 된다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import sys
import tempfile
from multiprocessing import get_context
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(Path(__file__).parent / "render3d")]

KST = dt.timezone(dt.timedelta(hours=9))
INTERVAL, DAY = 30, 86400
FIRST, GAP, HOLD = 8 * 3600, 40 * 60, 40 * 60  # 첫 사건, 사건 사이, 사건 뒤 그대로 두는 시간(초)
MODES = ("truth", "detector", "reference")


def story_second(at: int, start: int, seconds: int) -> int:
    """하루의 at초에 카메라가 보는 영상의 초."""
    if not start <= at < start + seconds + HOLD:
        return 0
    return min(at - start, seconds - 1)


def shots(start: int, seconds: int) -> list[int]:
    return sorted({story_second(at, start, seconds) for at in range(0, DAY, INTERVAL)})


def blind(truth: dict[str, Any], sec: int) -> bool:
    """어두워지거나 가려져 볼 수 없는 때."""
    ev = [e["at_sec"] for e in truth["events"]]
    if truth["video"].startswith("uc07-1"):
        return ev[0] <= sec < ev[1]
    return truth["video"].startswith("uc07-2") and sec >= ev[-1]


def watch(folder: Path, starts: dict[str, int]) -> dict[str, dict[str, dict[str, Any]]]:
    """영상에서 쓸 화면만 모델로 본다. {방식: {영상: {초: 찾은 물건 또는 볼 수 없는 까닭}}}"""
    import cv2

    from app.core.config import get_settings
    from app.services.adapters import get_detector_adapter
    from app.services.zone_inspector import CannotInspect, DetectorInspector, ReferenceInspector

    detector, conf = get_detector_adapter(), get_settings().detector_confidence
    if detector.model_id.startswith("mock"):
        raise SystemExit("DETECTOR_WEIGHTS_PATH에 학습한 모델을 적으세요.")
    out: dict[str, dict[str, dict[str, Any]]] = {"detector": {}, "reference": {}}
    for name, start in starts.items():
        truth, cap = load(folder, name), cv2.VideoCapture(str(folder / f"{name}.mp4"))
        photos = {}
        for sec in shots(start, truth["seconds"]):
            cap.set(cv2.CAP_PROP_POS_FRAMES, round(sec * truth["fps"]))
            ok, img = cap.read()
            if not ok:
                raise SystemExit(f"{name}: {sec}초 화면을 읽지 못했습니다.")
            photos[sec] = cv2.imencode(".jpg", img)[1].tobytes()
        cap.release()
        for mode, ins in (("detector", DetectorInspector(detector, conf)), ("reference", ReferenceInspector(detector, conf, lambda p=photos: p[0]))):
            seen = out[mode][name] = {}
            for sec, photo in photos.items():
                try:
                    seen[str(sec)] = [{**d, "bbox_xyxy": [float(v) for v in d["bbox_xyxy"]], "confidence": float(d["confidence"]), "mask_polygon": None} for d in ins.look(photo)]
                except CannotInspect as e:
                    seen[str(sec)] = e.code
    return out


def load(folder: Path, name: str) -> dict[str, Any]:
    return json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))


def run_camera(job: tuple[str, str, str, int, dict[str, Any] | None, str]) -> dict[str, Any]:
    """카메라 한 대의 하루를 서버 코드로 돌린다."""
    folder, name, mode, start, seen, day = job
    tmp = tempfile.TemporaryDirectory()
    os.environ.update(
        DATABASE_URL=f"sqlite:///{tmp.name}/day.db", LOCAL_STORAGE_DIR=f"{tmp.name}/st", APP_MODE="demo", APP_ENV="dev", FACE_BLUR_ENABLED="false", LLM_BACKEND="mock",
        SMTP_HOST="", SLACK_WEBHOOK_URL="", ALLOW_MOCK_FALLBACK="true", CHANGE_GATE_MODE="off",  # 밖으로 보내지 않는다
    )
    from sqlalchemy import select

    from app.core import config, database
    from app.models import Base, Event, Zone, ZoneRule
    from app.services import adapters, inspection_service, reminders, virtual_cctv
    from app.services.seed import ensure_demo_seed
    from app.services.zone_inspector import CannotInspect

    config.get_settings.cache_clear()
    database.reconfigure_database(os.environ["DATABASE_URL"])
    truth = load(Path(folder), name)
    known = None if mode == "truth" else {"person", "cardboard_box", "wood_crate", "fire_extinguisher", "jerrycan", "hand_cart"} & set(seen["classes"])

    class Eyes:
        """미리 본 결과를 돌려준다. 사진 자리에 영상의 초를 넣는다."""

        model_id, model_version, confidence, class_names = f"demo-day-{mode}", "1", 0.25, sorted(known or [])

        def look(self, photo, *, hints=None):
            sec = int(photo)
            if mode == "truth":
                found = "LOW_QUALITY" if blind(truth, sec) else [{**o, "confidence": 0.99, "mask_polygon": None} for o in truth["objects_every_sec"][sec]["objects"]]
            else:
                found = seen["shots"][str(sec)]
            if isinstance(found, str):
                raise CannotInspect(found)
            return [dict(d) for d in found]

        def cannot_find(self, zone):
            if known is None or (mode == "reference" and zone.rule_type == "KEEP_OUT"):
                return set()
            return set(zone.target_classes) - known

    class NoStorage:
        def save_bytes(self, key, data, *, bucket=None):
            return key, len(data), "0" * 64

        def read_bytes(self, key, *, bucket=None):
            return None  # 사진을 남기지 않으므로 기준 사진도 없다. 카메라 이동은 보지 않는다

    adapters.set_storage_driver(NoStorage())
    Base.metadata.create_all(database.engine)

    midnight = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(), KST).astimezone(dt.timezone.utc)
    with database.SessionLocal() as db:
        site = ensure_demo_seed(db)
        adapters.set_detector_adapter(Eyes())
        inspection_service.get_zone_inspector = lambda *_: Eyes()
        inspection_service.render_overlay = lambda *_, **__: b""
        virtual_cctv.ensure_virtual_videos(db, site)
        cam = db.get(virtual_cctv.Camera, f"virtual-video-{name.split('_')[0]}")
        zone = db.scalar(select(Zone).where(Zone.camera_id == cam.id))
        rule = db.scalar(select(ZoneRule).where(ZoneRule.zone_id == zone.id))
        rule.check_interval_sec, rule.violation_alert_sec, rule.sustained_alert_sec = INTERVAL, 60, 1800
        rule.cooldown_sec = 0 if zone.is_priority_safety else 600  # 규칙을 승인할 때와 같은 값
        for old in db.scalars(select(Event)):  # 시연용으로 미리 넣어 둔 알림은 세지 않는다
            old.action_status = "RESOLVED"
        db.commit()
        verdicts: dict[str, int] = {}
        alerts: list[dict[str, Any]] = []  # 새로 알린 것. 같은 건이 다시 생기거나 더 심해진 것도 센다
        again = [0]  # 재알림과 상급자 알림
        send = inspection_service.dispatch_notifications

        def count(db_, event, zone_, *, now=None, prefix="", recipients=None):
            if prefix:
                again[0] += 1
            else:
                alerts.append({"at": clock[0], "level": event.alert_level, "verdict": event.inspection_verdict, "title": event.title})
            return send(db_, event, zone_, now=now or midnight + dt.timedelta(seconds=clock[0]), prefix=prefix, recipients=recipients)

        inspection_service.dispatch_notifications = reminders.dispatch_notifications = count
        clock = [0]
        for at in range(0, DAY, INTERVAL):
            clock[0], when = at, midnight + dt.timedelta(seconds=at)
            sec = story_second(at, start, truth["seconds"])
            r = inspection_service.ingest_frame_and_evaluate(db, site_id=site.id, camera=cam, image_bytes=str(sec).encode(), captured_at=when, idempotency_key=f"{name}-{at}")
            verdicts[r["verdict"]] = verdicts.get(r["verdict"], 0) + 1
            if at % 60 == 0:
                reminders.run_reminders(db, site.id, when)
            if at % 3600 == 0:
                db.commit()
        db.commit()
    tmp.cleanup()
    return {"video": name, "mode": mode, "alerts": alerts, "again": again[0], "verdicts": verdicts}


def problem_from(truth: dict[str, Any]) -> list[int]:
    """영상에서 정상이 아닌 초."""
    from judge_truth import verdicts

    return [i for i, v in enumerate(verdicts(truth, 1)) if v != "NORMAL" or blind(truth, i)]


def compare(truth_day: dict[str, Any], day: dict[str, Any], truth: dict[str, Any], start: int) -> dict[str, Any]:
    """새로 생긴 알림마다 그때 정말 문제가 있었는지 본다."""
    bad = problem_from(truth)
    bad_at = {at for at in range(0, DAY, INTERVAL) if story_second(at, start, truth["seconds"]) in set(bad) and start <= at < start + truth["seconds"] + HOLD}
    right = [e for e in day["alerts"] if e["at"] in bad_at]
    wrong = [e for e in day["alerts"] if e["at"] not in bad_at]
    wanted = truth_day["alerts"]
    # 사건이 시작된 때부터 알림까지. 두 하루의 차이가 모델 때문에 늦은 시간이다
    late = right[0]["at"] - wanted[0]["at"] if right and wanted else None
    return {
        "wanted": len(wanted), "right": min(len(right), len(wanted)), "missed": max(0, len(wanted) - len(right)),
        "wrong": len(wrong) + max(0, len(right) - len(wanted)), "late_sec": late, "after_sec": right[0]["at"] - start - bad[0] if right and bad else None,
    }


def hhmm(sec: int) -> str:
    return f"{sec // 3600:02}:{sec % 3600 // 60:02}:{sec % 60:02}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("videos", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--day", default="2026-12-24", help="이미 지난 날짜")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args(argv)
    names = sorted(f.stem for f in a.videos.glob("*.json"))
    starts = {n: FIRST + i * GAP for i, n in enumerate(names)}
    a.out.mkdir(parents=True, exist_ok=True)
    cache = a.out / "seen.json"
    if cache.exists():
        seen = json.loads(cache.read_text(encoding="utf-8"))
    else:
        os.environ.setdefault("DETECTOR_BACKEND", "rfdetr")
        with get_context("spawn").Pool(1) as pool:
            seen = pool.apply(_watch, (a.videos, starts))
        cache.write_text(json.dumps(seen), encoding="utf-8")
    jobs = [
        (str(a.videos), n, m, starts[n], None if m == "truth" else {"classes": seen["classes"], "shots": seen[m][n]}, a.day)
        for m in MODES for n in names
    ]
    with get_context("spawn").Pool(a.workers, maxtasksperchild=1) as pool:
        days = {(d["mode"], d["video"]): d for d in pool.imap_unordered(run_camera, jobs, chunksize=1)}
    rows, log = [], []
    for m in MODES:
        for n in names:
            d, t = days[m, n], load(a.videos, n)
            rows.append({"mode": m, "video": n, "start": hhmm(starts[n]), **compare(days["truth", n], d, t, starts[n]), "again": d["again"], "alerts": d["alerts"], "verdicts": d["verdicts"]})
            log += [[m, n, hhmm(e["at"]), e["level"], e["title"], t["title"]] for e in d["alerts"]]
    (a.out / "day.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    with (a.out / "alerts.csv").open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([["방식", "영상", "시각", "등급", "알림", "영상 내용"], *log])
    for m in MODES:
        mine = [r for r in rows if r["mode"] == m]
        total = {k: sum(r[k] for r in mine) for k in ("wanted", "right", "missed", "wrong", "again")}
        print(f"\n{m}: 나와야 할 알림 {total['wanted']}, 맞음 {total['right']}, 놓침 {total['missed']}, 헛알림 {total['wrong']}, 재알림 {total['again']}")
        for r in mine:
            print(f"  {r['start'][:5]} {r['video']:24} 나와야 {r['wanted']} 맞음 {r['right']} 놓침 {r['missed']} 헛 {r['wrong']} 늦음 {r['late_sec']} 사건 뒤 {r['after_sec']} 재알림 {r['again']} | " + ", ".join(f"{hhmm(e['at'])} {e['level']} {e['verdict']}" for e in r["alerts"]))
    return 0


def _watch(folder: Path, starts: dict[str, int]) -> dict[str, Any]:
    from app.services.adapters import get_detector_adapter, known_classes

    return {**watch(folder, starts), "classes": sorted(known_classes(get_detector_adapter()) or [])}


if __name__ == "__main__":
    raise SystemExit(main())
