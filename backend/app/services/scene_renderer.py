"""점검 사진에 구역과 찾은 물건을 표시한다 (Pillow)."""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/services/scene_renderer.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.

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
