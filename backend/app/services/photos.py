"""사람이 올린 사진을 저장하기 전에 확인하고 정리한다 (조치 사진, 학습 사진)."""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.

from __future__ import annotations

import io

from fastapi import HTTPException, UploadFile
from PIL import Image, ImageOps

from app.core.config import get_settings
from app.services.adapters import get_detector_adapter, known_classes
from app.services.faces import PERSON_SCORE, FaceModelMissing, find_faces

FORMATS = {"JPEG": ("jpg", "image/jpeg", {"quality": 95}), "PNG": ("png", "image/png", {}), "WEBP": ("webp", "image/webp", {"quality": 95})}
MAX_PIXELS = 50_000_000  # 압축을 풀 때 메모리를 다 쓰는 파일을 막는다


def read_photo(file: UploadFile) -> tuple[bytes, str, str]:
    """(내용, 확장자, MIME). 다시 저장해 찍은 위치 같은 촬영 정보를 지우고 방향을 바로잡는다."""
    limit = get_settings().max_image_upload_mb
    raw = file.file.read(limit * 1024 * 1024 + 1)
    if len(raw) > limit * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"사진 한 장은 {limit}MB까지 올릴 수 있습니다.")
    try:
        img = Image.open(io.BytesIO(raw), formats=list(FORMATS))
        if img.width * img.height > MAX_PIXELS:
            raise HTTPException(status_code=413, detail="사진이 너무 큽니다. 5천만 화소까지 올릴 수 있습니다.")
        ext, mime, options = FORMATS[img.format or ""]
        clean = ImageOps.exif_transpose(img).convert("RGB")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=422, detail="JPG, PNG, WEBP 사진만 올릴 수 있습니다.") from exc
    out = io.BytesIO()
    clean.info.clear()
    clean.save(out, format=ext.replace("jpg", "jpeg"), **options)
    return out.getvalue(), ext, mime


def person_problem(data: bytes) -> str | None:
    """오래 남는 사진에는 사람이 없어야 한다. 쓸 수 없으면 이유를 돌려준다."""
    detector = get_detector_adapter()
    known = known_classes(detector)
    if known is not None and "person" not in known:
        return "지금 모델은 사람을 찾지 못해 이 사진에 사람이 있는지 확인할 수 없습니다."
    if any(str(d["class_name"]).lower() == "person" for d in detector.detect(data, 0.10)):
        return "사진에 사람이 있습니다."
    try:
        return "사진에 사람이 있습니다." if find_faces(data, PERSON_SCORE) else None
    except FaceModelMissing as exc:
        return str(exc)
