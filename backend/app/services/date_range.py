"""질문에 적힌 날짜를 조회 기간으로 바꾼다 (통합 명세 5.6). 날짜 계산은 LLM에 맡기지 않는다. 한국 시간 기준이다."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
Span = tuple[dt.datetime, dt.datetime]  # 시작 이상, 끝 미만

_WORDS = {"일주일": "7일", "이주일": "14일", "보름": "15일", "한달": "1개월", "두달": "2개월", "세달": "3개월", "하루": "1일", "이틀": "2일", "사흘": "3일"}
_LAST = r"(?:지난|저번)"
_RULES: tuple[tuple[str, str], ...] = (
    ("ymd", r"(?P<y>\d{4})\s*(?:년|[-./])\s*(?P<m>\d{1,2})\s*(?:월|[-./])\s*(?P<d>\d{1,2})(?:\s*일)?(?!\d)"),
    ("md", r"(?P<m>\d{1,2})\s*월\s*(?P<d>\d{1,2})\s*일"),
    ("md", r"(?<![\w./-])(?P<m>0?[1-9]|1[0-2])/(?P<d>\d{1,2})(?![\d/])"),
    ("ym", r"(?P<y>\d{4})\s*년\s*(?P<m>\d{1,2})\s*월"),
    ("ago", r"(?P<n>\d+)\s*일\s*전"),
    ("recent", r"(?:최근|지난|요)\s*(?P<n>\d+)\s*(?P<u>시간|일|주일|주|개월|달|년)(?!\s*전)(?:\s*(?:간|동안|이내))?"),
    ("recent", r"(?P<n>\d+)\s*(?P<u>시간|일|주일|주|개월|달|년)\s*(?:이내|동안)"),
    ("month", r"(?:지난\s*)?(?<!\d)(?P<m>\d{1,2})\s*월(?!\s*요일)"),
    ("year", r"(?P<y>\d{4})\s*년(?!\s*\d)"),
    ("today", r"오늘|금일"), ("yesterday", r"어제|작일"), ("before_yesterday", r"그저께|그제"),
    ("this_week", r"이번\s*주(?!말)|금주"), ("last_week", rf"{_LAST}\s*주(?!말)"),
    ("this_month", r"이번\s*달|이달|금월"), ("last_month", rf"{_LAST}\s*달"),
    ("this_year", r"올해|금년"), ("last_year", r"작년|지난해"),
)
_DATE = re.compile("|".join(f"(?P<r{i}>{re.sub(r'[?]P<[a-z]>', '?:', p)})" for i, (_, p) in enumerate(_RULES)))
# 알아듣지만 조회 조건으로 쓰지 못하는 말. 못 했다고 알려 준다
_UNSUPPORTED = re.compile(r"[월화수목금토일]요일|주말|평일|오전|오후|새벽|저녁|\d+\s*시(?!간)(?:\s*\d+\s*분)?|\d+\s*(?:주일|주|달|개월|년|시간|분)\s*전|상반기|하반기|\d\s*분기")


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
        def show(t: dt.datetime) -> str:
            return f"{t:%Y-%m-%d}" if t.time() == dt.time() else f"{t:%Y-%m-%d %H:%M}"

        last = self.end and (self.end - dt.timedelta(days=1) if self.end.time() == dt.time() else self.end)
        if self.start and last and show(self.start) == show(last):
            return show(self.start)
        return f"{show(self.start) if self.start else ''}~{show(last) if last else ''}"


def _months(day: dt.date, n: int) -> dt.date:
    """n달 뒤의 같은 날. 없는 날이면 그 달의 마지막 날."""
    y, m = divmod(day.year * 12 + day.month - 1 + n, 12)
    first_next = dt.date(y + (m == 11), (m + 1) % 12 + 1, 1)
    return min(dt.date(y, m + 1, 1) + dt.timedelta(days=day.day - 1), first_next - dt.timedelta(days=1))


def _read(kind: str, g: dict[str, str], now: dt.datetime) -> Span:
    today = now.date()

    def days(a: dt.date, b: dt.date) -> Span:
        return dt.datetime.combine(a, dt.time(), KST), dt.datetime.combine(b, dt.time(), KST)

    one = dt.timedelta(days=1)
    n = int(g.get("n") or 0)
    if kind in ("ymd", "md"):
        day = dt.date(int(g.get("y") or today.year), int(g["m"]), int(g["d"]))
        if not g.get("y") and day > today:
            day = dt.date(day.year - 1, day.month, day.day)
        return days(day, day + one)
    if kind in ("ym", "month"):
        first = dt.date(int(g.get("y") or today.year), int(g["m"]), 1)
        if not g.get("y") and first > today:
            first = _months(first, -12)
        return days(first, _months(first, 1))
    if kind == "recent":
        if not 0 < n <= 3650:
            raise ValueError(n)
        if g["u"] == "시간":
            return now - dt.timedelta(hours=n), now
        months = {"개월": n, "달": n, "년": 12 * n}.get(g["u"])
        back = _months(today, -months) + one if months else today - dt.timedelta(days=n * (7 if g["u"].startswith("주") else 1) - 1)
        return days(back, today + one)
    monday, first, year = today - dt.timedelta(days=today.weekday()), today.replace(day=1), int(g.get("y") or today.year)
    ago = {"today": 0, "yesterday": 1, "before_yesterday": 2, "ago": n}.get(kind)
    if ago is not None:
        return days(today - ago * one, today - (ago - 1) * one)
    if kind in ("year", "this_year", "last_year"):
        year -= kind == "last_year"
        return days(dt.date(year, 1, 1), dt.date(year + 1, 1, 1))
    return {
        "this_week": days(monday, monday + 7 * one), "last_week": days(monday - 7 * one, monday),
        "this_month": days(first, _months(first, 1)), "last_month": days(_months(first, -1), first),
    }[kind]


def read_period(question: str, now: dt.datetime | None = None) -> Period:
    now = (now or dt.datetime.now(KST)).astimezone(KST)
    text = question
    for word, number in _WORDS.items():
        text = re.sub(r"\s*".join(word), number, text)
    out, found = Period(), []
    out.not_applied = [m.group(0) for m in _UNSUPPORTED.finditer(text)]
    for m in _DATE.finditer(text):
        i = next(i for i in range(len(_RULES)) if m.group(f"r{i}") is not None)
        kind, pattern = _RULES[i]
        try:
            found.append((m.start(), m.end(), _read(kind, re.search(pattern, m.group(0)).groupdict(), now)))
        except (ValueError, OverflowError):  # 13월, 2월 30일
            out.not_applied.append(m.group(0))
    out.words = " ".join([text[a:b] for a, b, _ in found] + out.not_applied)
    if not found:
        return out
    a0, b0, (start, end) = found[0]
    after = text[b0:]
    if len(found) == 1:
        same_month = re.match(r"\s*(?:부터|에서|~|-)\s*(\d{1,2})\s*일", after)
        if same_month:
            try:
                out.start, out.end = start, start.replace(day=int(same_month[1])) + dt.timedelta(days=1)
                out.words += same_month[0]
            except ValueError:
                out.not_applied.append(text[a0:b0] + same_month[0])
        elif re.match(r"\s*(?:부터|이후|~)", after):
            out.start = start
        elif re.match(r"\s*까지", after):
            out.end = end
        elif re.match(r"\s*이전", after):
            out.end = start
        else:
            out.start, out.end = start, end
    elif len(found) == 2 and re.fullmatch(r"\s*(?:부터|에서|~|-)\s*", text[b0 : found[1][0]]):
        out.start, out.end = start, found[1][2][1]
    else:
        out.not_applied += [text[a:b] for a, b, _ in found]
    if out.start and out.end and out.start >= out.end:  # 12월 5일부터 12월 1일까지
        out.start = out.end = None
        out.not_applied.append(out.words)
    return out
