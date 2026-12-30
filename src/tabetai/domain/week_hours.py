"""The opening hours of a week, read from the day by day tables the platforms write.

It is for showing hours. Whether a place is open at a given time is for `domain.food_hours`."""

from datetime import date
import re
import unicodedata

from tabetai.domain.closing_dates import without_closing_dates
from tabetai.domain.food_hours import _OTHER_CLOSINGS, HOLIDAY, LAST_ORDER, SPAN, _am_pm, _days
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
# Pages that list lunch and dinner apart, with the days before or after the name of the meal.
_MEAL = re.compile(r"朝食?|昼食?|夜|ランチ|ディナー|モーニング|早餐|午餐|晚餐|\b(?:breakfast|lunch|dinner)\b")
_LAST = re.compile(r"\s*\(\s*(l\.?o\.?\s*:?\s*)?(\d{1,2}:\d{2})\s*(l\.?o\.?)?\s*\)")
_MARKS = re.compile(r"[\s■●【】\[\]:|]+")
_HOLIDAYS = re.compile(r"祝(?:前日|後日|日)?")
_NEVER = re.compile(r"(?:定休日?|店休日)?\s*(?:なし|無|(?:全年|年中)?無休)(?:\s*\([^()]*\))?")
# "L.O. food 22:30 drinks 23:00" is one note. The time for food stays beside its hours.
_DRINKS = r"(?:\s*(?:飲品|飲料|饮品|饮料|ドリンク|drinks?)\s*(?:l\.?\s?o\.?)?\s*:?\s*翌?\s*\d{1,2}:\d{2})?"
_LAST_ORDERS = re.compile(LAST_ORDER.pattern + _DRINKS, re.I)
_SPAN_LAST = re.compile(rf"(?P<span>{SPAN.pattern})\s*\(?\s*(?:料理|フード|food)?\s*(?:l\.?\s?o\.?(?![a-z])|ラストオーダー|最後點餐(?:時間)?|last order)"
                        rf"[^\d()]{{0,12}}(?P<last>\d{{1,2}}:\d{{2}}){_DRINKS}\s*\)?")
_KEPT = re.compile(r"\s*‹(\d{1,2}:\d{2})›")
_DAY_LABEL = rf"(?:{_WEEKDAY.pattern}|[月火水木金土日](?:[~〜、・,:]|[月火水木金土日祝]+\s*:))"
_START = re.compile(r"(\d{1,2}):(\d{2})\s*[~〜](?!\s*翌?\s*\d)")  # "18:00~": the page names the start only
_SECTIONS = re.compile(r"[■▪※《◆*]|【[^】]{6,}】")  # a long title in brackets opens a notice, 【昼】 a meal
# What a note may say without leaving anything out: the card tells these in lines of their own.
_TOLD = re.compile(r"[營营]業時間|营业时间|店休日?|定休日?|公休日?|不定(?:期)?休|(?:全年|年中)?無休|なし|無|年末年[初始]|跨年期間")
# When the phone is answered is not when the shop is open.
_PHONE_HOURS = re.compile(rf"[※お]*(?:電話|電话|전화)[^\d\n■※]{{0,16}}?(?:時間|时间|시간)\s*:?\s*\(?{SPAN.pattern}\)?(?:\s*\([^()]*\))?")
_CLOSING_SECTION = re.compile(r"\s*(?:店休日?|定休日?|公休日?)\s*:?\s*")
_LOOSE_DAY = re.compile(r"[月火水木金土日]{2}|平日|週末|周末|毎週|每週|每周")
# A row for holidays alone says nothing about the weekday before it.
_HOLIDAY_ROW = re.compile(rf"(?<=[\d休日›)])(?:\s+(?:{HOLIDAY.pattern})+\s*:?\s*(?:{SPAN.pattern}(?:\s*‹[\d:]+›)?(?:\s*,?\s*{SPAN.pattern}(?:\s*‹[\d:]+›)?)*"
                          rf"|(?:{_CLOSED.pattern})(?=\s|$)))+")
_KANA_OR_HAN = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff\d]")
_NOTE = re.compile(r"\([^()]*\)")


# What follows the table and holds only on some dates: "a Monday that is a holiday is open", the days around New Year.
_ON_SOME_DATES = re.compile(rf"(?<=\s)(?:若|如)?(?:{_WEEKDAY.pattern})日?(?:為|为|逢|遇|が)\s*(?:國定假日|国定假日|{HOLIDAY.pattern})[^。\n■※]*。?"
                            r"|(?<=\s)年末年初[^\n:■※]{0,12}:.*", re.S)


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


def _closing_days(text):
    """The weekdays a page closes on by its own field, or None when that is not settled."""
    rule = unicodedata.normalize("NFKC", text or "").split("※")[0].strip()
    if not rule:
        return None
    if _NEVER.fullmatch(rule):
        return set()
    found = set()
    for token in filter(None, re.split(r"[・、,/\s。]+", rule)):
        days = _days(token)
        if not days and not _HOLIDAYS.fullmatch(token) and not _OTHER_CLOSINGS.fullmatch(token):
            return None
        found |= days or set()
    return found


def _meal_days(label):
    """The weekdays of a label, an empty set for holidays only, or None."""
    label = _HOLIDAYS.sub("", label.replace("土休日", "土日").replace("平日", "月火水木金")).strip("・、,/ ")
    return _days(label) if label else set()


def _by_meal(value, closed):
    """The week of a page with lunch and dinner sections, else None. `closed` is its closing-day field."""
    value, *notes = value.split("※")
    if any(re.search(r"\d:\d|休", note) or _WEEKDAY.search(note) for note in notes):
        return None
    off, everyday, week = _closing_days(closed), [], {}
    days, outer, fresh, at = None, False, False, 0

    def label(text):
        """Take the days written in `text`. False when it says anything else."""
        nonlocal days, outer, fresh
        text = _MARKS.sub("", text).strip("・、,/")
        if text:
            days, outer, fresh = _meal_days(text), False, True
        return not text or days is not None

    for token in re.finditer(rf"(?P<meal>{_MEAL.pattern})|(?P<span>{SPAN.pattern})|(?P<start>{_START.pattern})", value):
        if not label(value[at:token.start()]):
            return None
        at = token.end()
        if token["meal"]:
            # Days before the name of a meal hold for the meals after it. Days after it are for that meal only.
            if fresh:
                outer = True
            elif not outer:
                days = None
            continue
        fresh = False
        if token["start"]:
            span = (_clock(*re.findall(r"\d+", token["start"])), "")
        else:
            clock = SPAN.fullmatch(token["span"])
            span = (_clock(clock[1], clock[2]), _clock(clock[4], clock[5], late=int(clock[4]) > 24))
        if last := _LAST.match(value, at):
            at = last.end()
            span += (("L.O. " if last[1] or last[3] else "") + last[2],)
        if days is None:
            everyday.append(span)
        for day in days or ():
            week.setdefault(day, []).append(span)
    if _MARKS.sub("", value[at:]).strip("・、,/。"):
        return None
    if everyday and off is None and len(week) < 7:
        return None  # open every day, or on days that the page did not name?
    for day in range(7) if everyday else ():
        week.setdefault(day, []).extend(everyday)
    if not week:
        return None
    week.update({day: [] for day in off or ()})
    return _rows(week), not notes


def _rows(week):
    rows = {}
    for day in sorted(week):
        rows.setdefault(tuple(sorted(week[day])), []).append(day)
    return [(days, list(spans)) for spans, days in rows.items()]


def week_hours(text, *, closed=None, market=None, today=None):
    """([(weekdays, spans)], whole), or None when any part is not understood.

    `closed` is what the page says of its closing days in another field. Hours that name no day need it. A span can
    end with the last order, ("17:00", "22:00", "L.O. 21:00"), or name its start only, ("17:00", "").

    Weekdays are 0 for Monday to 6, spans are ("11:00", "21:00") pairs, and no span means closed. Days that
    share their hours are one row. `whole` is False when a note such as the last order was left out."""
    lines = text if isinstance(text, (list, tuple)) else [text]
    value = _am_pm(unicodedata.normalize("NFKC", "\n".join(str(x) for x in lines if x)).lower())
    value, phoned = _PHONE_HOURS.subn(" ", value)
    if phoned:
        value += " ※電話"  # still a note that is left out
    value, some = _ON_SOME_DATES.subn(" ", value)
    if some:
        value += " ※假日"
    value = without_closing_dates(_ALL_DAY.sub("0:00-24:00", _NOTICE.sub(" ", value)), today)
    return _by_day(value, closed, market, today or date.today()) or _by_meal(value, closed)


def _by_day(value, closed, market, today):
    """The week of a page that lists its hours by day, else None."""
    # A date of a holiday must go with its hours, so it is looked at before the notes are dropped.
    # Sections such as "■ closing days" follow the table. One that names a weekday could change it.
    table, *after = _SECTIONS.split(value)
    off = _closing_days(closed) or set()
    noted = False
    for note in after:
        if _WEEKDAY.search(note):
            # "■ closing days: Sunday and every Wednesday" is read. Any other note on a weekday is left out, and told.
            head = _CLOSING_SECTION.match(note)
            days = head and _closing_days(re.sub(r"[及和與与]|[每毎][週周](?=星期|[月火水木金土日])", "、", note[head.end():]))
            off |= days or set()
            noted = noted or not days
    noted = noted or any(not _WEEKDAY.search(note) and _TOLD.sub("", note).strip(" \n、,。.()") for note in after)
    value = _SPAN_LAST.sub(lambda m: f"{m['span']}‹{m['last']}› ", table)
    noted = bool(_LAST_ORDERS.search(value)) or noted
    value = _HOLIDAY_ROW.sub("\n", _LAST_ORDERS.sub(" ", value))
    value = re.sub(rf"(?<=[\d休日›)])\s+(?={_DAY_LABEL})", "\n", value)
    parts = [p.strip() for p in re.split(r"[;\n]|(?<!\d)/|/(?!\d)", value) if p.strip()]
    week, whole = {}, not noted
    for index, part in enumerate(parts):
        dated = _ON_DATE.search(part)
        if dated and _special(int(dated[1]), int(dated[2]), today, market):
            continue
        part = _ON_DATE.sub("", part)
        bare = _NOTE.sub(" ", part)
        whole, part = whole and bare == part, HOLIDAY.sub("", bare)
        part = _KOREAN_DAY.sub(lambda m: _KOREAN[m[1]], part).replace("全日", "毎日")
        pauses = [(_clock(m[1], m[2]), _clock(m[4], m[5])) for m in _PAUSE.finditer(part)]
        part = _PAUSE.sub(" ", part)
        spans, found, at = [], [], None
        for m in SPAN.finditer(part):
            if at is not None and part[at:m.start()].strip(" ,、・."):
                return None  # hours of something else, such as the telephone
            last = _KEPT.match(part, m.end())
            at = (last or m).end()
            spans.append(m)
            found.append((_clock(m[1], m[2]), _clock(m[4], m[5], late=int(m[4]) > 24), *([f"L.O. {last[1].zfill(5)}"] if last else [])))
        closed_day = None if spans else _CLOSED.search(part)
        first = spans[0] if spans else closed_day
        if not first and _days(part):
            whole = False  # the day is listed without its hours
            continue
        days = first and _days(part[: first.start()])
        left = part[at if spans else first.end():].strip(" ,、・.") if first else ""
        if not days or left and (index < len(parts) - 1 or not _KANA_OR_HAN.match(left) or _LOOSE_DAY.search(left)):
            return None
        whole = whole and not left
        for start, end in pauses:
            found = [x for a, b, *last in found for x in (((a, start), (end, b, *last)) if a < start and end < b else ((a, b, *last),))]
        for day in days:
            week.setdefault(day, []).extend(x for x in found if x not in week.get(day, []))
    if not week:
        return None
    for day in off:
        week[day] = []
    return _rows(week), whole


def runs(days):
    """Weekdays in a row as (first, last) pairs: [0, 1, 2, 4] is Monday to Wednesday, and Friday."""
    out = []
    for day in days:
        if out and out[-1][1] == day - 1:
            out[-1][1] = day
        else:
            out.append([day, day])
    return [tuple(x) for x in out]
