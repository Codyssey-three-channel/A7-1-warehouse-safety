"""로컬 소형 LLM 조회(F-12a) 안전 allowlist 쿼리 실행기 (Q19, Q39).

- LLM이 임의 SQL 문자열을 실행하지 못하게 막고, 구조화된 JSON 조회 계획만 검증한다.
- 원본 테이블(events/zones/inspections)이 아닌 최소 노출 읽기 전용 뷰(v_llm_*)만 조회해
  PostgreSQL `llm_ro` 계정 권한 정책(post_migrate_hardening.sql)과 100% 일치시킨다.
- 허용 뷰/컬럼 allowlist + site_id 강제 필터 + 파라미터 바인딩 + LIMIT 100 상한.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop backend/app/services/llm_query.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
# - cho backend/app/text_to_sql.py 264~325행 (커밋 108dc32): 질문으로 기록 찾기. LLM이 SQL을 쓰지 않고 조회 계획만 만든다.

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Collection
from typing import Any

from sqlalchemy import DateTime, bindparam, text
from sqlalchemy.orm import Session

from app.services.date_range import Period
from app.services.glossary import OBJECT_NAMES

# quiet: 받아 주지만 공통 지시문의 조건 목록에는 적지 않는 것. 목록을 바꾸면 상관없는 질문의 답까지 달라진다 (docs/llm_connection.md 5절)
ALLOWED_TABLES: dict[str, dict[str, Any]] = {
    "events": {
        "view": "v_llm_events",
        "select_cols": ("id", "title", "alert_level", "inspection_verdict", "action_status", "occurrence_count", "opened_at"),
        "filters": {"alert_level", "action_status", "inspection_verdict", "absence_subtype", "zone_id", "object_class"},
        "time": ("opened_at", "알림이 생긴 시각 기준"),
    },
    "zones": {
        "view": "v_llm_zones",
        "select_cols": ("id", "name", "is_priority_safety", "is_active", "version"),
        "filters": {"zone_id", "is_active", "is_priority_safety"},
        "quiet": {"zone_id"},
        "columns": {"zone_id": "id"},  # 조건 이름과 열 이름이 다른 것
    },
    "inspections": {
        "view": "v_llm_inspections",
        "select_cols": ("id", "camera_id", "is_available", "observation_status", "inspection_verdict", "error_code", "captured_at"),
        "filters": {"is_available", "observation_status", "inspection_verdict", "zone_id", "camera_id", "object_class"},
        "quiet": {"zone_id", "object_class"},
        "time": ("captured_at", "사진을 찍은 시각 기준"),
    },
}


def as_list(value: Any) -> list[Any]:
    """조건 값은 하나일 수도 있고 목록일 수도 있다."""
    return value if isinstance(value, list) else [value]


def listed_filters(table: str) -> set[str]:
    """LLM에 알려 주는 조건."""
    return ALLOWED_TABLES[table]["filters"] - ALLOWED_TABLES[table].get("quiet", set())


LLM_VIEW_DDL: tuple[tuple[str, str], ...] = (
    (
        "v_llm_events",
        """
        SELECT id, site_id, zone_id, alert_level, action_status, human_reason,
               inspection_verdict, absence_subtype, title, occurrence_count,
               opened_at, acknowledged_at, resolved_at, object_classes
        FROM events
        """,
    ),
    (
        "v_llm_zones",
        """
        SELECT id, site_id, line_id, camera_id, name, is_priority_safety, is_active, version
        FROM zones
        """,
    ),
    (
        "v_llm_inspections",
        """
        SELECT id, site_id, camera_id, zone_id, captured_at, observation_status,
               inspection_verdict, is_available, error_code, calibration_missing,
               model_id, model_version, object_verdicts
        FROM inspections
        """,
    ),
)

FORBIDDEN_KEYWORDS = ("drop ", "delete ", "update ", "insert ", "alter ", "truncate ", ";--", "union select")


def ensure_llm_ro_views(bind) -> None:
    """SQLite 로컬 개발/테스트 DB에서도 PostgreSQL과 동일한 v_llm_* 뷰 계약을 보장한다."""
    with bind.begin() as conn:
        for view_name, select_sql in LLM_VIEW_DDL:
            conn.execute(text(f"DROP VIEW IF EXISTS {view_name}"))
            conn.execute(text(f"CREATE VIEW {view_name} AS {select_sql}"))


class Aliases:
    """외부로 나가는 질문에서 우리 이름을 "구역1", "사람1" 같은 별칭으로 바꾸고, 돌아온 계획의 별칭을 id로 되돌린다."""

    def __init__(self, names: dict[str, list[tuple[str, str]]]) -> None:
        """names: 별칭 머리말 -> [(이름, id)]"""
        self._pairs = [(n, f"{kind}{i}") for kind, rows in names.items() for i, (n, _) in enumerate(rows, 1) if n.strip()]
        self._pairs.sort(key=lambda p: -len(p[0]))  # 긴 이름부터 바꿔야 짧은 이름이 일부만 바꾸지 않는다
        self._names = {f"{kind}{i}": n for kind, rows in names.items() for i, (n, _) in enumerate(rows, 1)}
        self._ids = {f"{kind}{i}": rid for kind, rows in names.items() for i, (_, rid) in enumerate(rows, 1)}

    def hide(self, text_: str) -> str:
        if not self._pairs:
            return text_
        by_name = {n.casefold(): a for n, a in self._pairs}
        pattern = "|".join(re.escape(n) for n, _ in self._pairs)
        return re.sub(pattern, lambda m: by_name[m.group(0).casefold()], text_, flags=re.IGNORECASE)

    def show(self, text_: str) -> str:
        """우리 화면에 보일 글의 별칭을 이름으로 되돌린다."""
        return re.sub(r"[가-힣]+?\d+", lambda m: self._names.get(m.group(0), m.group(0)), text_)

    def restore(self, plan: dict[str, Any]) -> dict[str, Any]:
        if isinstance(plan.get("summary_ko"), str):
            plan = {**plan, "summary_ko": self.show(plan["summary_ko"])}
        filters = plan.get("filters")
        if not isinstance(filters, dict):
            return plan
        def restore_value(v: Any) -> Any:
            if isinstance(v, str):
                return self._ids.get(v, v)
            if isinstance(v, list):
                return [restore_value(x) for x in v]
            return v

        return {**plan, "filters": {k: restore_value(v) for k, v in filters.items()}}


class OwnObjects:
    """사업장에서 직접 이름을 정한 물건 (B10)을 묻는 질문. LLM은 정해 둔 물건 이름만 알므로 질문에 없는 아는 물건으로 바꿔 묻고, 돌아온 계획에서 되돌린다.

    직접 정한 이름이 외부 LLM으로 나가지 않는 효과도 있다.
    """

    def __init__(self, names: dict[str, str], question: str) -> None:
        """names: 사람이 부르는 이름 -> 저장한 물건 이름"""
        self.known = frozenset(names.values())
        self._swap: dict[str, tuple[str, str, str]] = {}  # 저장한 이름 -> (대신 쓰는 종류, 대신 쓰는 말, 사람이 쓴 말)
        spaced = {r"\s*".join(map(re.escape, "".join(n.split()))): own for n, own in names.items() if n.strip()}
        self._find = [(re.compile(p, re.IGNORECASE), own) for p, own in sorted(spaced.items(), key=lambda x: -len(x[0]))]
        rest, said = question, {}
        for pattern, own in self._find:  # 긴 이름부터. "공구함"이 "파란 공구함"의 일부를 바꾸지 않게 한다
            if m := pattern.search(rest):
                said.setdefault(own, m.group(0))
                rest = pattern.sub(" ", rest)
        plain = "".join(rest.split()).casefold()
        free = [(c, n[0]) for c, n in OBJECT_NAMES.items() if c != "person" and not any("".join(x.split()) in plain for x in n)]
        for (own, word), (cls, name) in zip(said.items(), free):
            self._swap[own] = (cls, name, word)

    def hide(self, text_: str) -> str:
        for pattern, own in self._find:
            if own in self._swap:
                text_ = pattern.sub(self._swap[own][1], text_)
        return text_

    def restore(self, plan: dict[str, Any]) -> dict[str, Any]:
        if not self._swap:
            return plan
        plan = dict(plan)
        for key in ("summary_ko", "reason"):
            if isinstance(plan.get(key), str):
                for cls, name, word in self._swap.values():
                    plan[key] = re.sub(rf"{re.escape(name)}|{cls}", lambda _, w=word: w, plan[key])
        if isinstance(plan.get("unknown_terms"), list):
            back = {name: word for _, name, word in self._swap.values()}
            plan["unknown_terms"] = [back.get(t, t) if isinstance(t, str) else t for t in plan["unknown_terms"]]
        filters = plan.get("filters")
        if isinstance(filters, dict) and "object_class" in filters:
            back = {cls: own for own, (cls, _, _) in self._swap.items()}
            v = filters["object_class"]
            swapped = [back.get(x, x) if isinstance(x, str) else x for x in as_list(v)]
            plan["filters"] = {**filters, "object_class": swapped if isinstance(v, list) else swapped[0]}
        return plan


def _iso_or_none(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    return str(value)


def _without_date_excuse(summary: str, words: str) -> str:
    """LLM이 적은 "지난주 조건은 적용하지 못함"을 지운다. 날짜는 서버가 거른다. 날짜 말고 다른 조건도 적은 문장은 남긴다."""
    date = "|".join(re.escape(w) for w in sorted(words.split(), key=len, reverse=True))
    kept = []
    for part in re.split(r"(?<=[.)])\s*|(?=\()", summary):
        rest = re.sub(rf"{date + '|' if date else ''}날짜|기간|이후|이전|부터|까지|동안|조건[은을]?|적용하지 (?:못함|못했습니다|않음)|[\s.,()~]", "", part)
        if rest or "적용하지" not in part:
            kept.append(part)
    return " ".join(p.strip() for p in kept if p.strip())


# 점검 기록에서 이 판정은 이 관측 상태와만 함께 저장된다 (inspection_service.py). 다른 상태와 묶어 찾으면 기록이 있어도 늘 0건이다
_ONLY_WITH = {"INSPECTION_UNAVAILABLE": "NOT_DETECTED", "NEEDS_REVIEW": "AMBIGUOUS"}


def fix_never_stored(plan: dict[str, Any]) -> None:
    """저장되는 일이 없는 조건을 고친다. 판정을 남기고 관측 상태를 뺀다. 알림에는 "정상"이 없으므로 점검 기록에서 찾는다."""
    filters = plan.get("filters")
    if plan.get("reject") is True or not isinstance(filters, dict):
        return
    verdict, note = filters.get("inspection_verdict"), ""
    if plan.get("table") == "events" and verdict == "NORMAL" and set(filters) <= ALLOWED_TABLES["inspections"]["filters"]:
        plan["table"], note = "inspections", "알림에는 정상이 없어 점검 기록에서 찾음"
    elif plan.get("table") == "inspections" and isinstance(verdict, str) and verdict in _ONLY_WITH:
        if _ONLY_WITH[verdict] not in as_list(filters.get("observation_status", _ONLY_WITH[verdict])):
            del filters["observation_status"]
            note = "함께 저장되지 않는 관측 상태 조건은 뺌"
    if note:
        plan["summary_ko"] = f"{plan.get('summary_ko') or ''} ({note})".strip()


# "다 괜찮아?"처럼 안심해도 되는지 묻는 말. 정상 기록만 보여 주면 문제가 있어도 없어 보인다
# "괜찮은 소화기", "클린룸"처럼 뒤의 말을 꾸미거나 다른 말의 일부인 것은 뺀다
_ALL_WELL = re.compile(
    r"(?:괜찮(?!은(?!\s*(?:가|거|건|것|지|편)))|(?:이상|문제|별\s*일)(?:은|는|이|도)?\s*없(?!던|는|은)|클린(?!룸)|깨끗|멀쩡|제자리|제대로(?!\s*된)"
    r"|정상(?:이|인(?=\s*(?:가|거|건|것|지))|적(?!인\s))|잘\s*(?:켜|되|돼|돌|작동|있|나오|나와|보이))[^.!?]*(?:지|나|가|까|아|어|야|요|니|죠)\s*[?.!]*\s*$"
    r"|잘\s*나와\s*[?.!]*\s*$"  # "잘 나와?"는 끝이 위의 어미가 아니다
)
# "뭐부터 할까?"처럼 무엇이 급한지 묻는 말. "뭐부터 배워야 해?"처럼 할 일이 아닌 것은 뺀다
_WHAT_FIRST = re.compile(
    r"(?:뭐|뭘|무엇|무얼|어디|어느\s*(?:것|곳|구역))\s*(?:부터|[을를]?\s*먼저)\s*(?:$|[?.!]|하|해|할|한|볼|봐|보|갈|가|처리|확인|챙|점검|손|치우|치워|고치|고쳐|살피|살펴|살필|돌)"
    r"|우선\s*순위(?:\s*(?:별|대로|순)|\s*[을를]?\s*(?:알려|보여|정해|뭐|$|[?.!]))|급한\s*(?:것|거|순|일)"
)
# 허락이나 처리를 바라는 말, 개수나 목록을 달라는 말, 현장 상태가 아닌 것을 묻는 말은 그대로 둔다.
# 허락은 "꺼도", "해도"처럼 동작에 붙은 "도"다. "지금도", "카메라도"는 허락이 아니다
_OTHER_ASK = re.compile(
    r"[아어해여워와켜꺼써가서쳐져춰둬놔봐내겨려셔돼되껴펴혀뤄빼깨매대세떼]도\s*(?:괜찮|되|돼)|처리\s*해(?:\s*(?:줘|주|라)|\s*[.!]*$)"
    r"|바꾸|바꿔|수정|삭제|지워|변경|종결|몇|기록|목록|비율|점검해|얼마|방법|어디서|구매|구입|추천"
)
_SHORT = 25  # 띄어쓰기를 뺀 글자 수. 긴 질문에는 다른 사정이 섞여 있어 LLM의 답을 그대로 쓴다
_NOT_DONE = ["ALERT_OPEN", "ACKNOWLEDGED", "IN_PROGRESS", "POST_ACTION_PENDING"]
# 카메라 상태를 묻는 말. "카메라1 소화기 제자리 있어?"의 카메라는 어디를 말하는 것이라 알림을 찾는다
_CAMERA_STATE = re.compile(
    r"카메라\s*\d*\s*(?:들)?\s*(?:은|는|이|가|도)?\s*(?:(?:화면|렌즈|연결|상태)(?:은|는|이|가|도)?\s*)?(?:(?:다|모두|전부|지금|계속)\s*)*"
    r"(?:잘|제대로|정상|괜찮|(?:이상|문제)(?:은|는|이|도)?\s*없|멀쩡|깨끗|켜|꺼|작동|나오|나와|보이|돌)"
)
_CAMERA_WORDS = re.compile(r"켜|찍|화면|렌즈|녹화|촬영")  # 카메라라고 하지 않아도 카메라를 말하는 것
_THINGS = re.compile("|".join(["물건", "적재", *(r"\s*".join(n.split()) for names in OBJECT_NAMES.values() for n in names)]))


# 조회 화면은 읽기만 한다. "삭제해줘", "정상으로 처리해"처럼 바꿔 달라는 말은 LLM에 묻지 않고 서버가 먼저 거절한다 (이슈 65).
# 그대로 두면 LLM에 따라 관련 알림을 보여 주어 처리된 줄로 오해할 수 있다
_CHANGE = re.compile(
    r"(?:(?:삭제|수정|변경|등록|입력|승인|반려|종결|초기화|설정|지정|처리|표시|적용|해제)(?:[을를]|도|만|부터)?\s*(?:좀\s*)?"
    r"(?:해\s*(?:줘|주세|주십|주시|주실|주겠|줄\s*(?:수|래)|달라|(?:놔|놓아|둬)\s*(?:줘|주|라|요?\s*[.!]*$)|두세|라|요?\s*[.!?~]*$)|하세요|하십시오|합시다|하자|바랍니다|바람|부탁|해야\s*(?:합니다|해요|돼요|됩니다)|(?:이|가)?\s*필요(?:합니다|해요?|함)?\s*[.!]*$)"
    r"|(?:바꿔|고쳐|지워|없애|넘겨|돌려|꺼|켜|올려|낮춰|높여|늘려|줄여|맞춰)\s*(?:줘|주세|주십|주시|주실|주겠|줄\s*(?:수|래)|달라|(?:놔|놓아|둬)\s*(?:줘|주|라|요?\s*[.!]*$)|두세|라\s*[.!]*$|요?\s*[.!]*$))"
)
# "처리해 줘야 할 알림 보여줘"처럼 찾아 달라는 말로 끝나면 조회다. "최신순으로 바꿔줘"는 자료가 아니라 보여 주는 모양이다
_LOOK = re.compile(r"(?:보여|알려|찾아|조회|검색|뽑아|출력|불러|확인\s*(?:해|하|좀)|몇|얼마|어디|언제|무엇|뭐|(?<!수 )있(?:어|나|는지))[^,.!?]{0,12}[.!?~]*\s*$|(?:목록|리스트|내역|현황)\s*[.!?~]*$|순서|순으로|정렬|표로|그래프")
CHANGE_REFUSED = "이 화면은 기록을 찾아 보기만 합니다. 아무것도 바꾸지 않았습니다. 알림은 '안전 알림 목록'에서 처리하고, 구역과 설정은 해당 화면에서 바꿔 주세요."


def asks_to_change(question: str) -> bool:
    """자료나 설정을 바꿔 달라는 말인지 본다. 애매하면 False를 돌려주어 LLM이 답하게 한다."""
    return bool(_CHANGE.search(question)) and not _LOOK.search(question)


# "제일 문제가 되는 물건이 뭐야?", "어디가 계속 말썽이지?"처럼 알림이 많은 물건이나 구역을 묻는 말.
# "가장 최근 알림"은 순위가 아니고, "물건이 제일 많은 곳"은 재고를 묻는 말이라 뺀다
_MOST = re.compile(r"(?:제일|가장|젤)\s*(?:많|자주|잦|문제|말썽|골치)|(?:많|잦)(?:은|이|아|나)|자주|계속|자꾸|되풀이|순위(?!\s*별)")
_HOT_SPOT = re.compile(r"우범|상습|다발\s*(?:구역|지역|지점|장소)")
_TROUBLE = re.compile(r"알림|알람|경고|이벤트|문제|말썽|골치|이탈|걸침|걸친|걸쳐|걸려|걸리|걸린|위반|사고|발생|울리|울려|울린|넘어|넘는|넘은|벗어|밖으로|나와\s*있|없어지|없어진|사라")
_RANK_ZONE = re.compile(r"어디|곳|구역(?!\s*\d)|장소|자리|위치|지점|우범")  # "구역1"은 이름을 가린 별칭이다
_RANK_OBJECT = re.compile(r"물건|물품|품목|뭐|뭘|뭔|무엇|무슨|어떤\s*(?:것|거|게)")
_NOT_RANK = re.compile(r"누가|누구|담당|직원|언제|요일|시간|시각|시에|왜|이유|원인|까닭|비교|보다|카메라|점검|사진|기록|적(?:은|게|어)|덜\s|몇|순서|방법|어떻게|뭐\s*(?:부터|하|할|해)|종류별|구역별")
_SAID = {  # 질문에 이런 말이 없으면 LLM이 지어낸 조건이다. 남겨 두면 일부만 세어 순위가 틀린다
    "alert_level": re.compile(r"우선|중요|주의|확인\s*필요|급한|급하|심각|위험"),
    "action_status": re.compile(r"처리|종결|해결|미결|남은|남아|조치|확인|오탐|치우|치운|치워|방치|안\s*끝|끝나|열린|열려"),
    "inspection_verdict": re.compile(r"이탈|걸침|걸친|걸쳐|넘어|넘는|넘은|벗어|밖|없어|사라|비어|빠진|부재"),
    "absence_subtype": re.compile(r"없어|사라|비어|빠진|부재"),
}


def _ranked_by(question: str) -> str | None:
    """무엇의 순위를 묻는지. 순위를 묻는 말이 아니면 None."""
    most = _HOT_SPOT.search(question) or _MOST.search(question)
    if not most or _NOT_RANK.search(question) or len("".join(question.split())) > 40:
        return None
    if not _HOT_SPOT.search(question) and not _TROUBLE.search(question):
        return None
    # "말통이 제일 많이 넘는 곳"처럼 뒤에 오는 말이 답이다. 없으면 "어디가 제일 말썽이지"처럼 바로 앞의 말을 본다
    found = [(m.start(), kind) for kind, p in (("zones", _RANK_ZONE), ("objects", _RANK_OBJECT)) for m in p.finditer(question)]
    after, before = [f for f in found if f[0] >= most.start()], [f for f in found if f[0] < most.start()]
    return min(after)[1] if after else max(before)[1] if before else None


def answer_ranking(plan: dict[str, Any], question: str) -> bool:
    """알림이 많은 순서를 묻는 말이면 알림 전체를 세게 한다. 사람이 말한 조건만 남기고, 세는 것은 _event_totals가 한다."""
    by = _ranked_by(question)
    if not by:
        return False
    given = plan.get("filters")
    given = given if isinstance(given, dict) else {}
    filters = {k: v for k, v in given.items() if k in ("zone_id", "object_class") or (k in _SAID and _SAID[k].search(question))}
    summary = f"알림이 많이 난 {'구역' if by == 'zones' else '물건'} 순서"
    if "action_status" not in filters:
        filters["action_status"] = [*_NOT_DONE, "RESOLVED"]
        summary += " (오탐으로 정한 알림은 뺌)"
    plan.update(reject=False, table="events", filters=filters, limit=50, summary_ko=summary, rank_by=by)
    if isinstance(plan.get("unknown_terms"), list):  # 서버가 알아들은 말은 되묻지 않는다
        plan["unknown_terms"] = [t for t in plan["unknown_terms"] if not (isinstance(t, str) and _HOT_SPOT.search(t))]
    return True


def answer_everyday(plan: dict[str, Any], question: str, has_period: bool) -> None:
    """"다 괜찮아?"와 "뭐부터 할까?"는 LLM마다 답이 다르다. 문제가 있는 것과 급한 것을 찾도록 서버가 조건을 정한다 (이슈 82).

    조건을 서버가 정하고 읽기만 하므로 LLM이 거절했어도 조회한다. 구역, 카메라, 물건 조건과 모르는 말은 그대로 둔다.
    """
    for key in ("urgent_first", "count_open_outside", "rank_by"):  # 서버만 정한다. LLM이 보내면 기간 조건이 사라질 수 있다
        plan.pop(key, None)
    if answer_ranking(plan, question):
        return
    if _OTHER_ASK.search(question) or len("".join(question.split())) > _SHORT:
        return
    well, first = _ALL_WELL.search(question), _WHAT_FIRST.search(question)
    if not (well or first):
        return
    given = plan.get("filters")
    given = given if isinstance(given, dict) else {}
    camera = bool(well) and "object_class" not in given and not _THINGS.search(question) and bool(
        _CAMERA_STATE.search(question) or (("camera_id" in given or "is_available" in given) and _CAMERA_WORDS.search(question))
    )
    keep = ("zone_id", "camera_id") if camera else ("zone_id", "object_class")
    filters: dict[str, Any] = {k: given[k] for k in keep if k in given}
    if camera:
        filters["is_available"] = False
        table, summary = "inspections", "카메라가 점검하지 못한 기록. 없으면 끊긴 적이 없음"
    else:
        table, summary = "events", "아직 처리가 끝나지 않은 알림을 급한 것부터" if first or not has_period else "그때 생긴 알림"
        if first or not has_period:  # "밤새 괜찮았어?"는 이미 처리한 것까지 보여 준다
            filters["action_status"] = list(_NOT_DONE)
        if "camera_id" in given:
            summary += " (카메라 조건은 알림에 적용하지 못해 모든 카메라의 알림)"
    urgent = not camera and "action_status" in filters
    plan.update(reject=False, table=table, filters=filters, limit=50, summary_ko=summary, urgent_first=urgent)
    if not camera and not urgent:  # 그때 것만 보여 주므로, 그 밖에 남은 알림은 건수를 알린다
        plan["count_open_outside"] = True


def _event_totals(db: Session, view: str, where: str, params: dict[str, Any], times: list[Any]) -> dict[str, Any]:
    """목록은 100건까지만 보여 주므로 전체 건수와, 어느 구역과 물건이 많은지를 따로 센다."""

    def count_by(column: str) -> list[tuple[Any, int]]:
        sql = text(f"SELECT {column}, COUNT(*) FROM {view} WHERE {where} GROUP BY {column}").bindparams(*times)
        return [(k, int(n)) for k, n in db.execute(sql, params).all()]

    def top(counts: dict[str, int]) -> list[dict[str, Any]]:
        return [{"name": k, "count": n} for k, n in sorted(counts.items(), key=lambda x: (-x[1], x[0]))[:3]]

    names = {k: v for k, v in db.execute(text("SELECT id, name FROM v_llm_zones WHERE site_id = :site_id"), {"site_id": params["site_id"]}).all()}
    zones: dict[str, int] = {}
    for zone_id, n in count_by("zone_id"):
        name = names.get(zone_id, zone_id)
        zones[name] = zones.get(name, 0) + n
    objects: dict[str, int] = {}
    for classes, n in count_by("object_classes"):
        for cls in {c for c in (classes or "").split(",") if c}:  # 한 알림에 물건이 여럿이면 저마다 센다
            label = OBJECT_NAMES[cls][0] if cls in OBJECT_NAMES else cls
            objects[label] = objects.get(label, 0) + n
    return {"count": sum(zones.values()), "zones": top(zones), "objects": top(objects)}


def validate_and_execute_plan(db: Session, site_id: str, prompt: str, plan: dict[str, Any], period: Period | None = None, own_objects: Collection[str] = ()) -> dict[str, Any]:
    low_prompt = prompt.lower()
    if any(kw in low_prompt for kw in FORBIDDEN_KEYWORDS):
        return {
            "valid": False,
            "error": "보안 정책: DDL/DML/다중 SQL 문장 키워드는 허용되지 않습니다(읽기 전용 SELECT 계획만 허용).",
            "applied_plan": None,
            "rows": [],
        }

    if plan.get("reject") is True:
        reason = str(plan.get("reason") or "POLICY_BLOCK")
        return {
            "valid": False,
            "error": f"보안/정책 정책에 의해 조회 요청이 차단되었습니다 ({reason}).",
            "applied_plan": None,
            "rows": [],
        }

    table = str(plan.get("table") or "").lower()
    if not table:  # 거절한 것이 아니라 무엇을 찾을지 고르지 못한 답이다. 막은 것처럼 보이지 않게 한다
        return {
            "valid": False,
            "unclear": True,
            "error": "무엇을 찾을지 알아듣지 못했습니다. 알림, 구역, 점검 기록 가운데 하나를 넣어 다시 물어 주세요. 예: \"아직 처리 안 된 알림\", \"지난주 소화기 알림\", \"오늘 카메라 점검 불가 기록\"",
            "applied_plan": None,
            "rows": [],
        }
    if table not in ALLOWED_TABLES:
        return {
            "valid": False,
            "error": f"allowlist에 없는 테이블입니다: {table!r} (허용: {sorted(ALLOWED_TABLES)})",
            "applied_plan": None,
            "rows": [],
        }

    spec = ALLOWED_TABLES[table]
    view_name = spec["view"]
    select_cols = ", ".join(spec["select_cols"])
    raw_filters = plan.get("filters") or {}
    if not isinstance(raw_filters, dict):
        return {"valid": False, "error": "filters는 JSON 객체여야 합니다.", "applied_plan": None, "rows": []}

    where_clauses = ["site_id = :site_id"]
    params: dict[str, Any] = {"site_id": site_id}
    sanitized_filters: dict[str, Any] = {}
    no_names_yet: str | None = None  # 물건 이름을 적기 전의 점검 기록을 세는 조건
    for k, v in raw_filters.items():
        if table == "inspections" and k == "inspection_verdict" and "object_class" in raw_filters and v:
            # 사진 전체의 판정은 가장 심한 것 하나다. 물건을 함께 물으면 아래에서 그 물건의 판정으로 찾는다
            if any(not isinstance(x, str) for x in as_list(v)):
                return {"valid": False, "error": f"쓸 수 없는 조건 값입니다: {table}.{k}", "applied_plan": None, "rows": []}
            sanitized_filters[k] = v
            continue
        if k not in spec["filters"]:
            return {"valid": False, "error": f"허용되지 않는 필터 컬럼입니다: {table}.{k}", "applied_plan": None, "rows": []}
        values = as_list(v)  # 구역·카메라·상태를 여러 개 한 번에 묻기 (#73)
        if not values:
            return {"valid": False, "error": f"빈 조건입니다: {table}.{k}", "applied_plan": None, "rows": []}
        if any(not isinstance(x, (str, bool)) for x in values):  # DB 오류가 나기 전에 막는다
            return {"valid": False, "error": f"쓸 수 없는 조건 값입니다: {table}.{k}", "applied_plan": None, "rows": []}
        if k == "object_class":  # 한 알림이나 점검에 물건이 여럿일 수 있다
            if any(not isinstance(x, str) or (x not in OBJECT_NAMES and x not in own_objects) for x in values):
                return {"valid": False, "error": f"모르는 물건 종류입니다: {v}", "applied_plan": None, "rows": []}
            # 직접 정한 이름의 _가 아무 글자나 뜻하지 않게 한다
            values = [re.sub(r"([!%_])", r"!\1", x) for x in values]
            column, forms = "object_classes", [f"%,{x},%" for x in values]
            if table == "inspections":
                # 사진 하나에 물건이 여럿이라 판정과 물건을 짝지어 찾는다. 따로 찾으면 다른 물건의 판정이 섞인다
                column = "object_verdicts"
                forms = [f"%,{v_}:{x},%" for v_ in as_list(raw_filters.get("inspection_verdict", "")) for x in values]
                no_names_yet = "object_verdicts IS NULL"
            likes = []
            for i, form in enumerate(forms):
                likes.append(f"{column} LIKE :f_{k}_{i} ESCAPE '!'")
                params[f"f_{k}_{i}"] = form
            where_clauses.append(f"({' OR '.join(likes)})")
            if no_names_yet:
                named = where_clauses[-1]
        elif len(values) == 1:
            where_clauses.append(f"{spec.get('columns', {}).get(k, k)} = :f_{k}")
            params[f"f_{k}"] = values[0]
        else:
            names = []
            for i, x in enumerate(values):
                names.append(f":f_{k}_{i}")
                params[f"f_{k}_{i}"] = x
            where_clauses.append(f"{spec.get('columns', {}).get(k, k)} IN ({', '.join(names)})")
        sanitized_filters[k] = v

    limit = max(1, min(100, int(plan.get("limit", 50))))
    params["limit"] = limit

    period = period or Period()
    summary = _without_date_excuse(str(plan.get("summary_ko") or ""), period.words)
    not_applied, applied_period = list(period.not_applied), None
    times = []
    if period.found and "time" in spec:
        column, basis = spec["time"]
        for key, op, value in (("t_from", ">=", period.start), ("t_to", "<", period.end)):
            if value:
                where_clauses.append(f"{column} {op} :{key}")
                params[key] = value.astimezone(dt.timezone.utc)
                times.append(bindparam(key, type_=DateTime(timezone=True)))
        applied_period = {"label": period.label(), "basis": basis}
        summary += f" (기간 {period.label()}, {basis})"
    elif period.found:
        not_applied.append(period.words)
    if not_applied:
        summary += f" (날짜 조건은 적용하지 못함: {', '.join(not_applied)})"

    if no_names_yet:
        others = " AND ".join(no_names_yet if c == named else c for c in where_clauses)
        if db.execute(text(f"SELECT 1 FROM {view_name} WHERE {others} LIMIT 1").bindparams(*times), {k: v for k, v in params.items() if k != "limit" and not k.startswith("f_object_class_")}).first():
            summary += " (물건 이름을 적기 전의 오래된 점검 기록은 빠져 있음)"

    open_outside = None
    if table == "events" and plan.get("count_open_outside") and times:
        # 기간 조건만 뒤집어, 같은 구역·물건의 처리가 끝나지 않은 알림이 그 밖에 몇 건인지 센다
        in_period = [c for c in where_clauses if c.endswith((" :t_from", " :t_to"))]
        others = [c for c in where_clauses if c not in in_period]
        open_names = {f"open_{i}": x for i, x in enumerate(_NOT_DONE)}
        others.append(f"action_status IN ({', '.join(':' + n for n in open_names)})")
        others.append(f"NOT ({' AND '.join(in_period)})")
        count_sql = text(f"SELECT COUNT(*) FROM {view_name} WHERE {' AND '.join(others)}").bindparams(*times)
        open_outside = int(db.execute(count_sql, {**{k: v for k, v in params.items() if k != "limit"}, **open_names}).scalar_one())
        if open_outside:
            summary += f" (이 기간 밖의 처리가 끝나지 않은 알림 {open_outside}건)"

    order = f"{spec['time'][0]} DESC" if "time" in spec else "name"  # "최근 20건"이 정말 최근 것이 되게 한다
    sort = "newest" if "time" in spec else "name"  # 화면이 "최근"과 "급한 것부터"를 가려 적는다
    if table == "events" and plan.get("urgent_first"):  # 급한 것부터, 같으면 오래 기다린 것부터
        sort = "urgent"
        order = "CASE alert_level WHEN 'PRIORITY' THEN 0 WHEN 'NEEDS_REVIEW' THEN 1 ELSE 2 END, opened_at"
    sql = text(f"SELECT {select_cols} FROM {view_name} WHERE {' AND '.join(where_clauses)} ORDER BY {order} LIMIT :limit").bindparams(*times)
    rows_raw = list(db.execute(sql, params).mappings().all())

    rows: list[dict[str, Any]] = []
    for r in rows_raw:
        if table == "events":
            rows.append(
                {
                    "id": r["id"],
                    "title": r["title"],
                    "alert_level": r["alert_level"],
                    "verdict": r["inspection_verdict"],
                    "action_status": r["action_status"],
                    "occurrence_count": int(r["occurrence_count"]) if r["occurrence_count"] is not None else 0,
                    "opened_at": _iso_or_none(r["opened_at"]),
                }
            )
        elif table == "zones":
            rows.append(
                {
                    "id": r["id"],
                    "name": r["name"],
                    "is_priority_safety": bool(r["is_priority_safety"]),
                    "is_active": bool(r["is_active"]),
                    "version": int(r["version"]) if r["version"] is not None else 1,
                }
            )
        elif table == "inspections":
            rows.append(
                {
                    "id": r["id"],
                    "camera_id": r["camera_id"],
                    "is_available": bool(r["is_available"]),
                    "observation_status": r["observation_status"],
                    "verdict": r["inspection_verdict"],
                    "error_code": r["error_code"],
                    "captured_at": _iso_or_none(r["captured_at"]),
                }
            )

    return {
        "valid": True,
        "error": None,
        "applied_plan": {
            "table": table,
            "view": view_name,
            "site_id_enforced": site_id,
            "filters": sanitized_filters,
            "period": applied_period,
            "limit": limit,
            "order": sort,
            "rank_by": plan.get("rank_by") if table == "events" else None,
            "summary_ko": summary.strip(),
        },
        "row_count": len(rows),
        "open_outside_period": open_outside,
        "totals": _event_totals(db, view_name, " AND ".join(where_clauses), {k: v for k, v in params.items() if k != "limit"}, times) if table == "events" else None,
        "rows": rows,
    }
