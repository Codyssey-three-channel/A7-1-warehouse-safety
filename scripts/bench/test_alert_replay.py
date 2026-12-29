"""alert_scenarios.py와 alert_replay.py의 시험 (이슈 39).

  python -m pytest scripts/bench/test_alert_replay.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import alert_replay as replay  # noqa: E402
from alert_scenarios import DAY, ZONES, Episode, generate, view_at  # noqa: E402

ZONE = {z.key: z for z in ZONES}
KINDS = {"brief_leave", "flicker", "occlusion_short", "occlusion_long", "camera_drop_short", "camera_lost", "violation", "violation_fixed"}


@pytest.mark.parametrize("zone", ZONES, ids=lambda z: z.key)
def test_scenario_is_seeded_complete_and_not_overlapping(zone):
    day = generate(zone, 39)
    assert day == generate(zone, 39)
    assert day != generate(zone, 40)
    in_use = set() if zone.rule_type == "KEEP_OUT" and zone.important else {"in_use"}
    assert {e.kind for e in day} == KINDS | in_use
    assert all(0 < e.start < e.end < DAY for e in day)
    assert all(a.end < b.start for a, b in zip(day, day[1:]))


def test_view_shows_missed_detections_inside_violation():
    day = [Episode("violation", 100, 200, "bad", "problem", gaps=((120, 130),))]
    assert [view_at(day, t) for t in (99, 100, 125, 130, 200)] == ["ok", "bad", "ok", "bad", "ok"]


def test_score_counts_false_late_missed_and_duplicate():
    day = [Episode("flicker", 10, 20, "bad", None), Episode("violation", 100, 200, "bad", "problem"), Episode("camera_lost", 300, 900, "offline", "unseen")]
    alerts = [{"at": 30, "kind": "problem"}, {"at": 160, "kind": "problem"}, {"at": 190, "kind": "problem"}, {"at": 250, "kind": "unseen"}]
    got = replay.score(day, alerts, 30)
    assert got["false_by"] == {"flicker": 1, "violation": 1}
    assert (got["real"], got["found"], got["missed"], got["duplicate"], got["delays"]) == (2, 1, 1, 1, [60])


def _run(zone: str, episodes: list[Episode], config: replay.Config) -> dict:
    """서버 코드를 따로 띄운 프로세스에서 돌린다. 다른 시험의 설정과 DB를 건드리지 않는다."""
    from multiprocessing import get_context

    with get_context("spawn").Pool(1) as pool:
        return pool.apply(replay.replay, (ZONE[zone], episodes, config))


def test_server_confirms_on_nth_observation():
    day = [Episode("violation", 600, 900, "bad", "problem")]
    two = _run("aisle", day, replay.Config(30, 2))
    four = _run("aisle", day, replay.Config(30, 4))
    assert [a["at"] for a in two["alerts"]] == [630]
    assert [a["at"] for a in four["alerts"]] == [690]


def test_server_reminds_priority_until_acknowledged():
    open_ = _run("exit", [Episode("violation", 600, 2400, "bad", "problem")], replay.Config(30, 2))
    acked = _run("exit", [Episode("violation_fixed", 600, 2400, "bad", "problem", ack_at=660)], replay.Config(30, 2))
    assert open_["reminders"] >= 5 and open_["superior"] >= 1
    assert acked["reminders"] == 0 and acked["superior"] == 0


def test_server_alerts_camera_loss_only_in_important_zone():
    day = [Episode("camera_lost", 600, 1500, "offline", "unseen")]
    assert [a["kind"] for a in _run("exit", day, replay.Config())["alerts"]] == ["unseen"]
    assert _run("aisle", day, replay.Config())["alerts"] == []


def test_server_keeps_planned_use_quiet():
    used = Episode("in_use", 660, 2400, "bad", None, planned=(600, 2460))
    assert _run("aisle", [used], replay.Config())["alerts"] == []
