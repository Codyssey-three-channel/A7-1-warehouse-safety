"""공식 보고서 PDF 생성기 (`reportlab` 한글 TTF 지원 + zero-dep %PDF-1.4 폴백).

- `reportlab` 패키지가 설치되어 있고 한글 TTF(`PDF_FONT_PATH` 또는 시스템 Noto/Nanum/Malgun)가 존재하면
  한글 글리프가 포함된 공식 `%PDF`를 생성합니다.
- 미설치/폰트 부재 환경에서는 외부 의존성 없는 표준 `%PDF-1.4`(Courier + ASCII 요약 + JSON 다이제스트)로
  안전하게 폴백하여 승인 스냅샷 발행이 중단되지 않게 보장합니다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/services/pdf_builder.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

from app.core.config import get_settings

_CANDIDATE_KOREAN_FONTS = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansKR-Regular.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "/usr/share/fonts/truetype/unfonts-core/UnDotum.ttf",
    "/usr/share/fonts/nanum/NanumGothic.ttf",
)


def find_korean_ttf(preferred_path: str | None = None) -> Path | None:
    candidates: list[Path] = []
    if preferred_path:
        candidates.append(Path(preferred_path))
    for raw in _CANDIDATE_KOREAN_FONTS:
        candidates.append(Path(raw))
    for p in candidates:
        if p.is_file():
            return p
    return None


def _pdf_escape(text: str) -> str:
    """PDF literal string 이스케이프 (ASCII/Latin-1 안전 변환)."""
    ascii_safe = text.encode("ascii", errors="replace").decode("ascii")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_reportlab_korean_pdf(
    *,
    font_path: Path,
    report_id: str,
    title: str,
    granularity: str,
    data_type: str,
    period_start: str,
    period_end: str,
    revision_no: int,
    snapshot_sha256: str,
    approved_by: str,
    decided_at_iso: str,
    summary: dict[str, Any],
    photos: list[tuple[str, bytes]],
) -> bytes:
    """reportlab + 한글 TTF 기반 공식 보고서 렌더링 (optional dependency)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    font_name = f"SafetyCVKorean-{font_path}"  # 글꼴 파일이 바뀌면 새로 등록한다
    if font_name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(font_name, str(font_path)))

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"공식 안전선 CV 점검 보고서 {report_id}")
    c.setSubject(f"SHA256={snapshot_sha256}")
    c.setFont(font_name, 14)
    y = 800
    c.drawString(40, y, "공식 현장 안전선 CV 점검 보고서 (불변 스냅샷)")
    y -= 24
    c.setFont(font_name, 10)
    rows = [
        f"보고서 ID: {report_id}",
        f"제목: {title}",
        f"집계 단위 / 구분: {granularity} / {data_type} / 구역: {summary.get('zone_name') or '전체'}",
        f"대상 기간 (KST): {period_start} ~ {period_end}",
        f"개정판: v{revision_no}",
        f"최종 승인자: {approved_by} ({decided_at_iso} UTC)",
        f"SHA-256 해시: {snapshot_sha256}",
        "--------------------------------------------------------------------",
        f"총 점검 수: {summary.get('total_inspections', 0)}건 | 정상: {summary.get('normal_count', 0)}건",
        f"점검 불가(정상률 분모 제외): {summary.get('unavailable_count', 0)}건 | 경계 걸침(위반 제외): {summary.get('boundary_count', 0)}건",
        f"정상률(%): {summary.get('normal_rate_pct')} | 사용·수리로 미리 입력한 시간(정상률 분모 제외): {summary.get('planned_count', 0)}건",
        f"총 이벤트: {summary.get('total_events', 0)}건 | 잠정 알림: {summary.get('provisional_alerts', 0)}건 | 확정 위반: {summary.get('confirmed_violations', 0)}건",
        f"종결 건수: {summary.get('closed_events', 0)}건 | 종결률(%): {summary.get('closure_rate_pct')}",
        f"조치 뒤 재발: {summary.get('recurred_events', 0)}건" + "".join(f" | {z['zone_name'][:16]} {z['count']}건" for z in summary.get("recurred_zones", [])[:3]),
        f"미결 건수: {summary.get('open_events', 0)}건",
        *[f"  - {c['opened_at'][:10]} {c['title'][:40]} (재알림 {c.get('remind_count', 0)}회)" for c in summary.get("open_cases", [])[:10]],
        *([f"  - 그 밖에 {summary['open_events'] - 10}건"] if summary.get("open_events", 0) > 10 else []),
        f"평균 확인(분): {summary.get('avg_ack_minutes')} | 평균 종결(분): {summary.get('avg_resolve_minutes')}",
        "--------------------------------------------------------------------",
        "면책 고지: 본 자동 CV 스냅샷 점검 결과는 법정 안전 점검 및 사람의 현장 확인을 대체하지 않습니다.",
        f"보관 안내: 이 PDF는 승인한 날부터 {get_settings().report_pdf_retention_days // 365}년, 인용한 사진 파일은 사업장 방침에 따라 최대 1년 동안 서버에 보관합니다.",
    ]
    for row in rows:
        c.drawString(40, y, row)
        y -= 18
    for i, (caption, data) in enumerate(photos):
        if i % 2 == 0:  # 한 쪽에 두 장
            c.showPage()
            c.setFont(font_name, 10)
        top = 800 - 390 * (i % 2)
        c.drawString(40, top, f"사진 {i + 1}. {caption} (얼굴 가림 처리)")
        c.drawImage(ImageReader(io.BytesIO(data)), 40, top - 360, width=515, height=350, preserveAspectRatio=True, anchor="nw")
    c.showPage()
    c.save()
    return buf.getvalue()


def _build_ascii_fallback_pdf(
    *,
    report_id: str,
    title: str,
    granularity: str,
    data_type: str,
    period_start: str,
    period_end: str,
    revision_no: int,
    snapshot_sha256: str,
    approved_by: str,
    decided_at_iso: str,
    summary: dict[str, Any],
) -> bytes:
    lines = [
        "OFFICIAL SAFETY CV INSPECTION REPORT (SNAPSHOT)",
        "================================================================",
        f"Report ID       : {report_id}",
        f"Title           : {title}",
        f"Granularity     : {granularity}",
        f"Data Type       : {data_type}",
        f"Period (KST)    : {period_start} ~ {period_end}",
        f"Revision        : v{revision_no}",
        f"Approved By     : {approved_by}",
        f"Approved At UTC : {decided_at_iso}",
        f"SHA-256         : {snapshot_sha256}",
        "----------------------------------------------------------------",
        "SUMMARY METRICS",
        f"  Total Inspections                  : {summary.get('total_inspections', 0)}",
        f"  Normal Count                       : {summary.get('normal_count', 0)}",
        f"  Unavailable (excl. from normal %)  : {summary.get('unavailable_count', 0)}",
        f"  Boundary (excl. from violations)   : {summary.get('boundary_count', 0)}",
        f"  Normal Rate (%)                    : {summary.get('normal_rate_pct')}",
        f"  Total Events                       : {summary.get('total_events', 0)}",
        f"  Provisional Alerts                 : {summary.get('provisional_alerts', 0)}",
        f"  Confirmed Violations               : {summary.get('confirmed_violations', 0)}",
        f"  Closed Events                      : {summary.get('closed_events', 0)}",
        f"  Open Events                        : {summary.get('open_events', 0)}",
        f"  Recurred After Closing             : {summary.get('recurred_events', 0)}",
        f"  Closure Rate (%)                   : {summary.get('closure_rate_pct')}",
        f"  Avg Ack Minutes                    : {summary.get('avg_ack_minutes')}",
        f"  Avg Resolve Minutes                : {summary.get('avg_resolve_minutes')}",
        "----------------------------------------------------------------",
        "DISCLAIMER:",
        "  Automated CV snapshot inspections DO NOT replace legally",
        "  required safety inspections or human on-site verification.",
        "  Cited evidence assets are pinned (kept up to 1 year).",
        "----------------------------------------------------------------",
        "JSON DIGEST (ASCII-escaped):",
    ]
    digest_json = json.dumps(
        {
            "report_id": report_id,
            "data_type": data_type,
            "period_start": period_start,
            "period_end": period_end,
            "snapshot_sha256": snapshot_sha256,
            "total_inspections": summary.get("total_inspections", 0),
            "normal_rate_pct": summary.get("normal_rate_pct"),
            "confirmed_violations": summary.get("confirmed_violations", 0),
            "provisional_alerts": summary.get("provisional_alerts", 0),
        },
        ensure_ascii=True,
        sort_keys=True,
    )
    for i in range(0, len(digest_json), 78):
        lines.append("  " + digest_json[i : i + 78])

    stream_ops = ["BT", "/F1 9 Tf", "40 755 Td", "13 TL"]
    for idx, line in enumerate(lines):
        escaped = _pdf_escape(line)
        stream_ops.append(f"({escaped}) Tj" if idx == 0 else f"T* ({escaped}) Tj")
    stream_ops.append("ET")
    content_bytes = "\n".join(stream_ops).encode("latin-1")

    info_title = _pdf_escape(f"Official Safety CV Report {report_id}")
    info_subject = _pdf_escape(f"SHA256={snapshot_sha256}")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
        f"<< /Length {len(content_bytes)} >>\nstream\n".encode("latin-1") + content_bytes + b"\nendstream",
        f"<< /Title ({info_title}) /Subject ({info_subject}) /Producer (SafetyCV-PDF/1.4) >>".encode("latin-1"),
    ]

    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for obj_num, body in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{obj_num} 0 obj\n".encode("latin-1"))
        buf.extend(body)
        buf.extend(b"\nendobj\n")

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info 6 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1"))
    return bytes(buf)


def build_official_report_pdf(
    *,
    report_id: str,
    title: str,
    granularity: str,
    data_type: str,
    period_start: str,
    period_end: str,
    revision_no: int,
    snapshot_sha256: str,
    approved_by: str,
    decided_at_iso: str,
    summary: dict[str, Any],
    photos: list[tuple[str, bytes]] = (),
    font_path: str | None = None,
) -> bytes:
    """공식 보고서 PDF 바이트 생성 (reportlab+한글 TTF 우선, 미설치 시 %PDF-1.4 폴백)."""
    preferred = font_path or get_settings().pdf_font_path or None
    ttf = find_korean_ttf(preferred)
    if ttf is not None:
        try:
            import reportlab  # noqa: F401

            return _build_reportlab_korean_pdf(
                font_path=ttf,
                report_id=report_id,
                title=title,
                granularity=granularity,
                data_type=data_type,
                period_start=period_start,
                period_end=period_end,
                revision_no=revision_no,
                snapshot_sha256=snapshot_sha256,
                approved_by=approved_by,
                decided_at_iso=decided_at_iso,
                summary=summary,
                photos=photos,
            )
        except Exception:
            if photos:  # 폴백 PDF에는 사진이 들어가지 않는다. 빠진 채로 확정하지 않는다
                raise
    if photos:
        raise RuntimeError("한글 글꼴이 없어 사진을 넣은 PDF를 만들 수 없습니다.")
    return _build_ascii_fallback_pdf(
        report_id=report_id,
        title=title,
        granularity=granularity,
        data_type=data_type,
        period_start=period_start,
        period_end=period_end,
        revision_no=revision_no,
        snapshot_sha256=snapshot_sha256,
        approved_by=approved_by,
        decided_at_iso=decided_at_iso,
        summary=summary,
    )
