"""사진 가져오기. 촬영 시각이 붙은 사진(Frame)을 점검 루프에 넘긴다.

구현 셋을 같은 자리(FrameSource)에 둔다. ref: D-12의 결정 5·6번
- Replayer: 촬영 시각이 붙은 사진 묶음을 시계에 맞춰 흘려 넣는다.
- FolderWatcher: 새 사진이 떨어지는 폴더를 지켜본다. 원본은 지우지도 옮기지도 않는다.
- VideoSampler: 영상 파일에서 정한 간격으로 프레임을 뽑는다.

시각은 시간대 없는 현장 시각이다(clock.py). 깨진 사진은 건너뛰고 skipped에 남긴다.
Windows의 cv2.imread는 한글 경로를 읽지 못하므로 np.fromfile + cv2.imdecode로 읽는다.
"""
from __future__ import annotations

import csv
import hashlib
import logging
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol, runtime_checkable

import cv2
import numpy as np

from zonecheck.service.clock import to_local_naive

log = logging.getLogger(__name__)

IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"})
TIMETABLE_NAME = "timetable.csv"


@dataclass(frozen=True, eq=False)
class Frame:
    """촬영 시각이 붙은 사진 한 장."""

    captured_at: datetime  # 촬영 시각(현장 시각, 시간대 없음)
    image: np.ndarray  # BGR uint8, (높이, 너비, 3)
    name: str  # 출처: 파일 이름, 영상은 '파일이름#f프레임번호'
    digest: str  # 파일 내용의 sha256(16진). 영상은 프레임 화소의 sha256


@dataclass(frozen=True)
class Skipped:
    """건너뛴 파일과 이유."""

    name: str
    reason: str


@runtime_checkable
class FrameSource(Protocol):
    """사진을 내주는 약속.

    poll(now)는 촬영 시각이 now 이하이고 아직 내주지 않은 사진을 촬영 시각 순으로 돌려준다.
    """

    @property
    def exhausted(self) -> bool: ...

    skipped: list[Skipped]

    def poll(self, now: datetime) -> list[Frame]: ...


# ---------------------------------------------------------------- 시각 읽기

_STAMP = re.compile(
    r"(?<!\d)(?P<y>20\d{2})(?P<ds>-?)(?P<mo>\d{2})(?P=ds)(?P<d>\d{2})"
    r"[T_ -]?"
    r"(?P<h>\d{2})(?P<ts>[-:.]?)(?P<mi>\d{2})(?P=ts)(?P<s>\d{2})"
    r"(?:[.,](?P<frac>\d{1,6})|(?P<ms>\d{3}))?"
    r"(?!\d)"
)


def parse_stamp(name: str) -> datetime | None:
    """파일 이름에서 촬영 시각을 읽는다. 없으면 None.

    받는 꼴: 20261220_093000, 20261220-093000, 20261220093000, 2026-12-20T09-30-00,
    2026-12-20_09-30-00, 2026-12-20 09.30.00. 뒤에 .123 같은 소수 초나 붙여 쓴 밀리초 3자리도 받는다.
    """
    stem = Path(name).stem if Path(name).suffix.lower() in IMAGE_SUFFIXES else name
    for m in _STAMP.finditer(stem):
        frac = m["frac"] or m["ms"] or ""
        micro = int(frac.ljust(6, "0")) if frac else 0
        try:
            return datetime(
                int(m["y"]), int(m["mo"]), int(m["d"]),
                int(m["h"]), int(m["mi"]), int(m["s"]), micro,
            )
        except ValueError:
            continue  # 13월 같은 숫자 줄은 시각이 아니다
    return None


def parse_iso(text: str) -> datetime:
    """시간표의 ISO 시각을 읽는다. 시간대가 붙어 있으면 현장 시각으로 바꾼다."""
    value = text.strip()
    if value.endswith(("Z", "z")):
        value = value[:-1] + "+00:00"
    return to_local_naive(datetime.fromisoformat(value))


def read_timetable(path: Path) -> tuple[dict[str, datetime], list[Skipped]]:
    """시간표 CSV(열: file, captured_at)를 읽는다. 읽지 못한 줄은 두 번째 값으로 돌려준다.

    머리줄이 없거나 열 이름이 다르면 설정 잘못으로 보고 ValueError를 낸다.
    같은 파일이 두 번 나오면 뒤의 줄을 쓴다.
    """
    times: dict[str, datetime] = {}
    bad: list[Skipped] = []
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = {(c or "").strip() for c in (reader.fieldnames or [])}
        if not {"file", "captured_at"} <= fields:
            raise ValueError(f"시간표의 머리줄은 'file,captured_at'이어야 합니다: {path.name}")
        for row in reader:
            row = {(k or "").strip(): (v or "") for k, v in row.items()}
            file = Path(row["file"].strip()).name
            if not file:
                continue
            try:
                times[file] = parse_iso(row["captured_at"])
            except ValueError:
                bad.append(Skipped(file, f"시간표의 시각을 읽지 못함: {row['captured_at']!r}"))
    return times, bad


# ---------------------------------------------------------------- 사진 읽기

def _jpeg_complete(b: bytes) -> bool:
    """JPEG의 머리 조각들을 건너 첫 SOS 뒤에 끝 표시(FFD9)가 있는지 본다.

    EXIF 미리보기 안의 FFD9에 속지 않고, 끝 표시 뒤에 붙은 휴대폰의 덧붙임 자료는 허용한다.
    꼴을 모르면 True를 돌려 판단을 imdecode에 맡긴다.
    """
    if b[:2] != b"\xff\xd8":
        return True
    i, n = 2, len(b)
    while i + 4 <= n:
        if b[i] != 0xFF:
            return True
        marker = b[i + 1]
        if marker == 0xFF:  # 채움 바이트
            i += 1
            continue
        if marker == 0x01 or 0xD0 <= marker <= 0xD8:  # 길이가 없는 표시
            i += 2
            continue
        if marker == 0xD9:
            return True
        length = int.from_bytes(b[i + 2 : i + 4], "big")
        if marker == 0xDA:  # SOS: 여기부터 압축 자료
            return b.find(b"\xff\xd9", i + 2 + length) != -1
        i += 2 + length
    return False  # 머리 조각 도중에 끝났다


def _looks_truncated(data: np.ndarray, suffix: str) -> bool:
    """끝 표시가 없는 JPEG·PNG인가. 잘린 JPEG는 imdecode가 회색으로 채워 그냥 돌려준다."""
    if suffix in (".jpg", ".jpeg"):
        return not _jpeg_complete(data.tobytes())
    if suffix == ".png":
        return b"IEND" not in data[-1024:].tobytes()
    return False


def load_image(path: Path) -> tuple[np.ndarray | None, str, str]:
    """사진 파일을 읽어 (BGR 배열 또는 None, sha256, 실패 이유)를 돌려준다. 파일 열기 실패는 OSError로 올린다."""
    data = np.fromfile(str(path), dtype=np.uint8)
    digest = hashlib.sha256(data).hexdigest()
    if data.size == 0:
        return None, digest, "빈 파일"
    if _looks_truncated(data, path.suffix.lower()):
        return None, digest, "잘린 파일(끝 표시 없음)"
    image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if image is None or image.size == 0:
        return None, digest, "사진으로 읽을 수 없음"
    return image, digest, ""


def _is_image_file(path: Path) -> bool:
    return (
        path.suffix.lower() in IMAGE_SUFFIXES
        and not path.name.startswith((".", "~"))
        and path.is_file()
    )


# ---------------------------------------------------------------- 재생기

@dataclass(frozen=True)
class _Entry:
    captured_at: datetime
    path: Path


class Replayer:
    """촬영 시각이 붙은 사진 묶음 폴더를 시계에 맞춰 내준다.

    촬영 시각은 파일 이름에서 읽고, 없으면 시간표(기본: 폴더 안의 timetable.csv)에서 읽는다.
    둘 다 없는 파일은 skipped에 남기고 건너뛴다. 사진은 poll에서 내줄 때 읽는다.
    """

    def __init__(self, folder: str | Path, timetable: str | Path | None = None):
        self.folder = Path(folder)
        if not self.folder.is_dir():
            raise ValueError(f"사진 묶음 폴더가 없습니다: {self.folder}")
        self.skipped: list[Skipped] = []

        table_path = Path(timetable) if timetable is not None else self.folder / TIMETABLE_NAME
        table: dict[str, datetime] = {}
        if table_path.is_file():
            table, bad = read_timetable(table_path)
            self.skipped.extend(bad)
        elif timetable is not None:
            raise ValueError(f"시간표 파일이 없습니다: {table_path}")

        entries: list[_Entry] = []
        present: set[str] = set()
        for path in sorted(self.folder.iterdir()):
            if not _is_image_file(path):
                continue
            present.add(path.name)
            at = parse_stamp(path.name) or table.get(path.name)
            if at is None:
                if not any(s.name == path.name for s in self.skipped):
                    self.skipped.append(Skipped(path.name, "촬영 시각 없음(이름에도 시간표에도 없음)"))
                continue
            entries.append(_Entry(at, path))
        for name in sorted(set(table) - present):
            self.skipped.append(Skipped(name, "시간표에 있지만 파일이 없음"))
        for s in self.skipped:
            log.warning("재생기에서 건너뜀: %s (%s)", s.name, s.reason)

        if not entries:
            raise ValueError(f"촬영 시각을 아는 사진이 없습니다: {self.folder}")
        entries.sort(key=lambda e: (e.captured_at, e.path.name))
        self._entries = entries
        self._next = 0

    def __len__(self) -> int:
        """촬영 시각을 아는 사진의 수."""
        return len(self._entries)

    @property
    def first_at(self) -> datetime:
        """묶음의 첫 촬영 시각. 가상 시계의 시작 시각으로 쓴다."""
        return self._entries[0].captured_at

    @property
    def last_at(self) -> datetime:
        return self._entries[-1].captured_at

    @property
    def next_at(self) -> datetime | None:
        """다음에 내줄 사진의 촬영 시각. 다 내줬으면 None."""
        return None if self.exhausted else self._entries[self._next].captured_at

    @property
    def remaining(self) -> int:
        return len(self._entries) - self._next

    @property
    def exhausted(self) -> bool:
        return self._next >= len(self._entries)

    def poll(self, now: datetime) -> list[Frame]:
        now = to_local_naive(now)
        out: list[Frame] = []
        while self._next < len(self._entries) and self._entries[self._next].captured_at <= now:
            entry = self._entries[self._next]
            self._next += 1
            frame = self._read(entry)
            if frame is not None:
                out.append(frame)
        return out

    def _read(self, entry: _Entry) -> Frame | None:
        name = entry.path.name
        try:
            image, digest, reason = load_image(entry.path)
        except OSError as e:
            image, digest, reason = None, "", f"파일을 열 수 없음: {e.__class__.__name__}"
        if image is None:
            self.skipped.append(Skipped(name, reason))
            log.warning("재생기에서 건너뜀: %s (%s)", name, reason)
            return None
        return Frame(entry.captured_at, image, name, digest)


# ---------------------------------------------------------------- 폴더 지켜보기

_Sig = tuple[int, int]  # (크기, 수정 시각 ns)


class FolderWatcher:
    """새 사진이 떨어지는 폴더를 poll마다 훑어 새 파일을 내준다.

    - 크기와 수정 시각이 두 번 연속 같은 파일만 읽는다(쓰는 중인 파일을 반쯤 읽지 않는다).
      그래서 새 파일은 처음 보인 다음 poll에서 나온다. poll 간격을 점검 주기보다 충분히 짧게 둔다.
    - 끝 표시가 없는 JPEG·PNG는 잘린 것으로 보고 건너뛰되, 파일이 바뀌면 다시 본다.
    - 같은 이름의 파일이 덮어써져 내용이 바뀌면 새 사진으로 내준다. 내용이 같으면 내주지 않는다.
    - 촬영 시각은 파일 이름에서 읽고, 없으면 파일의 수정 시각을 쓴다.
    - 원본은 지우지도 옮기지도 않는다. 보관은 사진을 떨어뜨리는 쪽의 책임이다(D-12의 결정 6번).
    """

    def __init__(self, folder: str | Path, skip_existing: bool = False):
        self.folder = Path(folder)
        if not self.folder.is_dir():
            raise ValueError(f"지켜볼 폴더가 없습니다: {self.folder}")
        self.skipped: list[Skipped] = []
        self._seen: dict[str, _Sig] = {}  # 지난 poll에서 본 크기·수정 시각(아직 처리 전)
        self._done: dict[str, tuple[_Sig, str]] = {}  # 처리한 파일의 크기·수정 시각과 digest
        if skip_existing:
            for path, sig in self._scan():
                self._done[path.name] = (sig, "")

    @property
    def exhausted(self) -> bool:
        """폴더에는 언제든 새 사진이 올 수 있으므로 끝나지 않는다."""
        return False

    def poll(self, now: datetime) -> list[Frame]:
        now = to_local_naive(now)
        out: list[Frame] = []
        current: set[str] = set()
        for path, sig in self._scan():
            name = path.name
            current.add(name)
            done = self._done.get(name)
            if done is not None and done[0] == sig:
                continue
            if self._seen.get(name) != sig or sig[0] == 0:
                self._seen[name] = sig  # 처음 보았거나 아직 바뀌는 중이다
                continue
            at = parse_stamp(name) or datetime.fromtimestamp(sig[1] / 1e9)
            if at > now:
                continue  # 아직 내줄 때가 아니다. 다음 poll에서 다시 본다
            try:
                image, digest, reason = load_image(path)
            except OSError:
                continue  # 다른 프로그램이 잡고 있다. 다음 poll에서 다시 본다
            del self._seen[name]
            if done is not None and done[1] == digest:
                self._done[name] = (sig, digest)  # 수정 시각만 바뀌고 내용은 같다
                continue
            self._done[name] = (sig, digest)
            if image is None:
                self.skipped.append(Skipped(name, reason))
                log.warning("폴더 지켜보기에서 건너뜀: %s (%s)", name, reason)
                continue
            out.append(Frame(at, image, name, digest))
        # 사라진 파일의 대기 기록은 지운다. 처리한 기록은 남겨 같은 파일이 다시 보여도 내주지 않는다.
        for name in set(self._seen) - current:
            del self._seen[name]
        out.sort(key=lambda f: (f.captured_at, f.name))
        return out

    def _scan(self) -> list[tuple[Path, _Sig]]:
        try:
            paths = sorted(self.folder.iterdir())
        except OSError as e:
            log.warning("폴더를 훑지 못함: %s (%s)", self.folder, e)
            return []
        found = []
        for path in paths:
            try:
                if not _is_image_file(path):
                    continue
                st = path.stat()
            except OSError:
                continue  # 훑는 사이에 사라졌다
            found.append((path, (st.st_size, st.st_mtime_ns)))
        return found


# ---------------------------------------------------------------- 영상에서 뽑기

class VideoSampler:
    """영상 파일에서 정한 간격으로 프레임을 뽑는다.

    프레임 번호 k의 촬영 시각은 start_at + k / fps 초다. 간격은 가장 가까운 프레임 수로 맞춘다.
    프레임은 poll에서 내줄 때 앞에서부터 차례로 읽는다.
    """

    def __init__(
        self,
        path: str | Path,
        start_at: datetime,
        every: timedelta | float,
        fps: float | None = None,
    ):
        self.path = Path(path)
        if not self.path.is_file():
            raise ValueError(f"영상 파일이 없습니다: {self.path}")
        seconds = every.total_seconds() if isinstance(every, timedelta) else float(every)
        if not seconds > 0:
            raise ValueError("뽑는 간격은 0보다 커야 합니다.")
        self._cap = cv2.VideoCapture(str(self.path))
        if not self._cap.isOpened():
            raise ValueError(f"영상을 열 수 없습니다: {self.path.name}")
        self.fps = float(fps) if fps else float(self._cap.get(cv2.CAP_PROP_FPS))
        if not (self.fps > 0 and math.isfinite(self.fps)):
            self._cap.release()
            raise ValueError("영상의 초당 프레임 수를 알 수 없습니다. fps를 넣어 주세요.")
        count = int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.frame_count: int | None = count if count > 0 else None  # 영상이 알려 준 값. 틀릴 수 있다
        self.start_at = to_local_naive(start_at)
        self.step = max(1, round(seconds * self.fps))  # 뽑는 간격(프레임 수)
        self.skipped: list[Skipped] = []
        self._pos = 0  # 다음에 grab할 프레임 번호
        self._target = 0  # 다음에 뽑을 프레임 번호
        self._ended = False
        self._check_end()

    @property
    def exhausted(self) -> bool:
        return self._ended

    @property
    def next_at(self) -> datetime | None:
        return None if self._ended else self._time_of(self._target)

    def poll(self, now: datetime) -> list[Frame]:
        now = to_local_naive(now)
        out: list[Frame] = []
        while not self._ended and self._time_of(self._target) <= now:
            k = self._target
            self._target += self.step
            image = self._read_at(k)
            if image is not None:
                digest = hashlib.sha256(np.ascontiguousarray(image)).hexdigest()
                out.append(Frame(self._time_of(k), image, f"{self.path.name}#f{k}", digest))
            self._check_end()
        return out

    def close(self) -> None:
        self._ended = True
        self._cap.release()

    def _time_of(self, k: int) -> datetime:
        return self.start_at + timedelta(seconds=k / self.fps)

    def _read_at(self, k: int) -> np.ndarray | None:
        # 위치 옮기기(set)는 코덱에 따라 어긋나므로 차례로 grab한다.
        while self._pos <= k:
            if not self._cap.grab():
                self.close()
                return None
            self._pos += 1
        ok, image = self._cap.retrieve()
        if not ok or image is None or image.size == 0:
            name = f"{self.path.name}#f{k}"
            self.skipped.append(Skipped(name, "프레임을 읽을 수 없음"))
            log.warning("영상에서 건너뜀: %s", name)
            return None
        if image.ndim == 2:
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        return image

    def _check_end(self) -> None:
        if self.frame_count is not None and self._target >= self.frame_count:
            self.close()

    def __del__(self):
        cap = getattr(self, "_cap", None)
        if cap is not None:
            cap.release()
