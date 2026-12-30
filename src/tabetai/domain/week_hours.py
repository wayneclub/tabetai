"""The opening hours of a week, read from the day by day tables the platforms write.

It is for showing hours. Whether a place is open at a given time is for `domain.food_hours`."""

from datetime import date
import re
import unicodedata

from tabetai.domain.food_hours import HOLIDAY, LAST_ORDER, SPAN, _am_pm, _days
from tabetai.domain.local_calendar import public_holiday, year_end

_KOREAN = dict(zip("월화수목금토일", "月火水木金土日"))
_KOREAN_DAY = re.compile(r"(?<![가-힣])([월화수목금토일])(?:요일)?(?![가-힣])")
_CLOSED = re.compile(r"closed|休息|休み|定休日?|公休日?|店休日?|休館日?|휴무일?|정기휴무")
_ON_DATE = re.compile(r"\(\s*(\d{1,2})/(\d{1,2})\s*\)")
_WEEKDAY = re.compile(r"(?:星期|週|周)[一二三四五六日]|[月火水木金土日]曜|\b(?:mon|tue|wed|thu|fri|sat|sun)")
_PAUSE = re.compile(SPAN.pattern + r"\s*(?:브레이크타임|휴게시간|break(?:\s*time)?)")
_ALL_DAY = re.compile(r"(?:open\s*)?24\s*(?:小時|小时|時間|시간|hours?)\s*(?:營業|营业|営業|영업|open)?")
# A page's own notice that hours can change. It changes no day of the table.
_NOTICE = re.compile(r"[營营]業時間[和及]節假日可能[^。\n]*。?|营业时间[和及]节假日可能[^。\n]*。?")
_NOTE = re.compile(r"\([^()]*\)")


def _special(month, day, today, market):
    """Whether the hours are those of a holiday, which say nothing about that weekday."""
    try:
        when = date(today.year + (month < today.month), month, day)
    except ValueError:
        return True
    return bool(public_holiday(when, market) or year_end(when, market))


def _clock(hour, minute, *, late=False):
    hour = int(hour) % 24 if late else int(hour)
    return f"{hour:02d}:{minute}"


def week_hours(text, *, market=None, today=None):
    """([(weekdays, spans)], whole), or None when any part is not understood.

    Weekdays are 0 for Monday to 6, spans are ("11:00", "21:00") pairs, and no span means closed. Days that
    share their hours are one row. `whole` is False when a note such as the last order was left out."""
    lines = text if isinstance(text, (list, tuple)) else [text]
    value = _am_pm(unicodedata.normalize("NFKC", "\n".join(str(x) for x in lines if x)).lower())
    value = _ALL_DAY.sub("0:00-24:00", _NOTICE.sub(" ", value))
    # A date of a holiday must go with its hours, so it is looked at before the notes are dropped.
    # Sections such as "■ closing days" follow the table. One that names a weekday could change it.
    table, _, after = value.partition("■")
    if _WEEKDAY.search(after):
        return None
    value = LAST_ORDER.sub(" ", table)
    noted = value != table or bool(after)
    value = re.sub(rf"(?<=[\d休日])\s+(?={_WEEKDAY.pattern})", "\n", value)
    parts = [p.strip() for p in re.split(r"[;\n]|(?<!\d)/|/(?!\d)", value) if p.strip()]
    week, whole, today = {}, not noted, today or date.today()
    for part in parts:
        dated = _ON_DATE.search(part)
        if dated and _special(int(dated[1]), int(dated[2]), today, market):
            continue
        part = _ON_DATE.sub("", part)
        bare = _NOTE.sub(" ", part)
        whole, part = whole and bare == part, HOLIDAY.sub("", bare)
        part = _KOREAN_DAY.sub(lambda m: _KOREAN[m[1]], part).replace("全日", "毎日")
        pauses = [(_clock(m[1], m[2]), _clock(m[4], m[5])) for m in _PAUSE.finditer(part)]
        part = _PAUSE.sub(" ", part)
        spans = list(SPAN.finditer(part))
        closed = None if spans else _CLOSED.search(part)
        first = spans[0] if spans else closed
        if not first and _days(part):
            whole = False  # the day is listed without its hours
            continue
        days = first and _days(part[: first.start()])
        if not days or re.search(r"[^\s,、・.]", (_CLOSED if closed else SPAN).sub("", part[first.start():])):
            return None
        found = [(_clock(m[1], m[2]), _clock(m[4], m[5], late=int(m[4]) > 24)) for m in spans]
        for start, end in pauses:
            found = [x for a, b in found for x in (((a, start), (end, b)) if a < start and end < b else ((a, b),))]
        for day in days:
            week.setdefault(day, []).extend(x for x in found if x not in week.get(day, []))
    rows = {}
    for day in sorted(week):
        rows.setdefault(tuple(sorted(week[day])), []).append(day)
    return ([(days, list(spans)) for spans, days in rows.items()], whole) if rows else None


def runs(days):
    """Weekdays in a row as (first, last) pairs: [0, 1, 2, 4] is Monday to Wednesday, and Friday."""
    out = []
    for day in days:
        if out and out[-1][1] == day - 1:
            out[-1][1] = day
        else:
            out.append([day, day])
    return [tuple(x) for x in out]
