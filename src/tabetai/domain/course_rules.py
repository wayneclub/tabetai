"""Filter explicit offer constraints without turning missing terms into seat promises."""

import json
import re
from datetime import date
from unicodedata import normalize

from tabetai.domain.local_calendar import public_holiday
from tabetai.domain.ranking import _pick_course, course_meal

# When a course names its season but no dates. Each has a month to spare: shops start early and end late.
_SEASONS = {"春": (2, 3, 4, 5, 6), "夏": (5, 6, 7, 8, 9), "秋": (8, 9, 10, 11, 12), "冬": (11, 12, 1, 2, 3)}
_SEASON = re.compile(r"([春夏秋冬][春夏秋冬・/]*)(?:季節|季|期|天|の)?限定")
_OCCASIONS = tuple(
    (re.compile(words, re.I), months)
    for words, months in (
        (r"クリスマス|christmas|x'?mas|natale|聖誕|圣诞", (11, 12)),
        (r"バレンタイン|valentine|情人節|情人节", (1, 2, 3)),
        (r"ハロウィ[ンー]|halloween|萬聖節|万圣节", (9, 10, 11)),
        (r"(?:お?花見|桜)(?:の)?(?:季節|時期)?限定", (2, 3, 4, 5)),
    )
)


# Shops also use the course list as a notice board. These name no meal that a guest can book.
_UNBOOKABLE = re.compile(
    r"^[※*\s]*(?:此|本|這個|这个|こちらの?|この)?(?:套餐|方案|コース|プラン)?(?:は|目前|暫時)?\s*"
    r"(?:(?:無法|无法|不能|不可|不接受)(?:預約|预约|預訂|预订)|ご?予約(?:は)?(?:できません|不可|いただけません|承れません|受け付けておりません))")
_CLOSED_NOTICE = re.compile(r"\d{1,2}(?:月|/)\d{1,2}.*(?:休業|休业|止營業|止营业|停止營業|店休|公休|休息|お休み)")
_HOLDERS_ONLY = re.compile(r"(?:僅限|仅限|限)[^。\n]{0,40}(?:股東|股东)|株主(?:様)?(?:ご)?優待[^。\n]{0,12}(?:専用|限定|のみ|お持ちの)")


def is_notice(plan):
    """Whether an entry of the course list only tells something, or is sold to holders of a voucher alone."""
    name, text = (normalize("NFKC", plan.get(key) or "") for key in ("name", "summary"))
    token = isinstance(price := plan.get("price_jpy"), (int, float)) and price <= 10  # a notice needs some price
    return bool(_UNBOOKABLE.search(name) or token and _CLOSED_NOTICE.search(name)
                or _HOLDERS_ONLY.search(name) or _HOLDERS_ONLY.search(text))


def _usual_months(name):
    """The months a stated season or occasion can mean, or None when the name says nothing."""
    name = normalize("NFKC", name or "").replace("’", "'")
    found = [months for words, months in _OCCASIONS if words.search(name)]
    found += [_SEASONS[c] for m in _SEASON.finditer(name) for c in m[1] if c in _SEASONS]
    return {month for months in found for month in months} or None


# "僅限12/28～1/3" or "12月28日〜1月3日限定". Without a word such as 限 the dates can be a notice about something else.
_DAY = r"(\d{1,2})(?:/|月)(\d{1,2})日?/?"
_SPAN = re.compile(rf"(?:僅限|仅限|限定|only)\s*[:：]?\s*{_DAY}\s*[~〜\-–]\s*{_DAY}|{_DAY}\s*[~〜\-–]\s*{_DAY}\s*(?:の|期間)?(?:限定|限り|のみ|only)", re.I)


_LAST_DAY = re.compile(r"(?:(20\d\d)[/年])?(?<!\d)(\d{1,2})(?:/|月)(\d{1,2})日?(?:\s*[(][^)]{1,3}[)])?\s*(?:まで(?!の?ご?予約|に)|為止|为止|截止|止)")


def _after_last_day(text, day):
    """Whether "～12/31止" is over. Without a year the end is the one within half a year before or after the visit."""
    found = _LAST_DAY.search(text)
    if not found:
        return False
    year, month, last = (int(x) if x else None for x in found.groups())
    try:
        if year:
            return day > date(year, month, last)
        ends = [date(y, month, last) for y in (day.year - 1, day.year)]
    except ValueError:
        return False
    return any(0 < (day - end).days <= 183 for end in ends)


def _outside_stated_dates(name, day):
    """Whether the name sells the course on other dates only. The span can run over the new year."""
    name = normalize("NFKC", name or "")
    found = _SPAN.search(name)
    if not found:
        return _after_last_day(name, day)
    first, start, last, end = (int(x) for x in found.groups() if x)
    if not (1 <= first <= 12 and 1 <= last <= 12 and 1 <= start <= 31 and 1 <= end <= 31):
        return False
    now, start, end = (day.month, day.day), (first, start), (last, end)
    return not (start <= now <= end if start <= end else now >= start or now <= end)


def exclusion(plan, day, clock, people, market=None):
    if plan.get("non_meal") or is_notice(plan):
        return "non_meal"
    if people and (people < (plan.get("min_people") or 1) or people > (plan.get("max_people") or 999)):
        return "party"
    if day:
        when = date.fromisoformat(day)
        limited = plan.get("weekdays") or plan.get("holidays")
        if limited and when.weekday() not in (plan.get("weekdays") or ()):
            if not (plan.get("holidays") and public_holiday(when, market or plan.get("market"))):
                return "weekday"
        ranges = plan.get("date_ranges")
        if ranges and not any(
            (not start or start <= day) and (not end or day <= end) for start, end in ranges
        ):
            return "date"
        if not ranges and _outside_stated_dates(plan.get("name"), when):
            return "date"
        months = plan.get("months") or (None if ranges else _usual_months(plan.get("name")))
        if months and when.month not in months:
            return "date"
    if clock:
        meal = plan.get("meal") or course_meal(plan.get("name") or "")
        start, end = plan.get("start_time") or "00:00", plan.get("end_time") or "99:99"
        # A window that ends before it starts runs past midnight.
        if not (start <= clock <= end if start <= end else clock >= start or clock <= end):
            return "hours"
        if meal == "teatime" and not "13:00" <= clock < "18:00":
            return "meal"
        if meal in ("lunch", "dinner") and meal != ("lunch" if clock < "16:00" else "dinner"):
            return "meal"
    return None


def pick_course(courses, meal, budget, day, clock, people, market=None, **avoiding):
    """The course that says what this visit costs. A course sold for other visits says nothing about it."""
    open_to_us = [c for c in courses if not exclusion(c, day, clock, people, market)]
    return _pick_course(open_to_us, meal, budget, **avoiding)


def shown_courses(courses, day, clock, people, market=None):
    """The courses this visit can book, or all of them when none fits."""
    courses = [c for c in courses if not is_notice(c)]
    return [c for c in courses if not exclusion(c, day, clock, people, market)] or courses


def eligible_plans(plans, day, clock, people, market=None):
    """Deduplicate within a seller only, preserving distinct prices, terms and plan IDs."""
    seen = set()
    kept = []
    for plan in plans:
        if exclusion(plan, day, clock, people, market):
            continue
        title = "".join(normalize("NFKC", plan.get("name") or "").casefold().split())
        key = json.dumps({**plan, "name": title}, sort_keys=True, ensure_ascii=False)
        if key not in seen:
            kept.append(plan)
            seen.add(key)
    return kept
