"""Search other providers beside the main one, without slowing it down.

``OtherSources`` sends one list request per provider when it is built. A provider with
``listing_page`` is read further in the background. Lists that have arrived add
restaurants to the choice. Later ones only add booking pages to
restaurants already chosen. ``Routed`` sends each detail read to its provider.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from threading import Condition, Lock, Thread

from tabetai.application.integration.venue_lookup import confirmed_match
from tabetai.application.search.discovery import meal_window
from tabetai.domain.values import restaurant_photos, utc_now_iso
from tabetai.domain.venue import same_place

ROW_READS = {
    "enrich_shortlist",
    "enrich_for_ranking",
    "enrich",
    "gallery",
    "availability_slots",
    "menus",
    "courses",
    "recommendation_photos",
}
WITH_DETAIL = {
    "menus",
    "courses",
    "recommendation_photos",
}  # other providers return these with the detail page, unless `menus_apart` or `courses_apart`
SHORT_LIST_S = 2.5  # Ikyu needs up to 2.4 s to sort an area that nobody asked for lately
DISH_LIST_S = 3.0  # for the pages of the asked dish alone: they are the best proof of who serves it
ALONE_S = 5.0
MOST_PAGES = 10  # of one provider's list, for one search
PAGE_GAP_S = 1.0  # leaves the provider free for the chosen restaurants


def _state(error):
    reason = (getattr(error, "payload", None) or {}).get("reason")
    if reason in ("no_area", "no_cuisine"):
        return reason
    status = getattr(error, "code", None) or getattr(error, "status", None)
    return {401: "refused", 403: "refused", 429: "paused"}.get(status, "failed")


IDENTITY = ("name", "geo", "telephone", "branch", "floor", "ward", "venue_alias", "name_ja", "address")


def identity(row, info):
    """What proves which restaurant this is, from its list row and its page."""
    place = {
        "name": row["name"],
        "geo": info.get("geo") or row.get("geo"),
        "telephone": info.get("telephone") or row.get("telephone"),
    }
    for key in IDENTITY[3:]:
        place[key] = info.get(key) or row.get(key)
    return place


def distinct(items, *, prefer=None, shown=()):
    """One item per restaurant, now that its page has been read.

    A list often has only a translated name, so two platforms can list one
    restaurant unnoticed. `items` start with (row, info). The first stays, unless
    `prefer(row)` is higher for the later one, which then takes over its place.
    `shown` holds identities the user has already seen."""
    kept, places = [], []
    for item in items:
        row, info = item[0], item[1]
        place = identity(row, info)
        if info.get("_enrich_failed"):
            kept.append(item)
            places.append(place)
            continue
        if any(same_place(place, known) is True for known in shown):
            continue
        twin = next(
            (
                i
                for i, known in enumerate(places)
                if kept[i][0].get("provider") != row.get("provider") and same_place(place, known) is True
            ),
            None,
        )
        if twin is None:
            kept.append(item)
            places.append(place)
        elif prefer and prefer(row) > prefer(kept[twin][0]):
            kept[twin], places[twin] = item, place
    return kept


class OtherSources:
    def __init__(self, catalogs, query, *, states=None, skip=(), shown=(), scales=None, near=None,
                 page_gap=PAGE_GAP_S, partners=None):
        # Partners have no list to search. Each is asked for its own page of one chosen place.
        self.partners, self._market = dict(partners or {}), getattr(query, "market", "JP")
        self._pages, self._pages_lock = {}, Lock()
        self._shown, self.scales = list(shown), dict(scales or {})
        self.near = near  # the spot the user named, or None for a district
        self._catalogs, self._states, self._skip, self._gap = (
            catalogs,
            dict(states or {}),
            set(skip),
            page_gap,
        )
        self._rows, self._dished, self._changed, self._started = {}, {}, Condition(), time.monotonic()
        for name, catalog in catalogs.items():
            # A daemon thread cannot hold the finished cards back.
            Thread(target=self._read, args=(name, catalog, query), daemon=True).start()

    def _read(self, name, catalog, query):
        """Publish the first page at once, or the first one with a place not shown before."""
        paged = getattr(catalog, "listing_page", None)
        found, page, last = {}, 1, 1
        while page <= min(last, MOST_PAGES):
            if self.report().get(name) in ("refused", "paused"):
                return
            if page == 1 and getattr(query, "dish", ()) and hasattr(catalog, "dish_listing"):
                with self._changed:
                    self._dished[name] = None  # on its way
                Thread(target=self._read_dish, args=(name, catalog, query), daemon=True).start()
            state = "ok"
            try:
                rows, last = paged(query, page) if paged else (catalog.listing(query), 1)
                self._add(name, found, rows)
            except Exception as error:
                state, last = _state(error), page
                if page > 1 and state not in ("refused", "paused"):
                    state = "ok"  # the pages before it still stand
            if page >= min(last, MOST_PAGES) or found.keys() - self._skip:
                self._publish(name, list(found.values()), state)
            page += 1
            if (
                page <= min(last, MOST_PAGES) and name in self._rows
            ):  # with nothing new yet, the user is waiting
                time.sleep(self._gap)

    @staticmethod
    def _add(name, found, rows):
        for row in rows:
            if row.get("name") and row.get("url"):
                found.setdefault(
                    row["url"],
                    {**row, "provider": name, "checked_at": row.get("checked_at") or utc_now_iso()},
                )

    def _read_dish(self, name, catalog, query):
        """Shops the provider files under the dish itself. Without them its cuisine list still stands."""
        found = {}
        try:
            self._add(name, found, catalog.dish_listing(query))
        except Exception as error:
            self.note(name, error)
        with self._changed:
            self._dished[name] = found
            self._changed.notify_all()

    def _both(self, name):
        """Both lists of a provider, each shop once with what either says about it, those of the dish first."""
        rows, dished = {row["url"]: row for row in self._rows.get(name, ())}, self._dished.get(name) or {}
        return [{**rows.get(url, {}), **row} for url, row in dished.items()] + [
            row for url, row in rows.items() if url not in dished]

    def _publish(self, name, rows, state):
        with self._changed:
            self._rows[name] = rows
            if self._states.get(name) not in ("refused", "paused"):
                self._states[name] = state
            self._changed.notify_all()

    def _missing(self):
        """Providers with a list still to come. One read by dish has two, and either can be used alone."""
        return [name for name in self._catalogs if name not in self._rows or self._dished.get(name, {}) is None]

    def arrived(self, seconds, meanwhile=None):
        """Wait until `seconds` after the start for every provider. True when any place was found.

        `meanwhile(missing)` runs before the wait and after each arrival, with the providers still
        to come, so the caller can use the time."""
        deadline, answered = self._started + seconds, -1
        while True:
            with self._changed:
                self._changed.wait_for(
                    lambda: not (missing := self._missing()) or meanwhile and len(missing) != answered,
                    max(0, deadline - time.monotonic()),
                )
                missing = self._missing()
                if not missing or not meanwhile or time.monotonic() >= deadline:
                    return any(map(self._both, self._catalogs))
                answered = len(missing)
            meanwhile(missing)

    def dish_arrived(self, seconds):
        """Wait until `seconds` after the start for the pages of the asked dish, whatever else is slow."""
        with self._changed:
            self._changed.wait_for(lambda: None not in self._dished.values(),
                                   max(0, self._started + seconds - time.monotonic()))

    def fallback(self, primary, error):
        """Give the other sources a longer deadline if the primary fails."""
        if not self.arrived(ALONE_S):
            return False
        with self._changed:
            self._states[primary] = "limited" if _state(error) in ("paused", "refused") else "failed"
        return True

    def report(self):
        with self._changed:
            return {**dict.fromkeys(self._catalogs, "late"), **self._states}

    def note(self, name, error):
        """Record that a provider stopped us after its list had arrived."""
        state = _state(error)
        if state in ("refused", "paused"):
            with self._changed:
                self._states[name] = state

    def _snapshot(self):
        with self._changed:  # Published lists are replaced, never extended in place.
            return [(name, self._both(name)) for name in self._catalogs]

    def lists_times(self, name):
        """Whether this provider can confirm a requested time before booking."""
        catalog = self._catalogs.get(name)
        return callable(getattr(catalog, "availability_slots", None)) and getattr(catalog, "lists_times", True)

    def _listed(self):
        return (row for _, rows in self._snapshot() for row in rows)

    def new_places(self, listed, skip=(), *, limit=None):
        """Restaurants that are not in `listed` and were not shown before."""
        seen = set(skip)
        seen.update(r.get("url") for r in listed)
        new = []
        for row in self._listed():
            # A possible duplicate remains independent until the identity check succeeds.
            if (
                row.get("area_genre")
                and row["url"] not in seen
                and not any(same_place(row, known) is True for known in [*self._shown, *listed, *new])
            ):
                seen.add(row["url"])
                # Preserve raw seller values separately from the primary rating scale.
                new.append(
                    {
                        **row,
                        "category_unclear": True,
                        "unrated": True,
                        "source_rating": row.get("rating"),
                        "source_reviews": row.get("reviews"),
                        "rating": None,
                        "reviews": None,
                    }
                )
                if len(new) == limit:
                    break
        return new

    def preview(self, listed, skip=()):
        """Independent directory suggestions, separate from ranked and verified offers."""
        return {
            "sources": self.report(),
            "elsewhere": [
                {key: row.get(key) for key in ("name", "provider", "url", "area_genre")}
                for row in self.new_places(listed, skip, limit=3)
            ],
        }

    def also_on(self, row, info, locale):
        """Booking pages of the same restaurant elsewhere. Only proven matches."""
        return [{"provider": m["provider"], "url": m["url"]} for m in self.matches(row, info, locale) if m.get("url")]

    def matches(self, row, info, locale, *, courses=False):
        """Collect proof once. Only a subsequent batch may spend a course read."""
        place = identity(row, info)
        matches = []
        for name, rows in self._snapshot():
            if (name == row.get("provider") or name in self.partners  # a partner finds its own page, with more on it
                    or not rows or self.report()[name] in ("paused", "refused")):
                continue
            catalog = self._catalogs[name]
            try:
                match = confirmed_match(place, rows, catalog, locale, identity_limit=1, missing_geo_only=True)
                if not match:
                    continue
                source = {**match, "provider": name}
                matches.append(source)
                if not courses:
                    # Keep already-read dishes for dietary evidence without fetching courses.
                    source.pop("courses", None)
                elif not source.get("courses") and callable(getattr(catalog, "courses", None)):
                    source["courses"] = catalog.courses(source, locale)
                    source["offer_checked_at"] = utc_now_iso()
            except Exception as error:
                self.note(name, error)
                if matches and matches[-1]["provider"] == name:
                    matches[-1]["read_failed"] = ["courses"]
        return matches + self._partner_pages(row, info, place, locale)

    def _partner_pages(self, row, info, place, locale):
        """The page of this place on each partner, looked up once for a search."""
        partners = [name for name in self.partners if name != row.get("provider")]
        if not partners:
            return []
        place = {**place, "official_url": info.get("official_url") or row.get("official_url"),
                 **{key: row[key] for key in ("opentable_url", "resy_url") if row.get(key)},
                 **({"google_place_id": row["id"]} if row.get("provider") == "google_maps" and row.get("id") else {})}

        def ask(name):
            try:
                return self.partners[name].counterpart(place, self._market, locale)
            except Exception as error:  # the card stands without it
                self.note(name, error)
                return None

        with self._pages_lock:
            lookup = self._pages.setdefault(row["url"], Lock())
        with lookup:
            known = self._pages.get((row["url"], "found"))
            if known is None:
                with ThreadPoolExecutor(max_workers=len(partners)) as pool:
                    found = dict(zip(partners, pool.map(ask, partners)))
                known = [{**{k: v for k, v in page.items() if v not in (None, "", [])}, "provider": name, "proven": True}
                         for name, page in found.items() if page]
                self._pages[row["url"], "found"] = known
        return [dict(page) for page in known]

    def partner_days(self, pages, days, people, clock):
        """Days without a seat yet, filled from the first partner page that sells one. None found stays unknown."""
        def one(day):
            for page in pages if not day.get("times") else ():
                read = getattr(self.partners.get(page.get("provider")), "seats", None)
                if not (read and page.get("proven")):
                    continue
                try:
                    times = meal_window(read(page, day["date"], people, clock), clock)
                except Exception as error:  # the next partner may know
                    self.note(page["provider"], error)
                    continue
                if times:
                    return {**day, "times": times, "status": "available", "reason": None,
                            "provider": page["provider"], "checked_at": utc_now_iso()}
            return day

        with ThreadPoolExecutor(max_workers=max(1, min(len(days), 4))) as pool:
            return list(pool.map(one, days))


def completed(info, pages):
    """A card's facts, with what its own platform lacks taken from proven pages elsewhere, then from guests."""
    info = dict(info)
    for page in pages:
        if not page.get("proven"):
            continue
        for key in ("price_text", "official_menu_url", "telephone"):
            if page.get(key) and not info.get(key):
                info[key] = page[key]
        if page.get("photo_urls") and not restaurant_photos(info):
            info["additional_photo_urls"] = page["photo_urls"][:5]
    if info.get("guest_price_text") and not info.get("price_text"):
        info["price_text"] = info["guest_price_text"]
    if info.get("guest_photo_urls") and len(restaurant_photos(info)) < 5:
        info["additional_photo_urls"] = [*(info.get("additional_photo_urls") or []), *info["guest_photo_urls"]]
    return info


class Routed:
    """The main catalog, with the other providers' own rows read by them."""

    def __init__(self, main, others, sources=None):
        self._main, self._others, self._sources = main, others, sources

    def of(self, provider):
        """The catalog that reads the pages of this provider."""
        return self._others.get(provider, self._main)

    def order_shop_reads(self, rows):
        """Ask Ikyu to take mixed shop pages in this list's order."""
        order = getattr(self._others.get("ikyu"), "order_shop_reads", None)
        if callable(order):
            order(rows)

    def finish_shop_reads(self, rows):
        """Release any mixed Ikyu shop that did not finish its own page."""
        done = getattr(self._others.get("ikyu"), "finish_shop_read", None)
        if callable(done):
            for row in rows:
                done(row)

    def __getattr__(self, name):
        main = getattr(self._main, name)
        if name not in ROW_READS:
            return main

        def read(row, *args, **kwargs):
            other = self._others.get(row.get("provider"))
            if other is None:
                return main(row, *args, **kwargs)
            if name in WITH_DETAIL and not getattr(other, f"{name}_apart", False):
                return {}
            if name == "availability_slots" and not getattr(other, "lists_times", True):
                raise ValueError("This provider shows open days, not times")
            try:
                found = getattr(other, name)(row, *args, **kwargs)
            except Exception as error:
                if self._sources:
                    self._sources.note(row["provider"], error)
                if name == "menus" and _state(error) not in ("refused", "paused"):
                    failed = (args[1] if len(args) > 1 else {}).get("read_failed", ())
                    return {"_menus_deferred": False, "read_failed": [*failed, "menu"]}  # the rest stands
                raise
            if name.startswith("enrich") and not (found.get("courses") or found.get("available_times")):
                found = {**found, "online_booking": None}  # a page there is not proof that it takes bookings
            return found

        return read
