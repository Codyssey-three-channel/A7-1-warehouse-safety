"""day_plan의 시각 대응과 기대 알림. bpy 없이 돈다."""

from __future__ import annotations

import pytest

from day_plan import Day, clock_of, seconds_of


def day_with(zone: str, start: str, end: str, state: str) -> Day:
    """start부터 end까지 문제가 있는 하루. 앞뒤는 줄이고 양 끝만 1배속이다."""
    d = Day(zone)
    d.skip(start)
    v0 = d.v
    d.live(v0 + 5)
    d.skip(end)
    v1 = d.v
    d.live(v1 + 5)
    d.skip("20:00:00")
    d.problems.append((v0, v1, state, d.event(v0, "violation", "문제")))
    return d


def test_clock_and_video_match_both_ways():
    d = Day("exit")
    d.live(10)
    d.skip("09:00:00", video=6)
    assert clock_of(d.clock(5)) == "08:00:05"
    assert clock_of(d.clock(16 - 1e-9 + 0)) in ("08:59:59", "09:00:00")
    assert d.video(seconds_of("08:00:05")) == pytest.approx(5)
    assert d.rate(5) == pytest.approx(1)
    assert d.rate(12) > 100


def test_time_cannot_go_back():
    d = Day("exit")
    d.skip("09:00:00")
    with pytest.raises(ValueError):
        d.skip("08:30:00")


@pytest.mark.parametrize(
    ("zone", "state", "at", "level"),
    [
        ("exit", "VIOLATION_CANDIDATE", "10:00:30", "PRIORITY"),  # 중요 구역은 2번
        ("cart", "VIOLATION_CANDIDATE", "10:01:00", "NEEDS_REVIEW"),  # 일반 구역은 1분(3번)
        ("jerrycan", "LOW_QUANTITY", "10:30:00", "NEEDS_REVIEW"),  # 수량 부족은 30분
    ],
)
def test_first_alert_time(zone, state, at, level):
    alerts = day_with(zone, "10:00:00", "11:00:00", state).expected_alerts()
    assert [(a["clock"], a["level"]) for a in alerts] == [(at, level)]


def test_brief_problem_has_no_alert():
    assert day_with("exit", "10:00:01", "10:00:25", "VIOLATION_CANDIDATE").expected_alerts() == []


def test_blind_alerts_only_important_zone_after_ten_minutes():
    for zone, minutes, count in (("exit", 15, 1), ("exit", 3, 0), ("cart", 15, 0)):
        d = Day(zone)
        d.skip("13:00:00")
        v0 = d.v
        d.skip(seconds_of("13:00:00") + minutes * 60)
        d.blinds.append((v0, d.v, d.event(v0, "occlusion", "가려짐")))
        d.skip("20:00:00")
        assert len(d.expected_alerts()) == count


def test_report_links_alert_to_event():
    report = day_with("exit", "10:00:00", "10:40:00", "VIOLATION_CANDIDATE").report()
    assert report["events"][0]["expect_alert"] is True
    assert report["events"][0]["alert_at"] == ["10:00:30"]
    assert report["timeline"][0]["clock_from"] == "08:00:00"
    assert report["timeline"][-1]["clock_to"] == "20:00:00"
