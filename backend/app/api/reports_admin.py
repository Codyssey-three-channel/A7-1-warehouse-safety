"""보고서(F-10) · 교육(F-11) · 로컬 LLM(F-12) · 관리/감사/보존(F-14) API."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/api/reports_admin.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
# - cho backend/app/routers/dashboard.py 170~200행 (커밋 108dc32): 일간 보고서. 최근 24시간이 아니라 한국 시간의 하루로 센다.

from __future__ import annotations

import csv
import datetime as dt
import io
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_current_user, require_roles
from app.core.database import get_db, get_llm_ro_db
from app.core.security import ensure_utc, utcnow
from app.core.config import get_settings
from app.models import (
    ApprovalSnapshot,
    AuditLog,
    Camera,
    Event,
    EvidenceAsset,
    Facility,
    Line,
    Site,
    Zone,
    GlossaryGap,
    GlossaryTerm,
    LLMDraft,
    NotificationPolicy,
    ObjectProfile,
    Report,
    TrainingRecord,
    User,
    UserRole,
    ZoneRule,
)
from app.services.adapters import get_llm_adapter, get_storage_adapter, use_status_words
from app.services.date_range import Period, kst_days, read_period
from app.services.faces import MAX_BOXES, check_boxes
from app.services.approval_service import create_and_submit_request, write_audit
from app.services.inspection_service import PhotoUnavailable, blurred_event_photo, compute_report_summary, run_retention_sweep, save_asset
from app.services.pdf_builder import find_korean_ttf
from app.services.record_retention import purge_old_records
from app.services import glossary
from app.services.pubsub import broker
from app.services.llm_query import CHANGE_REFUSED, Aliases, OwnObjects, answer_everyday, asks_to_change, fix_never_stored, validate_and_execute_plan

router = APIRouter()
KST = ZoneInfo("Asia/Seoul")


def _resolve_period(granularity: str, year: int, month: int | None, day: dt.date | None = None) -> tuple[dt.date, dt.date]:
    today = utcnow().astimezone(KST).date()
    g = granularity.lower()
    if g == "daily":
        return day or today, day or today
    if g == "yearly":
        return dt.date(year, 1, 1), dt.date(year, 12, 31)  # CALENDAR_YEAR (Q10/Q31)
    if g == "monthly":
        m = month or today.month
        start = dt.date(year, m, 1)
        nxt = dt.date(year + (1 if m == 12 else 0), 1 if m == 12 else m + 1, 1)
        return start, nxt - dt.timedelta(days=1)
    return today - dt.timedelta(days=6), today


# ---------------------------------------------------------------------------
# Reports (F-10)
# ---------------------------------------------------------------------------
def _check_zone(db: Session, ctx: AuthContext, zone_id: str | None) -> None:
    if zone_id and not db.scalar(select(Zone.id).where(Zone.id == zone_id, Zone.site_id == ctx.site_id)):
        raise HTTPException(status_code=404, detail="구역을 찾을 수 없습니다.")


@router.get("/reports/summary")
def reports_summary(
    granularity: str = Query(default="weekly", pattern="^(daily|weekly|monthly|yearly)$"),
    year: int = Query(default=2026),
    month: int | None = Query(default=None, ge=1, le=12),
    date: dt.date | None = Query(default=None, description="일간 보고서의 날짜(한국 시간). 비우면 오늘"),
    data_type: str = Query(default="INTERNAL_5S", pattern="^(INTERNAL_5S|LEGAL_REF)$"),
    zone_id: str | None = None,
    ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _check_zone(db, ctx, zone_id)
    start, end = _resolve_period(granularity, year, month, date)
    summary = compute_report_summary(db, site_id=ctx.site_id, period_start=start, period_end=end, data_type=data_type, zone_id=zone_id)
    summary["granularity"] = granularity.upper()
    summary["annual_report_basis"] = "CALENDAR_YEAR"
    saved = list(db.scalars(select(Report).where(Report.site_id == ctx.site_id).order_by(Report.created_at.desc()).limit(10)).all())
    snaps = {s.id: s.sha256_hash for s in db.scalars(select(ApprovalSnapshot).where(ApprovalSnapshot.site_id == ctx.site_id)).all()}
    expired = set(db.scalars(select(EvidenceAsset.id).where(EvidenceAsset.id.in_([r.pdf_asset_id for r in saved if r.pdf_asset_id]), EvidenceAsset.deleted_at.is_not(None))))
    summary["saved_reports"] = [
        {
            "id": r.id,
            "title": r.title,
            "granularity": r.granularity,
            "data_type": r.data_type,
            "status": r.status,
            "revision_no": r.revision_no,
            "snapshot_sha256": snaps.get(r.snapshot_id or ""),
            "pdf_asset_id": r.pdf_asset_id if r.pdf_asset_id not in expired else None,
            "pdf_expired": r.pdf_asset_id in expired,
            "approval_request_id": r.approval_request_id,
        }
        for r in saved
    ]
    return summary


@router.get("/reports/{report_id}/pdf")
def download_official_report_pdf(
    report_id: str,
    ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    rep = db.scalar(select(Report).where(Report.id == report_id, Report.site_id == ctx.site_id))
    if not rep:
        raise HTTPException(status_code=404, detail="보고서를 찾을 수 없습니다.")
    if not rep.pdf_asset_id:
        raise HTTPException(status_code=404, detail="확정된 PDF 스냅샷이 아직 없습니다(결재 승인 후 생성).")
    asset = db.scalar(
        select(EvidenceAsset).where(EvidenceAsset.id == rep.pdf_asset_id, EvidenceAsset.site_id == ctx.site_id)
    )
    if not asset:
        raise HTTPException(status_code=404, detail="PDF 증빙 메타데이터를 찾을 수 없습니다.")
    if asset.deleted_at:
        raise HTTPException(status_code=410, detail="보관 기간이 지나 지운 PDF입니다. 집계 수치와 해시는 남아 있습니다.")
    data = get_storage_adapter().read_bytes(asset.storage_key, bucket=asset.bucket)
    if data is None:
        raise HTTPException(status_code=404, detail="PDF 저장소 파일을 찾을 수 없습니다.")
    write_audit(
        db,
        site_id=ctx.site_id,
        actor_user_id=ctx.user.id,
        action="REPORT_EXPORT_PDF",
        resource_type="REPORT",
        resource_id=rep.id,
        after_json={"pdf_asset_id": asset.id, "sha256": asset.sha256_hash},
    )
    db.commit()
    return Response(
        content=data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="official_report_{rep.id[:8]}_v{rep.revision_no}.pdf"',
            "X-Asset-Sha256": asset.sha256_hash,
        },
    )


@router.get("/reports/export.csv")
def export_report_csv(
    granularity: str = Query(default="weekly", pattern="^(daily|weekly|monthly|yearly)$"),
    year: int = Query(default=2026),
    month: int | None = Query(default=None, ge=1, le=12),
    date: dt.date | None = None,
    data_type: str = Query(default="INTERNAL_5S", pattern="^(INTERNAL_5S|LEGAL_REF)$"),
    zone_id: str | None = None,
    ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _check_zone(db, ctx, zone_id)
    start, end = _resolve_period(granularity, year, month, date)
    summary = compute_report_summary(db, site_id=ctx.site_id, period_start=start, period_end=end, data_type=data_type, zone_id=zone_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["# 법정 점검 미대체 고지", summary["disclaimer"]])
    w.writerow(["지표", "값"])
    for k in (
        "period_start",
        "period_end",
        "data_type",
        "zone_name",
        "total_inspections",
        "normal_count",
        "unavailable_count",
        "boundary_count",
        "planned_count",
        "normal_rate_pct",
        "total_events",
        "provisional_alerts",
        "confirmed_violations",
        "boundary_events_excluded_from_violations",
        "closed_events",
        "recurred_events",
        "open_events",
        "avg_ack_minutes",
        "avg_resolve_minutes",
    ):
        w.writerow([k, summary.get(k)])
    write_audit(db, site_id=ctx.site_id, actor_user_id=ctx.user.id, action="REPORT_EXPORT_CSV", resource_type="REPORT", resource_id=None, after_json={"data_type": data_type, "period": f"{start}~{end}"})
    db.commit()
    return Response(
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="safety_report_{data_type}_{start}_{end}.csv"'},
    )


class ReportSubmitBody(BaseModel):
    granularity: str = Field(default="WEEKLY", pattern="^(DAILY|WEEKLY|MONTHLY|YEARLY)$")
    year: int = 2026
    month: int | None = Field(default=None, ge=1, le=12)
    date: dt.date | None = None
    data_type: str = "INTERNAL_5S"
    zone_id: str | None = None
    title: str | None = None
    photo_event_ids: list[str] = Field(default_factory=list, max_length=6)
    faces_checked: bool = False
    # 자동으로 못 가린 얼굴을 담당자가 직접 그린 네모. {알림 id: [[x1, y1, x2, y2], ...]}
    photo_boxes: dict[str, Annotated[list[list[float]], Field(max_length=MAX_BOXES), AfterValidator(check_boxes)]] = Field(default_factory=dict, max_length=6)


def _attach_photos(db: Session, rep: Report, event_ids: list[str], boxes: dict[str, list[list[float]]]) -> list[dict[str, Any]]:
    """얼굴을 가린 사본을 만들어 보고서에 붙인다. 원본은 붙이지 않는다 (B2)."""
    if find_korean_ttf(get_settings().pdf_font_path or None) is None:
        raise HTTPException(status_code=422, detail="한글 글꼴이 없어 사진을 넣은 PDF를 만들 수 없습니다. PDF_FONT_PATH를 확인하세요.")
    photos = []
    for event_id in dict.fromkeys(event_ids):
        e = db.scalar(select(Event).where(Event.id == event_id, Event.site_id == rep.site_id))
        if not e:
            raise HTTPException(status_code=404, detail="사진을 넣을 알림을 찾을 수 없습니다.")
        try:
            data = blurred_event_photo(db, e, boxes.get(e.id))
        except PhotoUnavailable as exc:
            raise HTTPException(status_code=422, detail=f"{e.title}: {exc}") from exc
        asset = save_asset(db, site_id=rep.site_id, kind="REPORT_PHOTO", data=data, blur_applied=True)
        photos.append({"asset_id": asset.id, "sha256": asset.sha256_hash, "event_id": e.id, "title": e.title, "opened_at": f"{ensure_utc(e.opened_at).astimezone(KST):%Y-%m-%d %H:%M}", "hand_blurred": len(boxes.get(e.id, []))})
    rep.cited_asset_ids_json = [p["asset_id"] for p in photos]
    return photos


@router.post("/reports/submit-official")
def submit_official_report(
    body: ReportSubmitBody,
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _check_zone(db, ctx, body.zone_id)
    start, end = _resolve_period(body.granularity, body.year, body.month, body.date)
    summary = compute_report_summary(db, site_id=ctx.site_id, period_start=start, period_end=end, data_type=body.data_type, zone_id=body.zone_id)
    rep = Report(
        site_id=ctx.site_id,
        title=body.title or f"{start}~{end} {summary['zone_name'] or '전체'} 공식 {body.data_type} 보고서"[:200],
        granularity=body.granularity.upper(),
        period_start=start,
        period_end=end,
        data_type=body.data_type,
        status="DRAFT",
        summary_json=summary,
        created_by=ctx.user.id,
    )
    if body.photo_event_ids and not body.faces_checked:
        raise HTTPException(status_code=422, detail="가린 사진을 보고 얼굴이 보이지 않는지 먼저 확인하세요.")
    if set(body.photo_boxes) - set(body.photo_event_ids):
        raise HTTPException(status_code=422, detail="보고서에 넣지 않은 사진에 가릴 곳이 있습니다. 사진을 다시 고르세요.")
    db.add(rep)
    db.flush()
    if body.photo_event_ids:
        summary = {**summary, "photos": _attach_photos(db, rep, body.photo_event_ids, body.photo_boxes)}
        rep.summary_json = summary
    req = create_and_submit_request(
        db,
        site_id=ctx.site_id,
        requester=ctx.user,
        doc_type="REPORT_OFFICIAL",
        target_type="REPORT",
        target_id=rep.id,
        title=rep.title,
        reason="공식 보고서 확정 결재 상신 (불변 SHA-256 스냅샷 생성)",
        draft_payload=summary,
    )
    db.commit()
    return {"report_id": rep.id, "approval_request_id": req.id, "status": rep.status}


# ---------------------------------------------------------------------------
# Training Records (F-11, P1 — 즉시 반영 + 사후 통보)
# ---------------------------------------------------------------------------
@router.get("/training-records")
def list_training(ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = list(db.scalars(select(TrainingRecord).where(TrainingRecord.site_id == ctx.site_id).order_by(TrainingRecord.trained_at.desc())).all())
    evs = {e.id: e.title for e in db.scalars(select(Event).where(Event.site_id == ctx.site_id)).all()}
    return [
        {
            "id": r.id,
            "target_group": r.target_group,
            "related_event_id": r.related_event_id,
            "related_event_title": evs.get(r.related_event_id or "", None),
            "trained_at": ensure_utc(r.trained_at).isoformat(),
            "summary": r.summary,
            "attendees_json": r.attendees_json,
        }
        for r in rows
    ]


class TrainingCreateBody(BaseModel):
    target_group: str
    summary: str
    related_event_id: str | None = None
    attendees_json: list[str] = []
    trained_on: dt.date | None = Field(default=None, description="교육한 날(한국 시간). 비우면 오늘")


@router.post("/training-records")
def create_training(
    body: TrainingCreateBody,
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    today = utcnow().astimezone(KST).date()
    if body.trained_on and body.trained_on > today:
        raise HTTPException(status_code=422, detail="아직 하지 않은 교육은 등록할 수 없습니다.")
    if body.related_event_id and not db.scalar(select(Event.id).where(Event.id == body.related_event_id, Event.site_id == ctx.site_id)):
        raise HTTPException(status_code=404, detail="관련 알림을 찾을 수 없습니다.")
    past = body.trained_on and body.trained_on != today
    rec = TrainingRecord(
        site_id=ctx.site_id,
        target_group=body.target_group,
        summary=body.summary,
        related_event_id=body.related_event_id or None,
        attendees_json=body.attendees_json,
        trained_at=dt.datetime.combine(body.trained_on, dt.time(), KST).astimezone(dt.timezone.utc) if past else utcnow(),
        acknowledged_by=ctx.user.id,
    )
    db.add(rec)
    db.flush()
    write_audit(db, site_id=ctx.site_id, actor_user_id=ctx.user.id, action="TRAINING_RECORD_NOTIFY_ONLY", resource_type="TRAINING_RECORD", resource_id=rec.id, after_json={"target_group": body.target_group, "trained_at": rec.trained_at.isoformat(), "related_event_id": rec.related_event_id})
    db.commit()
    return {"id": rec.id, "policy_mode": "NOTIFY_ONLY"}


# ---------------------------------------------------------------------------
# Local Small LLM (F-12a 조회 / F-12b 설정 초안 -> F-15 결재)
# ---------------------------------------------------------------------------
class LLMPromptBody(BaseModel):
    prompt: str


def _names_to_hide(db: Session, site_id: str) -> dict[str, list[tuple[str, str]]]:
    def rows(model) -> list[tuple[str, str]]:
        return [(name, rid) for name, rid in db.execute(select(model.name, model.id).where(model.site_id == site_id).order_by(model.id))]

    site_name = db.scalar(select(Site.name).where(Site.id == site_id)) or ""
    return {
        "구역": rows(Zone),
        "카메라": rows(Camera),
        "구획": rows(Line),
        "시설": rows(Facility),
        "사람": rows(User),
        "사업장": [(site_name, site_id)],
    }


def _own_object_names(db: Session, site_id: str) -> dict[str, str]:
    """모델이 배우지 않아 직접 이름을 정한 물건. 부르는 이름(표시 이름과 종류 이름) -> 저장한 종류 이름. 쓰지 않는 물건도 지난 기록에 있다."""
    names: dict[str, str] = {}
    for label, cls in db.execute(select(ObjectProfile.label, ObjectProfile.model_class_name).where(ObjectProfile.site_id == site_id)):
        cls = cls.strip().lower()
        if cls not in glossary.OBJECT_NAMES:
            names[cls] = cls
            if not glossary.class_of(label):
                names.setdefault(label, cls)
    return names


class LLMQueryBody(LLMPromptBody):
    skip_unknown: bool = False  # 사전에 없는 말을 빼고 조회한다


@router.post("/llm/query")
def llm_query(
    body: LLMQueryBody,
    ctx: AuthContext = Depends(get_current_user),
    ro_db: Session = Depends(get_llm_ro_db),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if asks_to_change(body.prompt):  # LLM에 보내지 않는다
        db.add(LLMDraft(
            site_id=ctx.site_id,
            requested_by=ctx.user.id,
            draft_type="QUERY_PLAN",
            prompt_text=body.prompt,
            proposed_json={"reject": True, "reason": "READ_ONLY"},
            validation_result_json={"valid": False, "error": CHANGE_REFUSED},
        ))
        db.commit()
        return {"model_used": "서버 규칙", "egress_bytes": 0, "valid": False, "read_only": True, "error": CHANGE_REFUSED, "applied_plan": None, "rows": [], "unknown_terms": [], "used_terms": []}
    adapter = get_llm_adapter()
    external = get_settings().llm_backend.lower() == "api"
    embedder = glossary.get_embedder()
    names = _names_to_hide(db, ctx.site_id)
    period = read_period(Aliases(names).hide(body.prompt))  # "12월 창고" 같은 이름을 날짜로 읽지 않는다
    # 로컬 LLM에도 별칭을 준다. 이름을 그대로 주면 모델이 이름을 돌려주는데, 조회는 id로 하므로 결과가 빈다
    aliases = Aliases(names)
    own = OwnObjects(_own_object_names(db, ctx.site_id), aliases.hide(body.prompt))
    outside = aliases if external or embedder.backend == "api" else Aliases({})
    matches = glossary.search_terms(db, ctx.site_id, body.prompt, embedder, outside.hide)
    terms = [m.row for m in matches]
    asked = own.hide(aliases.hide(body.prompt))
    try:
        plan, model_used = adapter.generate_query_plan(asked, [
            (own.hide(aliases.hide(m.row.term)), own.hide(aliases.hide(m.row.meaning)), m.score)
            for m in matches
        ])
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    plan = aliases.restore(plan)
    glossary.use_object_names(plan)
    use_status_words(plan)
    glossary.split_other_objects(plan, asked, [t.term for t in terms])
    glossary.add_joined_objects(plan, asked)
    plan = own.restore(plan)
    glossary.drop_date_words(plan, period.words)
    fix_never_stored(plan)
    answer_everyday(plan, asked, period.found)
    if plan.get("urgent_first"):
        period = Period()  # "오늘 뭐부터 할까?"에서 어제부터 밀린 알림이 빠지지 않게 한다
    unknown = [] if plan.get("reject") is True else glossary.record_unknown(db, ctx.site_id, body.prompt, plan.get("unknown_terms"))
    if unknown and not body.skip_unknown:
        result = {"valid": False, "error": f"사전에 없는 말이 있어 조회하지 않았습니다: {', '.join(unknown)}", "applied_plan": None, "rows": []}
        broker.publish(ctx.site_id, "glossary.missing", {"terms": unknown})
    else:
        result = validate_and_execute_plan(ro_db, ctx.site_id, body.prompt, plan, period, own.known)
    result |= {"unknown_terms": unknown, "used_terms": [t.term for t in terms if glossary.norm(t.term) in glossary.norm(body.prompt)]}
    draft = LLMDraft(
        site_id=ctx.site_id,
        requested_by=ctx.user.id,
        draft_type="QUERY_PLAN",
        prompt_text=body.prompt,
        proposed_json=plan,
        validation_result_json={"valid": result["valid"], "error": result["error"]},
    )
    db.add(draft)
    db.commit()
    return {"model_used": model_used, "egress_bytes": getattr(adapter, "egress_bytes", 0) + embedder.egress_bytes, **result}


# ---------------------------------------------------------------------------
# 용어 사전 (통합 명세 5.9)
# ---------------------------------------------------------------------------
class GlossaryTermBody(BaseModel):
    term: str = Field(min_length=1, max_length=60, pattern=r"\S")
    meaning: str = Field(min_length=1, max_length=300, pattern=r"\S")


@router.get("/llm/glossary")
def list_glossary(ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    terms = db.scalars(select(GlossaryTerm).where(GlossaryTerm.site_id == ctx.site_id).order_by(GlossaryTerm.term))
    gaps = db.scalars(select(GlossaryGap).where(GlossaryGap.site_id == ctx.site_id, GlossaryGap.status == "OPEN").order_by(GlossaryGap.last_asked_at.desc()))
    return {
        "builtin": [list(names) for names in glossary.OBJECT_NAMES.values() if len(names) > 1],
        "terms": [{"id": t.id, "term": t.term, "meaning": t.meaning} for t in terms],
        "gaps": [{"id": g.id, "term": g.term, "question": g.question, "asked_count": g.asked_count} for g in gaps],
    }


@router.post("/llm/glossary")
def save_glossary_term(body: GlossaryTermBody, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    embedder = glossary.get_embedder()
    aliases = Aliases(_names_to_hide(db, ctx.site_id) if embedder.backend == "api" else {})
    row, before = glossary.save_term(db, site_id=ctx.site_id, user_id=ctx.user.id, term=body.term, meaning=body.meaning, embedder=embedder, hide=aliases.hide)
    write_audit(
        db, site_id=ctx.site_id, actor_user_id=ctx.user.id, action="GLOSSARY_TERM_SAVED", resource_type="GLOSSARY_TERM", resource_id=row.id,
        before_json={"meaning": before} if before is not None else None, after_json={"term": row.term, "meaning": row.meaning},
    )
    db.commit()
    broker.publish(ctx.site_id, "glossary.updated", {"term": row.term})
    return {"id": row.id, "term": row.term, "meaning": row.meaning, "embedding_model": row.embedding_model}


@router.delete("/llm/glossary/{term_id}")
def delete_glossary_term(
    term_id: str,
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    row = db.scalar(select(GlossaryTerm).where(GlossaryTerm.id == term_id, GlossaryTerm.site_id == ctx.site_id))
    if not row:
        raise HTTPException(status_code=404, detail="용어를 찾을 수 없습니다.")
    write_audit(db, site_id=ctx.site_id, actor_user_id=ctx.user.id, action="GLOSSARY_TERM_DELETED", resource_type="GLOSSARY_TERM", resource_id=row.id, before_json={"term": row.term, "meaning": row.meaning})
    db.delete(row)
    db.commit()
    return {"deleted": True}


@router.post("/llm/glossary/gaps/{gap_id}/dismiss")
def dismiss_glossary_gap(gap_id: str, ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, bool]:
    gap = db.scalar(select(GlossaryGap).where(GlossaryGap.id == gap_id, GlossaryGap.site_id == ctx.site_id))
    if not gap:
        raise HTTPException(status_code=404, detail="항목을 찾을 수 없습니다.")
    gap.status = "DISMISSED"
    write_audit(db, site_id=ctx.site_id, actor_user_id=ctx.user.id, action="GLOSSARY_GAP_DISMISSED", resource_type="GLOSSARY_GAP", resource_id=gap.id, after_json={"term": gap.term})
    db.commit()
    broker.publish(ctx.site_id, "glossary.updated", {"term": gap.term})
    return {"dismissed": True}


@router.post("/llm/config-drafts")
def llm_config_draft(
    body: LLMPromptBody,
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    adapter = get_llm_adapter()
    try:
        proposed, model_used = adapter.generate_config_draft(body.prompt)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    draft = LLMDraft(
        site_id=ctx.site_id,
        requested_by=ctx.user.id,
        draft_type="CONFIG_CHANGE",
        prompt_text=body.prompt,
        proposed_json=proposed,
        validation_result_json={"valid": True, "requires_approval": True},
    )
    db.add(draft)
    write_audit(db, site_id=ctx.site_id, actor_user_id=ctx.user.id, action="LLM_CONFIG_DRAFT_CREATED", resource_type="LLM_DRAFT", resource_id=draft.id, after_json=proposed)
    db.commit()
    return {"draft_id": draft.id, "model_used": model_used, "egress_bytes": 0, "proposed_json": proposed, "direct_save_allowed": False}


class LLMDraftSubmitBody(BaseModel):
    target_rule_id: str | None = None


@router.post("/llm/config-drafts/{draft_id}/submit-approval")
def submit_llm_draft(
    draft_id: str,
    body: LLMDraftSubmitBody | None = None,
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    draft = db.scalar(select(LLMDraft).where(LLMDraft.id == draft_id, LLMDraft.site_id == ctx.site_id))
    if not draft:
        raise HTTPException(status_code=404, detail="LLM 초안을 찾을 수 없습니다.")
    payload = dict(draft.proposed_json or {})
    if body and body.target_rule_id:
        rule = db.scalar(select(ZoneRule).where(ZoneRule.id == body.target_rule_id, ZoneRule.site_id == ctx.site_id))
        if not rule:
            raise HTTPException(status_code=404, detail="대상 구역 규칙을 찾을 수 없습니다.")
        payload["target_rule_id"] = rule.id
        payload["target_rule_version"] = rule.version
    req = create_and_submit_request(
        db,
        site_id=ctx.site_id,
        requester=ctx.user,
        doc_type="LLM_CONFIG",
        target_type="LLM_DRAFT",
        target_id=draft.id,
        title=f"[LLM 초안] {draft.prompt_text[:40]}",
        reason="로컬 LLM 설정 초안 — F-15 결재(4-eyes) 승인 요청",
        draft_payload=payload,
    )
    draft.approval_request_id = req.id
    db.commit()
    return {"approval_request_id": req.id, "status": req.status}


# ---------------------------------------------------------------------------
# Admin · Notification Policies · Settings · Audit Logs · Retention
# ---------------------------------------------------------------------------
@router.get("/users")
def list_users(ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    users = list(db.scalars(select(User).where(User.site_id == ctx.site_id).order_by(User.created_at.asc())).all())
    roles_all = list(db.scalars(select(UserRole)).all())
    rmap: dict[str, list[str]] = {}
    for r in roles_all:
        rmap.setdefault(r.user_id, []).append(r.role_code)
    return [
        {"id": u.id, "email": u.email, "name": u.name, "is_active": u.is_active, "roles": rmap.get(u.id, []), "failed_login_count": u.failed_login_count}
        for u in users
    ]


@router.get("/notification-policies")
def list_notification_policies(ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(select(NotificationPolicy).where(NotificationPolicy.site_id == ctx.site_id)).all()
    return [
        {
            "id": p.id,
            "alert_level": p.alert_level,
            "channels_json": p.channels_json,
            "remind_interval_sec": p.remind_interval_sec,
            "escalate_after_sec": p.escalate_after_sec,
            "escalation_target_role": p.escalation_target_role,
            "is_enabled": p.is_enabled,
            "version": p.version,
        }
        for p in rows
    ]


@router.get("/settings")
def get_settings_all(ctx: AuthContext = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """실제로 적용되는 값. 서버의 환경 변수로 바꾼다."""
    s = get_settings()
    return {
        "일반 증거 사진 보관": f"{s.evidence_retention_days}일",
        "보고서에 쓴 사진, 미결 건의 가린 사진 보관": f"최대 {s.pinned_evidence_retention_days}일 (사업장 방침)",
        "보고서 PDF 보관": f"승인한 날부터 {s.report_pdf_retention_days}일",
        "끝난 알림과 점검 기록 보관": f"{s.record_retention_days}일 (유해화학물질 구역 {s.hazmat_record_retention_days}일)",
        "처음 감지한 사진 보관": f"{s.first_detection_retention_hours}시간",
        "평소 사진 보관": f"{s.routine_photo_retention_min}분",
        "저장할 때 얼굴 가리기": "켜짐" if s.face_blur_enabled else "꺼짐",
        "중요 구역 알림까지의 연속 감지": f"{max(2, s.priority_confirm_count)}회",
        "중요 구역이 가려졌을 때 알림": f"{s.obscured_alert_sec // 60}분 뒤",
        "중요 구역 '사용 중' 최대 시간": f"{s.priority_in_use_max_min}분",
        "'고장 수리 중' 최대 기간": f"{s.repair_max_days}일",
        "'우선 확인'을 확인만 하고 조치가 없을 때": f"{s.ack_no_action_min}분 뒤 다시 알림",
        "상급자 재알림": f"{s.superior_repeat_min}분마다",
        "처리되지 않은 알림 목록 메일": f"매일 {s.daily_digest_hour}시, 현장 관리자" if s.daily_digest_hour >= 0 else "꺼짐",
        "'우선 확인'이 아닌 알림의 재알림": f"{s.remind_max_count}회까지",
        "판정 모델과 신뢰도": f"{s.detector_backend} {s.detector_confidence}",
    }


@router.get("/audit-logs")
def list_audit_logs(
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    actor_id: str | None = Query(default=None, description="사용자 ID. system이면 사람이 하지 않은 일"),
    ctx: AuthContext = Depends(require_roles("SITE_ADMIN", "FIELD_MANAGER", "SAFETY_OFFICER")),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """조건에 맞는 최근 100건."""
    where = [AuditLog.site_id == ctx.site_id, *kst_days(AuditLog.created_at, date_from, date_to)]
    if actor_id:
        where.append(AuditLog.actor_user_id.is_(None) if actor_id == "system" else AuditLog.actor_user_id == actor_id)
    users = {u.id: u.name for u in db.scalars(select(User).where(User.site_id == ctx.site_id)).all()}
    rows = db.scalars(select(AuditLog).where(*where).order_by(AuditLog.created_at.desc()).limit(100)).all()
    return [
        {
            "id": r.id,
            "actor_name": users.get(r.actor_user_id or "", "시스템"),
            "action": r.action,
            "resource_type": r.resource_type,
            "resource_id": r.resource_id,
            "before_json": r.before_json,
            "after_json": r.after_json,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.post("/retention/run")
def run_retention(ctx: AuthContext = Depends(require_roles("SITE_ADMIN")), db: Session = Depends(get_db)) -> dict[str, int]:
    res = run_retention_sweep(db, site_id=ctx.site_id, actor_user_id=ctx.user.id) | purge_old_records(db, ctx.site_id)
    db.commit()
    return res

