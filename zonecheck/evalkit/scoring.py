"""판정 부품(Inspector)을 장면 묶음으로 채점한다. 규칙의 정본은 docs/evaluation.md 이다.

질문 1–5를 구역 단위로 센다. 무엇을 놓침·헛경보로 세는지는 evaluation.md의 표를 따른다.

| 질문 | 대상 구역 | 문제 있음(양성) | 문제 없음(음성) |
| --- | --- | --- | --- |
| 1 비워 둘 곳에 무언가 있는가 | 비워 둘 곳 | 기대 값 '물건 있음' | '정상' |
| 2 지정석이 비었는가 | 지정석 | '자리 비움' | 등록한 물건이 있음('정상', '선 걸침', 수량 다름) |
| 3 물건이 선을 넘었는가 | 지정석 | '선 걸침' | '정상' (비었거나 다른 물건이면 세지 않음) |
| 4 지정석에 다른 물건이 있는가 | 지정석 | '다른 물건' | 등록한 물건이 있음('정상', '선 걸침', '수량 다름'). 비었으면 세지 않음 |
| 5 개수가 맞는가 | 지정석 | '수량 다름' | '정상', '선 걸침' (비었거나 다른 물건이면 세지 않음) |

부품의 답은 이렇게 읽는다. 질문 1: '정상'이 아닌 값이면 '있음'. 질문 2: '자리 비움'이면 '비었음'.
질문 3: '선 걸침'이면 '넘음'. 질문 4: '다른 물건'이면 '다른 물건'. 질문 5: '수량 다름'이면 '범위 밖'.
어느 질문이든 '볼 수 없음'·'사진 없음'은 판단 포기다.

- 부품은 구역마다 값을 하나만 낸다. 그래서 질문 2–5는 그 질문의 값을 정확히 냈을 때만 잡은 것으로 센다.
  다른 물건이 놓인 자리를 '자리 비움'이라고 답하면 질문 4의 놓침이다. (AI 해석, 주인 미확인)
- 빈 자리는 등록한 물건이 0개지만 질문 5로 세지 않는다. 기대 값이 '자리 비움'이라 질문 2가 센다. (AI 해석, 주인 미확인)

- 정답이 분명한데 '볼 수 없음'이면 포기로 세고 놓침·헛경보에서 뺀다.
- 정답이 '볼 수 없음'인 사진에서 '볼 수 없음'이면 맞힌 것이다. 단정하면 '볼 수 없음 단정'으로 따로 센다.
- 정답이 애매한 사진(기대 값 None, 선에서 마진 ± 띠 안)은 빼고 수만 적는다.

장면 단위 집계(엄격한 쪽): 장면 안의 사진 중 하나라도 놓치면 그 장면은 놓친 장면이다.
놓침의 분모는 양성 사진이 하나 이상 답해진 장면 수다. 헛경보, 포기도 같은 방식으로 센다.
'볼 수 없음' 정답은 장면 안의 해당 사진을 모두 맞혀야 맞힌 장면이다.

목표 달성 여부는 사진 단위 비율로 가리고, 장면 수(MIN_SCENES, MIN_SCENES_PER_SIDE)가 모자라면
'판정 보류'로 적는다. 생성 이미지가 들어 있으면 달성 여부를 적지 않는다(evaluation.md, D-11의 결정 9번). 같은 장면의 사진끼리는 독립이 아니므로 사진 단위 95% 구간은 실제보다 좁다.

쓰는 법::

    report = score(inspector, scenes)
    print(report.to_text())
    json.dump(report.to_dict(), f, ensure_ascii=False)
"""
from __future__ import annotations

import math
import time
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Iterable, Sequence

from zonecheck.core.types import BLIND_VALUES, Value, ZoneKind, is_abnormal
from zonecheck.evalkit.dataset import Scene, TruthCriteria, ZoneTruth, expected_value
from zonecheck.judge.base import Inspector

QUESTIONS = {
    1: "비워 둘 곳에 무언가 있는가",
    2: "지정석이 비었는가",
    3: "물건이 선을 넘었는가",
    4: "지정석에 다른 물건이 있는가",
    5: "개수가 맞는가",
}

# 목표선(초기값). 정본은 docs/evaluation.md '목표선'이다. 근거 없는 AI 초기값이다(A-12, D-11).
TARGETS = {
    1: {"miss": 0.10, "false_alarm": 0.10},
    2: {"miss": 0.10, "false_alarm": 0.10},
    3: {"miss": 0.10, "false_alarm": 0.10},
    4: {"miss": 0.20, "false_alarm": 0.20},
    5: {"miss": 0.20, "false_alarm": 0.20},
}
TARGET_ABSTAIN = 0.10  # 판단 포기 비율. ref: evaluation.md (AI 초기값)
MIN_SCENES = 200  # 코드 합성 장면에서 질문마다 필요한 서로 다른 장면 수. 생성 이미지는 달성 여부를 말하지 않고 숫자만 적는다. ref: evaluation.md, D-11의 결정 9번 (AI 초기값, 주인이 맡김)
MIN_SCENES_PER_SIDE = 50  # 정답의 양쪽 각각의 장면 수. ref: evaluation.md (AI 초기값)
CHANCE = 0.5  # 놓침과 헛경보의 평균이 이 이상이면 찍는 것보다 못하다. ref: evaluation.md

_Z95 = 1.959963984540054

# 한 사진·구역·질문의 결과
TP, MISS, FA, TN, ABSTAIN, UNSEEN_HIT, UNSEEN_DECIDED, SKIPPED = (
    "tp", "miss", "false_alarm", "tn", "abstain", "unseen_hit", "unseen_decided", "skipped",
)


def wilson(k: int, n: int, z: float = _Z95) -> tuple[float, float]:
    """비율 k/n의 윌슨 점수 구간. n=0이면 (0, 1)."""
    if n <= 0:
        return 0.0, 1.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    # k=0, k=n일 때 끝점은 정확히 0, 1이다 (부동소수점 오차를 없앤다)
    return (0.0 if k == 0 else max(0.0, c - h)), (1.0 if k == n else min(1.0, c + h))


@dataclass(frozen=True)
class Rate:
    """k/n과 95% 윌슨 구간."""

    k: int
    n: int

    @property
    def rate(self) -> float | None:
        return self.k / self.n if self.n else None

    @property
    def ci(self) -> tuple[float, float] | None:
        return wilson(self.k, self.n) if self.n else None

    def to_dict(self) -> dict:
        ci = self.ci
        return {"k": self.k, "n": self.n, "rate": self.rate, "ci95": list(ci) if ci else None}

    def text(self) -> str:
        if not self.n:
            return "– (0/0)"
        lo, hi = self.ci
        return f"{100 * self.rate:.1f}% ({self.k}/{self.n}, 95% {100 * lo:.1f}–{100 * hi:.1f}%)"

    def short(self) -> str:
        return f"{self.k}/{self.n}" if self.n else "–"


# ---------------------------------------------------------------- 정답과 답을 질문의 말로


def truth_label(question: int, kind: ZoneKind, value: Value | None) -> str | None:
    """정답 값을 질문의 말로: 'pos', 'neg', 'unseen', 'skip'(애매함), None(이 질문의 대상 아님)."""
    if question == 1:
        if kind is not ZoneKind.KEEP_CLEAR:
            return None
        table = {Value.OBJECT_PRESENT: "pos", Value.NORMAL: "neg"}
    elif question == 2:
        if kind is not ZoneKind.HOME:
            return None
        table = {Value.EMPTY_HOME: "pos", Value.NORMAL: "neg", Value.OVER_LINE: "neg", Value.COUNT_MISMATCH: "neg"}
    elif question == 3:
        if kind is not ZoneKind.HOME:
            return None
        table = {Value.OVER_LINE: "pos", Value.NORMAL: "neg"}
    elif question == 4:
        if kind is not ZoneKind.HOME:
            return None
        table = {Value.WRONG_ITEM: "pos", Value.NORMAL: "neg", Value.OVER_LINE: "neg", Value.COUNT_MISMATCH: "neg"}
    elif question == 5:
        if kind is not ZoneKind.HOME:
            return None
        table = {Value.COUNT_MISMATCH: "pos", Value.NORMAL: "neg", Value.OVER_LINE: "neg"}
    else:
        raise ValueError(f"질문 {question}은 아직 채점하지 않는다")
    if value is None:
        return "skip"
    if value is Value.UNSEEN:
        return "unseen"
    return table.get(value)


def answer_label(question: int, value: Value) -> str:
    """부품의 답을 질문의 말로: 'pos', 'neg', 'unseen'(포기)."""
    if value in BLIND_VALUES:
        return "unseen"
    if question == 1:
        return "pos" if is_abnormal(value) else "neg"
    if question == 2:
        return "pos" if value is Value.EMPTY_HOME else "neg"
    if question == 3:
        return "pos" if value is Value.OVER_LINE else "neg"
    if question == 4:
        return "pos" if value is Value.WRONG_ITEM else "neg"
    if question == 5:
        return "pos" if value is Value.COUNT_MISMATCH else "neg"
    raise ValueError(f"질문 {question}은 아직 채점하지 않는다")


def outcome(truth: str, answer: str) -> str:
    if truth == "skip":
        return SKIPPED
    if truth == "unseen":
        return UNSEEN_HIT if answer == "unseen" else UNSEEN_DECIDED
    if answer == "unseen":
        return ABSTAIN
    if truth == "pos":
        return TP if answer == "pos" else MISS
    return FA if answer == "pos" else TN


# ---------------------------------------------------------------- 집계


@dataclass(frozen=True)
class Row:
    """사진 한 장·구역 하나·질문 하나의 채점."""

    scene_id: str
    photo: str
    zone_id: str
    question: int
    truth: str
    answer: str
    expected: str | None  # 기대 값(Value.value)
    got: str  # 부품의 값
    outcome: str
    tags: tuple[str, ...]


def _photo_rates(rows: Sequence[Row]) -> dict[str, Rate]:
    c = defaultdict(int)
    for r in rows:
        c[r.outcome] += 1
    clear = c[TP] + c[MISS] + c[FA] + c[TN] + c[ABSTAIN]
    return {
        "miss": Rate(c[MISS], c[MISS] + c[TP]),
        "false_alarm": Rate(c[FA], c[FA] + c[TN]),
        "abstain": Rate(c[ABSTAIN], clear),
        "unseen_hit": Rate(c[UNSEEN_HIT], c[UNSEEN_HIT] + c[UNSEEN_DECIDED]),
    }


def _scene_rates(rows: Sequence[Row]) -> dict[str, Rate]:
    by = defaultdict(list)
    for r in rows:
        by[r.scene_id].append(r.outcome)
    miss = fa = ab = uh = 0
    n_pos = n_neg = n_clear = n_un = 0
    for outs in by.values():
        if any(o in (TP, MISS) for o in outs):
            n_pos += 1
            miss += MISS in outs
        if any(o in (FA, TN) for o in outs):
            n_neg += 1
            fa += FA in outs
        if any(o in (TP, MISS, FA, TN, ABSTAIN) for o in outs):
            n_clear += 1
            ab += ABSTAIN in outs
        if any(o in (UNSEEN_HIT, UNSEEN_DECIDED) for o in outs):
            n_un += 1
            uh += UNSEEN_DECIDED not in outs
    return {
        "miss": Rate(miss, n_pos),
        "false_alarm": Rate(fa, n_neg),
        "abstain": Rate(ab, n_clear),
        "unseen_hit": Rate(uh, n_un),
    }


@dataclass
class QuestionResult:
    question: int
    title: str
    photo: dict[str, Rate]
    scene: dict[str, Rate]
    positives: int  # 정답이 분명한 양성 사진 수 (포기 포함)
    negatives: int
    unseen_truth: int
    skipped: int  # 정답이 애매해 뺀 사진 수
    scenes: int  # 이 질문의 대상 사진이 있는 장면 수
    enough: bool
    status: str

    def to_dict(self) -> dict:
        return {
            "question": self.question,
            "title": self.title,
            "photo": {k: v.to_dict() for k, v in self.photo.items()},
            "scene": {k: v.to_dict() for k, v in self.scene.items()},
            "positives": self.positives,
            "negatives": self.negatives,
            "unseen_truth": self.unseen_truth,
            "skipped": self.skipped,
            "scenes": self.scenes,
            "enough": self.enough,
            "status": self.status,
        }


def _status(q: int, photo: dict[str, Rate], enough: bool, targets: dict, numbers_only: bool = False) -> str:
    if numbers_only:
        return "판정 보류(생성 이미지는 숫자만 적음)"
    miss, fa = photo["miss"].rate, photo["false_alarm"].rate
    if miss is None or fa is None:
        return "판정 보류(한쪽 정답이 없음)"
    if (miss + fa) / 2 >= CHANCE:
        verdict = "찍는 것보다 못함"
    elif miss <= targets[q]["miss"] and fa <= targets[q]["false_alarm"] and (photo["abstain"].rate or 0) <= TARGET_ABSTAIN:
        verdict = "목표 달성"
    else:
        verdict = "목표 미달, 찍는 것보다 나음"
    return verdict if enough else f"판정 보류(장면 부족) / 참고: {verdict}"


def _question_result(q: int, rows: Sequence[Row], targets: dict, numbers_only: bool = False) -> QuestionResult:
    photo = _photo_rates(rows)
    scene = _scene_rates(rows)
    pos = sum(r.truth == "pos" for r in rows)
    neg = sum(r.truth == "neg" for r in rows)
    scenes = len({r.scene_id for r in rows})
    clear_scenes = len({r.scene_id for r in rows if r.truth in ("pos", "neg")})
    enough = clear_scenes >= MIN_SCENES and scene["miss"].n >= MIN_SCENES_PER_SIDE and scene["false_alarm"].n >= MIN_SCENES_PER_SIDE
    return QuestionResult(
        question=q,
        title=QUESTIONS[q],
        photo=photo,
        scene=scene,
        positives=pos,
        negatives=neg,
        unseen_truth=sum(r.truth == "unseen" for r in rows),
        skipped=sum(r.truth == "skip" for r in rows),
        scenes=scenes,
        enough=enough,
        status=_status(q, photo, enough, targets, numbers_only),
    )


# ---------------------------------------------------------------- 보고서


@dataclass
class Report:
    inspector: str
    data: dict
    criteria: TruthCriteria
    questions: dict[int, QuestionResult]
    by_tag: dict[str, dict[int, dict[str, Rate]]]
    timing: dict
    missing_observations: int
    rows: list[Row] = field(default_factory=list, repr=False)

    def to_dict(self, with_rows: bool = False) -> dict:
        d = {
            "inspector": self.inspector,
            "data": self.data,
            "criteria": asdict(self.criteria),
            "questions": {str(q): r.to_dict() for q, r in self.questions.items()},
            "by_tag": {t: {str(q): {k: v.to_dict() for k, v in m.items()} for q, m in qs.items()} for t, qs in self.by_tag.items()},
            "timing": self.timing,
            "missing_observations": self.missing_observations,
        }
        if with_rows:
            d["rows"] = [asdict(r) for r in self.rows]
        return d

    def failures(self) -> list[Row]:
        """틀린 사진(놓침, 헛경보, 포기, 볼 수 없음 단정)."""
        return [r for r in self.rows if r.outcome in (MISS, FA, ABSTAIN, UNSEEN_DECIDED)]

    def to_text(self) -> str:
        d = self.data
        lines = [
            f"# 채점: {self.inspector}",
            "",
            f"자료: {', '.join(f'{k} {v}장면' for k, v in d['sources'].items())}, 사진 {d['photos']}장",
            *([f"정답: 주인이 확정하지 않은 초안이 {d['draft_scenes']}장면 들어 있다"] if d.get("draft_scenes") else []),
            "",
            "## 질문별 (사진 단위)",
            "",
            "| 질문 | 놓침 | 헛경보 | 포기 | '볼 수 없음' 정답을 맞힘 | 뺀 사진 | 판정 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for q, r in self.questions.items():
            p = r.photo
            lines.append(
                f"| {q}. {r.title} | {p['miss'].text()} | {p['false_alarm'].text()} | {p['abstain'].text()} "
                f"| {p['unseen_hit'].short()} | {r.skipped} | {r.status} |"
            )
        lines += [
            "",
            "## 질문별 (장면 단위: 장면 안의 사진 하나라도 틀리면 틀린 장면)",
            "",
            "| 질문 | 장면 | 놓침 | 헛경보 | 포기 | '볼 수 없음' 정답을 맞힘 |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for q, r in self.questions.items():
            s = r.scene
            lines.append(
                f"| {q} | {r.scenes} | {s['miss'].text()} | {s['false_alarm'].text()} | {s['abstain'].text()} | {s['unseen_hit'].short()} |"
            )
        qs = list(self.questions)
        lines += [
            "",
            "## 변화의 종류별 (사진 단위, 놓침 · 헛경보 · 포기)",
            "",
            "| 변화 | " + " | ".join(f"질문 {q}" for q in qs) + " |",
            "| --- |" + " --- |" * len(qs),
        ]
        for tag, m in self.by_tag.items():
            cells = []
            for q in qs:
                x = m.get(q)
                cells.append("–" if x is None else f"{x['miss'].short()} · {x['false_alarm'].short()} · {x['abstain'].short()}")
            lines.append(f"| {tag} | " + " | ".join(cells) + " |")
        t = self.timing
        lines += [
            "",
            "## 처리 시간",
            "",
            f"사진 {t['photos']}장, 한 장 평균 {1000 * t['mean_s']:.1f}ms, 가장 긴 것 {1000 * t['max_s']:.1f}ms"
            f" (기준 사진 학습 평균 {1000 * t['fit_mean_s']:.1f}ms, 장면 {t['scenes']}개)",
        ]
        if self.missing_observations:
            lines += ["", f"구역의 관측을 내지 않은 경우 {self.missing_observations}건은 '볼 수 없음'으로 셌다."]
        return "\n".join(lines) + "\n"


def _name(inspector) -> str:
    name = getattr(inspector, "name", None) or type(inspector).__name__
    version = getattr(inspector, "version", None)
    return f"{name} {version}" if version else str(name)


def score(
    inspector: Inspector,
    scenes: Iterable[Scene],
    *,
    criteria: TruthCriteria | None = None,
    questions: Sequence[int] = tuple(QUESTIONS),
    targets: dict | None = None,
) -> Report:
    """부품을 장면마다 기준 사진에 맞추고(fit), 사진마다 관측을 받아(inspect) 채점한다.

    부품에는 읽기 전용 사진을 건넨다. 시간은 inspect 한 번(사진 한 장의 구역 전체)을 time.perf_counter로 잰다.
    """
    criteria = criteria or TruthCriteria()
    targets = targets or TARGETS
    rows: list[Row] = []
    fit_times, times = [], []
    sources: dict[str, int] = defaultdict(int)
    n_photos = n_scenes = missing = drafts = 0
    for scene in scenes:
        n_scenes += 1
        sources[scene.source] += 1
        drafts += scene.meta.get("truth_status") == "draft"
        refs = [_readonly(r) for r in scene.references]
        t0 = time.perf_counter()
        inspector.fit(refs)
        fit_times.append(time.perf_counter() - t0)
        for photo in scene.photos:
            n_photos += 1
            img = _readonly(photo.image)
            t0 = time.perf_counter()
            obs = inspector.inspect(img, photo.captured_at, scene.zones)
            times.append(time.perf_counter() - t0)
            got: dict[str, Value] = {}
            for o in obs:
                got.setdefault(o.zone_id, o.value)
            for zone in scene.zones:
                value = got.get(zone.id)
                if value is None:
                    missing += 1
                    value = Value.UNSEEN
                truth = photo.truth.get(zone.id) or ZoneTruth(zone.id)
                exp = expected_value(zone, truth, criteria)
                tags = tuple(dict.fromkeys(photo.tags + truth.tags))
                for q in questions:
                    t = truth_label(q, zone.kind, exp)
                    if t is None:
                        continue
                    a = answer_label(q, value)
                    rows.append(
                        Row(scene.scene_id, photo.name, zone.id, q, t, a, exp.value if exp else None, value.value, outcome(t, a), tags)
                    )
    by_q = {q: [r for r in rows if r.question == q] for q in questions}
    results = {q: _question_result(q, by_q[q], targets, "generated" in sources) for q in questions}
    tag_rows: dict[str, dict[int, list[Row]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        for tag in r.tags:
            tag_rows[tag][r.question].append(r)
    by_tag = {tag: {q: _photo_rates(rs) for q, rs in sorted(qs.items())} for tag, qs in sorted(tag_rows.items())}
    timing = {
        "photos": len(times),
        "scenes": len(fit_times),
        "mean_s": sum(times) / len(times) if times else 0.0,
        "max_s": max(times) if times else 0.0,
        "total_s": sum(times),
        "fit_mean_s": sum(fit_times) / len(fit_times) if fit_times else 0.0,
        "clock": "time.perf_counter",
    }
    return Report(
        inspector=_name(inspector),
        data={"scenes": n_scenes, "photos": n_photos, "sources": dict(sources)} | ({"draft_scenes": drafts} if drafts else {}),
        criteria=criteria,
        questions=results,
        by_tag=by_tag,
        timing=timing,
        missing_observations=missing,
        rows=rows,
    )


def _readonly(img):
    v = img.view()
    v.flags.writeable = False
    return v
