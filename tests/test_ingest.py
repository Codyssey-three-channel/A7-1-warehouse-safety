"""사진 가져오기와 시계의 시험. 사진은 tmp_path 안에서 만든다."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2
import numpy as np
import pytest

from zonecheck.service.clock import Clock, ScaledClock, SystemClock, VirtualClock, to_local_naive
from zonecheck.service.ingest import (
    FolderWatcher,
    Frame,
    FrameSource,
    Replayer,
    VideoSampler,
    parse_iso,
    parse_stamp,
    read_timetable,
)

T0 = datetime(2026, 12, 20, 9, 30, 0)


def write_image(path: Path, value: int = 0, ext: str | None = None) -> Path:
    """단색 사진을 쓴다. 한글 경로에서도 되도록 imencode + tofile을 쓴다."""
    image = np.full((24, 32, 3), value, np.uint8)
    image[0, 0] = (value, 255 - value, 7)  # 값마다 내용이 달라지게
    ok, buf = cv2.imencode(ext or path.suffix, image)
    assert ok
    path.parent.mkdir(parents=True, exist_ok=True)
    buf.tofile(str(path))
    return path


def names(frames: list[Frame]) -> list[str]:
    return [f.name for f in frames]


class FakeTicker:
    def __init__(self):
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


# ---------------------------------------------------------------- 시계

def test_clocks_follow_protocol():
    assert isinstance(SystemClock(), Clock)
    assert isinstance(VirtualClock(T0), Clock)
    assert isinstance(ScaledClock(T0, ticker=FakeTicker()), Clock)


def test_system_clock_is_local_naive():
    before = datetime.now()
    now = SystemClock().now()
    assert now.tzinfo is None
    assert before <= now <= datetime.now()


def test_virtual_clock_moves_forward_only():
    clock = VirtualClock(T0)
    assert clock.now() == T0
    assert clock.advance(timedelta(minutes=5)) == T0 + timedelta(minutes=5)
    assert clock.advance(30) == T0 + timedelta(minutes=5, seconds=30)
    clock.set(T0 + timedelta(hours=1))
    assert clock.now() == T0 + timedelta(hours=1)
    clock.set(T0 + timedelta(hours=1))  # 같은 시각은 받아 준다
    with pytest.raises(ValueError):
        clock.set(T0)
    with pytest.raises(ValueError):
        clock.advance(timedelta(seconds=-1))
    assert clock.now() == T0 + timedelta(hours=1)


def test_virtual_clock_drops_timezone():
    aware = datetime(2026, 12, 20, 0, 30, tzinfo=timezone.utc)
    clock = VirtualClock(aware)
    assert clock.now().tzinfo is None
    assert clock.now() == to_local_naive(aware)


def test_scaled_clock_runs_at_speed():
    ticker = FakeTicker()
    clock = ScaledClock(T0, speed=60, ticker=ticker)
    assert clock.now() == T0
    ticker.t += 10  # 실제 10초 → 가상 10분
    assert clock.now() == T0 + timedelta(minutes=10)
    clock.set_speed(1)
    ticker.t += 10
    assert clock.now() == T0 + timedelta(minutes=10, seconds=10)
    ticker.t -= 100  # 실제 시계 함수가 뒤로 가도 가상 시각은 물러나지 않는다
    assert clock.now() == T0 + timedelta(minutes=10, seconds=10)
    with pytest.raises(ValueError):
        clock.set_speed(0)
    with pytest.raises(ValueError):
        ScaledClock(T0, speed=-1, ticker=ticker)


# ---------------------------------------------------------------- 시각 읽기

@pytest.mark.parametrize(
    "name, expected",
    [
        ("20261220_093000.jpg", T0),
        ("cam1_20261220-093000.png", T0),
        ("20261220093000.jpg", T0),
        ("2026-12-20T09-30-00.jpg", T0),
        ("2026-12-20_09-30-00.jpg", T0),
        ("door 2026-12-20 09.30.00.jpg", T0),
        ("20261220T093000.jpg", T0),
        ("20261220_093000.250.jpg", T0.replace(microsecond=250000)),
        ("10.0.0.1_01_20261220093000123_TIMING.jpg", T0.replace(microsecond=123000)),
        ("cam2_20261320_093000_20261220_093000.jpg", T0),  # 13월은 건너뛰고 다음 것을 읽는다
        ("photo_001.jpg", None),
        ("2026122_093000.jpg", None),
        ("IMG_123456.jpg", None),
    ],
)
def test_parse_stamp(name, expected):
    assert parse_stamp(name) == expected


def test_parse_iso_converts_offset_to_local():
    assert parse_iso("2026-12-20T09:30:00") == T0
    assert parse_iso(" 2026-12-20 09:30:00 ") == T0
    aware = datetime(2026, 12, 20, 0, 30, tzinfo=timezone.utc)
    assert parse_iso("2026-12-20T00:30:00Z") == to_local_naive(aware)
    assert parse_iso("2026-12-20T09:30:00+09:00") == to_local_naive(aware)


def test_read_timetable(tmp_path):
    table = tmp_path / "timetable.csv"
    table.write_text(
        "file,captured_at\n"
        "a.jpg,2026-12-20T09:30:00\n"
        "sub/b.jpg,2026-12-20 09:31:00\n"
        "c.jpg,어제쯤\n"
        ",\n",
        encoding="utf-8-sig",  # 엑셀이 붙이는 BOM도 읽는다
    )
    times, bad = read_timetable(table)
    assert times == {"a.jpg": T0, "b.jpg": T0 + timedelta(minutes=1)}
    assert [s.name for s in bad] == ["c.jpg"]


def test_read_timetable_rejects_wrong_header(tmp_path):
    table = tmp_path / "timetable.csv"
    table.write_text("name,time\na.jpg,2026-12-20T09:30:00\n", encoding="utf-8")
    with pytest.raises(ValueError):
        read_timetable(table)


# ---------------------------------------------------------------- 재생기

def make_bundle(folder: Path) -> None:
    """09:30부터 1분 간격 사진 넷. 이름 꼴을 섞고 하나는 시간표로만 시각을 준다."""
    write_image(folder / "20261220_093200.jpg", 30)
    write_image(folder / "2026-12-20T09-30-00.png", 10)
    write_image(folder / "20261220-093100.jpg", 20)
    write_image(folder / "noname.jpg", 40)  # 시간표로 09:33
    write_image(folder / "orphan.jpg", 50)  # 시각 없음
    (folder / "readme.txt").write_text("사진이 아님", encoding="utf-8")
    (folder / "timetable.csv").write_text(
        "file,captured_at\nnoname.jpg,2026-12-20T09:33:00\nmissing.jpg,2026-12-20T09:34:00\n",
        encoding="utf-8",
    )


def test_replayer_bounds_and_skips(tmp_path):
    make_bundle(tmp_path)
    r = Replayer(tmp_path)
    assert isinstance(r, FrameSource)
    assert len(r) == 4
    assert r.first_at == T0
    assert r.last_at == T0 + timedelta(minutes=3)
    skipped = {s.name: s.reason for s in r.skipped}
    assert set(skipped) == {"orphan.jpg", "missing.jpg"}


def test_replayer_releases_in_order_once(tmp_path):
    make_bundle(tmp_path)
    r = Replayer(tmp_path)
    clock = VirtualClock(r.first_at - timedelta(seconds=1))
    assert r.poll(clock.now()) == []

    clock.set(r.first_at)
    first = r.poll(clock.now())
    assert names(first) == ["2026-12-20T09-30-00.png"]
    assert r.poll(clock.now()) == []  # 같은 시각으로 다시 불러도 겹치지 않는다

    clock.advance(timedelta(minutes=1, seconds=30))
    assert names(r.poll(clock.now())) == ["20261220-093100.jpg"]
    assert not r.exhausted
    assert r.next_at == T0 + timedelta(minutes=2)

    clock.advance(timedelta(hours=1))
    rest = r.poll(clock.now())
    assert names(rest) == ["20261220_093200.jpg", "noname.jpg"]
    assert [f.captured_at for f in rest] == [T0 + timedelta(minutes=2), T0 + timedelta(minutes=3)]
    assert r.exhausted and r.next_at is None
    assert r.poll(clock.now()) == []

    frame = first[0]
    assert frame.image.dtype == np.uint8 and frame.image.shape == (24, 32, 3)
    assert frame.captured_at == T0


def test_replayer_reads_lazily(tmp_path):
    """사진은 poll에서 읽는다. 만든 뒤에 지운 파일은 그때 건너뛴 것으로 남는다."""
    make_bundle(tmp_path)
    r = Replayer(tmp_path)
    (tmp_path / "20261220_093200.jpg").unlink()
    frames = r.poll(T0 + timedelta(hours=1))
    assert names(frames) == ["2026-12-20T09-30-00.png", "20261220-093100.jpg", "noname.jpg"]
    assert "20261220_093200.jpg" in [s.name for s in r.skipped]
    assert r.exhausted


def test_replayer_skips_broken_files(tmp_path):
    write_image(tmp_path / "20261220_093000.jpg", 10)
    (tmp_path / "20261220_093100.jpg").write_bytes(b"not an image at all")
    good = (tmp_path / "20261220_093000.jpg").read_bytes()
    (tmp_path / "20261220_093200.jpg").write_bytes(good[: len(good) // 2])  # 잘린 JPEG
    (tmp_path / "20261220_093300.png").write_bytes(b"")
    write_image(tmp_path / "20261220_093400.jpg", 20)
    # 끝 표시 뒤에 덧붙임 자료가 있는 JPEG(휴대폰 사진에 흔하다)는 정상으로 본다
    (tmp_path / "20261220_093500.jpg").write_bytes(good + b"TRAILER" * 2000)
    # 머리 조각 안에 FFD9가 든 JPEG(EXIF 미리보기 흉내): 온전하면 읽고, 잘리면 건너뛴다
    app1 = b"\xff\xe1" + (2 + 10).to_bytes(2, "big") + b"xx\xff\xd9xxxxxx"
    with_thumb = good[:2] + app1 + good[2:]
    (tmp_path / "20261220_093600.jpg").write_bytes(with_thumb)
    (tmp_path / "20261220_093700.jpg").write_bytes(with_thumb[: len(with_thumb) * 2 // 3])
    r = Replayer(tmp_path)
    frames = r.poll(T0 + timedelta(hours=1))
    assert names(frames) == [
        "20261220_093000.jpg", "20261220_093400.jpg", "20261220_093500.jpg", "20261220_093600.jpg",
    ]
    assert {s.name for s in r.skipped} == {
        "20261220_093100.jpg", "20261220_093200.jpg", "20261220_093300.png", "20261220_093700.jpg",
    }
    assert r.exhausted


def test_replayer_with_scaled_clock(tmp_path):
    make_bundle(tmp_path)
    r = Replayer(tmp_path)
    ticker = FakeTicker()
    clock = ScaledClock(r.first_at, speed=60, ticker=ticker)
    got = names(r.poll(clock.now()))
    ticker.t += 1  # 실제 1초 = 가상 1분
    got += names(r.poll(clock.now()))
    assert got == ["2026-12-20T09-30-00.png", "20261220-093100.jpg"]


def test_replayer_korean_folder(tmp_path):
    folder = tmp_path / "1공장_통로"
    write_image(folder / "20261220_093000.jpg", 10)
    write_image(folder / "사진_20261220_093100.png", 20)
    r = Replayer(folder)
    frames = r.poll(T0 + timedelta(minutes=5))
    assert names(frames) == ["20261220_093000.jpg", "사진_20261220_093100.png"]
    assert all(f.image.shape == (24, 32, 3) for f in frames)


def test_replayer_needs_some_timed_photo(tmp_path):
    write_image(tmp_path / "noname.jpg")
    with pytest.raises(ValueError):
        Replayer(tmp_path)
    with pytest.raises(ValueError):
        Replayer(tmp_path / "없는폴더")


def test_digest_follows_content(tmp_path):
    a = write_image(tmp_path / "20261220_093000.png", 10)
    b = tmp_path / "20261220_093100.png"
    b.write_bytes(a.read_bytes())
    write_image(tmp_path / "20261220_093200.png", 99)
    frames = Replayer(tmp_path).poll(T0 + timedelta(hours=1))
    d = [f.digest for f in frames]
    assert d[0] == d[1] != d[2]
    assert len(d[0]) == 64 and int(d[0], 16) >= 0


# ---------------------------------------------------------------- 폴더 지켜보기

def test_watcher_releases_only_new_files(tmp_path):
    watch = tmp_path / "받는곳"
    watch.mkdir()
    w = FolderWatcher(watch)
    assert isinstance(w, FrameSource)
    now = T0 + timedelta(hours=1)
    assert w.poll(now) == []

    write_image(watch / "20261220_093000.jpg", 10)
    assert w.poll(now) == []  # 처음 보인 poll에서는 기다린다
    first = w.poll(now)
    assert names(first) == ["20261220_093000.jpg"]
    assert first[0].captured_at == T0
    assert w.poll(now) == []  # 이미 내준 파일은 다시 내주지 않는다

    write_image(watch / "20261220_093200.jpg", 30)
    write_image(watch / "20261220_093100.jpg", 20)
    w.poll(now)
    assert names(w.poll(now)) == ["20261220_093100.jpg", "20261220_093200.jpg"]
    assert w.poll(now) == []
    assert not w.exhausted

    # 원본은 지우지도 옮기지도 않는다
    assert sorted(p.name for p in watch.iterdir()) == [
        "20261220_093000.jpg", "20261220_093100.jpg", "20261220_093200.jpg",
    ]


def test_watcher_waits_for_file_being_written(tmp_path):
    w = FolderWatcher(tmp_path)
    now = T0 + timedelta(hours=1)
    data = write_image(tmp_path / "x.jpg", 10).read_bytes()
    (tmp_path / "x.jpg").unlink()

    target = tmp_path / "20261220_093000.jpg"
    with open(target, "wb") as f:
        f.write(data[:100])
        f.flush()
        assert w.poll(now) == []
        f.write(data[100:200])
        f.flush()
        assert w.poll(now) == []  # 크기가 바뀌었으니 아직 쓰는 중이다
        f.write(data[200:])
        f.flush()
        assert w.poll(now) == []
    # 파일을 닫을 때 수정 시각이 한 번 더 바뀌는 파일 체계도 있어 한 번 더 기다릴 수 있다
    frames = w.poll(now) or w.poll(now)
    assert names(frames) == ["20261220_093000.jpg"]
    assert frames[0].image.shape == (24, 32, 3)
    assert w.skipped == []


def test_watcher_rereads_truncated_file_after_change(tmp_path):
    """끝 표시가 없는 채로 멈춘 파일은 건너뛰고, 나중에 마저 써지면 내준다."""
    w = FolderWatcher(tmp_path)
    now = T0 + timedelta(hours=1)
    data = write_image(tmp_path / "x.jpg", 10).read_bytes()
    (tmp_path / "x.jpg").unlink()
    target = tmp_path / "20261220_093000.jpg"
    target.write_bytes(data[: len(data) // 2])
    w.poll(now)
    assert w.poll(now) == []
    assert [s.name for s in w.skipped] == ["20261220_093000.jpg"]
    target.write_bytes(data)
    w.poll(now)
    assert names(w.poll(now)) == ["20261220_093000.jpg"]


def test_watcher_uses_mtime_without_stamp_and_respects_now(tmp_path):
    w = FolderWatcher(tmp_path)
    path = write_image(tmp_path / "latest.jpg", 10)
    stamp = datetime(2026, 12, 20, 10, 0, 0)
    os.utime(path, (stamp.timestamp(), stamp.timestamp()))
    write_image(tmp_path / "20261220_110000.jpg", 20)  # 아직 오지 않은 시각

    w.poll(stamp)
    frames = w.poll(stamp)
    assert names(frames) == ["latest.jpg"]
    assert frames[0].captured_at == stamp
    assert w.poll(stamp) == []
    later = datetime(2026, 12, 20, 11, 0, 0)
    assert names(w.poll(later)) == ["20261220_110000.jpg"]


def test_watcher_overwritten_file(tmp_path):
    """같은 이름에 덮어쓴 사진은 내용이 바뀌었을 때만 새로 내준다."""
    w = FolderWatcher(tmp_path)
    path = tmp_path / "latest.jpg"
    write_image(path, 10)
    t1 = datetime(2026, 12, 20, 10, 0, 0)
    os.utime(path, (t1.timestamp(), t1.timestamp()))
    now = datetime(2026, 12, 20, 12, 0, 0)
    w.poll(now)
    assert len(w.poll(now)) == 1

    os.utime(path, (t1.timestamp() + 60, t1.timestamp() + 60))  # 내용은 그대로
    w.poll(now)
    assert w.poll(now) == []

    write_image(path, 99)
    t2 = datetime(2026, 12, 20, 10, 5, 0)
    os.utime(path, (t2.timestamp(), t2.timestamp()))
    w.poll(now)
    frames = w.poll(now)
    assert len(frames) == 1 and frames[0].captured_at == t2


def test_watcher_skips_broken_and_existing(tmp_path):
    write_image(tmp_path / "20261220_090000.jpg", 5)
    w = FolderWatcher(tmp_path, skip_existing=True)
    now = T0 + timedelta(hours=1)
    (tmp_path / "20261220_093000.jpg").write_bytes(b"broken")
    write_image(tmp_path / "20261220_093100.jpg", 20)
    (tmp_path / "20261220_093200.jpg.part").write_bytes(b"still copying")
    w.poll(now)
    frames = w.poll(now)
    assert names(frames) == ["20261220_093100.jpg"]
    assert [s.name for s in w.skipped] == ["20261220_093000.jpg"]
    assert w.poll(now) == []  # 깨진 파일을 되풀이해 기록하지 않는다
    assert len(w.skipped) == 1


def test_watcher_korean_folder(tmp_path):
    folder = tmp_path / "카메라 1" / "받은 사진"
    folder.mkdir(parents=True)
    w = FolderWatcher(folder)
    write_image(folder / "현관_20261220_093000.jpg", 10)
    w.poll(T0)
    frames = w.poll(T0)
    assert names(frames) == ["현관_20261220_093000.jpg"]
    assert frames[0].image.shape == (24, 32, 3)


# ---------------------------------------------------------------- 영상에서 뽑기

def make_video(path: Path, frames: int = 25, fps: float = 10.0) -> Path | None:
    """프레임마다 밝기가 다른 작은 영상을 만든다. 이 환경에서 못 쓰면 None."""
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps, (64, 48))
    if not writer.isOpened():
        return None
    for i in range(frames):
        writer.write(np.full((48, 64, 3), i * 10, np.uint8))
    writer.release()
    probe = cv2.VideoCapture(str(path))
    ok = probe.isOpened() and probe.read()[0]
    probe.release()
    return path if ok else None


@pytest.fixture
def video(tmp_path):
    path = make_video(tmp_path / "영상" / "line.avi")
    if path is None:
        pytest.skip("이 환경에서는 영상을 쓰거나 읽을 수 없다")
    return path


def test_video_sampler(video):
    s = VideoSampler(video, start_at=T0, every=timedelta(seconds=1))  # 10fps → 10프레임마다
    assert isinstance(s, FrameSource)
    assert s.step == 10
    assert s.poll(T0 - timedelta(seconds=1)) == []

    first = s.poll(T0)
    assert names(first) == ["line.avi#f0"]
    assert first[0].captured_at == T0
    assert first[0].image.shape == (48, 64, 3) and first[0].image.dtype == np.uint8
    assert s.poll(T0) == []

    rest = s.poll(T0 + timedelta(minutes=1))
    assert names(rest) == ["line.avi#f10", "line.avi#f20"]
    assert [f.captured_at for f in rest] == [T0 + timedelta(seconds=1), T0 + timedelta(seconds=2)]
    # 프레임의 밝기로 정말 그 프레임을 뽑았는지 본다(압축 오차를 감안)
    assert abs(int(rest[0].image.mean()) - 100) <= 6
    assert abs(int(rest[1].image.mean()) - 200) <= 6
    assert s.exhausted
    assert s.poll(T0 + timedelta(hours=1)) == []
    assert len({f.digest for f in first + rest}) == 3


def test_video_sampler_rejects_bad_input(tmp_path, video):
    with pytest.raises(ValueError):
        VideoSampler(video, start_at=T0, every=0)
    with pytest.raises(ValueError):
        VideoSampler(tmp_path / "없음.avi", start_at=T0, every=1)
    broken = tmp_path / "broken.avi"
    broken.write_bytes(b"not a video")
    with pytest.raises(ValueError):
        VideoSampler(broken, start_at=T0, every=1)
