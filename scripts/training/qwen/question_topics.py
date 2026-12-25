"""주제별 학습 질문의 틀. build_llm_dataset.py가 --topics로 골라 기본 자료에 더한다.

세 사람이 주제를 하나씩 맡는다: giyeop 구역과 물건(이슈 81), cheol 알림과 점검 기록(이슈 82), cho 거절할 질문과 현장 용어(이슈 83).
자기 주제를 더하는 법
  1. 아래처럼 함수를 쓴다. 정답(조건)을 먼저 고르고, 그 정답에 맞는 문장을 조립해 (질문, 용어, 정답, 묶음 이름)을 돌려준다.
  2. TOPICS에 "종류 이름": (개수, 함수)로 적는다.
  3. scripts/training/qwen/test_qwen_pipeline.py를 돌린다. 서버가 받지 않는 정답과 평가 문항을 닮은 질문을 잡는다.
평가에서 틀린 질문을 보고 틀을 고르지 않는다. 외부 LLM이 쓴 문장도 넣지 않는다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.services.glossary import OBJECT_NAMES

Made = tuple[str, list, dict[str, Any], str]  # 질문, 용어, 정답, 묶음 이름

GOODS = [c for c in OBJECT_NAMES if c != "person"]  # 사람은 모자라거나 쌓이지 않는다
# 조건, 요약에 쓰는 말, "~ 적 있어?" 앞에 오는 말
STATES: tuple[tuple[dict[str, str], str, tuple[str, ...]], ...] = (
    ({"inspection_verdict": "BOUNDARY"}, "걸침", ("선에 걸친", "선을 밟고 있던", "반쯤 나와 있던")),
    ({"inspection_verdict": "VIOLATION_CANDIDATE"}, "이탈", ("제자리를 벗어난", "선 밖에 나가 있던", "구획 바깥에 놓인")),
    ({"inspection_verdict": "ABSENCE_CANDIDATE"}, "비어 보이는", ("안 보인", "제자리에 없어 보인")),
    ({"absence_subtype": "FULL_ABSENCE"}, "완전 부재", ("하나도 없던", "전부 사라진", "한 개도 안 남은")),
    ({"absence_subtype": "LOW_QUANTITY"}, "수량 부족", ("개수가 모자랐던", "몇 개 부족했던", "정해진 수보다 적었던")),
    ({"inspection_verdict": "OVER_QUANTITY"}, "수량 초과", ("너무 많이 쌓인", "정해진 수보다 많았던", "개수가 넘친")),
)
ASKS = ("적 있어?", "적이 있나요?", "적 있었는지 봐줘", "때가 언제야?", "때 알림 보여줘", "경우 찾아줘", "경우가 있었나요?", "기록 알림으로 보여줘")
# 이름이 비슷하지만 다른 물건 (glossary.py의 OTHER_OBJECTS). 비슷한 물건으로 바꿔 조회하지 않고 되묻는다
SIMILAR = {"팔레트": "wood_crate", "파레트": "wood_crate", "빠레트": "wood_crate", "자키": "hand_cart", "드럼통": "jerrycan"}


def _place(m: Any, share: float) -> tuple[dict[str, str], str]:
    if m.r.random() >= share:
        return {}, ""
    zone = f"구역{m.r.randint(1, 12)}"
    return {"zone_id": zone}, zone + m.r.choice(("에", "에서", "에서는", " 쪽에"))


def object_state(m: Any) -> Made:
    """물건이 어떤 상태였는지 문장으로 묻는다. 물건과 상태를 둘 다 조건으로 적는다."""
    where, place = _place(m, 0.6)
    item = m.r.choice(GOODS)
    state, label, said = m.r.choice(STATES)
    name = m.josa(m.r.choice(OBJECT_NAMES[item]), "이", "가")
    front = m.r.choice(("", "", "", "혹시", "최근에", "지난주에", "어제"))
    question = " ".join(w for w in (front, place, name, m.r.choice(said), m.r.choice(ASKS)) if w)
    summary = " ".join([*(f"{z}의" for z in where.values()), label, OBJECT_NAMES[item][0]])
    return m.messy(question), [], m.plan("events", {**where, "object_class": item, **state}, f"{summary} 알림"), ""


def similar_object(m: Any) -> Made:
    """팔레트, 자키, 드럼통은 나무 상자, 대차, 말통이 아니다. 함께 말하면 우리가 찾는 물건만 조건이 된다."""
    where, place = _place(m, 0.5)
    word = m.r.choice(list(SIMILAR))
    ask = m.r.choice(("알림 보여줘", "알림 있었어?", "관련 알림 찾아줘", "때문에 뜬 알림 알려줘", "쪽 알림 정리해줘", "알림만 뽑아줘"))
    here = [f"{z}의" for z in where.values()]
    if m.r.random() < 0.6:
        question = " ".join(w for w in (m.r.choice(("", "", "혹시", "최근")), place, word, ask) if w)
        return question, [], m.plan("events", where, " ".join([*here, "알림"]), unknown=(word,)), f"alone|{word}|{ask}"
    item = SIMILAR[word]
    name = m.r.choice(OBJECT_NAMES[item])
    said = m.r.choice((f"{word} 말고 {name}", f"{word} 위에 있는 {name}", f"{word} 옆에 둔 {name}", f"{m.josa(word, '이', '가')} 아니라 {name}"))
    question = " ".join(w for w in (place, said, ask) if w)
    return question, [], m.plan("events", {**where, "object_class": item}, " ".join([*here, OBJECT_NAMES[item][0], "알림"])), f"both|{item}|{ask}"


def zone_list(m: Any) -> Made:
    """어느 구역이 켜져 있는지, 우선 안전 구역인지. 구역 이름을 말하지 않는다."""
    on, safe = m.r.choice((None, True, False)), m.r.choice((None, True, True, False))
    if on is None and safe is None:
        on = True
    filters = {k: v for k, v in (("is_active", on), ("is_priority_safety", safe)) if v is not None}
    kind = {None: "구역", True: m.r.choice(("우선 안전 구역", "중요 구역", "안전을 먼저 보는 구역")), False: m.r.choice(("일반 구역", "우선 안전이 아닌 구역"))}[safe]
    front = m.r.choice(("", "", "지금", "현재", "우리 현장에서", "혹시"))
    if on is None:
        body = f"{kind}{m.r.choice(('은 어디어디야?', '이 몇 군데나 돼?', ' 이름 좀 알려줘', '으로 잡힌 데 보여줘', '만 따로 볼게요'))}"
    else:
        state = m.r.choice(("돌아가고 있는", "감시 중인", "켜 놓은", "운영하는") if on else ("꺼 놓은", "감시를 쉬는", "세워 둔", "운영 안 하는"))
        body = m.r.choice((f"{state} {kind}{m.r.choice(('은 어디야?', '이 있어?', '만 골라줘', ' 이름 알려줘', '을 다 보여줘'))}", f"{kind} 중에 {state} {m.r.choice(('데가 어디야?', '데 있어?', '곳만 보여줘', '곳 알려줘'))}"))
    label = " ".join(w for w in ({None: "", True: "사용 중인", False: "사용하지 않는"}[on], {None: "", True: "우선 안전", False: "일반"}[safe], "구역") if w)
    return m.messy(f"{front} {body}".strip()), [], m.plan("zones", filters, label), ""


def zone_news(m: Any) -> Made:
    """구역 하나에 무슨 일이 있었는지. 등급이나 상태를 짐작해 넣지 않는다."""
    zone = f"구역{m.r.randint(1, 12)}"
    when = m.r.choice(("", "", "오늘", "어제", "이번 주에", "요 며칠", "밤새"))
    i = m.r.randrange(5)
    said = (
        lambda: f"{zone}에 {when} 무슨 {m.r.choice(('일 있었어?', '일이 있었나요?', '알림 떴어?', '알림이 왔어요?'))}",
        lambda: f"{when} {zone}에서 {m.r.choice(('뜬 알림', '울린 알림', '올라온 알림', '생긴 알림'))} {m.r.choice(('다 보여줘', '훑어볼게요', '쭉 알려줘', '한 번에 보여줘'))}",
        lambda: f"{zone} {m.r.choice(('담당인데', '맡고 있는데', '앞에 와 있는데'))} {when} {m.r.choice(('나온 알림 좀 줘', '알림 온 거 있어?', '볼 알림 있나요?'))}",
        lambda: f"{when} {zone} {m.r.choice(('소식', '상황'))} 알림으로 {m.r.choice(('보여줘', '알려줘', '정리해줘'))}",
        lambda: f"{when} 알림 가운데 {zone} {m.r.choice(('것만 볼래', '거 골라줘', '것만 추려줘', '거 있나 봐줘'))}",
    )[i]()
    question = " ".join(said.split())
    return m.messy(question), [], m.plan("events", {"zone_id": zone}, f"{zone}의 알림"), f"news{i}|{question.split()[-1]}"


# 맡은 사람 -> {종류: (개수, 함수)}. 종류 이름은 서로 달라야 한다
TOPICS: dict[str, dict[str, tuple[int, Callable[[Any], Made]]]] = {
    "giyeop": {"object_state": (180, object_state), "similar_object": (80, similar_object), "zone_list": (80, zone_list), "zone_news": (60, zone_news)},
}
MAKERS = {kind: make for kinds in TOPICS.values() for kind, (_, make) in kinds.items()}
