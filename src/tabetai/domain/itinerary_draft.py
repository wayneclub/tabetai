"""The itinerary draft a host writes from the user's own text: its fields, limits and errors.

A draft holds only what the user said. Problems come back as a list, never as an exception,
so the host can ask about all of them at once.
"""
from datetime import date, timedelta
from functools import lru_cache
import re

MAX_DAYS = 14
# slot: (usual time, first time, last time)
SLOTS = {
    "breakfast": ("08:30", "07:00", "10:00"),
    "lunch": ("12:00", "11:00", "14:00"),
    "snack": ("15:00", "14:00", "17:00"),
    "dinner": ("19:00", "17:00", "21:00"),
    "late": ("21:30", "20:30", "23:30"),
}
STATUSES = ("fixed", "wanted", "open")
PRIORITIES = ("must", "nice")
ANCHORS = ("sight", "hotel", "station", "airport", "other")
TIME_HINTS = {"morning": "10:00", "noon": "12:30", "afternoon": "15:00", "evening": "17:30", "night": "20:30"}
EVENTS = ("arrive", "depart")
_CLOCK = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")


@lru_cache(maxsize=1440)
def minutes(clock):
    return int(clock[:2]) * 60 + int(clock[3:])


def _day(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


class _Check:
    def __init__(self):
        self.errors, self.assumed = [], []

    def error(self, path, code, value=None, **more):
        self.errors.append({"path": path, "code": code, **({"value": value} if value is not None else {}), **more})

    def items(self, owner, key, path):
        """The objects of a list with their paths. A missing list is empty."""
        rows = owner.get(key)
        if rows is None:
            return []
        if not isinstance(rows, list):
            self.error(path, "not_a_list")
            return []
        found = []
        for index, row in enumerate(rows):
            if isinstance(row, dict):
                found.append((f"{path}[{index}]", row))
            else:
                self.error(f"{path}[{index}]", "not_an_object")
        return found

    def text(self, owner, key, path):
        value = owner.get(key)
        if value is None or isinstance(value, str):
            return (value or "").strip() or None
        self.error(f"{path}.{key}" if path else key, "not_text")
        return None

    def choice(self, owner, key, path, allowed, default=None):
        value = owner.get(key, default)
        if value is None:
            return None
        if not isinstance(value, str) or value not in allowed:
            self.error(f"{path}.{key}", "unknown_value", value, allowed=list(allowed))
            return None
        return value

    def number(self, owner, key, top, default=None):
        value = owner.get(key)
        if value is None:
            return default
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= top:
            self.error(key, "bad_number", value)
            return default
        return value

    def clock(self, owner, path):
        value = owner.get("time")
        if value is None:
            return None
        if not isinstance(value, str) or not _CLOCK.fullmatch(value):
            self.error(f"{path}.time", "bad_time", value)
            return None
        return value


def _keep(**values):
    return {key: value for key, value in values.items() if value is not None}


def _anchors(check, day, path):
    found = []
    for at, row in check.items(day, "anchors", f"{path}.anchors"):
        name, area = check.text(row, "name", at), check.text(row, "area", at)
        if not name and not area:
            check.error(at, "needs_name_or_area")
        found.append(_keep(type=check.choice(row, "type", at, ANCHORS, "sight") or "sight", name=name or area, area=area,
                           time_hint=check.choice(row, "time_hint", at, tuple(TIME_HINTS)), time=check.clock(row, at),
                           event=check.choice(row, "event", at, EVENTS), confidence=row.get("confidence")))
    return found


def _meals(check, day, path):
    found, seen = [], set()
    for at, row in check.items(day, "meals", f"{path}.meals"):
        slot = check.choice(row, "slot", at, tuple(SLOTS))
        if slot is None:
            if "slot" not in row:
                check.error(f"{at}.slot", "missing")
            continue
        if slot in seen:
            check.error(f"{at}.slot", "repeated", slot)
            continue
        seen.add(slot)
        status = check.choice(row, "status", at, STATUSES, "open") or "open"
        shop, clock = check.text(row, "shop_name", at), check.clock(row, at)
        if status == "fixed" and not shop:
            check.error(f"{at}.shop_name", "missing")
        if status == "fixed" and not clock:
            check.assumed.append(f"{at}.time")
            clock = SLOTS[slot][0]
        found.append(_keep(slot=slot, status=status, shop_name=shop, time=clock, cuisine=check.text(row, "cuisine", at),
                           genre=check.text(row, "genre", at), area_hint=check.text(row, "area_hint", at),
                           confidence=row.get("confidence")))
    return found


def _fill(day):
    """Lunch and dinner are part of every day, unless the traveller is not there yet or has left."""
    arrive = [minutes(a["time"]) for a in day["anchors"] if a.get("event") == "arrive" and a.get("time")]
    depart = [minutes(a["time"]) for a in day["anchors"] if a.get("event") == "depart" and a.get("time")]
    have = {meal["slot"] for meal in day["meals"]}
    for slot in ("lunch", "dinner"):
        _, first, last = map(minutes, SLOTS[slot])
        if slot in have or (arrive and max(arrive) + 30 > last) or (depart and min(depart) - 90 < first):
            continue
        day["meals"].append({"slot": slot, "status": "open", "added": True})
    order = list(SLOTS)
    day["meals"].sort(key=lambda meal: order.index(meal["slot"]))


def check_draft(raw, today):
    """(clean draft, errors). The clean draft has every day of the trip and an `assumed` list."""
    check = _Check()
    if not isinstance(raw, dict):
        check.error("", "not_an_object")
        return {}, check.errors
    dates = raw.get("dates")
    if not isinstance(dates, dict):
        check.error("dates", "missing" if dates is None else "not_an_object")
        dates = {}
    start, end = _day(dates.get("start")), _day(dates.get("end"))
    for key, value in (("start", start), ("end", end)):
        if value is None and dates:
            check.error(f"dates.{key}", "bad_date" if dates.get(key) else "missing", dates.get(key))
    trip = []
    if start and end:
        if start < today:
            check.error("dates.start", "in_the_past", start.isoformat())
        if end < start:
            check.error("dates.end", "before_start", end.isoformat())
        elif (end - start).days >= MAX_DAYS:
            check.error("dates", "too_long", (end - start).days + 1, allowed=MAX_DAYS)
        else:
            trip = [(start + timedelta(days=n)).isoformat() for n in range((end - start).days + 1)]

    days = {}
    for path, row in check.items(raw, "days", "days"):
        value = _day(row.get("date"))
        key = value.isoformat() if value else None
        if not value:
            check.error(f"{path}.date", "bad_date" if row.get("date") else "missing", row.get("date"))
        elif trip and key not in trip:
            check.error(f"{path}.date", "outside_the_trip", key)
        elif key in days:
            check.error(f"{path}.date", "repeated", key)
        day = _keep(date=key, city=check.text(row, "city", path))
        day.update(anchors=_anchors(check, row, path), meals=_meals(check, row, path))
        if key:
            days.setdefault(key, day)

    wishes = []
    for path, row in check.items(raw, "wishlist", "wishlist"):
        shop, cuisine = check.text(row, "shop_name", path), check.text(row, "cuisine", path)
        if not shop and not cuisine:
            check.error(path, "needs_shop_or_cuisine")
        wishes.append(_keep(shop_name=shop, cuisine=cuisine, genre=check.text(row, "genre", path),
                            area_hint=check.text(row, "area_hint", path),
                            priority=check.choice(row, "priority", path, PRIORITIES, "nice") or "nice"))

    wants = raw.get("preferences")
    if wants is not None and not isinstance(wants, dict):
        check.error("preferences", "not_an_object")
        wants = None
    preferences = {}
    for key in ("allergy", "avoid", "prefer"):
        value = (wants or {}).get(key) or []
        if not isinstance(value, list) or not all(isinstance(word, str) for word in value):
            check.error(f"preferences.{key}", "not_a_list")
            continue
        preferences[key] = [word.strip() for word in value if word.strip()]
    preferences["no_raw"] = (wants or {}).get("no_raw") is True

    if raw.get("party") is None:
        check.assumed.insert(0, "party")
    draft = _keep(title=check.text(raw, "title", ""), city=check.text(raw, "city", ""), base_area=check.text(raw, "base_area", ""),
                  party=check.number(raw, "party", 100, 2), budget=check.number(raw, "budget_per_meal_jpy", 1_000_000),
                  notes=check.text(raw, "notes", ""))
    draft.update(dates={"start": trip[0], "end": trip[-1]} if trip else {}, wishlist=wishes, preferences=preferences,
                 days=[days.get(key) or {"date": key, "anchors": [], "meals": []} for key in trip], assumed=check.assumed)
    for day in draft["days"]:
        _fill(day)
    return draft, check.errors
