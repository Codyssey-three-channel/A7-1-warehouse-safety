"""질문에 적힌 날짜를 조회 기간으로 바꾼다 (통합 명세 5.6). 날짜 계산은 LLM에 맡기지 않는다. 한국 시간 기준이다."""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException

KST = ZoneInfo("Asia/Seoul")
Span = tuple[dt.datetime, dt.datetime]  # 시작 이상, 끝 미만

_WORDS = {"일주일": "7일", "이주일": "14일", "보름": "15일", "한달": "1개월", "두달": "2개월", "세달": "3개월", "하루": "1일", "이틀": "2일", "사흘": "3일", "한시간": "1시간", "두시간": "2시간"}
_LAST = r"(?:지난|저번)"
_THIS_YEAR, _LAST_YEAR = "올해|금년", "작년|지난해"
_YEAR = rf"(?:(?P<y>\d{{4}})\s*년|(?P<r>{_THIS_YEAR}|{_LAST_YEAR}))"
_RULES: tuple[tuple[str, str], ...] = (
    ("ymd", r"(?P<y>\d{4})\s*[-./]\s*(?P<m>\d{1,2})\s*[-./]\s*(?P<d>\d{1,2})(?:\s*일)?(?!\d)"),
    ("ymd", rf"(?:{_YEAR}\s*)?(?P<m>\d{{1,2}})\s*월\s*(?P<d>\d{{1,2}})\s*일"),
    ("ymd", r"(?<![\w./-])(?P<m>0?[1-9]|1[0-2])/(?P<d>\d{1,2})(?![\d/])"),
    ("month_day", rf"(?P<w>이번\s*달|이달|금월|{_LAST}\s*달)\s*(?P<d>\d{{1,2}})\s*일"),
    ("month", rf"{_YEAR}\s*(?P<m>\d{{1,2}})\s*월"),
    ("quarter", rf"(?:{_YEAR}\s*)?(?P<q>[1-4])\s*분기"),
    ("near_quarter", rf"(?P<w>이번|{_LAST})\s*분기"),
    ("half", rf"(?:{_YEAR}\s*)?(?P<h>상|하)반기"),
    ("ago", r"(?P<n>\d+)\s*(?P<u>시간|일|주일|주|개월|달|년)\s*전"),
    ("recent", r"(?:최근|지난|요)\s*(?P<n>\d+)\s*(?P<u>분(?!기)|시간|일|주일|주|개월|달|년)(?:\s*(?:간|동안|이내))?"),
    ("recent", r"(?P<n>\d+)\s*(?P<u>시간|일|주일|주|개월|달|년)\s*(?:이내|동안)"),
    ("month", r"(?:지난\s*)?(?<!\d)(?P<m>\d{1,2})\s*월(?!\s*요일)"),
    ("year", r"(?P<y>\d{4})\s*년(?!\s*\d)"),
    ("weekday", rf"(?:(?P<w>이번\s*주|금주|{_LAST}\s*주|지지난\s*주|이번|{_LAST})\s*)?(?P<k>[월화수목금토일])요일(?!\s*마다)"),
    ("weekend", rf"(?P<w>이번\s*주?|{_LAST}\s*주?)\s*말(?!고)"),
    ("today", r"오늘|금일"), ("yesterday", r"어제|작일"), ("before_yesterday", r"그저께|그제"),
    ("two_weeks_ago", r"지지난\s*주"), ("this_week", r"이번\s*주|금주"), ("last_week", rf"{_LAST}\s*주"),
    ("this_month", r"이번\s*달|이달|금월"), ("last_month", rf"{_LAST}\s*달"),
    ("this_year", _THIS_YEAR), ("last_year", _LAST_YEAR),
    ("overnight", r"(?<![가-힣])(?:밤새|간밤|지난\s*밤|어젯밤)"),
    # 숫자 없는 "최근"과 "요 며칠"은 7일. "가장 최근", "최근순", "최근 것부터"는 기간이 아니라 순서다
    ("lately", r"(?<![가-힣])(?<!가장\s)(?<!제일\s)(?:최근(?!\s*(?:순|것|거|꺼))(?:\s*며칠)?|요\s*며칠|요즘|요새)"),
)
# "최근 알림 20건"의 "최근"은 최신순으로 20건이라는 뜻이다. "3개 부족"처럼 개수를 따지는 말은 아니다
_NEWEST = re.compile(r"(?:\d+|(?<![가-힣])(?:한|두|세|네|다섯|열))\s*(?:건|개)(?!월|\s*(?:이상|이하|부족|모자|초과|넘))|(?<![가-힣])하나만")
_DATE = re.compile("|".join(f"(?P<r{i}>{re.sub(r'[?]P<[a-z]>', '?:', p)})" for i, (_, p) in enumerate(_RULES)))
# 날짜 바로 뒤에 붙은 시각. 새벽 0~6시, 오전 0~12시, 아침 6~12시, 오후 12~24시, 저녁 18~24시로 본다
_PARTS = {"새벽": (0, 6), "오전": (0, 12), "아침": (6, 12), "오후": (12, 24), "저녁": (18, 24)}
_CLOCK = re.compile(rf"\s*(?P<p>{'|'.join(_PARTS)})?(?:\s*(?P<h>\d{{1,2}})\s*시(?!간)(?:\s*(?P<m>\d{{1,2}})\s*분|\s*(?P<half>반))?)?")
_TO = r"\s*(?:부터|에서|~|-)\s*"
# 날짜 말이지만 조회 조건으로 쓰지 못하는 말. 못 했다고 알려 준다
_UNSUPPORTED = re.compile(
    r"[월화수목금토일]요일(?:\s*마다)?|주말(?:\s*마다)?|평일|이맘때|(?:첫|둘|셋|넷|다섯)째\s*주|오전|오후|새벽|아침|저녁|(?<![가-힣])밤|내일|모레|다음\s*(?:주|달|해)|내년"
    r"|\d+\s*시(?!간)(?:\s*\d+\s*분|\s*반)?|\d+\s*분\s*전|\d+\s*(?:분기|반기)|(?<!\d)\d{1,2}\s*일(?=\s|$|[에의~]|부터|까지)"
)


@dataclass
class Period:
    start: dt.datetime | None = None
    end: dt.datetime | None = None
    not_applied: list[str] = field(default_factory=list)  # 조회 조건으로 쓰지 못한 말
    words: str = ""  # 질문에서 날짜로 읽은 말 전부

    @property
    def found(self) -> bool:
        return self.start is not None or self.end is not None

    def label(self) -> str:
        timed = any(t and t.time() != dt.time() for t in (self.start, self.end))

        def show(t: dt.datetime | None, last: bool) -> str:
            if not t:
                return ""
            if last and t.time() == dt.time():  # 끝은 그 시각 바로 앞까지다
                return f"{t - dt.timedelta(days=1):%Y-%m-%d}" + (" 24:00" if timed else "")
            return f"{t:%Y-%m-%d %H:%M}" if timed else f"{t:%Y-%m-%d}"

        a, b = show(self.start, False), show(self.end, True)
        return a if a == b else f"{a}~{b}"


def kst_days(column: Any, first: dt.date | None, last: dt.date | None) -> list[Any]:
    """한국 시간의 날짜로 거르는 조건. 마지막 날도 넣는다."""
    if first and last and first > last:
        raise HTTPException(status_code=422, detail="시작 날짜는 끝 날짜보다 늦을 수 없습니다.")
    out = []
    try:
        if first:
            out.append(column >= dt.datetime.combine(first, dt.time(), KST).astimezone(dt.timezone.utc))
        if last:
            out.append(column < dt.datetime.combine(last + dt.timedelta(days=1), dt.time(), KST).astimezone(dt.timezone.utc))
    except OverflowError as exc:
        raise HTTPException(status_code=422, detail="날짜가 올바르지 않습니다.") from exc
    return out


def _months(day: dt.date, n: int) -> dt.date:
    """n달 뒤의 같은 날. 없는 날이면 그 달의 마지막 날."""
    y, m = divmod(day.year * 12 + day.month - 1 + n, 12)
    first_next = dt.date(y + (m == 11), (m + 1) % 12 + 1, 1)
    return min(dt.date(y, m + 1, 1) + dt.timedelta(days=day.day - 1), first_next - dt.timedelta(days=1))


def _read(kind: str, g: dict[str, str | None], now: dt.datetime) -> Span:
    today, one = now.date(), dt.timedelta(days=1)

    def days(a: dt.date, b: dt.date) -> Span:
        return dt.datetime.combine(a, dt.time(), KST), dt.datetime.combine(b, dt.time(), KST)

    def months(first: dt.date, n: int) -> Span:
        """해를 적지 않았는데 아직 오지 않은 때면 지난해로 본다."""
        if not year_given and first > today:
            first = _months(first, -12)
        return days(first, _months(first, n))

    n, which = int(g.get("n") or 0), re.sub(r"\s", "", g.get("w") or "")
    year_given = bool(g.get("y") or g.get("r"))
    year = int(g["y"]) if g.get("y") else today.year - (g.get("r") in _LAST_YEAR.split("|"))
    monday, first = today - today.weekday() * one, today.replace(day=1)
    last = which.startswith(("지난", "저번"))
    if kind == "ymd":
        day = dt.date(year, int(g["m"]), int(g["d"]))
        if not year_given and day > today:
            day = day.replace(year=year - 1)
        return days(day, day + one)
    if kind == "month_day":
        day = (_months(first, -1) if last else first).replace(day=int(g["d"]))
        return days(day, day + one)
    if kind == "month":
        return months(dt.date(year, int(g["m"]), 1), 1)
    if kind == "quarter":
        return months(dt.date(year, int(g["q"]) * 3 - 2, 1), 3)
    if kind == "half":
        return months(dt.date(year, 1 if g["h"] == "상" else 7, 1), 6)
    if kind == "near_quarter":
        q = _months(dt.date(today.year, (today.month - 1) // 3 * 3 + 1, 1), -3 if last else 0)
        return days(q, _months(q, 3))
    if kind in ("recent", "ago"):
        if not 0 < n <= 3650:
            raise ValueError(n)
        unit = {"주일": "주", "달": "개월"}.get(g["u"], g["u"])
        if kind == "recent":
            if unit in ("분", "시간"):
                return now - dt.timedelta(**{"minutes" if unit == "분" else "hours": n}), now
            if unit in ("개월", "년"):
                return days(_months(today, -n * (12 if unit == "년" else 1)) + one, today + one)
            return days(today - (n * (7 if unit == "주" else 1) - 1) * one, today + one)
        if unit == "시간":  # "3시간 전"은 그때부터 한 시간
            return now - dt.timedelta(hours=n), now - dt.timedelta(hours=n - 1)
        if unit == "일":
            return days(today - n * one, today - (n - 1) * one)
        if unit == "주":  # "2주 전"은 그 주 월요일부터 일요일까지
            return days(monday - 7 * n * one, monday - 7 * (n - 1) * one)
        if unit == "개월":
            return days(_months(first, -n), _months(first, 1 - n))
        return days(dt.date(today.year - n, 1, 1), dt.date(today.year - n + 1, 1, 1))
    if kind == "weekday":
        k = "월화수목금토일".index(g["k"])
        if which.endswith("주"):
            day = monday + (k - 7 * (2 if which.startswith("지지난") else 1 if last else 0)) * one
        elif which == "이번":
            day = monday + k * one
        else:  # "월요일"은 가장 가까운 지난 월요일. "지난 월요일"은 오늘을 빼고 센다
            back = (today.weekday() - k) % 7
            day = today - (back or 7 * last) * one
        return days(day, day + one)
    if kind == "overnight":  # 어제 저녁 6시부터 오늘 아침 6시까지
        midnight = days(today, today)[0]
        return midnight - dt.timedelta(hours=6), midnight + dt.timedelta(hours=6)
    if kind == "lately":
        return days(today - 6 * one, today + one)
    if kind == "weekend":
        saturday = monday + (5 - 7 * last) * one
        return days(saturday, saturday + 2 * one)
    ago = {"today": 0, "yesterday": 1, "before_yesterday": 2}.get(kind)
    if ago is not None:
        return days(today - ago * one, today - (ago - 1) * one)
    if kind in ("year", "this_year", "last_year"):
        year -= kind == "last_year"
        return days(dt.date(year, 1, 1), dt.date(year + 1, 1, 1))
    return {
        "this_week": days(monday, monday + 7 * one), "last_week": days(monday - 7 * one, monday), "two_weeks_ago": days(monday - 14 * one, monday - 7 * one),
        "this_month": days(first, _months(first, 1)), "last_month": days(_months(first, -1), first),
    }[kind]


def _clock(day: dt.datetime, m: re.Match[str], part: str | None = None) -> Span | None:
    """그날의 "오후", "오후 3시", "14시 30분". 오전인지 오후인지 모르면 None."""
    part = m["p"] or part
    if not m["h"]:
        a, b = _PARTS[part]
        return day + dt.timedelta(hours=a), day + dt.timedelta(hours=b)
    hour, minute = int(m["h"]), 30 if m["half"] else int(m["m"] or 0)
    if hour > 24 or minute > 59:
        return None
    if part in ("오후", "저녁") and hour < 12:
        hour += 12
    elif part in ("새벽", "오전", "아침") and hour == 12:
        hour = 0
    elif not part and 1 <= hour <= 12:
        return None
    at = day + dt.timedelta(hours=hour, minutes=minute)
    return at, at + (dt.timedelta(minutes=1) if m["m"] or m["half"] else dt.timedelta(hours=1))


def read_period(question: str, now: dt.datetime | None = None) -> Period:
    now = (now or dt.datetime.now(KST)).astimezone(KST)
    text = question
    for word, number in _WORDS.items():
        text = re.sub(r"(?<![가-힣])" + r"\s*".join(word), number, text)
    out, found, used = Period(), [], []  # found: (시작 위치, 끝 위치, 기간, 규칙, 오전·오후), used: 날짜로 읽은 자리
    for m in _DATE.finditer(text):
        i = next(i for i in range(len(_RULES)) if m.group(f"r{i}") is not None)
        kind, pattern = _RULES[i]
        if kind == "lately" and _NEWEST.search(text):
            continue
        used.append(m.span())
        try:
            span = _read(kind, re.search(pattern, m.group(0)).groupdict(), now)
        except (ValueError, OverflowError):  # 13월, 2월 30일
            out.not_applied.append(m.group(0))
            continue
        end, part = m.end(), None
        clock = _CLOCK.match(text, end)
        if span[1] - span[0] == dt.timedelta(days=1) and span[0].time() == dt.time() and (clock["p"] or clock["h"]) and (at := _clock(span[0], clock)):
            span, end, part = at, clock.end(), clock["p"]
            used[-1] = (m.start(), end)
        found.append((m.start(), end, span, kind, part))
    # "최근에 지난주", "어제 밤새"처럼 다른 날짜가 함께 있으면 그 날짜를 따른다
    if any(f[3] not in ("lately", "overnight") for f in found):
        for f in [f for f in found if f[3] in ("lately", "overnight")]:
            found.remove(f)
            if f[3] == "overnight":  # "최근"은 덧붙인 말이지만 "밤새"는 빠지면 뜻이 달라져 알린다
                used.remove(f[:2])
                out.not_applied.append(text[f[0]:f[1]])
                text = text[: f[0]] + "\0" * (f[1] - f[0]) + text[f[1] :]
    if found:
        _combine(text, found, used, out)
    blank = text
    for a, b in used:
        blank = blank[:a] + "\0" * (b - a) + blank[b:]
    out.not_applied += [m.group(0) for m in _UNSUPPORTED.finditer(blank)]
    out.words = " ".join([text[a:b] for a, b in used] + out.not_applied)
    return out


def _combine(text: str, found: list, used: list, out: Period) -> None:
    a0, b0, (start, end), kind, part = found[0]
    after, midnight = text[b0:], start.replace(hour=0, minute=0)
    if len(found) == 1:
        same_month = re.match(_TO + r"(\d{1,2})\s*일(?!\s*(?:간|동안))", after)
        same_day = re.match(_TO, after)
        clock = _CLOCK.match(after, same_day.end()) if same_day else None
        if same_month and midnight.day and end - start <= dt.timedelta(days=1):
            used[0] = (a0, b0 + same_month.end())
            try:
                out.start, out.end = start, midnight.replace(day=int(same_month[1])) + dt.timedelta(days=1)
            except ValueError:
                out.not_applied.append(text[slice(*used[0])])
        elif clock and (clock["p"] or clock["h"]) and end - start <= dt.timedelta(days=1) and (to := _clock(midnight, clock, part)):
            used[0] = (a0, b0 + clock.end())  # "오후 3시부터 5시까지"는 5시에 끝난다
            out.start, out.end = start, to[0] if clock["h"] else to[1]
        elif re.match(r"\s*(?:부터|이후|~)", after):
            out.start = start
        elif re.match(r"\s*까지", after):
            out.end = start if end - start <= dt.timedelta(hours=1) else end
        elif re.match(r"\s*이전", after):
            out.end = start
        else:
            out.start, out.end = start, end
    elif len(found) == 2 and re.fullmatch(_TO, text[b0 : found[1][0]]):
        a1, b1, (start1, end1), kind1, _ = found[1]
        week = dt.timedelta(days=7)
        if kind == kind1 == "weekday" and re.fullmatch(r"[월화수목금토일]요일", text[a1:b1].strip()):
            if "주" in text[a0:b0]:  # "지난주 월요일부터 수요일까지"는 같은 주, "지난주 금요일부터 월요일까지"는 그다음 월요일
                ahead = dt.timedelta(days=(start1 - midnight).days % 7)
                start1, end1 = midnight + ahead, midnight + ahead + dt.timedelta(days=1)
            elif start > start1:
                start -= week
        out.start, out.end = start, start1 if end1 - start1 <= dt.timedelta(hours=1) else end1
    else:
        out.not_applied += [text[a:b] for a, b, *_ in found]
    if out.start and out.end and out.start >= out.end:  # 12월 5일부터 12월 1일까지
        out.start = out.end = None
        out.not_applied.append(" ".join(text[a:b] for a, b in used))
