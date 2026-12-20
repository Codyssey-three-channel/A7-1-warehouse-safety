"""HTTP 서버. JSON API와 화면 파일(`zonecheck/service/web/`)을 내준다. ref: D-12의 결정 1·2번

- 화면은 빌드 단계 없는 HTML과 자바스크립트다. 외부 주소에서 불러오는 것이 없다(API 문서 화면도 끈다).
- 시각은 모두 시간대 없는 현장 시각의 ISO 글자다(예: 2026-12-21T09:30:00).
- 오류는 `{"detail": "한국어 이유"}` 모양이다. 입력이 틀리면 422, 없는 것은 404, 잠겨 있으면 403,
  지금 할 수 없는 일은 409다.
- 사건 규칙과 판정 부품을 건드리는 요청은 모두 점검 루프의 메서드를 거친다(잠금 하나). 읽기만 하는 요청은
  저장소와 루프가 펴낸 요약을 읽으므로 판정이 오래 걸려도 기다리지 않는다.
- 등록·삭제 잠금이 켜져 있으면 구역과 기준 사진을 바꾸는 요청과 재생 조작을 403으로 거절한다.
"""
from __future__ import annotations

import math
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import cv2
from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from zonecheck.core.config import ZONE_DEFAULTS
from zonecheck.core.geometry import validate_polygon
from zonecheck.core.types import (
    VALUE_LABELS,
    Event,
    EventKind,
    EventState,
    Expected,
    Importance,
    Observation,
    UnseenReason,
    Value,
    Zone,
    ZoneKind,
)
from zonecheck.service.clock import Clock, to_local_naive
from zonecheck.service.evidence import EVIDENCE_KIND_LABELS, SCOPE_LABELS, decode_image, describe_path, encode_image
from zonecheck.service.ingest import IMAGE_SUFFIXES
from zonecheck.service.notify import NOTICE_KIND_LABELS, notice_text
from zonecheck.service.report import GROUPS, NO_RECORD, NO_RECORD_LABEL, build_report
from zonecheck.service.report import group_of as report_group
from zonecheck.service.runner import FEEDBACK_ZONE_DELETED, InspectionLoop, ReplayError
from zonecheck.service.settings import ServiceSettings
from zonecheck.service.store import (
    FEEDBACK_ACKNOWLEDGED,
    FEEDBACK_CONFIRMED,
    FEEDBACK_FALSE_ALARM,
    FEEDBACK_OCCLUSION_ONLY,
    BaselineRecord,
    EvidenceRecord,
    FeedbackRecord,
    NoticeRecord,
    SqlStore,
    Store,
)

WEB_DIR = Path(__file__).resolve().parent / "web"


class WebFiles(StaticFiles):
    """화면 파일. 서버를 고친 뒤 옛 화면 파일이 남지 않도록 브라우저가 매번 바뀌었는지 묻게 한다."""

    async def get_response(self, path: str, scope: Any) -> Response:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response

# ---------------------------------------------------------------- 화면에 쓰는 이름. ref: D-10의 결정 1번

ZONE_KIND_LABELS = {ZoneKind.KEEP_CLEAR: "비워 둘 곳", ZoneKind.HOME: "지정석"}
IMPORTANCE_LABELS = {Importance.HIGH: "중요", Importance.NORMAL: "일반"}
EVENT_STATE_LABELS = {
    EventState.WATCHING: "지켜보는 중",
    EventState.NEEDS_CHECK: "확인 필요",
    EventState.RESOLVED: "해소",
    EventState.BRIEF: "잠깐",
}
EVENT_KIND_LABELS = {EventKind.ABNORMAL: "정상 아님", EventKind.UNSEEN: "볼 수 없음"}
REASON_LABELS = {
    UnseenReason.OCCLUDED: "가려짐",
    UnseenReason.DARK: "어두움",
    UnseenReason.MISALIGNED: "화면 어긋남",
    UnseenReason.UNDECIDED: "판단 못 함",
}
# 담당자가 사건을 정리하며 고르는 것. ref: D-08의 결정 6번, D-10의 결정 8번
REVIEW_KINDS = {
    FEEDBACK_CONFIRMED: "실제로 맞음",
    FEEDBACK_FALSE_ALARM: "잘못 잡음",
    FEEDBACK_OCCLUSION_ONLY: "가림일 뿐",
}
FEEDBACK_LABELS = {FEEDBACK_ACKNOWLEDGED: "확인함", FEEDBACK_ZONE_DELETED: "구역이 지워짐", **REVIEW_KINDS}
NOT_READY_LABELS = {
    "no_baseline": "기준 사진이 없습니다. 기준 사진을 잡아야 점검을 시작합니다.",
    "baseline_error": "기준 사진을 읽지 못했습니다. 기준 사진을 다시 잡아 주세요.",
    "no_zones": "등록한 구역이 없습니다. 구역을 그려야 점검을 시작합니다.",
}
LOCKED_MESSAGE = "시연판에서는 등록, 삭제, 재생 조작이 잠겨 있습니다."
# 값의 다섯 묶음. 리포트의 띠와 현황판의 색·모양이 이 묶음을 쓴다
GROUP_LABELS = {"normal": "정상", "abnormal": "정상 아님", "unseen": "볼 수 없음", "no_photo": "사진 없음", NO_RECORD: NO_RECORD_LABEL}
assert tuple(GROUP_LABELS) == GROUPS


# ---------------------------------------------------------------- JSON으로 바꾸기


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t is not None else None


def _event_url(event_id: str) -> str:
    return f"/api/events/{quote(event_id, safe='')}"


def zone_json(z: Zone) -> dict[str, Any]:
    e = z.expected
    return {
        "id": z.id,
        "name": z.name,
        "kind": z.kind.value,
        "kind_label": ZONE_KIND_LABELS[z.kind],
        "importance": z.importance.value,
        "importance_label": IMPORTANCE_LABELS[z.importance],
        "polygon": [[x, y] for x, y in z.polygon],
        "check_interval_s": z.check_interval.total_seconds(),
        "grace_s": z.grace.total_seconds(),
        "expected": None if e is None else {"item": e.item, "min_count": e.min_count, "max_count": e.max_count},
        "baseline_occupied": z.baseline_occupied,
    }


def duration_ko(seconds: float) -> str:
    """초를 '30초', '5분', '1분 30초', '1시간 30분'처럼 적는다."""
    total = int(round(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    parts = [f"{hours}시간"] if hours else []
    if minutes:
        parts.append(f"{minutes}분")
    if secs and not hours:
        parts.append(f"{secs}초")
    return " ".join(parts) or "0초"


def cadence_json(zone: Zone, photo_interval_s: float | None, no_photo_after_checks: int, slack: float) -> dict[str, Any]:
    """사진이 들어오는 간격과 구역의 점검 주기를 견준다. 간격이 더 길면 사용자에게 알릴 말을 만든다.

    규칙은 그대로다. 사진 간격이 주기의 n배(사건 규칙의 값)보다 길면 사진 사이마다 '사진 없음'이 된다는 것을 알려 준다.
    """
    check = zone.check_interval.total_seconds()
    slow = photo_interval_s is not None and photo_interval_s > check * (1.0 + slack)
    gaps = slow and photo_interval_s > check * no_photo_after_checks  # type: ignore[operator]
    message = None
    if slow:
        message = f"이 구역은 {duration_ko(check)}마다 보도록 되어 있는데 사진은 약 {duration_ko(photo_interval_s)}마다 들어옵니다."  # type: ignore[arg-type]
        if gaps:
            message += " 그래서 사진 사이에 '사진 없음'으로 바뀝니다. 점검 주기를 사진 간격에 맞추면 사라집니다."
    return {
        "photo_interval_s": photo_interval_s,
        "check_interval_s": check,
        "slower_than_check": bool(slow),
        "causes_no_photo": bool(gaps),
        "message": message,
    }


def group_of_value(value: Value | None) -> str:
    """값이 드는 다섯 묶음(normal, abnormal, unseen, no_photo, no_record). 화면의 색과 모양은 이 묶음으로 정한다."""
    return report_group(value)


def observation_json(o: Observation | None) -> dict[str, Any] | None:
    if o is None:
        return None
    evidence = o.evidence if isinstance(o.evidence, dict) else {}
    judged = evidence.get("judge") if isinstance(evidence.get("judge"), dict) else {}
    seen = evidence.get("filter") if isinstance(evidence.get("filter"), dict) else {}
    return {
        "value": o.value.value,
        "label": VALUE_LABELS[o.value],
        "group": group_of_value(o.value),
        "reason": None if o.reason is None else o.reason.value,
        "reason_label": None if o.reason is None else REASON_LABELS[o.reason],
        "confidence": o.confidence,
        "judge": o.judge,
        "captured_at": _iso(o.captured_at),
        "note": judged.get("note") or seen.get("note") or evidence.get("error"),  # 사람이 읽는 근거 한 줄
        "evidence": evidence,
    }


def _current_value(e: Event) -> Value:
    for _, v in reversed(e.history):
        if v is not Value.NORMAL:
            return v
    return e.history[-1][1] if e.history else Value.UNSEEN


def event_json(e: Event, zones: dict[str, Zone], deleted: dict[str, str], now: datetime) -> dict[str, Any]:
    zone = zones.get(e.zone_id)
    value = _current_value(e)
    until = e.closed_at or max(now, e.last_seen_at)
    return {
        "id": e.id,
        "url": _event_url(e.id),
        "zone_id": e.zone_id,
        "zone_name": zone.name if zone is not None else deleted.get(e.zone_id),
        "zone_deleted": zone is None,
        "zone_kind": None if zone is None else zone.kind.value,
        "importance": None if zone is None else zone.importance.value,
        "importance_label": None if zone is None else IMPORTANCE_LABELS[zone.importance],
        "kind": e.kind.value,
        "kind_label": EVENT_KIND_LABELS[e.kind],
        "state": e.state.value,
        "state_label": EVENT_STATE_LABELS[e.state],
        "open": e.closed_at is None,
        "value": value.value,
        "value_label": VALUE_LABELS[value],
        "opened_at": _iso(e.opened_at),
        "last_seen_at": _iso(e.last_seen_at),
        "closed_at": _iso(e.closed_at),
        "duration_s": max(0.0, (until - e.opened_at).total_seconds()),  # 열려 있으면 지금까지
        "abnormal_count": e.abnormal_count,
        "notified_at": _iso(e.notified_at),
        "renotified_at": [_iso(t) for t in e.renotified_at],
        "acknowledged_at": _iso(e.acknowledged_at),
        "history": [{"at": _iso(t), "value": v.value, "label": VALUE_LABELS[v]} for t, v in e.history],
        "related": list(e.related),
    }


def baseline_json(b: BaselineRecord, size: tuple[int | None, int | None] = (None, None)) -> dict[str, Any]:
    return {
        "id": b.id,
        "registered_at": _iso(b.registered_at),
        "memo": b.memo,
        "active": b.active,
        "width": size[0],
        "height": size[1],
        "image_url": f"/api/baselines/{b.id}/image",
    }


def evidence_json(r: EvidenceRecord) -> dict[str, Any]:
    scope, box = describe_path(r.path)
    return {
        "id": r.id,
        "kind": r.kind,
        "kind_label": EVIDENCE_KIND_LABELS.get(r.kind, r.kind),
        "scope": scope,
        "scope_label": SCOPE_LABELS.get(scope or "", None),
        "box": box,  # 구역 조각이 원래 사진에서 차지한 자리 [x0, y0, x1, y1]
        "captured_at": _iso(r.captured_at),
        "url": f"{_event_url(r.event_id)}/evidence/{r.id}",
    }


def feedback_json(r: FeedbackRecord) -> dict[str, Any]:
    return {
        "id": r.id,
        "event_id": r.event_id,
        "kind": r.kind,
        "kind_label": FEEDBACK_LABELS.get(r.kind, r.kind),
        "at": _iso(r.at),
        "memo": r.memo,
    }


def notice_json(r: NoticeRecord, zones: dict[str, Zone], deleted: dict[str, str]) -> dict[str, Any]:
    n = r.notice
    zone = zones.get(n.zone_id)
    return {
        "id": r.id,
        "event_id": n.event_id,
        "event_url": _event_url(n.event_id),
        "zone_id": n.zone_id,
        "zone_name": zone.name if zone is not None else deleted.get(n.zone_id),
        "importance": None if zone is None else zone.importance.value,
        "at": _iso(n.at),
        "kind": n.kind.value,
        "kind_label": NOTICE_KIND_LABELS[n.kind],
        "value": n.value.value,
        "value_label": VALUE_LABELS[n.value],
        "text": notice_text(n, zone) if zone is not None else f"{deleted.get(n.zone_id, n.zone_id)} · {VALUE_LABELS[n.value]} · {NOTICE_KIND_LABELS[n.kind]}",
        "seen": r.seen,
    }


def _plain_times(value: Any) -> Any:
    """루프가 펴낸 요약 안의 datetime을 ISO 글자로 바꾼다."""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _plain_times(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain_times(v) for v in value]
    return value


# ---------------------------------------------------------------- 입력 읽기


def _fail(message: str, status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail=message)


def parse_time(text: str | None, name: str) -> datetime | None:
    if text is None or text.strip() == "":
        return None
    value = text.strip()
    if value.endswith(("Z", "z")):
        value = value[:-1] + "+00:00"
    try:
        return to_local_naive(datetime.fromisoformat(value))
    except ValueError:
        raise _fail(f"{name}의 시각을 읽지 못했습니다. 2026-12-21T09:30:00 같은 꼴로 주세요: {text!r}") from None


def _enum(cls: type, raw: Any, what: str, labels: dict) -> Any:
    try:
        return cls(raw)
    except ValueError:
        choices = ", ".join(f"{k.value}({v})" for k, v in labels.items())
        raise _fail(f"{what}는 {choices} 중 하나여야 합니다: {raw!r}") from None


def _seconds(raw: Any, what: str, *, allow_zero: bool) -> timedelta:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
        raise _fail(f"{what}은 초 단위의 숫자여야 합니다: {raw!r}")
    if raw < 0 or (raw == 0 and not allow_zero):
        raise _fail(f"{what}은 0{'보다 커야' if not allow_zero else ' 이상이어야'} 합니다: {raw!r}")
    return timedelta(seconds=float(raw))


def _count(raw: Any, what: str) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        raise _fail(f"{what}은 0 이상의 정수여야 합니다: {raw!r}")
    return raw


def _expected(raw: Any) -> Expected | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise _fail("있어야 할 것(expected)은 {item, min_count, max_count} 모양이어야 합니다.")
    item = raw.get("item")
    if not isinstance(item, str) or not item.strip():
        raise _fail("있어야 할 것의 종류(expected.item)를 적어 주세요.")
    low, high = _count(raw.get("min_count"), "최소 수량"), _count(raw.get("max_count"), "최대 수량")
    if low is not None and high is not None and low > high:
        raise _fail(f"최소 수량({low})이 최대 수량({high})보다 큽니다.")
    return Expected(item.strip(), low, high)


def parse_zone(payload: Any, existing: Zone | None, zone_id: str) -> Zone:
    """요청 본문에서 구역을 만든다. existing이 있으면 본문에 없는 칸은 그대로 둔다."""
    if not isinstance(payload, dict):
        raise _fail("요청 본문은 JSON 객체여야 합니다.")

    def given(key: str) -> bool:
        return key in payload

    name = payload.get("name", existing.name if existing else None)
    if not isinstance(name, str) or not name.strip():
        raise _fail("구역의 이름을 적어 주세요.")
    if len(name.strip()) > 200:
        raise _fail("구역의 이름은 200자 이하여야 합니다.")
    if given("kind") or existing is None:
        if not given("kind"):
            raise _fail("구역의 종류(kind)를 골라 주세요: keep_clear(비워 둘 곳) 또는 home(지정석).")
        kind = _enum(ZoneKind, payload["kind"], "구역의 종류(kind)", ZONE_KIND_LABELS)
    else:
        kind = existing.kind
    if given("importance") and payload["importance"] is not None:
        importance = _enum(Importance, payload["importance"], "중요도(importance)", IMPORTANCE_LABELS)
    else:
        importance = existing.importance if existing else Importance.NORMAL
    if given("polygon") or existing is None:
        if not given("polygon"):
            raise _fail("구역의 다각형(polygon)을 [[x, y], ...]로 주세요.")
        try:
            polygon = validate_polygon(payload["polygon"])
        except (ValueError, TypeError) as error:
            raise _fail(str(error) if isinstance(error, ValueError) else "구역의 꼭짓점은 (x, y) 숫자 쌍이어야 합니다.") from None
    else:
        polygon = existing.polygon

    # 주기와 허용 시간: 비우면(없거나 null) 초기값. 고칠 때 본문에 없으면 그대로 둔다. ref: D-10의 초기값 표
    defaults = ZONE_DEFAULTS[(kind, importance)]
    if payload.get("check_interval_s") is not None:
        check_interval = _seconds(payload["check_interval_s"], "점검 주기(check_interval_s)", allow_zero=False)
    elif existing is not None and not given("check_interval_s"):
        check_interval = existing.check_interval
    else:
        check_interval = defaults.check_interval
    if payload.get("grace_s") is not None:
        grace = _seconds(payload["grace_s"], "허용 시간(grace_s)", allow_zero=True)
    elif existing is not None and not given("grace_s"):
        grace = existing.grace
    else:
        grace = defaults.grace

    expected = _expected(payload["expected"]) if given("expected") else (existing.expected if existing else None)
    if expected is not None and kind is not ZoneKind.HOME:
        raise _fail("있어야 할 것(expected)은 지정석(home)에만 등록합니다.")
    occupied = payload.get("baseline_occupied", existing.baseline_occupied if existing else False)
    if not isinstance(occupied, bool):
        raise _fail("baseline_occupied는 true 또는 false여야 합니다.")
    return Zone(zone_id, name.strip(), kind, importance, polygon, check_interval, grace, expected, occupied)


def _image_response(
    data: bytes, path: Path, headers: dict[str, str] | None = None, width: int | None = None, quality: int = 85
) -> Response:
    """사진 파일의 바이트를 그대로 내준다. width를 주면 그 너비보다 큰 사진을 줄여 JPEG로 내준다(화면 표시용)."""
    media = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    if width is not None:
        image = decode_image(data)
        if image is not None:
            h, w = image.shape[:2]
            if w > width:
                image = cv2.resize(image, (width, max(1, round(h * width / w))), interpolation=cv2.INTER_AREA)
            data, media = encode_image(image, ".jpg", quality), "image/jpeg"
    return Response(content=data, media_type=media, headers={"Cache-Control": "no-store", **(headers or {})})


# 화면 표시용으로 줄일 너비(화소). 비우면 원본 그대로다
WidthQuery = Query(default=None, ge=16, le=8192, alias="w")


# ---------------------------------------------------------------- 앱


def create_app(
    settings: ServiceSettings | None = None,
    *,
    store: Store | None = None,
    loop: InspectionLoop | None = None,
    clock: Clock | None = None,
    autostart: bool = True,
) -> FastAPI:
    """서버를 만든다. store와 loop를 넘기지 않으면 설정대로 만든다.

    autostart가 참이면 서버가 뜰 때 점검 스레드를 열고 내릴 때 닫는다. 시험에서는 끄고 `loop.step()`을 직접 부른다.
    만든 것은 `app.state.settings`, `app.state.store`, `app.state.loop`에 있다.
    """
    settings = settings or ServiceSettings.from_env()
    owns_store = store is None and loop is None
    if loop is not None:
        store = loop.store
    elif store is None:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        store = SqlStore(settings.database_url)
    if loop is None:
        loop = InspectionLoop(settings, store, clock=clock)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if autostart:
            loop.start()
        try:
            yield
        finally:
            if autostart:
                await run_in_threadpool(loop.stop)
            if owns_store:
                store.close()

    app = FastAPI(
        title="zonecheck",
        lifespan=lifespan,
        docs_url=None,  # 문서 화면은 외부 주소에서 스크립트를 불러오므로 끈다
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.settings, app.state.store, app.state.loop = settings, store, loop
    cam = settings.camera_id

    @app.exception_handler(RequestValidationError)
    async def _bad_request(_: Request, error: RequestValidationError) -> JSONResponse:
        first = error.errors()[0] if error.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", ()) if p not in ("body", "query", "path"))
        detail = f"요청이 맞지 않습니다({where or '본문'}): {first.get('msg', '')}"
        return JSONResponse(status_code=422, content={"detail": detail})

    def unlocked() -> None:
        if settings.lock_registration:
            raise _fail(LOCKED_MESSAGE, 403)

    def zone_map() -> dict[str, Zone]:
        return {z.id: z for z in store.list_zones(cam)}

    def deleted_names() -> dict[str, str]:
        return loop.status().get("deleted_zones", {})

    def get_event_or_404(event_id: str) -> Event:
        event = store.get_event(event_id)
        if event is None:
            raise _fail(f"없는 사건입니다: {event_id}", 404)
        return event

    def read_file(path: Path | None, what: str) -> bytes:
        try:
            if path is None:
                raise FileNotFoundError
            return path.read_bytes()
        except OSError:
            raise _fail(f"{what} 파일이 없습니다.", 404) from None

    # ============================================================ 요약

    @app.get("/api/state")
    def get_state() -> dict[str, Any]:
        """화면 한 번에 필요한 요약."""
        st = loop.status()
        now = loop.now()
        zones = store.list_zones(cam)
        zmap = {z.id: z for z in zones}
        deleted = st.get("deleted_zones", {})
        opened = [event_json(e, zmap, deleted, now) for e in store.list_events(open_only=True)]
        # 중요한 구역, 확인 필요, 오래된 순. ref: D-10의 결정 1번
        opened.sort(key=lambda e: (e["importance"] != "high", e["state"] != "needs_check", e["opened_at"]))
        zone_rows = []
        checks, slack = loop.event_settings.no_photo_after_checks, settings.interval_slack
        for z in sorted(zones, key=lambda z: z.importance is not Importance.HIGH):
            live = st["zones"].get(z.id, {})
            zone_rows.append(
                {
                    **zone_json(z),
                    "latest": observation_json(live.get("latest")),
                    "last_photo_at": _iso(live.get("last_photo_at")),
                    "no_photo_since": _iso(live.get("no_photo_since")),
                    "unseen_since": _iso(live.get("unseen_since")),
                    "unseen_count": live.get("unseen_count", 0),
                    "next_check_at": _iso(live.get("next_check_at")),
                    "cadence": cadence_json(z, st.get("photo_interval_s"), checks, slack),
                    "open_events": [e for e in opened if e["zone_id"] == z.id],
                }
            )
        unseen = store.count_unseen_notices()
        loop_view = _plain_times({k: v for k, v in st.items() if k not in ("zones", "deleted_zones")})
        loop_view["not_ready_message"] = NOT_READY_LABELS.get(st.get("not_ready") or "")
        return {
            "now": _iso(now),
            "camera": {"id": cam, "name": settings.camera_name},
            "locked": settings.lock_registration,
            "loop": loop_view,
            "zones": zone_rows,
            "open_events": opened,
            "unseen_notices": unseen,
            "counts": {
                "zones": len(zones),
                "open_events": len(opened),
                "needs_check": sum(1 for e in opened if e["state"] == "needs_check"),
                "unseen_notices": unseen,
            },
        }

    @app.get("/api/meta")
    def get_meta() -> dict[str, Any]:
        """바뀌지 않는 것: 값과 상태의 한국어 이름, 구역 초기값, 설정."""
        return {
            "labels": {
                "value": {**{v.value: label for v, label in VALUE_LABELS.items()}, NO_RECORD: NO_RECORD_LABEL},
                "group": dict(GROUP_LABELS),
                "value_group": {**{v.value: group_of_value(v) for v in VALUE_LABELS}, NO_RECORD: NO_RECORD},
                "reason": {k.value: v for k, v in REASON_LABELS.items()},
                "zone_kind": {k.value: v for k, v in ZONE_KIND_LABELS.items()},
                "importance": {k.value: v for k, v in IMPORTANCE_LABELS.items()},
                "event_state": {k.value: v for k, v in EVENT_STATE_LABELS.items()},
                "event_kind": {k.value: v for k, v in EVENT_KIND_LABELS.items()},
                "notice_kind": {k.value: v for k, v in NOTICE_KIND_LABELS.items()},
                "evidence_kind": dict(EVIDENCE_KIND_LABELS),
                "evidence_scope": dict(SCOPE_LABELS),
                "feedback": dict(FEEDBACK_LABELS),
                "review": dict(REVIEW_KINDS),
                "not_ready": dict(NOT_READY_LABELS),
            },
            "zone_defaults": [
                {
                    "kind": kind.value,
                    "importance": importance.value,
                    "check_interval_s": d.check_interval.total_seconds(),
                    "grace_s": d.grace.total_seconds(),
                }
                for (kind, importance), d in ZONE_DEFAULTS.items()
            ],
            "settings": {
                "locked": settings.lock_registration,
                "camera": {"id": cam, "name": settings.camera_name},
                "evidence_scope": settings.evidence_scope,
                "evidence_retention_days": settings.evidence_retention_days,
                "replay_speed": settings.replay_speed,
                "respect_zone_interval": settings.respect_zone_interval,
                "max_upload_bytes": settings.max_upload_bytes,
                "person_masker": loop.evidence.masker.name,
            },
        }

    # ============================================================ 구역

    @app.get("/api/zones")
    def list_zones() -> dict[str, Any]:
        return {"zones": [zone_json(z) for z in store.list_zones(cam)]}

    @app.post("/api/zones", status_code=201, dependencies=[Depends(unlocked)])
    def create_zone(payload: Any = Body(...)) -> dict[str, Any]:
        zone = parse_zone(payload, None, f"z-{uuid.uuid4().hex[:8]}")
        loop.save_zone(zone)
        return zone_json(zone)

    @app.get("/api/zones/{zone_id}")
    def get_zone(zone_id: str) -> dict[str, Any]:
        zone = store.get_zone(zone_id)
        if zone is None:
            raise _fail(f"없는 구역입니다: {zone_id}", 404)
        return zone_json(zone)

    @app.put("/api/zones/{zone_id}", dependencies=[Depends(unlocked)])
    @app.patch("/api/zones/{zone_id}", dependencies=[Depends(unlocked)])
    def update_zone(zone_id: str, payload: Any = Body(...)) -> dict[str, Any]:
        """본문에 있는 칸만 고친다."""
        existing = store.get_zone(zone_id)
        if existing is None:
            raise _fail(f"없는 구역입니다: {zone_id}", 404)
        zone = parse_zone(payload, existing, zone_id)
        loop.save_zone(zone)
        return zone_json(zone)

    @app.delete("/api/zones/{zone_id}", dependencies=[Depends(unlocked)])
    def delete_zone(zone_id: str) -> dict[str, Any]:
        try:
            closed = loop.delete_zone(zone_id)
        except KeyError:
            raise _fail(f"없는 구역입니다: {zone_id}", 404) from None
        return {"deleted": True, "zone_id": zone_id, "closed_events": closed}

    # ============================================================ 기준 사진

    def baseline_size(b: BaselineRecord) -> tuple[int | None, int | None]:
        info = loop.status().get("baseline") or {}
        return (info.get("width"), info.get("height")) if info.get("id") == b.id else (None, None)

    def baseline_result(b: BaselineRecord, status: int = 200) -> JSONResponse:
        st = loop.status()
        info, photo = st.get("baseline") or {}, st.get("latest_photo") or {}
        warnings = []
        if info.get("error"):
            warnings.append(info["error"])
        if info.get("width") and photo.get("width") and (info["width"], info["height"]) != (photo["width"], photo["height"]):
            warnings.append(
                f"기준 사진의 크기({info['width']}×{info['height']})가 최근 사진({photo['width']}×{photo['height']})과 다릅니다. "
                "크기가 다른 사진은 판정하지 못합니다."
            )
        body = {**baseline_json(b, baseline_size(b)), "warnings": warnings}
        return JSONResponse(status_code=status, content=body)

    @app.get("/api/baseline")
    def get_baseline() -> dict[str, Any]:
        """지금 쓰는 기준 사진. 없으면 baseline이 null이다."""
        b = store.current_baseline(cam)
        info = loop.status().get("baseline") or {}
        return {
            "baseline": None if b is None else baseline_json(b, baseline_size(b)),
            "ok": bool(info.get("ok")),
            "error": info.get("error"),
        }

    quality = settings.display_jpeg_quality

    @app.get("/api/baseline/image")
    def get_baseline_image(w: int | None = WidthQuery) -> Response:
        b = store.current_baseline(cam)
        if b is None:
            raise _fail("기준 사진이 없습니다.", 404)
        path = loop.data_path(b.path)
        return _image_response(read_file(path, "기준 사진"), path, None, w, quality)

    @app.get("/api/baselines")
    def list_baselines() -> dict[str, Any]:
        """보관한 기준 사진 전부. 최근에 등록한 것부터."""
        return {"baselines": [baseline_json(b, baseline_size(b)) for b in store.list_baselines(cam)]}

    @app.get("/api/baselines/{baseline_id}/image")
    def get_baseline_image_by_id(baseline_id: int, w: int | None = WidthQuery) -> Response:
        for b in store.list_baselines(cam):
            if b.id == baseline_id:
                path = loop.data_path(b.path)
                return _image_response(read_file(path, "기준 사진"), path, None, w, quality)
        raise _fail(f"없는 기준 사진입니다: {baseline_id}", 404)

    @app.post("/api/baseline/from-latest", status_code=201, dependencies=[Depends(unlocked)])
    def baseline_from_latest(payload: Any = Body(default=None)) -> JSONResponse:
        """가장 최근 사진을 기준으로 잡는다. 본문(선택): {"memo": "..."}"""
        memo = payload.get("memo", "") if isinstance(payload, dict) else ""
        try:
            record = loop.baseline_from_latest(str(memo or ""))
        except LookupError as error:
            raise _fail(str(error), 409) from None
        return baseline_result(record, 201)

    @app.post("/api/baseline/upload", status_code=201, dependencies=[Depends(unlocked)])
    async def baseline_upload(request: Request, memo: str = "") -> JSONResponse:
        """요청 본문의 사진 바이트(JPEG, PNG 등)를 기준으로 잡는다. 폼이 아니라 원시 바이트다."""
        limit = settings.max_upload_bytes
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > limit:
            raise _fail(f"사진이 너무 큽니다. {limit // (1024 * 1024)}MB 이하로 주세요.", 413)
        data = await request.body()
        if len(data) > limit:
            raise _fail(f"사진이 너무 큽니다. {limit // (1024 * 1024)}MB 이하로 주세요.", 413)
        image = await run_in_threadpool(decode_image, data)
        if image is None:
            raise _fail("요청 본문을 사진으로 읽을 수 없습니다. JPEG나 PNG 파일의 바이트를 그대로 보내 주세요.")
        record = await run_in_threadpool(loop.register_baseline, image, memo)
        return await run_in_threadpool(baseline_result, record, 201)

    @app.post("/api/baselines/{baseline_id}/activate", dependencies=[Depends(unlocked)])
    def activate_baseline(baseline_id: int) -> JSONResponse:
        """보관한 기준으로 되돌린다. ref: D-10의 결정 8번"""
        try:
            record = loop.activate_baseline(baseline_id)
        except KeyError:
            raise _fail(f"없는 기준 사진입니다: {baseline_id}", 404) from None
        return baseline_result(record)

    # ============================================================ 사진

    @app.get("/api/photos/latest/info")
    def latest_photo_info() -> dict[str, Any]:
        info = loop.status().get("latest_photo")
        return {"photo": None if not info else {**info, "url": "/api/photos/latest"}}

    @app.get("/api/photos/latest")
    def latest_photo(w: int | None = WidthQuery) -> Response:
        """가장 최근에 처리한 사진(JPEG). 촬영 시각은 X-Captured-At 머리에 있다."""
        info = loop.status().get("latest_photo") or {}
        path = settings.latest_path
        headers = {"X-Captured-At": info.get("captured_at") or "", "X-Photo-Name": quote(info.get("name") or "")}
        return _image_response(read_file(path if path.is_file() else None, "최근 사진"), path, headers, w, quality)

    # ============================================================ 사건

    @app.get("/api/events")
    def list_events(
        open_only: bool = False,
        zone_id: str | None = None,
        start: str | None = None,
        end: str | None = None,
        order: str = "desc",
        limit: int = Query(default=200, ge=1, le=5000),
    ) -> dict[str, Any]:
        """사건 목록. 기간은 사건의 구간이 [start, end)와 겹치는 것을 고른다. 기본은 최근에 열린 것부터."""
        if order not in ("asc", "desc"):
            raise _fail("order는 asc 또는 desc여야 합니다.")
        events = store.list_events(zone_id, parse_time(start, "start"), parse_time(end, "end"), open_only)
        if order == "desc":
            events.reverse()
        now, zmap, deleted = loop.now(), zone_map(), deleted_names()
        return {"total": len(events), "events": [event_json(e, zmap, deleted, now) for e in events[:limit]]}

    @app.get("/api/events/{event_id}")
    def get_event(event_id: str) -> dict[str, Any]:
        """사건 하나와 그 증거 사진, 담당자 입력."""
        event = get_event_or_404(event_id)
        zmap = zone_map()
        zone = zmap.get(event.zone_id)
        # 사건 동안의 관측(닫은 사진까지). 길면 마지막 200개만 준다
        until = None if event.closed_at is None else event.closed_at + timedelta(microseconds=1)
        seen = store.list_observations(event.zone_id, event.opened_at, until)[-200:]
        return {
            **event_json(event, zmap, deleted_names(), loop.now()),
            "zone": None if zone is None else zone_json(zone),
            "observations": [observation_json(o) for o in seen],
            "evidence": [evidence_json(r) for r in store.list_evidence(event_id)],
            "feedback": [feedback_json(r) for r in store.list_feedback(event_id)],
        }

    @app.get("/api/events/{event_id}/evidence/{evidence_id}")
    def get_evidence(event_id: str, evidence_id: int, w: int | None = WidthQuery) -> Response:
        """증거 사진 한 장(JPEG)."""
        for r in store.list_evidence(event_id):
            if r.id == evidence_id:
                path = loop.evidence.resolve(r.path)
                return _image_response(read_file(path, "증거 사진"), path or Path("x.jpg"), None, w, quality)
        raise _fail(f"없는 증거 사진입니다: {evidence_id}", 404)

    @app.post("/api/events/{event_id}/ack")
    def acknowledge_event(event_id: str) -> dict[str, Any]:
        """'확인함'. 다시 알림이 멈춘다. 사건은 닫히지 않는다. ref: D-10의 결정 6번"""
        try:
            event = loop.acknowledge(event_id)
        except KeyError:
            raise _fail(f"없는 사건입니다: {event_id}", 404) from None
        except ValueError:
            raise _fail("아직 알린 적 없는 사건은 '확인함'으로 표시할 수 없습니다.", 409) from None
        return event_json(event, zone_map(), deleted_names(), loop.now())

    @app.post("/api/events/{event_id}/feedback", status_code=201)
    def add_feedback(event_id: str, payload: Any = Body(...)) -> dict[str, Any]:
        """담당자의 정리 입력. 사건을 닫지는 않는다. 본문: {"kind": "confirmed|false_alarm|occlusion_only", "memo": "..."}"""
        get_event_or_404(event_id)
        kind = payload.get("kind") if isinstance(payload, dict) else None
        if kind not in REVIEW_KINDS:
            choices = ", ".join(f"{k}({v})" for k, v in REVIEW_KINDS.items())
            raise _fail(f"정리 입력의 종류(kind)는 {choices} 중 하나여야 합니다.")
        memo = payload.get("memo") or ""
        if not isinstance(memo, str) or len(memo) > 2000:
            raise _fail("메모는 2000자 이하의 글이어야 합니다.")
        at = loop.now()
        feedback_id = store.add_feedback(event_id, kind, at, memo)
        return feedback_json(FeedbackRecord(feedback_id, event_id, kind, at, memo))

    # ============================================================ 관측

    @app.get("/api/observations")
    def list_observations(
        zone_id: str | None = None,
        start: str | None = None,
        end: str | None = None,
        order: str = "desc",
        limit: int = Query(default=200, ge=1, le=5000),
    ) -> dict[str, Any]:
        """사진마다의 구역 값. 촬영 시각이 [start, end)인 것. start를 비우면 끝에서 24시간 전부터다. 기본은 최근 것부터."""
        if order not in ("asc", "desc"):
            raise _fail("order는 asc 또는 desc여야 합니다.")
        end_at = parse_time(end, "end")
        start_at = parse_time(start, "start") or (end_at or loop.now()) - timedelta(hours=24)
        found = store.list_observations(zone_id, start_at, end_at)
        if order == "desc":
            found.reverse()
        rows = [{"zone_id": o.zone_id, **(observation_json(o) or {})} for o in found[:limit]]
        return {"total": len(found), "observations": rows}

    # ============================================================ 알림

    @app.get("/api/notices")
    def list_notices(unseen_only: bool = False, limit: int = Query(default=50, ge=1, le=1000)) -> dict[str, Any]:
        """알림 목록. 최근 것부터."""
        zmap, deleted = zone_map(), deleted_names()
        rows = store.list_notices(limit=limit, unseen_only=unseen_only)
        return {"unseen": store.count_unseen_notices(), "notices": [notice_json(r, zmap, deleted) for r in rows]}

    @app.post("/api/notices/seen")
    def mark_notices_seen(payload: Any = Body(default=None)) -> dict[str, Any]:
        """알림을 본 것으로 표시한다. 본문 {"ids": [1, 2]}. 본문이 없거나 ids가 없으면 전부."""
        ids = payload.get("ids") if isinstance(payload, dict) else None
        if ids is not None and (not isinstance(ids, list) or any(isinstance(i, bool) or not isinstance(i, int) for i in ids)):
            raise _fail("ids는 알림 id(정수)의 목록이어야 합니다.")
        marked = store.mark_notices_seen(ids)
        return {"marked": marked, "unseen": store.count_unseen_notices()}

    # ============================================================ 리포트

    @app.get("/api/report")
    def get_report(
        start: str | None = None,
        end: str | None = None,
        zone_id: str | None = None,
        at: list[str] | None = Query(default=None),
    ) -> dict[str, Any]:
        """기간 리포트. 비우면 지금까지의 24시간이다. at을 주면 그 시각들의 구역별 값(상태표)을 함께 준다."""
        now = loop.now()
        end_at = parse_time(end, "end") or now
        start_at = parse_time(start, "start") or end_at - timedelta(hours=24)
        if end_at < start_at:
            raise _fail("기간의 끝이 시작보다 이릅니다.")
        zones = store.list_zones(cam)
        if zone_id is not None:
            zones = [z for z in zones if z.id == zone_id]
            if not zones:
                raise _fail(f"없는 구역입니다: {zone_id}", 404)
        # 기간이 시작할 때의 값을 알려면 그 전의 관측이 필요하다. 값이 이어지는 가장 긴 시간만큼 앞에서부터 읽는다.
        checks = loop.event_settings.no_photo_after_checks
        hold = max((z.check_interval * checks for z in zones), default=timedelta(0))
        observations = store.list_observations(zone_id, start_at - hold, end_at)
        have = {o.zone_id for o in observations if o.captured_at <= start_at}
        for z in zones:
            if z.id not in have:  # 드문 경우: 오래 끊겼던 구역은 기간 전의 마지막 관측 하나를 따로 찾는다
                earlier = store.list_observations(z.id, None, start_at - hold)
                observations.extend(earlier[-1:])
        events = store.list_events(zone_id, start_at, end_at)
        report = build_report(zones, observations, events, start_at, end_at, now=now, settings=loop.event_settings)
        body = report.to_dict()
        body["now"] = _iso(now)
        body["snapshots"] = [report.snapshot(t) for t in (parse_time(a, "at") for a in at or []) if t is not None]
        return body

    # ============================================================ 재생 (시연용)

    def replay_view(extra: dict[str, Any] | None = None) -> dict[str, Any]:
        st = loop.status()
        return {
            "now": _iso(loop.now()),
            "source": _plain_times(st["source"]),
            "clock": st["clock"],
            "default_speed": settings.replay_speed,
            "bundles_dir": None if settings.bundles_dir is None else str(settings.bundles_dir),
            "locked": settings.lock_registration,
            **(extra or {}),
        }

    def bundle_folder(raw: Any) -> Path:
        if not isinstance(raw, str) or not raw.strip():
            raise _fail("사진 묶음 폴더(folder)를 적어 주세요.")
        path = Path(raw.strip())
        if not path.is_absolute() and settings.bundles_dir is not None:
            path = settings.bundles_dir / path
        return path

    @app.get("/api/replay")
    def replay_status() -> dict[str, Any]:
        return replay_view()

    @app.get("/api/replay/bundles")
    def replay_bundles() -> dict[str, Any]:
        """설정한 묶음 폴더(bundles_dir) 아래에서 고를 수 있는 사진 묶음."""
        root = settings.bundles_dir
        bundles: list[dict[str, Any]] = []
        if root is not None and root.is_dir():
            for folder in [root, *sorted(p for p in root.iterdir() if p.is_dir())]:
                try:
                    photos = sum(1 for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES)
                except OSError:
                    continue
                if photos:
                    bundles.append(
                        {
                            "name": "." if folder == root else folder.name,
                            "folder": str(folder),
                            "photos": photos,
                            "is_scene": (folder / "scene.json").is_file(),
                        }
                    )
        return {"bundles_dir": None if root is None else str(root), "bundles": bundles}

    @app.post("/api/replay/start", dependencies=[Depends(unlocked)])
    def replay_start(payload: Any = Body(...)) -> dict[str, Any]:
        """사진 묶음을 배속으로 흘려 넣기 시작한다.

        본문: {"folder": "경로", "speed": 60, "timetable": "시간표 경로(선택)", "import_scene": false}
        import_scene이 참이면 장면 폴더(scene.json)의 구역과 기준 사진을 먼저 등록한다.
        """
        if not isinstance(payload, dict):
            raise _fail("요청 본문은 JSON 객체여야 합니다.")
        folder = bundle_folder(payload.get("folder"))
        speed = payload.get("speed")
        if speed is not None and (isinstance(speed, bool) or not isinstance(speed, (int, float))):
            raise _fail("배속(speed)은 0보다 큰 숫자여야 합니다.")
        imported = None
        try:
            if payload.get("import_scene"):
                done = loop.import_scene(folder)
                imported = {"zones": [zone_json(z) for z in done["zones"]], "baseline": baseline_json(done["baseline"])}
            warnings = loop.start_replay(folder, speed, payload.get("timetable") or None)
        except ValueError as error:
            raise _fail(str(error)) from None
        return replay_view({"warnings": warnings, "imported": imported})

    def replay_action(action) -> dict[str, Any]:
        try:
            action()
        except ReplayError as error:
            raise _fail(str(error), 409) from None
        except ValueError as error:
            raise _fail(str(error)) from None
        return replay_view()

    @app.post("/api/replay/pause", dependencies=[Depends(unlocked)])
    def replay_pause() -> dict[str, Any]:
        """가상 시계를 세운다. /api/replay/resume으로 이어 간다."""
        return replay_action(loop.pause_replay)

    @app.post("/api/replay/resume", dependencies=[Depends(unlocked)])
    def replay_resume() -> dict[str, Any]:
        return replay_action(loop.resume_replay)

    @app.post("/api/replay/speed", dependencies=[Depends(unlocked)])
    def replay_speed(payload: Any = Body(...)) -> dict[str, Any]:
        """재생 중에 배속을 바꾼다. 본문: {"speed": 120}"""
        speed = payload.get("speed") if isinstance(payload, dict) else None
        if isinstance(speed, bool) or not isinstance(speed, (int, float)):
            raise _fail("배속(speed)은 0보다 큰 숫자여야 합니다.")
        return replay_action(lambda: loop.set_replay_speed(speed))

    @app.post("/api/replay/stop", dependencies=[Depends(unlocked)])
    def replay_stop() -> dict[str, Any]:
        """재생을 그만둔다. 가상 시계는 그 시각에 서 있는다."""
        return replay_action(loop.stop_replay)

    # ============================================================ 그 밖

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    def no_such_api(rest: str) -> None:
        raise _fail(f"없는 API입니다: /api/{rest}", 404)

    if WEB_DIR.is_dir():
        app.mount("/", WebFiles(directory=str(WEB_DIR), html=True), name="web")
    return app
