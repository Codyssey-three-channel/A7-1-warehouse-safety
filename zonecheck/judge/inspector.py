"""거름망과 판정 자리를 묶어 사진 한 장에서 구역마다 관측 하나를 낸다. ref: D-08의 결정 1번"""
from __future__ import annotations

from datetime import datetime
from typing import Sequence

import numpy as np

from zonecheck.core.types import Observation, UnseenReason, Value, Zone, ZoneKind
from zonecheck.judge.base import Change, ChangeFilter, Question, SeatJudge, Verdict
from zonecheck.judge.detect import DetectionJudge, Place

_NEEDED = frozenset({Question.FLOOR_INSIDE, Question.SEAT_EMPTY})


class BasicInspector:
    """비워 둘 곳과 지정석을 보는 기본 흐름.

    - 거름망이 비교하지 못했으면 '볼 수 없음'(이유는 거름망의 것 그대로).
    - 비워 둘 곳: 달라지지 않았으면 정상, 달라졌으면 바닥이 구역 안인지 묻는다.
    - 지정석: 비었는지 먼저 묻고, 비지 않았으면 바닥이 선을 넘었는지 묻는다.
      기준 사진에서 물건이 놓여 있던 자리(Zone.baseline_occupied)를 어떻게 읽는지는 판정 자리가 정한다.
    - 물건 탐지를 꽂으면, 달라졌지만 비지도 넘지도 않은 지정석에서 종류와 개수를 더 묻는다(질문 4·5).
      물건이 그대로인 자리에는 묻지 않는다. 탐지가 놓친 것을 '다른 물건'으로 읽지 않으려는 것이다.
      '선 걸침'이면 그 물건이 정말 넘었는지 확인한다. 제자리에 있으면 앞의 다른 물건이 화면에서만 가린 것이다.
    """

    def __init__(self, filter: ChangeFilter, judge: SeatJudge, items: DetectionJudge | None = None):
        missing = _NEEDED - judge.answers
        if missing:
            raise ValueError(f"판정 자리 {judge.name}이 답하지 못하는 질문: {sorted(q.value for q in missing)}")
        self.filter = filter
        self.judge = judge
        self.items = items
        self.label = f"{filter.name}/{filter.version}+{judge.name}/{judge.version}"
        if items is not None:
            self.label += f"+{items.name}/{items.version}"
        self._reference: np.ndarray | None = None

    def fit(self, references: Sequence[np.ndarray]) -> None:
        """빈 상태의 기준 사진을 받는다. 판정 자리에는 첫 장을 대표로 넘긴다."""
        self.filter.fit(references)
        self._reference = references[0]

    def inspect(self, image: np.ndarray, captured_at: datetime, zones: Sequence[Zone]) -> list[Observation]:
        if self._reference is None:
            raise RuntimeError("먼저 기준 사진으로 fit을 실행하세요.")
        return [self._observe(image, captured_at, zone) for zone in zones]

    def _observe(self, image: np.ndarray, captured_at: datetime, zone: Zone) -> Observation:
        change = self.filter.check(image, zone)
        seen = {"score": round(float(change.score), 4), "changed": bool(change.changed), **change.detail}
        if not change.usable:
            reason = change.reason or UnseenReason.UNDECIDED
            return Observation(zone.id, captured_at, Value.UNSEEN, reason, None, self.label, {"filter": seen})
        if zone.kind is ZoneKind.KEEP_CLEAR:
            if not change.changed:
                confidence = round(1.0 - min(1.0, change.score), 3)
                return Observation(zone.id, captured_at, Value.NORMAL, None, confidence, self.label, {"filter": seen})
            verdict = self._ask(image, zone, change, Question.FLOOR_INSIDE)
            evidence = {"filter": seen, "judge": verdict.evidence}
        else:
            verdict = self._ask(image, zone, change, Question.SEAT_EMPTY)
            evidence = {"filter": seen, "judge": verdict.evidence}
            if verdict.value is Value.NORMAL:  # 비지 않았다. 선을 넘었는지 본다
                seat = verdict.evidence
                verdict = self._ask(image, zone, change, Question.FLOOR_INSIDE)
                evidence = {"filter": seen, "seat": seat, "judge": verdict.evidence}  # 두 질문의 근거를 모두 남긴다
                if verdict.value is Value.NORMAL and self._ask_items(zone, change, seat):
                    floor, verdict = verdict, self._item(image, zone, change, seat)
                    if verdict.evidence["answered"]:
                        evidence = {"filter": seen, "seat": seat, "floor": floor.evidence, "judge": verdict.evidence}
                    else:  # 탐지가 답하지 못한 사진이다. 바닥 기준의 답을 그대로 쓴다
                        evidence["items"], verdict = verdict.evidence, floor
                elif verdict.value is Value.OVER_LINE and self.items is not None and zone.baseline_occupied and self.items.can_answer(zone):
                    checked = self._check_over_line(image, zone, change)
                    if checked is not None:
                        evidence = {"filter": seen, "seat": seat, "floor": verdict.evidence, "judge": checked.evidence}
                        verdict = checked
        return Observation(zone.id, captured_at, verdict.value, verdict.reason, verdict.confidence, self.label, evidence)

    def _ask_items(self, zone: Zone, change: Change, seat: dict) -> bool:
        if self.items is None or not change.changed or seat.get("branch") == "item_unchanged":
            return False
        return self.items.can_answer(zone)

    def _item(self, image: np.ndarray, zone: Zone, change: Change, seat: dict) -> Verdict:
        """종류를 먼저 묻고, 등록한 종류가 있으면 개수를 묻는다."""
        verdict = self.items.judge(self._reference, image, zone, change, Question.ITEM_KIND)
        if not verdict.evidence["answered"]:
            return verdict
        if verdict.value is Value.NORMAL:
            return self.items.judge(self._reference, image, zone, change, Question.COUNT)
        similarity = seat.get("floor_similarity")
        if not verdict.evidence["counts"] and similarity is not None and similarity >= self.items.params.empty_floor_similarity:
            note = f"{verdict.evidence['note']}. 자리가 둘레의 바닥과 닮았다"
            return Verdict(Value.EMPTY_HOME, None, similarity, {**verdict.evidence, "note": note})
        return verdict

    def _check_over_line(self, image: np.ndarray, zone: Zone, change: Change) -> Verdict | None:
        """바닥 기준이 '선 걸침'이라고 한 자리를 다시 본다. 바꿀 근거가 없으면 None."""
        place = self.items.place(self._reference, image, zone, change)
        if place is None:
            return None
        if place is Place.SAME:
            verdict = self.items.judge(self._reference, image, zone, change, Question.COUNT)
            why = "물건이 기준 사진과 같은 자리에 있다"
        else:
            verdict = self.items.judge(self._reference, image, zone, change, Question.ITEM_KIND)
            why = "물건이 칸 밖으로 다 나가 옆에 있다"
            if not verdict.evidence["counts"]:
                verdict = Verdict(Value.EMPTY_HOME, None, None, verdict.evidence)
        return Verdict(verdict.value, None, verdict.confidence, {**verdict.evidence, "place": place.value, "note": f"{verdict.evidence['note']}. {why}"})

    def _ask(self, image: np.ndarray, zone: Zone, change: Change, question: Question) -> Verdict:
        return self.judge.judge(self._reference, image, zone, change, question)
