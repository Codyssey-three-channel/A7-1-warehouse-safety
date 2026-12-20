"""증거 사진을 파일로 쓰고 기록한다. ref: D-12의 결정 8·9번

- 사건이 열릴 때, 알릴 때, 닫힐 때의 사진만 남긴다. 화면 전체와 구역 조각 가운데 무엇을 남길지는 설정값이다.
- 저장하기 직전에 사람을 가린다(`PersonMasker`). 사람 탐지 부품이 아직 없어 기본 구현은 아무것도 가리지 않는다.
  그동안에는 사람이 찍히지 않은 자료만 넣는다.
- 보관 기간이 지난 파일을 지운다. 저장소가 돌려준 경로이면서 증거 사진 폴더 안에 있는 파일만 지운다.
- 기록에 적는 경로는 자료 폴더를 기준으로 한 상대 경로다. 자료 폴더를 옮겨도 그대로 읽힌다.
- Windows의 cv2.imread/imwrite는 한글 경로에서 실패하므로 바이트로 읽고 쓴다.

파일 이름에 범위와 조각의 자리를 적는다(기록에는 종류와 경로만 남기 때문이다)::

    evidence/20261221/093000_z-1a2b-3_opened_full.jpg
    evidence/20261221/093000_z-1a2b-3_opened_crop-120-80-420-330.jpg   (x0-y0-x1-y1, 원래 사진의 화소)
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol, Sequence, runtime_checkable

import cv2
import numpy as np

from zonecheck.core.types import Event, Point, Zone
from zonecheck.service.settings import SCOPE_BOTH, SCOPE_CROP, SCOPE_FULL, ServiceSettings
from zonecheck.service.store import EVIDENCE_CLOSED, EVIDENCE_NOTIFIED, EVIDENCE_OPENED, Store

log = logging.getLogger(__name__)

# 닫혔다가 이어 붙은 사건이 다시 열릴 때. 저장소의 세 종류에 더한 것이다. ref: D-10의 결정 3번
EVIDENCE_REOPENED = "reopened"

EVIDENCE_KIND_LABELS = {
    EVIDENCE_OPENED: "열릴 때",
    EVIDENCE_REOPENED: "다시 열릴 때",
    EVIDENCE_NOTIFIED: "알릴 때",
    EVIDENCE_CLOSED: "닫힐 때",
}
SCOPE_LABELS = {SCOPE_FULL: "화면 전체", SCOPE_CROP: "구역 조각"}


# ---------------------------------------------------------------- 사람 가리기


@runtime_checkable
class PersonMasker(Protocol):
    """사진을 받아 사람을 가린 사진을 돌려준다. 받은 배열은 고치지 않는다. ref: D-12의 결정 9번"""

    name: str

    def mask(self, image: np.ndarray) -> np.ndarray: ...


class NoMasker:
    """아무것도 가리지 않는다. 사람 탐지 부품이 들어오기 전의 자리 채움이다."""

    name = "none"

    def mask(self, image: np.ndarray) -> np.ndarray:
        return image


# ---------------------------------------------------------------- 사진 읽기·쓰기


def encode_image(image: np.ndarray, suffix: str = ".jpg", quality: int = 90) -> bytes:
    params = [cv2.IMWRITE_JPEG_QUALITY, int(quality)] if suffix.lower() in (".jpg", ".jpeg") else []
    ok, buf = cv2.imencode(suffix, image, params)
    if not ok:
        raise ValueError(f"사진을 {suffix}로 바꾸지 못했습니다.")
    return buf.tobytes()


def write_image(path: Path, image: np.ndarray, quality: int = 90) -> None:
    """사진을 쓴다. 임시 파일에 쓴 뒤 이름을 바꿔, 읽는 쪽이 반쯤 쓴 파일을 보지 않게 한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = encode_image(image, path.suffix or ".jpg", quality)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    try:
        os.replace(tmp, path)
    except OSError:
        # Windows에서는 누가 읽고 있는 파일을 바꿔치지 못한다. 그 자리에 바로 쓴다.
        try:
            path.write_bytes(data)
        finally:
            tmp.unlink(missing_ok=True)


def read_image(path: Path) -> np.ndarray | None:
    """사진을 BGR 배열로 읽는다. 없거나 읽지 못하면 None."""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        return None
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def decode_image(data: bytes) -> np.ndarray | None:
    """사진 바이트를 BGR 배열로 푼다. 사진이 아니면 None."""
    if not data:
        return None
    return cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)


def crop_box(polygon: Sequence[Point], shape: tuple, margin: float, min_margin_px: int = 16) -> tuple[int, int, int, int] | None:
    """다각형을 감싼 상자에 여유(상자 크기의 margin 배, 적어도 min_margin_px)를 둔 (x0, y0, x1, y1).

    끝은 포함하지 않는다. 사진 밖이면 None.
    """
    h, w = shape[:2]
    pts = np.asarray(polygon, float)
    x0, y0 = pts.min(axis=0)
    x1, y1 = pts.max(axis=0)
    pad_x = max(min_margin_px, (x1 - x0) * margin)
    pad_y = max(min_margin_px, (y1 - y0) * margin)
    left, top = max(0, int(np.floor(x0 - pad_x))), max(0, int(np.floor(y0 - pad_y)))
    right, bottom = min(w, int(np.ceil(x1 + pad_x)) + 1), min(h, int(np.ceil(y1 + pad_y)) + 1)
    if right - left < 2 or bottom - top < 2:
        return None
    return left, top, right, bottom


_SAFE = re.compile(r"[^0-9A-Za-z_-]+")
_CROP = re.compile(r"_crop-(\d+)-(\d+)-(\d+)-(\d+)(?:_\d+)?$")
_FULL = re.compile(r"_full(?:_\d+)?$")


def describe_path(path: str) -> tuple[str | None, list[int] | None]:
    """증거 사진의 경로에서 (범위, 조각의 상자)를 읽는다. 모르는 이름이면 (None, None)."""
    stem = Path(path).stem
    m = _CROP.search(stem)
    if m:
        return SCOPE_CROP, [int(v) for v in m.groups()]
    if _FULL.search(stem):
        return SCOPE_FULL, None
    return None, None


# ---------------------------------------------------------------- 쓰기와 지우기


@dataclass
class PurgeResult:
    removed: list[str] = field(default_factory=list)  # 지운 파일
    missing: list[str] = field(default_factory=list)  # 기록은 있었지만 파일이 없던 것
    refused: list[str] = field(default_factory=list)  # 증거 사진 폴더 밖이라 손대지 않은 것


class EvidenceWriter:
    """증거 사진과 최근 사진을 자료 폴더에 쓴다."""

    def __init__(self, settings: ServiceSettings, store: Store, masker: PersonMasker | None = None) -> None:
        self.settings = settings
        self.store = store
        self.masker: PersonMasker = masker or NoMasker()

    # ---- 경로 ----

    def resolve(self, path: str) -> Path | None:
        """기록의 경로를 실제 경로로 바꾼다. 증거 사진 폴더 밖을 가리키면 None."""
        root = self.settings.evidence_dir.resolve()
        p = Path(path)
        full = (p if p.is_absolute() else self.settings.data_dir / p).resolve()
        return full if full.is_relative_to(root) and full != root else None

    def _new_path(self, event: Event, kind: str, captured_at: datetime, tail: str) -> Path:
        day = self.settings.evidence_dir / captured_at.strftime("%Y%m%d")
        stem = f"{captured_at.strftime('%H%M%S')}_{_SAFE.sub('-', event.id)}_{_SAFE.sub('-', kind)}_{tail}"
        path, n = day / f"{stem}.jpg", 1
        while path.exists():  # 같은 사진이 한 사건의 같은 종류로 두 번 남을 때(다시 알림)
            n += 1
            path = day / f"{stem}_{n}.jpg"
        return path

    def _record(self, event: Event, kind: str, path: Path, image: np.ndarray, captured_at: datetime) -> int:
        write_image(path, image, self.settings.evidence_jpeg_quality)
        relative = path.resolve().relative_to(self.settings.data_dir.resolve()).as_posix()
        return self.store.add_evidence(event.id, kind, relative, captured_at)

    # ---- 쓰기 ----

    def save(self, event: Event, zone: Zone | None, kind: str, image: np.ndarray, captured_at: datetime) -> list[int]:
        """사건의 증거 사진을 설정한 범위대로 쓰고 기록의 id들을 돌려준다. 구역을 모르면 화면 전체만 남긴다."""
        scope = self.settings.evidence_scope
        masked = self.masker.mask(image)  # 저장하기 직전에 가린다. 판정은 가리기 전의 사진을 쓴다
        ids: list[int] = []
        box = None
        if zone is not None:
            s = self.settings
            box = crop_box(zone.polygon, masked.shape, s.evidence_crop_margin, s.evidence_crop_min_margin_px)
        if scope in (SCOPE_FULL, SCOPE_BOTH) or box is None:
            ids.append(self._record(event, kind, self._new_path(event, kind, captured_at, "full"), masked, captured_at))
        if scope in (SCOPE_CROP, SCOPE_BOTH) and box is not None:
            x0, y0, x1, y1 = box
            tail = f"crop-{x0}-{y0}-{x1}-{y1}"
            piece = masked[y0:y1, x0:x1]
            ids.append(self._record(event, kind, self._new_path(event, kind, captured_at, tail), piece, captured_at))
        return ids

    def write_latest(self, image: np.ndarray) -> None:
        """가장 최근에 처리한 사진을 한 장만 덮어쓴다. 화면이 구역을 그리고 기준을 잡는 데 쓴다."""
        write_image(self.settings.latest_path, self.masker.mask(image), self.settings.evidence_jpeg_quality)

    # ---- 지우기 ----

    def purge(self, now: datetime) -> PurgeResult:
        """보관 기간이 지난 증거 사진의 기록과 파일을 지운다. 보관 기간이 0 이하면 아무것도 하지 않는다."""
        result = PurgeResult()
        days = self.settings.evidence_retention_days
        if days <= 0:
            return result
        folders: set[Path] = set()
        for raw in self.store.purge_evidence(now - timedelta(days=days)):
            path = self.resolve(raw)
            if path is None:
                result.refused.append(raw)
                log.warning("증거 사진 폴더 밖의 경로라 지우지 않음: %s", raw)
                continue
            try:
                path.unlink()
                result.removed.append(raw)
                folders.add(path.parent)
            except FileNotFoundError:
                result.missing.append(raw)
            except OSError as error:
                result.refused.append(raw)
                log.warning("증거 사진을 지우지 못함: %s (%s)", raw, error)
        root = self.settings.evidence_dir.resolve()
        for folder in folders:
            if folder != root:
                try:
                    folder.rmdir()  # 비어 있을 때만 지워진다
                except OSError:
                    pass
        return result
