"""Filter explicit offer constraints without turning missing terms into seat promises."""

import json
import re
from datetime import date
from unicodedata import normalize

from tabetai.domain.food_hours import japan_holiday
from tabetai.domain.ranking import course_meal

# A Christmas course whose page gives no period. Shops sell it from November.
_CHRISTMAS = re.compile(r"クリスマス|christmas|x'?mas|natale|聖誕|圣诞", re.I)


def exclusion(plan, day, clock, people):
    if plan.get("non_meal"):
        return "non_meal"
    if people and (people < (plan.get("min_people") or 1) or people > (plan.get("max_people") or 999)):
        return "party"
    if day:
        when = date.fromisoformat(day)
        limited = plan.get("weekdays") or plan.get("holidays")
        if limited and when.weekday() not in (plan.get("weekdays") or ()):
            if not (plan.get("holidays") and japan_holiday(when)):
                return "weekday"
        ranges = plan.get("date_ranges")
        if ranges and not any(
            (not start or start <= day) and (not end or day <= end) for start, end in ranges
        ):
            return "date"
        if plan.get("months") and when.month not in plan["months"]:
            return "date"
        if not ranges and when.month < 11 and _CHRISTMAS.search(normalize("NFKC", plan.get("name") or "").replace("’", "'")):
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


def eligible_plans(plans, day, clock, people):
    """Deduplicate within a seller only, preserving distinct prices, terms and plan IDs."""
    seen = set()
    kept = []
    for plan in plans:
        if exclusion(plan, day, clock, people):
            continue
        title = "".join(normalize("NFKC", plan.get("name") or "").casefold().split())
        key = json.dumps({**plan, "name": title}, sort_keys=True, ensure_ascii=False)
        if key not in seen:
            kept.append(plan)
            seen.add(key)
    return kept
