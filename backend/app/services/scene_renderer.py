"""데모용 창고/연구소 합성 카메라 이미지 및 오버레이 렌더러 (Pillow 기반).

주의: 외부 저작권 참고 이미지(`image-search/`)를 일절 사용하지 않고
100% 자체 생성한 1280×720 3정5S/안전선 기준 이미지를 반환합니다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/services/scene_renderer.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 git blame으로 본다.

from __future__ import annotations

import io
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from app.services.pdf_builder import find_korean_ttf


def _font(size: int = 16) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for candidate in (
        str(find_korean_ttf() or ""),  # 구역 이름이 한글이다
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size=size)
        except Exception:
            continue
    return ImageFont.load_default()


def render_warehouse_scene(
    cam_label: str,
    scene: str = "normal",
    width: int = 1280,
    height: int = 720,
) -> bytes:
    """연구소 겸 소형 창고(Q40) 기준 1280x720 PNG 장면 생성."""
    img = Image.new("RGB", (width, height), (42, 48, 56))
    draw = ImageDraw.Draw(img)

    # 배경 벽면 & 천장 조명
    draw.rectangle([0, 0, width, 250], fill=(72, 80, 92))
    for lx in (240, 640, 1040):
        draw.rectangle([lx - 75, 22, lx + 75, 36], fill=(235, 242, 252))
    # 바닥 콘크리트 (원근 타일 격자)
    draw.rectangle([0, 250, width, height], fill=(116, 122, 128))
    for y in range(280, height, 65):
        draw.line([(0, y), (width, y)], fill=(104, 110, 116), width=2)
    for x in range(-120, width + 240, 180):
        draw.line([(width // 2 + (x - width // 2) // 2, 250), (x, height)], fill=(104, 110, 116), width=2)

    # 랙 / 선반 배경
    for sx in (60, 960):
        draw.rectangle([sx, 110, sx + 260, 270], fill=(56, 74, 96), outline=(36, 46, 62), width=3)
        for sy in (160, 215):
            draw.line([(sx, sy), (sx + 260, sy)], fill=(230, 165, 45), width=4)
        # 선반 위 박스들
        for bx in (sx + 20, sx + 100, sx + 180):
            draw.rectangle([bx, 126, bx + 58, 158], fill=(185, 145, 98), outline=(120, 90, 52), width=2)
            draw.rectangle([bx + 6, 178, bx + 54, 212], fill=(170, 132, 88), outline=(110, 82, 48), width=2)

    if "CAM-01" in cam_label:
        # 비상구 문 (녹색 유도등)
        draw.rectangle([500, 68, 700, 250], fill=(48, 128, 92), outline=(22, 74, 52), width=4)
        draw.rectangle([545, 32, 655, 62], fill=(24, 168, 96), outline=(240, 255, 244), width=2)
        draw.text((572, 38), "EXIT", fill=(255, 255, 255), font=_font(18))

        # 황색 안전선 — 비상구 통로 KEEP_OUT (중앙)
        draw.polygon([(400, 260), (800, 260), (860, 610), (340, 610)], fill=(96, 118, 108), outline=(245, 200, 48), width=6)
        draw.line([(420, 290), (780, 290)], fill=(245, 200, 48), width=4)
        for stripe_y in range(320, 590, 52):
            draw.line([(390, stripe_y), (810, stripe_y + 20)], fill=(225, 185, 45), width=2)
        draw.text((525, 275), "KEEP OUT - EXIT", fill=(255, 232, 128), font=_font(18))

        # 황색 구획선 — 자재 정위치 KEEP_IN (우측)
        draw.polygon([(870, 320), (1210, 320), (1235, 615), (890, 615)], fill=(108, 114, 122), outline=(248, 206, 54), width=6)
        draw.text((945, 336), "5S ZONE A", fill=(255, 232, 128), font=_font(17))

        # 기본 정위치 박스 & 대차 (박스는 비상구 안전 거리 50cm 밖)
        draw.rectangle([985, 420, 1075, 540], fill=(192, 148, 94), outline=(126, 92, 50), width=3)
        draw.rectangle([1085, 445, 1190, 548], fill=(166, 124, 78), outline=(112, 82, 46), width=3)

        if scene == "exit_blocked":
            draw.rectangle([500, 360, 670, 515], fill=(204, 152, 92), outline=(220, 64, 52), width=4)
            draw.line([(500, 415), (670, 415)], fill=(140, 96, 48), width=3)
        elif scene == "person_in_zone":
            # 작업자 실루엣 (안전조끼)
            draw.ellipse([570, 305, 622, 357], fill=(245, 206, 62), outline=(40, 40, 40), width=2)
            draw.rectangle([558, 360, 634, 468], fill=(242, 128, 34), outline=(40, 40, 40), width=2)
            draw.rectangle([568, 468, 596, 545], fill=(42, 54, 78))
            draw.rectangle([600, 468, 628, 545], fill=(42, 54, 78))
        elif scene == "boundary":
            # 우측 외곽선 1/3 걸침 (비상구 KEEP_OUT 안전마진 비침범)
            draw.rectangle([1150, 430, 1270, 545], fill=(198, 150, 92), outline=(245, 188, 42), width=4)
        elif scene == "ambiguous":
            draw.rectangle([550, 410, 598, 456], fill=(150, 125, 96), outline=(180, 160, 110), width=2)

    else:
        # CAM-02: 말통존(3개 기준) & 소화기존(2개 기준)
        draw.polygon([(120, 320), (620, 320), (650, 600), (100, 600)], fill=(104, 112, 122), outline=(248, 206, 54), width=6)
        draw.text((220, 336), "JERRYCAN ZONE (QTY:3)", fill=(255, 232, 128), font=_font(18))

        draw.polygon([(740, 320), (1180, 320), (1200, 600), (720, 600)], fill=(116, 102, 102), outline=(238, 86, 72), width=6)
        draw.text((815, 336), "FIRE EXTINGUISHER (QTY:2)", fill=(255, 198, 190), font=_font(17))

        qty_j = 3
        qty_f = 2
        if scene == "qty_2":
            qty_j = 2
        elif scene == "qty_0":
            qty_j = 0
        elif scene == "ext_missing":
            qty_f = 0

        for i in range(qty_j):
            jx = 175 + i * 145
            draw.rectangle([jx, 410, jx + 92, 545], fill=(38, 118, 208), outline=(22, 68, 130), width=3)
            draw.rectangle([jx + 22, 392, jx + 56, 412], fill=(235, 238, 244))
            draw.text((jx + 28, 462), f"J{i+1}", fill=(255, 255, 255), font=_font(20))

        for i in range(qty_f):
            fx = 835 + i * 175
            draw.rectangle([fx, 398, fx + 72, 545], fill=(214, 48, 48), outline=(128, 24, 24), width=3)
            draw.rectangle([fx + 20, 376, fx + 52, 398], fill=(36, 36, 36))
            draw.rectangle([fx + 14, 444, fx + 58, 476], fill=(248, 248, 248))
            draw.text((fx + 22, 450), f"F{i+1}", fill=(180, 30, 30), font=_font(16))

    # 카메라 OSD 바
    draw.rectangle([0, 0, width, 34], fill=(15, 23, 42))
    draw.text((16, 8), f"{cam_label}  |  SCENE: {scene.upper()}  |  SYNTHETIC DEMO FEED", fill=(226, 232, 240), font=_font(15))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def render_overlay(
    base_png: bytes,
    zones: list[dict[str, Any]],
    detections: list[dict[str, Any]],
    badge_text: str = "",
) -> bytes:
    img = Image.open(io.BytesIO(base_png)).convert("RGBA")
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    for z in zones:
        pts = [(float(p[0]), float(p[1])) for p in z.get("polygon_json", [])]
        if len(pts) < 3:
            continue
        is_prio = z.get("is_priority_safety", False)
        outline = (239, 68, 68, 230) if is_prio else (250, 204, 21, 220)
        fill = (239, 68, 68, 36) if is_prio else (250, 204, 21, 30)
        draw.polygon(pts, fill=fill, outline=outline)
        for i in range(len(pts)):
            draw.line([pts[i], pts[(i + 1) % len(pts)]], fill=outline, width=4)
        draw.text((pts[0][0] + 6, pts[0][1] + 6), z.get("name", ""), fill=(255, 255, 255, 240), font=_font(16))

    for d in detections:
        x1, y1, x2, y2 = map(float, d["bbox_xyxy"])
        conf = float(d.get("confidence", 0.0))
        color = (239, 68, 68, 255) if conf >= 0.6 else (245, 158, 11, 255)
        draw.rectangle([x1, y1, x2, y2], outline=color, width=4)
        label = f"{d.get('class_name')} {conf:.2f}"
        draw.rectangle([x1, max(0, y1 - 24), x1 + len(label) * 9 + 12, y1], fill=color)
        draw.text((x1 + 6, max(0, y1 - 20)), label, fill=(255, 255, 255, 255), font=_font(14))
        fp = d.get("footpoint_px")
        if fp:
            fx, fy = float(fp[0]), float(fp[1])
            draw.ellipse([fx - 7, fy - 7, fx + 7, fy + 7], fill=(14, 165, 233, 255), outline=(255, 255, 255, 255), width=2)

    if badge_text:
        draw.rectangle([16, img.height - 52, 420, img.height - 14], fill=(15, 23, 42, 220))
        draw.text((28, img.height - 42), badge_text, fill=(254, 240, 138, 255), font=_font(17))

    out = Image.alpha_composite(img, overlay).convert("RGB")
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    return buf.getvalue()
