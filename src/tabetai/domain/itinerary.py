"""Put restaurants into the meals of a trip: hours, travel, variety and wishes.

The search is greedy with local exchange. A trip has a few meals a day and a few places per
meal, so this needs no solver package. Every weight is in WEIGHTS.
"""
from dataclasses import dataclass, field
from functools import lru_cache
from time import monotonic

from tabetai.domain.food_hours import at_visit, visit_window
from tabetai.domain.itinerary_draft import SLOTS, TIME_HINTS, minutes
from tabetai.domain.venue import distance_m

WEIGHTS = {
    "filled": 30.0,          # a meal with a place, before anything about the place
    "quality": 10.0,         # first of the recommendations, down to 0 for the last
    "must": 60.0,            # the user must eat here
    "nice": 14.0,
    "asked_meal": 6.0,       # a wished shop at the meal the user named it for
    "seat_open": 8.0,
    "seat_none_listed": -5.0,  # still possible: the user may wait for a seat
    "no_online_booking": -4.0,
    "hours_unknown": -3.0,
    "last_order_soon": -4.0,  # under 45 minutes to the last order
    "over_budget": -16.0,    # at twice the budget. Less in proportion
    "diet_caution": -5.0,
    "regional": 3.0,         # a documented specialty of the area
    "half_hour_off": -1.0,   # each half hour from the usual or asked time
    "travel_minute": -0.3,
    "same_cuisine": -7.0,    # twice in a row
}
STAY = {"breakfast": 45, "lunch": 60, "snack": 45, "dinner": 100, "late": 60}
WALK_M = 1300
DETOUR = 1.3        # streets are longer than a straight line
WALK_M_PER_MIN = 75
TRAIN_WAIT_MIN = 10
TRAIN_M_PER_MIN = 400
OUT_OF_THE_STATION_MIN = 30  # after an arrival, before the first meal
CLOCKS_KEPT = 4     # times tried for one place at one meal
ROUNDS = 12
STARTS = 5
SEARCH_S = 2.0      # then the best plan so far. A long trip on a slow machine reaches it
SNACK_KINDS = frozenset("dessert cafe kissaten coffee tea matcha japanese_tea black_tea kanmi cake pancakes bakery "
                        "bubble_tea juice afternoon_tea takoyaki".split())
LUNCH_KINDS = frozenset("ramen udon soba tsukemen curry sandwich hoto okonomiyaki tonkatsu tofu".split())
LATE_KINDS = frozenset("bar cocktail_bar whisky_bar wine_bar beer_bar sake_bar shochu_bar pub standing_bar".split())


@dataclass(eq=False)
class Place:
    key: str
    name: str
    geo: dict | None = None
    hours: str | None = None
    kind: str | None = None           # cuisine, to avoid the same one twice in a row
    prices: dict = field(default_factory=dict)  # {"lunch": yen, "dinner": yen}
    quality: float = 0.5
    seats: dict = field(default_factory=dict)   # meal id: {"state": ..., "times": [...]}
    caution: bool = False
    regional: bool = False
    wish: str | None = None           # "must", "nice" or None
    asked_for: str | None = None      # id of the meal the user named it for
    closed: str | None = None         # closing days, when the page names them apart from its hours
    data: dict = field(default_factory=dict)

    def window(self, day, clock):
        return visit_window(self.hours, self.closed, day, clock, self.data.get("destination") or self.data.get("market"))


@dataclass(eq=False)
class Meal:
    day: str
    slot: str
    status: str = "open"
    clock: str | None = None          # set only when the user gave a time
    kind: str | None = None           # cuisine the user asked for here
    candidates: list = field(default_factory=list)
    wishes_only: bool = False         # exists only to hold a wish. It may stay empty

    @property
    def id(self):
        return f"{self.day}/{self.slot}"


@dataclass(eq=False)
class Stop:
    name: str
    geo: dict | None = None
    at: int | None = None             # minutes after midnight. None: any time of the day
    exact: bool = False               # the user gave a clock time
    event: str | None = None          # "arrive", "depart", "start", "end"


@dataclass(eq=False)
class Option:
    place: Place
    clock: str
    score: float
    hours: dict | None


def travel(a, b):
    """An estimate from the straight line, never a route. None when a position is unknown."""
    metres = distance_m(a, b) if a and b else None
    if metres is None:
        return None
    metres *= DETOUR
    walk = metres <= WALK_M
    spent = metres / WALK_M_PER_MIN if walk else TRAIN_WAIT_MIN + metres / TRAIN_M_PER_MIN
    return {"km": round(metres / 1000, 1), "minutes": max(1, round(spent)), "mode": "walk" if walk else "train", "estimated": True}


def _spent(a, b):
    return _way(a["lat"], a["lng"], b["lat"], b["lng"]) if a and b else 0


@lru_cache(maxsize=20_000)
def _way(*ends):
    leg = travel({"lat": ends[0], "lng": ends[1]}, {"lat": ends[2], "lng": ends[3]})
    return leg["minutes"] if leg else 0


def stops_of(day, locate, base=None):
    """The fixed frame of a day. `locate(anchor)` gives a position or None."""
    stops, hotel = [], None
    for anchor in day["anchors"]:
        geo = locate(anchor)
        if anchor["type"] == "hotel":
            hotel = hotel or Stop(anchor["name"], geo)
            continue
        clock = anchor.get("time") or TIME_HINTS.get(anchor.get("time_hint"))
        stops.append(Stop(anchor["name"], geo, minutes(clock) if clock else None, bool(anchor.get("time")), anchor.get("event")))
    hotel = hotel or base
    if hotel and hotel.geo:
        if not any(s.event == "arrive" for s in stops):
            stops.append(Stop(hotel.name, hotel.geo, 0, event="start"))
        if not any(s.event == "depart" for s in stops):
            stops.append(Stop(hotel.name, hotel.geo, 1440, event="end"))
    return stops


def route(stops, visits):
    """Every stop and visit of a day in order. A sight without a time goes where it adds least travel."""
    order = sorted((s for s in stops if s.at is not None), key=lambda s: s.at)
    order = sorted([*order, *visits], key=lambda s: s.at)
    for sight in (s for s in stops if s.at is None):
        first = 1 if order and order[0].event in ("start", "arrive") else 0
        evening = next((i for i, s in enumerate(order) if s.at is not None and s.at >= 1020), len(order))
        best = None
        for at in range(first, max(first, evening) + 1):
            before = order[at - 1].geo if at else None
            after = order[at].geo if at < len(order) else None
            added = _spent(before, sight.geo) + _spent(sight.geo, after) - _spent(before, after)
            if best is None or added < best[0]:
                best = added, at
        order.insert(best[1], sight)
    return order


def _seat(place, meal, clock):
    """(state, whether `clock` can be taken). A slot that is not listed is never proof of a full house."""
    seat = place.seats.get(meal.id) or {}
    times = seat.get("times")
    return seat.get("state") or "not_checked", not times or clock in times


def options_for(meal, place, budget=None, stops=()):
    """The times this place can take this meal, best first, without known closed hours and trains."""
    usual, first, last = SLOTS[meal.slot]
    if meal.status == "fixed":
        return [Option(place, meal.clock, 0.0, place.window(meal.day, meal.clock))]
    clocks = [meal.clock] if meal.clock else [
        f"{m // 60:02d}:{m % 60:02d}" for m in range(minutes(first), minutes(last) + 1, 30)]
    seats = (place.seats.get(meal.id) or {}).get("times")
    if seats and not meal.clock:
        clocks = [c for c in seats if first <= c <= last]
    found = []
    for clock in clocks:
        state, free = _seat(place, meal, clock)
        # A seat on sale is better proof than the page's general rule.
        window = at_visit(place.hours, meal.day, clock, place.data.get("destination") or place.data.get("market")) if state == "open" and free else place.window(meal.day, clock)
        if window["status"] == "closed":
            continue
        score = WEIGHTS["filled"] + WEIGHTS["quality"] * place.quality
        score += WEIGHTS.get(place.wish, 0) + (WEIGHTS["asked_meal"] if place.asked_for == meal.id else 0)
        if state == "open" and not free:
            state = "none_listed"  # other times are open, not the one the user asked for
        score += {"open": WEIGHTS["seat_open"], "none_listed": WEIGHTS["seat_none_listed"],
                  "no_online_booking": WEIGHTS["no_online_booking"]}.get(state, 0)
        if window["status"] == "unknown":
            score += WEIGHTS["hours_unknown"]
        left = window.get("minutes_to_last_order")
        if left is not None and left < 45:
            score += WEIGHTS["last_order_soon"]
        price = place.prices.get("dinner" if meal.slot in ("dinner", "late") else "lunch")
        if budget and price and price > budget:
            score += WEIGHTS["over_budget"] * min(2.0, price / budget - 1)
        score += WEIGHTS["diet_caution"] * place.caution + WEIGHTS["regional"] * place.regional
        score += WEIGHTS["half_hour_off"] * abs(minutes(clock) - minutes(meal.clock or usual)) / 30
        option = Option(place, clock, score, window)
        if not any(stop.at is not None and _stop_clash(meal, option, stop) for stop in stops):
            found.append(option)
    found.sort(key=lambda o: (-o.score, o.clock))
    return found[:CLOCKS_KEPT]


def takes(meal, place):
    """Whether a wished shop may fill this meal. An asked cuisine keeps its meal."""
    if place.asked_for == meal.id:
        return True
    if meal.status == "fixed" or (meal.status == "wanted" and meal.kind and meal.kind != place.kind):
        return False
    if place.kind in SNACK_KINDS:
        return meal.slot in ("snack", "breakfast")
    if place.kind in LATE_KINDS:
        return meal.slot == "late"
    return meal.slot in ("lunch", "dinner")


def room_for_wishes(meals, days, wishes):
    """Meals to add so that wished sweets and bars have a place in the day. They may stay empty."""
    have, added = {meal.id for meal in meals}, []
    for kinds, slot in ((SNACK_KINDS, "snack"), (LATE_KINDS, "late")):
        if any(wish.kind in kinds for wish in wishes):
            added += [Meal(day, slot, wishes_only=True) for day in days if f"{day}/{slot}" not in have]
    return added


def _clash(a, b):
    """Whether two visits (start, stay, geo) overlap, with the way between them."""
    if a[0] > b[0]:
        a, b = b, a
    return a[0] + a[1] + _spent(a[2], b[2]) > b[0]


def _stop_clash(meal, option, stop):
    start, stay = minutes(option.clock), STAY[meal.slot]
    way = _spent(option.place.geo, stop.geo)
    if stop.event == "arrive":
        return stop.at + max(way, OUT_OF_THE_STATION_MIN) > start
    if stop.event == "depart":
        return start + stay + way > stop.at
    return stop.exact and start < stop.at + way and stop.at < start + stay + way


class _Search:
    def __init__(self, meals, stops, options):
        self.meals, self.stops, self.options = meals, stops, options
        self.days = {}
        for index, meal in enumerate(meals):
            self.days.setdefault(meal.day, []).append(index)
        self.day_score = lru_cache(maxsize=None)(self._day_score)
        self.until = monotonic() + SEARCH_S

    def fits(self, picks, index, option):
        """Hard rules. Two things the user fixed never exclude each other: that is a conflict to report."""
        meal = self.meals[index]
        if meal.status == "fixed":
            return True
        mine = minutes(option.clock), STAY[meal.slot], option.place.geo
        for other, pick in enumerate(picks):
            if other == index or pick is None:
                continue
            if pick.place.key == option.place.key:
                return False
            if self.meals[other].day == meal.day and _clash(
                    mine, (minutes(pick.clock), STAY[self.meals[other].slot], pick.place.geo)):
                return False
        return True

    def _day_score(self, day, picks):
        visits = [Stop(p.place.name, p.place.geo, minutes(p.clock)) for p in picks if p]
        order = [s.geo for s in route(self.stops[day], visits) if s.geo]
        way = sum(_spent(a, b) for a, b in zip(order, order[1:]))
        return sum(p.score for p in picks if p) + WEIGHTS["travel_minute"] * way

    def total(self, picks):
        score = sum(self.day_score(day, tuple(picks[i] for i in at)) for day, at in self.days.items())
        kinds = [p.place.kind for p in picks if p]
        return score + WEIGHTS["same_cuisine"] * sum(a is not None and a == b for a, b in zip(kinds, kinds[1:]))

    def best(self, picks, index, skip=()):
        """The best option for one meal with the others as they are, or None."""
        found, score = None, None
        for option in self.options[index]:
            if option.place.key in skip or not self.fits(picks, index, option):
                continue
            value = self.total([*picks[:index], option, *picks[index + 1:]])
            if score is None or value > score + 1e-9:
                found, score = option, value
        return found

    def _exchange(self, picks, index, option):
        """Take a place from another meal, or its time, and give that meal its next best."""
        trial, moved = [*picks[:index], option, *picks[index + 1:]], []
        for other, pick in enumerate(picks):
            if other != index and pick and self.meals[other].status != "fixed":
                same_day = self.meals[other].day == self.meals[index].day
                if pick.place.key == option.place.key or (same_day and _clash(
                        (minutes(option.clock), STAY[self.meals[index].slot], option.place.geo),
                        (minutes(pick.clock), STAY[self.meals[other].slot], pick.place.geo))):
                    trial[other] = None
                    moved.append(other)
        if not self.fits(trial, index, option):
            return None
        for other in moved:
            trial[other] = self.best(trial, other)
        return trial

    def run(self):
        picks = [self.options[i][0] if meal.status == "fixed" else None for i, meal in enumerate(self.meals)]
        # Wishes first, then the meals with the least choice.
        order = sorted((i for i, m in enumerate(self.meals) if m.status != "fixed"),
                       key=lambda i: (-max((o.score for o in self.options[i]), default=0), len(self.options[i]), i))
        # Another first meal leads to another plan, so try a few and keep the best.
        starts = [order[n:] + order[:n] for n in range(min(STARTS, len(order)))] or [order]
        best = None
        for start in starts:
            if best and monotonic() > self.until:
                break
            found = self._improve(picks, start)
            best = found if best is None or found[1] > best[1] else best
        return best[0]

    def _improve(self, picks, order):
        picks = [*picks]
        for index in order:
            picks[index] = self.best(picks, index)
        score = self.total(picks)
        for _ in range(ROUNDS):
            better = False
            for index in order:
                if monotonic() > self.until:
                    return picks, score
                for option in self.options[index]:
                    if option is picks[index]:
                        continue
                    trial = self._exchange(picks, index, option)
                    value = self.total(trial) if trial else None
                    if value is not None and value > score + 1e-9:
                        picks, score, better = trial, value, True
            pair = self._pair(picks, order, score)
            if pair:
                picks, score = pair
            elif not better:
                break
        return picks, score

    def _pair(self, picks, order, score):
        """Two meals close to each other changed together, when one alone cannot improve the trip."""
        found = None
        for a in order:
            if monotonic() > self.until:
                break
            for b in (b for b in order if a < b <= a + 2):
                rest = [*picks]
                rest[a] = rest[b] = None
                for one in self.options[a]:
                    if not self.fits(rest, a, one):
                        continue
                    trial = [*rest[:a], one, *rest[a + 1:]]
                    for two in self.options[b]:
                        if not self.fits(trial, b, two):
                            continue
                        value = self.total([*trial[:b], two, *trial[b + 1:]])
                        if value > score + 1e-9:
                            found, score = [*trial[:b], two, *trial[b + 1:]], value
        return (found, score) if found else None


def _open_at(place, meals):
    """Meals of the trip when listed hours allow this shop, to offer as another time."""
    found = []
    for meal in meals:
        usual = meal.clock or SLOTS[meal.slot][0]
        if place.window(meal.day, usual)["status"] != "closed":
            found.append({"date": meal.day, "slot": meal.slot, "time": usual})
    return found


def _why_empty(meal, options, picks):
    if not meal.candidates:
        return "none_found"
    if not options:
        return "no_time" if any(options_for(meal, place) for place in meal.candidates) else "closed"
    used = {p.place.key for p in picks if p}
    return "none_left" if all(o.place.key in used for o in options) else "no_time"


def schedule(meals, stops, wishes=(), budget=None):
    """(picks by meal id, backups by meal id, changes, conflicts).

    Conflicts name everything that did not fit. Nothing is dropped or replaced in silence."""
    meals = sorted(meals, key=lambda m: (m.day, list(SLOTS).index(m.slot)))
    places = [[*m.candidates, *(w for w in wishes if w not in m.candidates and takes(m, w))] for m in meals]
    options = [[o for place in found for o in options_for(meal, place, budget, stops[meal.day])] for meal, found in zip(meals, places)]
    search = _Search(meals, stops, options)
    picks = search.run()
    conflicts, changes, backups = [], [], {}

    for index, (meal, pick) in enumerate(zip(meals, picks)):
        if meal.status == "fixed":
            if pick.hours and pick.hours["status"] == "closed":
                conflicts.append({"code": "fixed_closed", "meal": meal.id, "shop": pick.place.name, "reason": pick.hours["reason"],
                                  "other_times": _open_at(pick.place, [m for m in meals if m is not meal and m.status != "fixed"])})
            for stop in stops[meal.day]:
                if stop.at is not None and _stop_clash(meal, pick, stop):
                    conflicts.append({"code": "fixed_clash", "meal": meal.id, "shop": pick.place.name, "with": stop.name})
            for other in range(index + 1, len(meals)):
                rival = picks[other]
                if meals[other].status == "fixed" and meals[other].day == meal.day and _clash(
                        (minutes(pick.clock), STAY[meal.slot], pick.place.geo),
                        (minutes(rival.clock), STAY[meals[other].slot], rival.place.geo)):
                    conflicts.append({"code": "fixed_clash", "meal": meal.id, "shop": pick.place.name, "with": rival.place.name})
            continue
        if pick is None:
            if not meal.wishes_only:
                conflicts.append({"code": "meal_empty", "meal": meal.id,
                                  "reason": _why_empty(meal, options[index], picks)})
            continue
        spare, used = [], {p.place.key for p in picks if p}
        while len(spare) < 2 and (extra := search.best(picks, index, used)):
            spare.append(extra)
            used.add(extra.place.key)
        backups[meal.id] = spare
        if _seat(pick.place, meal, pick.clock)[0] == "none_listed" or not _seat(pick.place, meal, pick.clock)[1]:
            conflicts.append({"code": "no_seat_listed", "meal": meal.id, "shop": pick.place.name,
                              "times": (pick.place.seats.get(meal.id) or {}).get("times") or []})

    placed = {p.place.key: meal for meal, p in zip(meals, picks) if p}
    for wish in wishes:
        meal = placed.get(wish.key)
        if meal and wish.asked_for and wish.asked_for != meal.id:
            wanted = next((m for m in meals if m.id == wish.asked_for), None)
            closed = wanted is not None and not options_for(wanted, wish)
            changes.append({"code": "moved", "shop": wish.name, "from": wish.asked_for, "to": meal.id,
                            "reason": "closed" if closed else "better_fit"})
        if meal is None:
            fit = [m for m in meals if takes(m, wish)]
            open_then = [m for m in fit if options_for(m, wish)]
            reason = "no_meal_free" if not fit else "closed" if not open_then else "others_fit_better"
            conflicts.append({"code": "wish_not_placed", "shop": wish.name, "priority": wish.wish, "reason": reason,
                              "other_times": _open_at(wish, [m for m in meals if m.status != "fixed" and not m.wishes_only
                                                             and m.slot in ("lunch", "dinner")])})
    return ({meal.id: pick for meal, pick in zip(meals, picks) if pick}, backups, changes, conflicts)
