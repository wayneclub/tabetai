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


def _usual_months(name):
    """The months a stated season or occasion can mean, or None when the name says nothing."""
    name = normalize("NFKC", name or "").replace("’", "'")
    found = [months for words, months in _OCCASIONS if words.search(name)]
    found += [_SEASONS[c] for m in _SEASON.finditer(name) for c in m[1] if c in _SEASONS]
    return {month for months in found for month in months} or None


def exclusion(plan, day, clock, people, market=None):
    if plan.get("non_meal"):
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
    return [c for c in courses if not exclusion(c, day, clock, people, market)] or list(courses)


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
