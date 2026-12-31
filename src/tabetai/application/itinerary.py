"""Turn an itinerary draft into a plan: names to shops, blanks to recommendations, then the schedule.

Every lookup is injected, so this module sends nothing itself. Lookups run together under one
deadline. What did not answer in time is reported, and the rest of the trip is still planned.
"""
from argparse import Namespace
from collections import Counter, defaultdict
from datetime import datetime
import os
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
import time
from zoneinfo import ZoneInfo

from tabetai.domain.labels import guest_name
from tabetai.domain.platforms import DEFAULT
from tabetai.application.dietary import apply_memory, evidence
from tabetai.domain.itinerary import (LATE_KINDS, LUNCH_KINDS, SNACK_KINDS, Meal, Place, Stop, room_for_wishes, route, schedule, stops_of,
                                      takes, travel)
from tabetai.domain.itinerary_draft import SLOTS, TIME_HINTS, check_draft, minutes
from tabetai.domain.signals import _online_booking
from tabetai.domain.values import budget_low, venue_address
from tabetai.storage.workspace import load_json, save_json

CANDIDATES = 3        # per meal
SPARES_FOR_DIET = 2   # read when some may be refused food
SPARES_FOR_SWEETS = 2  # an open meal's list also holds cake and coffee shops
SEARCH_S = 25.0       # names and recommendations
PAGES_S = 40.0        # restaurant pages and seats, from the start
REASONS_S = 12.0      # why a scheduled shop lists no seats
NO_SEAT = ("sold_out", "not_open_yet", "no_booking_day", "shop_not_listed", "online_booking_closed", "party_size_not_sold", "no_seats_around")
PLAN_FILE = "~/workspace/tabetai-itinerary.json"
MEMORY_FILE = "~/workspace/tabetai-preferences.json"
VERSION = 1


def gather(jobs, until):
    """{key: (value, error)} of the jobs that answered in time. Threads are daemons, so a late one holds nothing."""
    answers, done = Queue(), {}

    def run(key, job):
        try:
            answers.put((key, (job(), None)))
        except Exception as error:  # reported with its meal or shop
            answers.put((key, (None, error)))

    for key, job in jobs.items():
        Thread(target=run, args=(key, job), daemon=True).start()
    while len(done) < len(jobs):
        try:
            key, answer = answers.get(timeout=max(0.0, until - time.monotonic()))
        except Empty:
            break
        done[key] = answer
    return done


def _invalid(errors, code, next_step):
    error = ValueError(code)
    error.payload = {"error": code, "errors": errors, "next_step": next_step}
    return error


def _diet_options(draft, memory):
    wants = draft["preferences"]
    options = Namespace(allergy=",".join(wants.get("allergy", ())), avoid=",".join(wants.get("avoid", ())),
                        prefer=",".join(wants.get("prefer", ())), no_raw=wants["no_raw"], prefer_vegetarian=False, genre=None, saved_needs=[])
    apply_memory(options, Path(memory))
    return options


def _diet(row, info, options):
    """("refused" | "caution" | None, what was found). An allergy counts wherever it is named."""
    found = evidence(row, info, None, options)
    avoid, raw = found.get("avoid", ()), found.get("raw") or {}
    refused = found.get("allergy") or any(a["level"] == "primary" for a in avoid) or raw.get("level") == "primary"
    words = [a.get("allergen") or a.get("food") for a in (*found.get("allergy", ()), *avoid)] + (["raw"] if raw else [])
    return ("refused" if refused else "caution" if words else None), list(dict.fromkeys(words))


class _Planner:
    def __init__(self, draft, lookups, options, lang=None):
        self.lang = lang
        self.draft, self.lookups, self.options = draft, lookups, options
        self.started = time.monotonic()
        self.conflicts, self.timings, self.unplaced_anchors = [], {}, []
        self.meals, self.asks, self.positions = [], {}, {}
        self.wishes = []       # (Place, draft wish)
        self.by_id = {}

    def mark(self, name):
        self.timings[name] = round(time.monotonic() - self.started, 2)

    # ---------- areas ----------
    def position(self, anchor):
        key = anchor.get("name"), anchor.get("area")
        if key not in self.positions:
            self.positions[key] = next((p for p in (self.lookups.position(text) for text in key if text) if p), None)
            if self.positions[key] is None:
                self.unplaced_anchors.append(anchor["name"])
        return self.positions[key]

    def area_for(self, day, slot, hint=None):
        """The first searchable name: the user's own, then the anchor nearest in time, then where they stay."""
        at, near = minutes(SLOTS[slot][0]), []
        for index, anchor in enumerate(day["anchors"]):
            clock = anchor.get("time") or TIME_HINTS.get(anchor.get("time_hint"))
            when = minutes(clock) if clock else at + 200
            if anchor["type"] == "hotel":
                when = 480 if slot == "breakfast" else 1260
            near.append((abs(when - at), index, anchor))
        names = [hint, *(text for _, _, a in sorted(near, key=lambda n: n[:2]) for text in (a["name"], a.get("area"))),
                 self.draft.get("base_area"), day.get("city"), self.draft.get("city")]
        return next((name for name in names if name and self.lookups.searchable(name)), None)

    # ---------- draft to meals ----------
    def read_draft(self):
        errors, wishes = [], [dict(wish) for wish in self.draft["wishlist"]]

        def kind(owner, path):
            if not owner.get("cuisine") and not owner.get("genre"):
                return None, ()
            found = self.lookups.cuisine(owner.get("cuisine"), owner.get("genre"))
            if not found:
                errors.append({"path": path, "code": "unknown_cuisine", "value": owner.get("cuisine") or owner["genre"]})
            return found or (None, ())

        def shared(name, path):
            choices = name and self.lookups.choices(name)
            if choices:
                errors.append({"path": path, "code": "area_has_two_meanings", "value": name, "choices": list(choices)})

        for key in ("base_area", "city"):
            shared(self.draft.get(key), key)
        for day in self.draft["days"]:
            for index, row in enumerate(day["meals"]):
                path = f"{day['date']}/{row['slot']}"
                shared(row.get("area_hint"), path)
                genre, dish = kind(row, path)
                meal = Meal(day["date"], row["slot"], row["status"], row.get("time"), genre)
                if row.get("shop_name"):
                    self.asks[meal.id] = (row["shop_name"], self.area_for(day, row["slot"], row.get("area_hint")))
                    if meal.status != "fixed":
                        # The user wants this shop, so it may move to a day when it is open.
                        wishes.append({"shop_name": row["shop_name"], "priority": "must", "asked_for": meal.id,
                                       "area_hint": row.get("area_hint")})
                        del self.asks[meal.id]
                        meal.status = "open"
                if meal.status == "wanted" and not genre:
                    meal.status = "open"
                self.meals.append(meal)
                self.by_id[meal.id] = {"row": row, "day": day, "genre": genre, "dish": dish, "source": None}
        self.asked = {wish["asked_for"] for wish in wishes if wish.get("asked_for")}
        self.place_cuisines([(wish, *kind(wish, f"wishlist/{wish['cuisine']}")) for wish in wishes if not wish.get("shop_name")])
        self.shop_wishes = [wish for wish in wishes if wish.get("shop_name")]
        for wish in self.shop_wishes:
            shared(wish.get("area_hint"), f"wishlist/{wish['shop_name']}")
        if errors:
            raise _invalid(errors, "The draft needs changes", "Fix what the conversation answers. Ask the user the rest in one "
                           "message, with `choices` as options. For unknown_cuisine add the closest `genre`. Then run plan again.")

    def near_hint(self, meal, hint):
        """Whether the user is at the wish's place that day anyway."""
        facts = self.by_id[meal.id]
        named = {text for a in facts["day"]["anchors"] for text in (a["name"], a.get("area"))} | {facts["row"].get("area_hint")}
        return bool(hint) and hint in named

    def place_cuisines(self, wishes):
        """A wish for a kind of food takes an open meal, or adds a snack or a late stop."""
        for wish, genre, dish in sorted(wishes, key=lambda w: w[0]["priority"] != "must"):
            if not genre:
                continue
            slots = ("snack",) if genre in SNACK_KINDS else ("late",) if genre in LATE_KINDS else ("lunch", "dinner")
            free = [m for m in self.meals if m.status == "open" and not m.kind and m.slot in slots and m.id not in self.asked]
            usual = "lunch" if genre in LUNCH_KINDS else "dinner"
            meal = min(free, key=lambda m: (not self.near_hint(m, wish.get("area_hint")), m.slot != usual, m.day), default=None)
            if meal is None and len(slots) == 1:
                counts = Counter(m.day for m in self.meals)
                have = {m.id for m in self.meals}
                days = [d for d in self.draft["days"] if f"{d['date']}/{slots[0]}" not in have]
                if days:
                    day = min(days, key=lambda d: (counts[d["date"]], d["date"]))
                    meal = Meal(day["date"], slots[0])
                    self.meals.append(meal)
                    self.by_id[meal.id] = {"row": {"added": True}, "day": day}
            if meal is None:
                self.conflicts.append({"code": "wish_not_placed", "shop": wish["cuisine"], "priority": wish["priority"],
                                       "reason": "no_meal_free", "other_times": []})
                continue
            meal.status, meal.kind = "wanted", genre
            self.by_id[meal.id].update(genre=genre, dish=dish, source="wish", hint=wish.get("area_hint"), priority=wish["priority"])

    # ---------- lookups ----------
    def search(self):
        jobs, groups = {}, defaultdict(list)
        for ask_id, (name, area) in self.asks.items():
            jobs["name", ask_id] = lambda name=name, area=area: self.lookups.find(name, area)
        for index, wish in enumerate(self.shop_wishes):
            first = next((d for d in self.draft["days"] if wish.get("asked_for", "").startswith(d["date"])), self.draft["days"][0])
            area = self.area_for(first, wish["asked_for"].split("/")[1] if wish.get("asked_for") else "dinner", wish.get("area_hint"))
            jobs["name", index] = lambda name=wish["shop_name"], area=area: self.lookups.find(name, area)
        for meal in self.meals:
            if meal.status == "fixed":
                continue
            facts = self.by_id[meal.id]
            facts["area"] = self.area_for(facts["day"], meal.slot, facts["row"].get("area_hint") or facts.get("hint"))
            if facts["area"] is None:
                facts["missing"] = "no_area"
                continue
            groups[facts["area"], facts.get("genre"), meal.slot].append(meal)
        extra = SPARES_FOR_DIET if any((self.options.allergy, self.options.avoid, self.options.no_raw)) else 0
        for (area, genre, slot), meals in groups.items():
            for meal in meals:
                facts = self.by_id[meal.id]
                facts["count"] = CANDIDATES + len(meals) - 1 + extra
                request = Namespace(
                    area=area, genre=genre or {"snack": "cafe", "breakfast": "cafe", "late": "bar"}.get(slot), dish=facts.get("dish") or (),
                    # A cafe or a late bar takes few bookings, so seats are only read for lunch and dinner.
                    date=meal.day if slot in ("lunch", "dinner") else None, time=meal.clock or SLOTS[slot][0],
                    meal=slot if slot in ("lunch", "dinner") else None, people=self.draft["party"],
                    budget=self.draft.get("budget"), limit=facts["count"] + (0 if genre else SPARES_FOR_SWEETS), options=self.options)
                jobs["meal", meal.id] = lambda request=request: self.lookups.recommend(request)
        self.found = gather(jobs, self.started + SEARCH_S)
        self.mark("search")
        answers = list(self.found.values())
        if jobs and answers and len(answers) == len(jobs) and all(error for _, error in answers):
            raise answers[0][1]  # nothing at all was read, for example under a request limit

    def shop(self, key, name):
        """The row of a named shop, or None with a conflict that says why."""
        answer, error = self.found.get(("name", key), (None, "late"))
        if error:
            self.conflicts.append({"code": "shop_not_checked", "shop": name})
            return None
        rows = answer["places"]
        inside = [row for row in rows if not row.get("outside_area")] or rows
        if not inside:
            self.conflicts.append({"code": "shop_not_found", "shop": name,
                                   "possible": [{k: row[k] for k in ("name", "url", "area_genre") if row.get(k)}
                                                for row in answer.get("possible", ())]})
            return None
        same = [row for row in inside if row["name"] == name or row.get("name_ja") == name] or inside
        row = same[0]
        branches = [r for r in same if r["provider"] == row["provider"]]
        if len(branches) > 1:
            self.conflicts.append({"code": "several_branches", "shop": name, "used": row["name"],
                                   "choices": [{k: r[k] for k in ("name", "url", "area_genre") if r.get(k)} for r in branches]})
        return row

    def pages(self):
        """Read the page of every shop that can be scheduled, and the seats of the wished ones."""
        rows, wanted = {}, {}
        for meal in self.meals:
            facts = self.by_id[meal.id]
            if meal.status == "fixed":
                row = self.shop(meal.id, facts["row"]["shop_name"])
                wanted["fixed", meal.id] = row
                rows.update({row["url"]: row} if row else {})
            elif not facts.get("missing"):
                answer, error = self.found.get(("meal", meal.id), (None, "late"))
                facts["missing"] = ("search_late" if error == "late" else "search_failed") if error else None
                fit = [row for row in answer or [] if meal.kind or meal.slot not in ("lunch", "dinner")
                       or self.lookups.kind(row) not in SNACK_KINDS][:facts["count"]]
                wanted["meal", meal.id] = fit
                rows.update({row["url"]: row for row in fit})
        for index, wish in enumerate(self.shop_wishes):
            wanted["wish", index] = row = self.shop(index, wish["shop_name"])
            rows.update({row["url"]: row} if row else {})
        jobs = {("page", url): lambda row=row: self.lookups.detail(row) for url, row in rows.items()}
        for url in {row["url"] for key, row in wanted.items() if key[0] == "wish" and row}:
            for day in self.draft["days"]:
                jobs["seats", url, day["date"]] = lambda row=rows[url], day=day["date"]: self.lookups.slots(row, day, self.draft["party"])
        read = gather(jobs, self.started + PAGES_S)
        self.mark("pages")
        self.late_pages = sorted(rows[key[1]]["name"] for key in jobs if key[0] == "page" and (key not in read or read[key][1]))
        self.build(rows, wanted, read)

    def build(self, rows, wanted, read):
        def made(row, quality):
            info = (read.get(("page", row["url"])) or (None, None))[0] or {}
            state, words = _diet(row, info, self.options)
            prices = {meal: budget_low(row.get(f"budget_{meal}")) for meal in ("lunch", "dinner")}
            hours, closed = info.get("hours"), info.get("closed")
            place = Place(row["url"], row.get("name_ja") or guest_name(row["name"], info.get("venue_alias"), self.lang), info.get("geo") or row.get("geo"), hours,
                          self.lookups.kind(row), {k: v for k, v in prices.items() if v}, quality, caution=state == "caution",
                          closed=None if closed and closed in (hours or "") else closed,  # read with the hours already
                          data={"row": row, "info": info, "diet": words})
            return place, state

        def seat(place, meal, times, checked=True):
            info, row = place.data["info"], place.data["row"]
            _, first, last = SLOTS[meal.slot]
            times = [t for t in times or [] if first <= t <= last]
            online = _online_booking(info, row)
            # An empty calendar says something only where seats are sold online.
            state = "open" if times else "no_online_booking" if online is False else \
                "none_listed" if online and checked else "not_checked"
            place.seats[meal.id] = {"state": state, "times": times}

        places = {}  # one object for a shop that several meals may use
        for meal in self.meals:
            facts = self.by_id[meal.id]
            if meal.status == "fixed":
                row = wanted["fixed", meal.id]
                name = facts["row"]["shop_name"]
                place, state = made(row, .5) if row else (Place(f"unknown:{name}", name), None)
                meal.candidates = [place]
                if state:
                    self.conflicts.append({"code": "diet_risk", "meal": meal.id, "shop": place.name, "found": place.data["diet"]})
                continue
            found = wanted.get(("meal", meal.id), [])
            refused = 0
            for row in found:
                if row["url"] not in places:
                    places[row["url"]] = made(row, 0.0)
                place, state = places[row["url"]]
                if state == "refused":
                    refused += 1
                elif len(meal.candidates) < facts["count"]:
                    meal.candidates.append(place)
                    seat(place, meal, row.get("available_times"), meal.slot in ("lunch", "dinner"))
            for rank, place in enumerate(meal.candidates):
                place.quality = max(place.quality, 1 - rank / max(3, len(meal.candidates)))
                place.kind = place.kind or meal.kind
                place.regional = place.regional or self.lookups.regional(facts["area"], place.kind)
            if not meal.candidates and refused:
                facts["missing"] = "diet"
        for index, wish in enumerate(self.shop_wishes):
            row = wanted["wish", index]
            if not row:
                continue
            place, state = places.get(row["url"]) or made(row, .5)
            place.wish, place.asked_for = wish["priority"], place.asked_for or wish.get("asked_for")
            if place not in self.wishes:
                self.wishes.append(place)
            if state:
                self.conflicts.append({"code": "diet_risk", "shop": place.name, "found": place.data["diet"]})
        for meal in room_for_wishes(self.meals, [d["date"] for d in self.draft["days"]], self.wishes):
            self.meals.append(meal)
            self.by_id[meal.id] = {"row": {"added": True}, "day": next(d for d in self.draft["days"] if d["date"] == meal.day)}
        for place in self.wishes:
            for meal in (m for m in self.meals if takes(m, place)):
                times, error = read.get(("seats", place.key, meal.day), (None, "late"))
                seat(place, meal, times, checked=not error and meal.slot in ("lunch", "dinner"))

    # ---------- schedule and output ----------
    def result(self):
        base = None
        if area := self.draft.get("base_area"):
            base = Stop(area, self.lookups.position(area))
        stops = {day["date"]: stops_of(day, self.position, base) for day in self.draft["days"]}
        picks, backups, changes, conflicts = schedule(self.meals, stops, self.wishes, self.draft.get("budget"))
        for conflict in conflicts:
            facts = self.by_id.get(conflict.get("meal"), {})
            if conflict["code"] == "meal_empty" and facts.get("missing"):
                conflict["reason"] = facts["missing"]
        self.explain_seats(picks, conflicts)
        self.conflicts += conflicts
        self.mark("total")
        days = [self.day(day, stops[day["date"]], picks, backups) for day in self.draft["days"]]
        return {"version": VERSION, "status": "partial" if self.conflicts else "ready", "title": self.draft.get("title"),
                "dates": self.draft["dates"], "party": self.draft["party"], "budget_per_meal_jpy": self.draft.get("budget"),
                "days": days, "changes": changes, "conflicts": self.conflicts, "assumed": self.draft["assumed"],
                "travel_note": "Travel times are estimates from straight-line distance, not directions.",
                # Someone else's diet, or a memory that could not be read. Silence would look like "no allergies".
                "saved_needs": self.options.saved_needs, "no_position": self.unplaced_anchors, "pages_not_read": self.late_pages, "timings_s": self.timings}

    def explain_seats(self, picks, conflicts):
        """Tell full from not on sale yet, and ask shops that list no times about the one planned.

        Only scheduled shops are asked, because one answer may take several requests."""
        unlisted = {c["meal"]: c for c in conflicts if c["code"] == "no_seat_listed"}
        jobs = {}
        for meal in self.meals:
            pick = picks.get(meal.id)
            if not pick or meal.status == "fixed" or meal.slot not in ("lunch", "dinner") or not pick.place.data:
                continue
            seat = pick.place.seats.get(meal.id) or {}
            if not seat.get("times") and seat.get("state") in ("none_listed", "not_checked"):
                jobs[meal.id] = lambda row=pick.place.data["row"], day=meal.day, clock=pick.clock: \
                    self.lookups.seat_state(row, day, self.draft["party"], clock)
        answers = gather(jobs, time.monotonic() + REASONS_S)
        for key in jobs:
            seat, state = picks[key].place.seats[key], answers.get(key, (None, None))[0]
            seat["state"] = state or seat["state"]
            if key in unlisted and state == "open":
                conflicts.remove(unlisted.pop(key))
            elif key not in unlisted and state in NO_SEAT:
                unlisted[key] = {"code": "no_seat_listed", "meal": key, "shop": picks[key].place.name, "times": []}
                conflicts.append(unlisted[key])
        for key, conflict in unlisted.items():
            conflict["seat"] = picks[key].place.seats[key]["state"] if key in jobs else "none_listed"

    def day(self, day, stops, picks, backups):
        visits = {}
        for meal in self.meals:
            if meal.day == day["date"] and meal.id in picks:
                pick = picks[meal.id]
                visits[Stop(pick.place.name, pick.place.geo, minutes(pick.clock))] = meal, pick
        order, before, spent = [], None, 0
        for stop in route(stops, list(visits)):
            leg = travel(before, stop.geo)
            before = stop.geo or before
            spent += leg["minutes"] if leg else 0
            entry = {"name": stop.name, "travel": leg}
            if stop in visits:
                entry = {**self.meal(*visits[stop], backups), "travel": leg}
            elif stop.event in ("start", "end"):
                entry["kind"] = "base"
            else:
                entry.update(kind="anchor", **({"time": f"{stop.at // 60:02d}:{stop.at % 60:02d}"} if stop.exact else {}))
                kind = next((anchor["type"] for anchor in day["anchors"] if anchor["name"] == stop.name), None)
                if kind:
                    entry["type"] = kind
            order.append(entry)
        empty = [{"id": m.id, "slot": m.slot} for m in self.meals if m.day == day["date"] and m.id not in picks and not m.wishes_only]
        return {"date": day["date"], "stops": order, "travel_minutes": spent, "empty_meals": empty}

    def meal(self, meal, pick, backups):
        facts, place = self.by_id[meal.id], pick.place
        source = "fixed" if meal.status == "fixed" else "wish" if place.wish or facts.get("source") else "recommended"
        eaten = "dinner" if meal.slot in ("dinner", "late") else "lunch"
        price = place.prices.get(eaten)
        entry = {"kind": "meal", "id": meal.id, "slot": meal.slot, "time": pick.clock, "source": source,
                 **_shop(place), "price_jpy": price,
                 "budget_range": (place.data.get("row") or {}).get(f"budget_{eaten}") if price else None, "seat": "fixed" if source == "fixed" else _seat_of(place, meal, pick.clock),
                 "hours": (pick.hours or {}).get("status", "unknown"), "geo": place.geo}
        if price and self.draft.get("budget") and price > self.draft["budget"]:
            entry["over_budget_jpy"] = price - self.draft["budget"]
        if place.data.get("diet"):
            entry["diet_found"] = place.data["diet"]
        if place.data:
            entry["booking"] = {"url": place.key, "provider": entry.get("provider"), "date": meal.day, "time": pick.clock,
                                "people": self.draft["party"]}
        entry["backups"] = [{**_shop(o.place), "time": o.clock, "seat": _seat_of(o.place, meal, o.clock)} for o in backups.get(meal.id, ())]
        return {key: value for key, value in entry.items() if value is not None}


def _seat_of(place, meal, clock):
    seat = place.seats.get(meal.id) or {"state": "not_checked", "times": []}
    return "none_listed" if seat["times"] and clock not in seat["times"] else seat["state"]


def _shop(place):
    row, info = place.data.get("row") or {}, place.data.get("info") or {}
    found = {"name": place.name, "url": row.get("url"), "provider": row.get("provider") or (DEFAULT if row else None),
             "area_genre": row.get("area_genre"), "rating": row.get("rating"), "reviews": row.get("reviews"),
             "address": venue_address(row, info)}
    return {key: value for key, value in found.items() if value is not None}


def _abroad(draft):
    """The first place of the draft that is in another country, or None."""
    from tabetai.domain.destination import destination
    names = (draft.get("city"), draft.get("base_area"), *(day.get("city") for day in draft.get("days") or ()))
    return next((name for name in names if (destination(name) or "JP") != "JP"), None)


def plan(draft, lookups, *, memory=MEMORY_FILE, today=None, lang=None):
    """The finished plan. A draft that cannot be used raises ValueError with every problem in its payload."""
    clean, errors = check_draft(draft, today or datetime.now(ZoneInfo("Asia/Tokyo")).date())
    if errors:
        raise _invalid(errors, "The draft has problems", "Fix what the conversation answers. Ask the user the rest in one "
                       "spoken message, without field names. Then run plan again.")
    if place := _abroad(clean):
        error = ValueError(f"The trip planner covers Japan only, and {place} is in another country")
        error.payload = {"error": str(error), "next_step": "Tell the user briefly. Then offer the meals one by one: run recommend with "
                         "--area, --date and --time for the first meal, and go on when the user is ready."}
        raise error
    planner = _Planner(clean, lookups, _diet_options(clean, memory), lang)
    planner.read_draft()
    planner.search()
    planner.pages()
    return planner.result()


def itinerary(args, *, lookups=None, render):
    """`plan` saves the trip on this machine and renders it. `show`, `export` and `share` read the saved one."""
    path = os.path.expanduser(args.file or PLAN_FILE)
    if args.itinerary_cmd in ("show", "export", "share"):
        if not os.path.exists(path):
            raise ValueError("No itinerary is saved yet")
        found = load_json(path, {})
        if found.get("version") != VERSION or not isinstance(found.get("days"), list):
            raise ValueError(f"{path} is not an itinerary of this version. Run plan again")
    else:
        source = os.path.expanduser(args.draft)
        if not os.path.exists(source):
            raise ValueError(f"No draft at {source}")
        found = plan(load_json(source, {}), lookups, memory=args.dietary_memory or MEMORY_FILE, lang=getattr(args, "lang", None))
        save_json(path, found)
    return {"file": path, **render(args, found)}
