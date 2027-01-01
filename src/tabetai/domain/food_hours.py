"""Conservative reader for listed business hours; anything unclear is unknown.

Only a cleanly parsed table can show that a venue is closed. Irregular
closing days, holiday rules and unrecognized text never become a verdict.
"""

from datetime import date, timedelta
import re
import unicodedata

from tabetai.domain.closing_dates import closed_down, closing_dates
from tabetai.domain.local_calendar import public_holiday, year_end
from tabetai.domain.platforms import MAP_SOURCE

DAYS = "月火水木金土日"
CHINESE_DAYS = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6}
ENGLISH_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
UNCERTAIN = (
    "不定",
    "第",
    "祝",
    "假日",
    "隔週",
    "除",
    "翌日",
    "翌平日",
    "場合",
    "異な",
    "holiday",
    "irregular",
    "except",
)
# Irregular closing days can only close a place. They never open it outside its listed hours.
ONLY_CLOSES = re.compile(r"不定(?:期)?休|不定期の?休業?|irregular(?:ly)? clos(?:ed|ings?|ing days?)", re.I)
CLOSED = r"(?:定休日|店休日|公休日|休業日|定休|公休|closed)"
SPAN = re.compile(r"(\d{1,2}):(\d{2})\s*[-–—~〜～]\s*(翌日?|隔日|次日)?\s*(\d{1,2}):(\d{2})")
LAST_ORDER = re.compile(
    r"(?:(?<![a-z])L\.?\s?O\.?(?![a-z])|ラストオーダー|最後點餐|last order)[^\d]{0,12}(\d{1,2}):(\d{2})", re.I
)

# Holiday columns are handled by date; "節假日" must not be read as Sunday.
HOLIDAY = re.compile(r"[・、,，]?\s*(?:節假日|节假日|祝(?:日|前日|後日|前|後)|public holidays?)[前後后]?")
# Standard page disclaimers, not a statement about this venue's closing days.
DISCLAIMER = re.compile(r"營業時間及店休[^。■]*變更[^。■]*。?|営業時間・定休日は変更[^。■]*。?")
ALL_DAY = re.compile(r"(?<!\d)24\s*(?:小時|小时|時間|시간)\s*(?:營業|营业|営業|영업)|(?:open\s+)?(?<!\d)24\s*hours", re.I)
# 【營業時間變更通知】 12月24日 ...: a notice after the week's table. Its dates are read by `closing_dates`.
NOTICE = re.compile(r"【[^】]*(?:變更|变更|変更|通知|お知らせ|公告)[^】]*】[^■]*")
DATED = re.compile(r"年末|年始|年初|\d\s*月\s*\d")


def japan_holiday(day):
    return bool(public_holiday(day, "JP"))


def _days(text):
    """Weekday indexes in a label that contains nothing else, else None."""
    value = re.sub(r"[\s\[\]【】()（）:：]", "", text.lower())
    if not value:
        return None
    if value in {"毎日", "每日", "每天", "daily", "everyday"}:
        return set(range(7))
    value = re.sub(r"(星期|週|周)", "", value).replace("曜日", "").replace("曜", "")
    value = re.sub(r"(mon|tue|wed|thu|fri|sat|sun)[a-z]*", lambda m: DAYS[ENGLISH_DAYS.index(m[1])], value)
    value = "".join(DAYS[CHINESE_DAYS[c]] if c in CHINESE_DAYS else c for c in value)
    found, tokens = set(), re.split(r"[・、,，/.]", value)
    for token in tokens:
        span = re.fullmatch(f"([{DAYS}])[-–~〜～至到]([{DAYS}])", token)
        if span:
            start, end = (DAYS.index(d) for d in span.groups())
            found.update((start + i) % 7 for i in range((end - start) % 7 + 1))
        elif token and all(c in DAYS for c in token):
            found.update(DAYS.index(c) for c in token)
        else:
            return None
    return found or None


def _label(text):
    """The weekday label immediately before a span, or None if there is none."""
    match = re.search(
        r"((?:[\[【]?(?:(?:星期|週|周)?[一二三四五六日]|[月火水木金土日](?:曜日?)?|"
        r"(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*|毎日|每日|每天|daily)[\]】]?"
        r"[\s・、,，/.\-–~〜～至到:：]*)+)$",
        text.strip(),
        re.I,
    )
    return match.group(1).strip(" ・、,，/.-–~〜～:：") if match else None


AM_PM = re.compile(r"(?<![\d:])(\d{1,2})(?::(\d{2}))?\s*(?:([ap])\.?m\.?(?![a-z])|(noon|midnight))", re.I)


def _am_pm(text):
    """Yelp and friends list 5:00 PM - 11:00 PM, Zomato 8am – 12midnight; the span reader wants 17:00 - 23:00."""
    def swap(m):
        hour = int(m[1]) % 12 + (12 if (m[3] or m[4]).lower() in ("p", "noon") else 0)
        return f"{hour:02d}:{m[2] or '00'}"
    return AM_PM.sub(swap, text)


def service_window(text, weekday, minute, day: date | None = None, market: str | dict | None = None, *, include_close=False):
    """Classify an arrival minute against listed hours for one weekday.

    ``day`` marks national holidays and the year-end period, when ordinary
    weekday tables do not apply.

    Returns status open/closed/unknown with a stable reason code and, when
    listed, the minutes left before last order. ``open`` means listed as
    open, never that a seat exists.
    """
    unknown = {"status": "unknown", "reason": "hours_not_parsed", "minutes_to_last_order": None}
    if not text or weekday is None:
        return {**unknown, "reason": "hours_missing" if not text else "date_unknown"}
    if day and ((new_year := year_end(day, market)) or public_holiday(day, market) is not False):
        # A place that no weekday has open at this hour, such as a lunch counter in the evening, is not open then either.
        if minute is not None and all(service_window(text, other, minute)["status"] == "closed" for other in range(7)):
            return {"status": "closed", "reason": "outside_listed_hours", "minutes_to_last_order": None}
        # Some open on their day off in the last days of December. Nobody gives up a day off in the first of January.
        if new_year and day.month == 1 and service_window(text, weekday, minute)["reason"] == "listed_closing_day":
            return dict(_ON_CLOSING_DATE)
        return {**unknown, "reason": "year_end_hours_unconfirmed" if new_year else "holiday_hours_unconfirmed"}
    low = HOLIDAY.sub("", DISCLAIMER.sub("", _am_pm(unicodedata.normalize("NFKC", text).lower())))
    low = NOTICE.sub("", low) if SPAN.search(ALL_DAY.sub("00:00 - 24:00", NOTICE.sub("", low))) else low
    low = ALL_DAY.sub(" 00:00 - 24:00 ", low)
    # Sections about specific dates say nothing about an ordinary week.
    low = "■".join(part for part in low.split("■") if not DATED.search(part))
    uncertain = any(w in low for w in UNCERTAIN)
    for closing in re.finditer(CLOSED + r"\s*[：:]?\s*([^■※\n]*)", low, re.I):
        # Japanese pages list "定休日 水曜日"; zh-TW pages "星期三 店休日".
        rule, before = closing.group(1).strip(" 。."), _label(low[: closing.start()])
        if weekday in (_days(rule) or ()) or before and weekday in (_days(before) or ()):
            return (
                {**unknown, "reason": "closing_day_uncertain"}
                if uncertain
                else {"status": "closed", "reason": "listed_closing_day", "minutes_to_last_order": None}
            )
    if minute is None:
        return {**unknown, "reason": "time_unknown"}
    spans, active, position = [], None, 0
    matches = list(SPAN.finditer(low))
    for index, match in enumerate(matches):
        label = _label(low[position : match.start()])
        if label is not None:
            active = _days(label)
            if active is None:
                return unknown
        start = int(match[1]) * 60 + int(match[2])
        end = int(match[4]) * 60 + int(match[5])
        if match[3] or end <= start:
            end += 1440
        tail = low[match.end() : matches[index + 1].start() if index + 1 < len(matches) else len(low)]
        order = LAST_ORDER.search(tail)
        last = int(order[1]) * 60 + int(order[2]) if order else None
        if last is not None and last < start:
            last += 1440
        spans.append((active, start, end, last))
        position = match.end()
    if not spans:
        return unknown
    # Labels on only some spans mean the table was not understood.
    if any(s[0] is None for s in spans) and any(s[0] is not None for s in spans):
        return unknown
    # The previous day's service can run past midnight.
    for days, start, end, last in spans:
        for shift in (0, 1440):
            day = (weekday - (1 if shift else 0)) % 7
            at = minute + shift
            if (days is None or day in days) and start <= at < end:
                if last is not None and at > last:
                    return {"status": "closed", "reason": "after_last_order", "minutes_to_last_order": 0}
                return {
                    "status": "open",
                    "reason": "listed_open",
                    "minutes_to_last_order": last - at if last is not None else None,
                    **({"minutes_to_close": end - at} if include_close else {}),
                }
    if any(w in ONLY_CLOSES.sub("", low) for w in UNCERTAIN):
        return {**unknown, "reason": "hours_have_exceptions"}
    return {"status": "closed", "reason": "outside_listed_hours", "minutes_to_last_order": None}


# Drinks are often served after the kitchen's last order, which a bar guest does not mind.
DRINKS_UNTIL = re.compile(r"(?:飲品|飲料|ドリンク|drinks?)[^\d]{0,8}(\d{1,2}):(\d{2})", re.I)


_ON_CLOSING_DATE = {"status": "closed", "reason": "listed_closing_day", "minutes_to_last_order": None}


def closes_on_date(hours, closed, day):
    """Whether a page names `day` (YYYY-MM-DD) among the dates that it closes on."""
    day = date.fromisoformat(day)
    return day in closing_dates(hours, today=day) or day in closing_dates(closed, field=True, today=day)


def restaurant_visit(row, info, day, clock, market=None):
    """A date-specific Maps report is advisory. Never use it as inventory or permanent closure."""
    market = market or row.get("destination") or row.get("market") or info.get("market")
    if any(closed_down(source.get(key)) for source in (info, row) for key in ("hours", "closed")):
        return {"status": "closed", "reason": "closed_down", "minutes_to_last_order": None}
    if day and any(closes_on_date(source.get("hours"), source.get("closed"), day) for source in (info, row)):
        return dict(_ON_CLOSING_DATE)  # the shop's own notice says more than usual hours or a general holiday table
    own, google = info.get("hours") or row.get("hours"), info.get("google")
    listed = google.get("hours") if isinstance(google, dict) else None
    regular = at_visit(own or listed, day, clock, market)
    if regular and listed and not own:
        regular = {**regular, "hours_source": MAP_SOURCE}
    if regular and regular["reason"] == "hours_missing":
        # Part of a week can say that the place is open, never that it is closed.
        parts = (source.get("some_hours") for source in (info, info.get("google") or {}, row) if isinstance(source, dict))
        regular = next((found for text in parts if text and (found := at_visit(text, day, clock, market))["status"] == "open"), regular)
    if day and (not regular or regular["reason"] == "hours_missing"):
        local_day = date.fromisoformat(day)
        if year_end(local_day, market) or public_holiday(local_day, market):
            regular = {"status": "unknown", "reason": "holiday_hours_unconfirmed", "minutes_to_last_order": None}
    if not day:
        return regular
    matched = google.get("dated_hours") if isinstance(google, dict) else None
    # An unrelated dated entry must not hide the branch's hours for this day.
    calendars = [(info.get("dated_hours"), row.get("provider")), (row.get("dated_hours"), row.get("provider")),
                 (matched, MAP_SOURCE)]
    counterparts = info.get("counterpart_hours") or ()
    calendars.extend((p.get("dated_hours"), p["provider"]) for p in counterparts)
    previous = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    entries = [(d, source) for d, source in calendars if isinstance(d, dict)]
    relevant = [(d, source) for d, source in entries if day in d]
    overnight = [(d, source) for d, source in entries if previous in d]
    dates, provider = next(iter(relevant or overnight), ({}, None))
    if any(d[day] != dates[day] for d, _ in relevant[1:]):
        return dict(status="unknown", reason="holiday_hours_unconfirmed",
                    conflicting_hours=True, minutes_to_last_order=None)
    if not dates:
        if regular and regular["reason"] in ("hours_missing", "hours_not_parsed"):
            # On ordinary days a verified branch's hours may fill missing
            # evidence; an incomplete week can confirm open but never closed.
            for page in counterparts:
                text = page.get("hours") or page.get("some_hours")
                alt = at_visit(text, day, clock, market)
                if alt and alt["status"] == "open":
                    return dict(alt, hours_source=page["provider"])
        return regular
    change = dates.get(day)
    result = dict(source=provider or MAP_SOURCE, date=day, minutes_to_last_order=None)
    if clock:
        minute = int(clock[:2])*60 + int(clock[3:])
        carry = [[0, end-1440] for _, end in dates.get(previous, {}).get("intervals", []) if end > 1440]
        if any(minute < end for _, end in carry) and any(d[previous] != dates[previous] for d, _ in overnight):
            return dict(result, status="unknown", reason="holiday_hours_unconfirmed", conflicting_hours=True)
        if any(minute < end for _, end in carry):
            if change and change.get("status") != "special":
                return dict(result, status="unknown", reason="holiday_hours_unconfirmed")
            return dict(result, status="open", reason="special_hours", intervals=carry)
    if not change:
        return regular
    if change["status"] == "uncertain":
        if change.get("conflicting_hours"):
            result["conflicting_hours"] = True
        return dict(result, status="unknown", reason="holiday_hours_unconfirmed")
    if change["status"] == "closed":
        return dict(result, status="closed", reason="special_hours_closed")
    intervals = change["intervals"]
    status = "unknown"
    if clock:
        status = "open" if any(a <= minute < b for a, b in intervals) else "closed"
        if status == "open" and regular and regular["reason"] in ("after_last_order", "drinks_only"):
            return regular
    return dict(result, status=status, reason="special_hours", intervals=intervals)


def contradicts_seat(visit):
    """An explicit closure or contradictory dated evidence cannot establish an open visit."""
    return bool(visit and (visit.get("conflicting_hours") or visit.get("reason") == "closed_down"
                or visit.get("status") == "closed" and visit.get("reason") in {"special_hours", "special_hours_closed"}))


def with_seat(visit, row, clock):
    """A table on sale at the asked time says that the place is open then, whatever its usual hours leave unclear.
    It also outweighs the usual hours on the map, but not those of the place's own page."""
    unsure = visit and (visit["status"] == "unknown" or visit.get("hours_source") == MAP_SOURCE and visit["status"] == "closed")
    if unsure and not contradicts_seat(visit) and clock and clock in (row.get("available_times") or ()):
        return {"status": "open", "reason": "seat_on_sale", "minutes_to_last_order": None}
    return visit


def at_visit(text, day, clock, market=None):
    """Whether listed hours cover a visit on `day` (YYYY-MM-DD) at `clock` (HH:MM), or None without both."""
    if not day or not clock:
        return None
    day, minute = date.fromisoformat(day), int(clock[:2]) * 60 + int(clock[3:])
    text = text if isinstance(text, str) else None
    window = service_window(text, day.weekday(), minute, day, market)
    if window["reason"] == "after_last_order":
        ends = [int(m[1]) * 60 + int(m[2]) for m in DRINKS_UNTIL.finditer(unicodedata.normalize("NFKC", text))]
        late = lambda m: m + 1440 if m < 360 else m  # noqa: E731
        if any(late(minute) <= late(end) for end in ends):
            return {"status": "open", "reason": "drinks_only", "minutes_to_last_order": 0}
    return window


# What a closing-day field may say beside weekdays without opening the place on one of them.
_OTHER_CLOSINGS = re.compile(r"第[\d一二三四五]+(?:[月火水木金土日](?:曜日?)?)?|年末年始|不定(?:期)?休(?:あり|有り)?")
_REOPENS = re.compile(r"営業|場合|除|翌|無休|異な|振替|変更|貸切|open|except", re.I)


def closing_day(text, day, market=None) -> bool:
    """Whether a page's own closing-day field closes `day` (YYYY-MM-DD). Only a rule that is understood whole counts."""
    if not isinstance(text, str) or not day:
        return False
    day = date.fromisoformat(day)
    if year_end(day, market):
        return False
    text = unicodedata.normalize("NFKC", text).strip()
    rule, *notes = text.split("※")
    if any(_REOPENS.search(note) or "休" not in note for note in notes):
        return False
    rule = re.sub(CLOSED + r"\s*:?", "", rule, count=1)
    weekdays, holidays = set(), False
    for token in filter(None, re.split(r"[・、,，/\s。]+", rule)):
        if re.fullmatch(r"祝日?", token):
            holidays = True
        elif not _OTHER_CLOSINGS.fullmatch(token):
            days = _days(token)
            if not days:
                return False
            weekdays |= days
    # Many places open on a holiday that falls on their closing day.
    holiday = public_holiday(day, market)
    return holidays if holiday else holiday is False and day.weekday() in weekdays


def visit_window(hours, closed, day, clock, market=None):
    """`at_visit`, after the closing day that a page names apart from its hours."""
    if day and closes_on_date(hours, closed, day) or closing_day(closed, day, market):
        return dict(_ON_CLOSING_DATE)
    return at_visit(hours, day, clock, market)


def next_visit(now):
    """The next half hour a guest nearby can still reach, as (date, clock). Seat calendars use half hours."""
    start = now + timedelta(minutes=10)
    start += timedelta(minutes=-start.minute % 30)
    return start.date().isoformat(), f"{start:%H:%M}"
