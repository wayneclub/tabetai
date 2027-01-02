"""Search other providers beside the main one, without slowing it down.

``OtherSources`` sends one list request per provider when it is built. A provider with
``listing_page`` is read further in the background. Lists that have arrived add
restaurants to the choice. Later ones only add booking pages to
restaurants already chosen. ``Routed`` sends each detail read to its provider.
"""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Condition, Event, Lock, Thread
from copy import deepcopy

from tabetai.ports.catalog import SearchQuery
from tabetai.domain.closing_dates import shut_by_name
from tabetai.domain.platforms import LISTING_LINKS, MAP_SOURCE, ORDERED_READS, facts
from tabetai.application.integration.venue_lookup import confirmed_match
from tabetai.application.search.discovery import meal_window
from tabetai.domain.google_place import card_size
from tabetai.domain.values import restaurant_photos, utc_now_iso
from tabetai.domain.venue import SAME_BLOCK_M, can_prove_same_place, distance_m, identity_conflict, same_place

def lookup_keyword(place):
    name = place.get("name_ko") or place.get("venue_alias") or place["name"]
    return re.sub(r"^restaurant\s+(?=\w+\s+\w+)", "", name, flags=re.I)


ROW_READS = {
    "enrich_shortlist",
    "enrich_for_ranking",
    "enrich",
    "gallery",
    "availability_slots",
    "menus",
    "courses",
}
WITH_DETAIL = {
    "menus",
    "courses",
}  # other providers return these with the detail page, unless `menus_apart` or `courses_apart`
SHORT_LIST_S = 2.5  # Ikyu needs up to 2.4 s to sort an area that nobody asked for lately
DISH_LIST_S = 3.0  # for the pages of the asked dish alone: they are the best proof of who serves it
ALONE_S = 5.0
LAST_S = 12.0  # when nothing at all has come by then. The other way out is an error
MOST_PAGES = 10  # of one provider's list, for one search
PAGE_GAP_S = 1.0  # leaves the provider free for the chosen restaurants


def _state(error):
    reason = (getattr(error, "payload", None) or {}).get("reason")
    if reason in ("no_area", "no_cuisine"):
        return reason
    status = getattr(error, "code", None) or getattr(error, "status", None)
    return {401: "refused", 403: "refused", 429: "paused"}.get(status, "failed")


IDENTITY = ("name", "geo", "telephone", "branch", "floor", "ward", "venue_alias", "name_ja", "address", "address_ko",
            "provider", "market", "namespace", "id", "name_ko", "name_zh", "name_en", "name_th", "name_fr", "google_place_id")


def identity(row, info):
    """What proves which restaurant this is, from its list row and its page."""
    place = {
        "name": row["name"],
        "geo": info.get("geo") or row.get("geo"),
        "telephone": info.get("telephone") or row.get("telephone"),
    }
    for key in IDENTITY[3:]:
        if key in ("provider", "market", "namespace", "id"):
            place[key] = row.get(key) or info.get(key)
        else:
            place[key] = info.get(key) or row.get(key)
    return place


def _names_page(row, other):
    """Whether this row names the page of the other as its own, as Google does with a booking page."""
    return other.get("url") in {*(row.get(key) for key in LISTING_LINKS), *(row.get("proven_urls") or ())}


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

        def repeats(i):
            other = kept[i][0]
            if other.get("provider") == row.get("provider"):
                return False
            if same_place(place, places[i]) is True:
                return True
            # Its own booking page says more than how a platform writes the name. Another block still says no.
            apart = distance_m(place.get("geo"), places[i].get("geo"))
            return ((_names_page(row, other) or _names_page(other, row))
                    and not identity_conflict(place, places[i]) and (apart is None or apart <= SAME_BLOCK_M))

        twin = next(filter(repeats, range(len(kept))), None)
        if twin is None:
            kept.append(item)
            places.append(place)
        elif prefer and prefer(row) > prefer(kept[twin][0]):
            # The page taking over may list no hours where the other did.
            if not info.get("hours") and kept[twin][1].get("hours"):
                info["hours"] = kept[twin][1]["hours"]
            kept[twin], places[twin] = item, place
        elif not kept[twin][1].get("hours") and info.get("hours"):
            kept[twin][1]["hours"] = info["hours"]
    return kept


WRONG_PARTY = {"party_too_small", "party_too_large"}


class OtherSources:
    def __init__(self, catalogs, query, *, states=None, skip=(), shown=(), scales=None, near=None,
                 page_gap=PAGE_GAP_S, partners=None, primary=None, primary_catalog=None, page_cap=MOST_PAGES, cancel=None, shared=None,
                 context_order=(), context_pause=None):
        if not 1 <= page_cap <= MOST_PAGES:
            raise ValueError("Invalid discovery page budget")
        catalogs = dict(catalogs)
        self._cancel = cancel or Event()
        self._query = query
        self._named = {}
        self._confirmed = {}
        self._primary_lookup = {primary: primary_catalog} if primary_catalog is not None else {}
        self._shared = shared
        self._context_order, self.context_pause = tuple(context_order), context_pause
        self._cap = page_cap
        if primary in catalogs or set(catalogs).intersection(states or {}):
            raise ValueError("A discovery source must have one initial state")
        self._scope = {"market": getattr(query, "market", "JP"), "area": getattr(query, "area", None),
                       "locale": getattr(query, "locale", None), "genre": getattr(query, "genre", None)}
        self._excluded = {k: v for k, v in (states or {}).items() if v in ("not_connected", "unsupported_city", "unsupported_locale")}
        planned = dict.fromkeys([*catalogs, *(states or {}), *([primary] if primary else [])])
        self._slots = {k: {"pages": [], "state": (states or {}).get(k, "late"),
                           "freshness": "unknown"} for k in planned if k not in self._excluded}
        self._choice = self._choice_rows = None
        self._operations = {}
        self._pending = set(catalogs)
        for name, catalog in catalogs.items():
            slot = self._slots[name]
            slot["cap"] = page_cap if callable(getattr(catalog, "listing_page", None)) else 1
            if getattr(query, "dish", ()) and callable(getattr(catalog, "dish_listing", None)):
                slot["dish"] = "late"
        # A partner lookup verifies one place independently of its discovery role.
        self.partners, self._market = dict(partners or {}), getattr(query, "market", "JP")
        self._pages, self._pages_lock, self._seats = {}, Lock(), {}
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

    def wait_pages(self, seconds):
        with self._changed:
            return self._changed.wait_for(lambda: not self._pending, seconds)

    def primary_result(self, name, history, regional, cap):
        with self._changed:
            slot = self._slots.setdefault(name, {"pages": [], "freshness": "unknown"})
            if name in self._states or not history or history[-1].get("stop_reason") == "failed":
                slot["state"] = self._states.get(name, "missing")
                return
            last = history[-1]
            partial = (bool((regional or {}).get("unavailable")) or any(p.get("failed_lists") for p in history)
                       or (last.get("stop_reason") in ("enough_matches", "within_tolerance")
                           and last.get("page", 1) < (regional or {}).get("primary_page_limit", cap)))
            slot.update(nonempty=bool(last.get("unique") or (regional or {}).get("received")),
                        pages=deepcopy(history), cap=(regional or {}).get("primary_page_limit", cap),
                        truncated=last.get("stop_reason") != "last_page",
                        state="partial" if partial else "live" if last.get("unique") or (regional or {}).get("received") else "empty",
                        freshness="live")

    def freeze(self):
        """Copy evidence and ranking inputs under one lock. Later reads only enrich cards."""
        with self._changed:
            if self._choice is None:
                slots = deepcopy(self._slots)
                self._choice_rows = list(self._listed())
                for name, slot in slots.items():
                    if name not in self._catalogs:
                        continue
                    pages = slot["pages"]
                    good = any(p["state"] == "ok" for p in pages) or slot.get("dish") == "ok"
                    if good:
                        complete = (pages and pages[-1]["state"] == "ok" and slot.get("finished")
                                    and slot.get("dish", "ok") == "ok")
                        slot["nonempty"] = bool(self._both(name))
                        if slot["freshness"] == "shared":
                            slot["state"] = "shared" if slot["until"] > time.time() else "expired"
                            if slot["state"] == "expired":
                                slot["nonempty"] = False
                                self._choice_rows = [r for r in self._choice_rows if r["provider"] != name]
                            continue
                        slot["freshness"] = "live"
                        slot["state"] = ("live" if self._both(name) else "empty") if complete else "partial"
                    elif slot["state"] == "late":
                        slot["state"] = self._states.get(name, "late")
                # An editorial link is an extra candidate, never proof of live coverage.
                supplements = getattr(self._shared, "supplements", lambda: {})()
                seen = {r["url"] for r in self._choice_rows}
                directory_only = {}
                for name, (rows, generation, until) in supplements.items():
                    fresh = [r for r in rows if r["url"] not in seen]
                    stats = dict(total=len(rows), added=len(fresh), generation=generation, until=until)
                    if name in slots:
                        slots[name]["directory"] = stats
                    else:
                        directory_only[name] = stats
                    self._choice_rows.extend(fresh)
                    seen.update(r["url"] for r in fresh)
                current = sum(s["state"] in ("live", "empty", "shared") for s in slots.values())
                usable = current + sum(s["state"] == "partial" for s in slots.values())
                self._choice = dict(scope=self._scope, slots=slots, eligible=len(slots),
                                    configured=len(slots) + len(self._excluded),
                                    nonempty=sum(bool(s.get("nonempty")) for s in slots.values()),
                                    current=current if slots else None, usable=usable if slots else None,
                                    exclusions=self._excluded)
                if directory_only:
                    self._choice["directory_only"] = directory_only
            return deepcopy(self._choice)

    def expand_food(self, seconds=2.0):
        """Supplement the frozen pool once. Only the caller can accept a timely result."""
        catalog = self._catalogs.get(MAP_SOURCE) or self._primary_lookup.get(MAP_SOURCE)
        read = getattr(catalog, "expand_food", None)
        if (not callable(read) or self._choice is None or self._cancel.is_set()
                or self.report().get(MAP_SOURCE, "ok") not in ("ok", "shared", "empty")
                or getattr(self, "_expanded", False)):
            return False
        self._expanded = True
        deadline = time.monotonic() + seconds
        found = {}

        def fetch():
            try:
                self._add(MAP_SOURCE, found, read(self._query, deadline))
            except Exception as error:
                self.operation(MAP_SOURCE, "expand_food", _state(error))
                found.clear()

        worker = Thread(target=fetch, daemon=True)
        worker.start()
        worker.join(max(0, deadline - time.monotonic()))
        if worker.is_alive() or time.monotonic() > deadline or self._cancel.is_set():
            return False
        seen = {r["url"] for r in self._choice_rows}
        extra = [r for url, r in found.items() if url not in seen]
        self._choice_rows = self._choice_rows + extra
        return bool(extra)

    def _read(self, name, catalog, query):
        try:
            if self._shared and not self._cancel.is_set() and not callable(getattr(catalog, "listing_page", None)):
                hit = self._shared(name)
                if hit and hit[2] > time.time() + ALONE_S and not self._cancel.is_set():
                    rows, generation, until = hit
                    with self._changed:
                        slot = self._slots[name]
                        slot.update(finished=True, freshness="shared", generation=generation, until=until)
                        slot["pages"].append(dict(page=1, state="ok", added=len(rows),
                                                  elapsed_ms=round(1000*(time.monotonic()-self._started))))
                        self._publish(name, rows, "shared")
                    return
            self._pages_for(name, catalog, query)
        finally:
            with self._changed:
                self._pending.discard(name)
                self._changed.notify_all()

    def _pages_for(self, name, catalog, query):
        """Publish the first page at once, or the first one with a place not shown before."""
        paged = getattr(catalog, "listing_page", None)
        found, page, last = {}, 1, 1
        while page <= min(last, self._cap):
            if self._cancel.is_set() or time.monotonic() >= self._started + ALONE_S:
                with self._changed:
                    state = "cancelled" if self._cancel.is_set() else "late"
                    self._slots[name]["state"] = state
                    self._publish(name, list(found.values()), state)
                return
            if self.report().get(name) in ("refused", "paused"):
                return
            if page == 1 and "dish" in self._slots[name]:
                with self._changed:
                    self._dished[name] = None  # on its way
                Thread(target=self._read_dish, args=(name, catalog, query), daemon=True).start()
            state, before = "ok", len(found)
            try:
                rows, last = paged(query, page) if paged else (catalog.listing(query), 1)
                if type(last) is not int or last < 0:
                    raise ValueError("Invalid listing depth")
                rows = list(rows)
                if self._cancel.is_set():
                    with self._changed:
                        self._slots[name]["state"] = "cancelled"
                        self._publish(name, list(found.values()), "cancelled")
                    return
                if any(not r.get("name") or not r.get("url") or r.get("market", self._market) != self._market
                       or r.get("provider", name) != name for r in rows):
                    raise ValueError("Invalid listing row")
                self._add(name, found, rows)
            except Exception as error:
                state, last = _state(error), page
            with self._changed:
                slot = self._slots[name]
                slot["pages"].append(dict(page=page, state=state, added=len(found)-before,
                                          elapsed_ms=round(1000*(time.monotonic()-self._started))))
                slot.update(finished=page >= min(last, self._cap), truncated=last > self._cap)
                if slot["finished"] or found.keys() - self._skip:
                    status = "ok" if page > 1 and state not in ("refused", "paused") else state
                    self._publish(name, list(found.values()), status)
            page += 1
            if (
                page <= min(last, self._cap) and name in self._rows
            ):  # with nothing new yet, the user is waiting
                self._cancel.wait(self._gap)

    @staticmethod
    def _add(name, found, rows):
        for row in rows:
            if row.get("name") and row.get("url") and not shut_by_name(row["name"]):
                found.setdefault(
                    row["url"],
                    {**row, "provider": name, "checked_at": row.get("checked_at") or utc_now_iso()},
                )

    def _read_dish(self, name, catalog, query):
        """Shops the provider files under the dish itself. Without them its cuisine list still stands."""
        found = {}
        try:
            rows = list(catalog.dish_listing(query))
            if any(not r.get("name") or not r.get("url") or r.get("market", self._market) != self._market
                       or r.get("provider", name) != name for r in rows):
                raise ValueError("Invalid dish row")
            if not self._cancel.is_set():
                self._add(name, found, rows)
            state = "cancelled" if self._cancel.is_set() else "ok"
        except Exception as error:
            state = _state(error)
            if state in ("paused", "refused"):
                with self._changed:
                    self._states[name] = state
        with self._changed:
            self._slots[name]["dish"] = state
            self._dished[name] = found
            self._changed.notify_all()

    def _both(self, name):
        """Both lists of a provider, each shop once with what either says about it, those of the dish first."""
        if self._slots[name].get("until", float("inf")) <= time.time():
            return []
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
            with self._changed:
                self._changed.wait_for(lambda: any(map(self._both, self._catalogs)) or not self._missing(),
                                       max(0, self._started + LAST_S - time.monotonic()))
                if not any(map(self._both, self._catalogs)):
                    return False
        with self._changed:
            self._states[primary] = "limited" if _state(error) in ("paused", "refused") else "failed"
        return True

    def report(self):
        with self._changed:
            return {**dict.fromkeys(self._catalogs, "late"), **self._states}

    def context_prior_stop(self, primary):
        """Automatic discovery can already have skipped its normal primary after a refusal."""
        states = self.report()
        for name in self._context_order:
            if name == primary:
                break
            if states.get(name) in ("paused", "refused", "limited"):
                return name

    def context_peers(self):
        """Previously planned direct discovery readers, never link-only or booking readers.

        A paused or refused slot is kept as a stop even if no reader was constructed.
        No lookup, network request, new catalog or waiting happens here.
        """
        states = self.report()
        return [(name, self._catalogs.get(name), states.get(name))
                for name in self._context_order
                if name in self._catalogs or states.get(name) in ("paused", "refused", "limited")]

    def operation(self, name, operation, state):
        with self._changed:
            counts = self._operations.setdefault(name, {}).setdefault(operation, {})
            counts[state] = counts.get(state, 0) + 1

    def note(self, name, error, operation="detail"):
        """Record that a provider stopped us after its list had arrived."""
        state = _state(error)
        self.operation(name, operation, state)
        with self._changed:
            if name in self._slots:
                self._slots[name][operation] = state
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
        # A verified Maps place ID on an inline row refers to the same branch.
        map_ids = {r["id"] for r in listed if r.get("provider") == MAP_SOURCE and r.get("id")}
        comparable = [r for r in (*self._shown, *listed) if can_prove_same_place(r)]
        new = []
        for row in self._listed() if self._choice_rows is None else self._choice_rows:
            # A possible duplicate remains independent until the identity check succeeds.
            if (
                row.get("area_genre")
                and row["url"] not in seen
                and not (facts(row.get("provider")).verified_map_link and row.get("google_place_id") in map_ids)
            ):
                if can_prove_same_place(row):
                    if any(same_place(row, known) is True for known in comparable):
                        continue
                    comparable.append(row)
                seen.add(row["url"])
                if facts(row.get("provider")).verified_map_link and row.get("google_place_id"):
                    map_ids.add(row["google_place_id"])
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
        with self._changed:
            operations = deepcopy(self._operations)
        return {
            "sources": self.report(),
            **({"operations": operations} if operations else {}),
            **({"coverage": self.freeze()} if self._choice is not None else {}),
            "elsewhere": [
                {**{key: row.get(key) for key in ("name", "provider", "url", "area_genre")},
                 **({"link_status": row["link_status"]} if row.get("link_status") else {})}
                for row in self.new_places(listed, skip, limit=3)
            ],
        }

    def also_on(self, row, info, locale):
        """Booking pages of the same restaurant elsewhere. Only proven matches."""
        return [{"provider": m["provider"], "url": m["url"]} for m in self.matches(row, info, locale) if m.get("url")]

    def matches(self, row, info, locale, *, courses=False, preview=False):
        """Overlap US seller reads with independent list identity checks."""
        place = identity(row, info)
        quick = preview and self._market == "US" and not courses
        partners = []
        for name in self.partners:
            if name == row.get("provider"):
                continue
            if quick and not (row.get(name + "_url") or
                              (facts(name).official_lookup and (row.get("official_url") or info.get("official_url")))):
                self.operation(name, "counterpart", "deferred")
                continue
            partners.append(name)

        def listed():
            return self._list_matches(row, place, locale, courses, partners if quick else self.partners, quick)

        if not partners:
            matches = listed()
        elif self._market in ("US", "KR") and self._catalogs:
            with ThreadPoolExecutor(max_workers=1) as executor:
                local = executor.submit(listed)
                pages = self._partner_pages(row, info, place, locale, partners)
                matches = local.result() + pages
        else:
            matches = listed() + self._partner_pages(row, info, place, locale, partners)
        if quick or courses or not row.get("url"):
            return matches
        with self._changed:
            self._confirmed[row["url"]] = matches
        return matches + self._named_match(row, place, {m["provider"] for m in matches})

    def ready_matches(self, url):
        """A slow optional catalog must not hide another source that already matched."""
        with self._changed:
            ready = list(self._confirmed.get(url, ()))
            seen = {m["provider"] for m in ready}
            ready.extend(m for key, m in self._named.get(url, {}).items() if m and key not in seen)
            return deepcopy(ready)

    def map_matches(self, row, info, matched):
        """Recheck completed lists at publication without waiting for partner or detail reads."""
        if (row.get("provider") != MAP_SOURCE or row.get("link_status") or info.get("link_status")
                or info.get("_enrich_failed") or not row.get("url")):
            return matched
        place = identity(row, info)
        if not can_prove_same_place(place):
            return matched
        seen = {MAP_SOURCE, *(page["provider"] for page in matched)}
        groups = {}
        with self._changed:
            states = self.report()
            for page in self.ready_matches(row["url"]):
                groups.setdefault(page["provider"], []).append(page)
            for key in self._catalogs:
                if key not in seen:
                    groups.setdefault(key, []).extend(self._both(key))
        result = list(matched)
        for key, rows in groups.items():
            if key in seen or states.get(key, "ok") not in ("ok", "shared"):
                continue
            pages = {}
            for page in rows:
                if (page.get("url") and page.get("provider", key) == key
                        and page.get("market", self._market) == self._market
                        and not page.get("link_status") and not page.get("_enrich_failed")
                        and page.get("state", "ok") == "ok" and same_place(place, page) is True):
                    existing = pages.setdefault(page["url"], page)
                    if identity_conflict(existing, page):
                        pages.clear()
                        break
                    if page.get("menu") and not existing.get("menu"):
                        pages[page["url"]] = page
            if len(pages) == 1:
                page = dict(next(iter(pages.values())), provider=key)
                for field in ("proven", "courses", "seat_observation"):
                    page.pop(field, None)
                result.append(page)
        return result

    def _named_match(self, row, place, matched=()):
        """Check missing catalogs independently, including the primary on a secondary card."""
        if (not row.get("url") or not can_prove_same_place(place) or not place.get("name")
                or self._cancel.is_set() or not isinstance(self._query, SearchQuery)):
            return []
        states = self.report()
        sources = {**self._catalogs, **self._primary_lookup}
        skip = {row.get("provider"), *matched}
        eligible = sorted((key for key in sources if key not in skip and facts(key).name_lookup_priority
                           and states.get(key, "ok" if key in self._primary_lookup else "") in ("ok", "shared")),
                          key=lambda key: facts(key).name_lookup_priority)
        if not eligible:
            return []
        with self._changed:
            if row["url"] not in self._named and len(self._named) >= 5:
                return []
            cache = self._named.setdefault(row["url"], {})
            pending = [key for key in eligible if key not in cache]
            cache.update(dict.fromkeys(pending))

        def check(key):
            if self._cancel.is_set() or self.report().get(key) in ("refused", "paused"):
                return
            source = sources[key]
            query = SearchQuery(area=self._query.area, market=self._market, destination=self._query.destination,
                                keyword=lookup_keyword(place),
                                locale={"KR": "kr", "CN": "tw", "TH": "th"}.get(self._market, "en"), limit=8)
            try:
                candidates = (item for item in source.listing(query) if item.get("url")
                              and item.get("market", self._market) == self._market
                              and item.get("provider", key) == key)
                match = confirmed_match(place, candidates, source, query.locale, identity_limit=1)
            except Exception as error:
                self.note(key, error, "named_match")
                return
            self.operation(key, "named_match", "ok" if match else "unverified")
            if match and match.get("url"):
                with self._changed:
                    cache[key] = {**match, "provider": key, "same_place": True}

        if len(pending) == 1:
            check(pending[0])
        elif pending:
            with ThreadPoolExecutor(max_workers=min(3, len(pending))) as pool:
                list(pool.map(check, pending))
        with self._changed:
            return [deepcopy(cache[key]) for key in eligible if cache.get(key)]

    def _list_matches(self, row, place, locale, courses, partners, quick):
        matches = []
        for name, rows in self._snapshot():
            if (name == row.get("provider") or name in partners  # a verified partner page has priority
                    or not rows or self.report()[name] in ("paused", "refused")):
                continue
            catalog = self._catalogs[name]
            try:
                match = confirmed_match(place, rows, catalog, locale, identity_limit=0 if quick else 1, missing_geo_only=True)
                self.operation(name, "identity", "ok" if match else "unverified")
                if not match:
                    continue
                source = {**match, "provider": name, "same_place": True}  # enough to ask it for a table
                matches.append(source)
                if not courses:
                    # Keep already-read dishes for dietary evidence without fetching courses.
                    source.pop("courses", None)
                elif not source.get("courses") and callable(getattr(catalog, "courses", None)):
                    source["courses"] = catalog.courses(source, locale)
                    self.operation(name, "courses", "ok")
                    source["offer_checked_at"] = utc_now_iso()
            except Exception as error:
                matched = bool(matches and matches[-1]["provider"] == name)
                self.note(name, error, "courses" if matched else "identity")
                if matched:
                    matches[-1]["read_failed"] = ["courses"]
        return matches

    def _partner_pages(self, row, info, place, locale, partners):
        """The page of this place on each partner, looked up once for a search."""
        place = {**place, "official_url": info.get("official_url") or row.get("official_url"),
                 **{key: row[key] for key in LISTING_LINKS if row.get(key)},
                 **({"google_place_id": row["id"]} if row.get("provider") == MAP_SOURCE and row.get("id") else {})}

        def ask(name):
            if self.report().get(name) in ("paused", "refused"):
                return None
            try:
                answer = self.partners[name].counterpart(place, self._market, locale)
                if answer and (identity_conflict(place, answer) or answer.get("market", self._market) != self._market):
                    answer = None
                self.operation(name, "counterpart", "ok" if answer else "unverified")
                return answer
            except Exception as error:  # the card stands without it
                self.note(name, error, "counterpart")
                return None

        key = self._market, row.get("provider"), row.get("namespace"), row.get("id"), row["url"]
        with self._pages_lock:
            lookup = self._pages.setdefault(key, Lock())
        with lookup:
            known = self._pages.setdefault((key, "found"), {})
            missing = [name for name in partners if name not in known]
            if len(missing) == 1:
                known[missing[0]] = ask(missing[0])
            elif missing:
                with ThreadPoolExecutor(max_workers=len(missing)) as pool:
                    known.update(zip(missing, pool.map(ask, missing)))
            return [{**{k: v for k, v in known[name].items() if v not in (None, "", [])},
                     "provider": name, "proven": True}
                    for name in partners if known[name]]

    def sells_seats(self, row):
        """Whether the platform of this row shows its seats itself."""
        return bool(self._seat_reader(row.get("provider")))

    def _seat_reader(self, name, method="seats"):
        return getattr(self.partners.get(name) or self._catalogs.get(name) or self._primary_lookup.get(name), method, None)

    def seat_times(self, row, info, locale, day, people, clock):
        """Times on sale for a place before the choice: from its own page, else from a proven partner page.

        The pages and times are kept, so `partner_days` does not ask for them again."""
        pages = [{**row, "proven": True}]
        if not self._seat_reader(row.get("provider")):
            pages = self._partner_pages(row, info, identity(row, info), locale,
                                        [name for name in self.partners if self._seat_reader(name)])
            row["proven_urls"] = [page["url"] for page in pages if page.get("url")]
        found, = self.partner_days(pages, [{"date": day}], people, clock)
        row["seats_from"] = found.get("provider")
        return found.get("times") or []

    def calendar(self, pages, day, people):
        """What the seat reads of these pages also told about the week, from the first platform with a calendar."""
        for page in pages:
            read = self._seat_reader(page.get("provider"), "calendar")
            if read and (page.get("proven") or page.get("same_place")) and (known := read(page, day, people)):
                return {**known, "provider": page["provider"]}
        return {}

    def limits_of(self, pages):
        """Whom and until when the platform takes bookings, by the seat reads. With several platforms none speaks for all."""
        pages = [page for page in pages if (page.get("proven") or page.get("same_place")) and self._seat_reader(page.get("provider"))]
        read = self._seat_reader(pages[0]["provider"], "limits_of") if len(pages) == 1 else None
        return read(pages[0]) if read else {}

    def partner_days(self, pages, days, people, clock):
        """Days without a seat yet, filled from the first partner page that sells one. None found stays unknown.

        When every platform that takes bookings refuses this party size, the day says so."""
        def one(day):
            whys = set()
            for page in pages if not day.get("times") else ():
                name = page.get("provider")
                read = self._seat_reader(name)
                if not (read and (page.get("proven") or page.get("same_place"))):
                    continue
                try:
                    key = name, page.get("url"), day["date"], people, clock
                    if key not in self._seats:
                        if self.report().get(name) in ("paused", "refused"):
                            continue
                        answer = self._seat_reader(name, "seats_answer")
                        self._seats[key] = answer(page, day["date"], people, clock) if answer else (read(page, day["date"], people, clock), None)
                    times, why = self._seats[key]
                    times = meal_window(times, clock)
                    whys.add(why)
                    self.operation(page["provider"], "availability", "ok")
                except Exception as error:  # the next partner may know
                    self.note(page["provider"], error, "availability")
                    whys.add(None)
                    continue
                if times:
                    return {**day, "times": times, "status": "available", "reason": None,
                            "provider": page["provider"], "checked_at": utc_now_iso()}
            whys.discard("no_online_booking")
            return {**day, "reason": min(whys)} if whys and whys <= WRONG_PARTY else day

        with ThreadPoolExecutor(max_workers=max(1, min(len(days), 4))) as pool:
            return list(pool.map(one, days))


def _menu_asset_attribution(page, url):
    """Carry a proven partner's schedule alongside its exact branch link."""
    source = {"provider": page.get("provider"), "branch_url": page.get("url")}
    metadata = (page.get("menu_asset_sources") or {}).get(url)
    if isinstance(metadata, dict):
        for field in ("channel", "menu_scope", "menu_group", "label"):
            if isinstance(metadata.get(field), str):
                source[field] = metadata[field]
    else:
        metadata = {}
    if page.get("menu_scope") and "menu_scope" not in source:
        source["menu_scope"] = page["menu_scope"]
    groups = (page.get("menu_asset_schedule") or {}).get(url) or metadata.get("schedule_groups")
    if isinstance(groups, list):
        source["schedule_groups"] = groups
    if url in (page.get("menu_current_assets") or []) and isinstance(page.get("menu_current_checked_at"), str):
        source["current_checked_at"] = page["menu_current_checked_at"]
    elif isinstance(metadata.get("current_checked_at"), str):
        source["current_checked_at"] = metadata["current_checked_at"]
    return source


def completed(info, pages):
    """A card's facts, with what its own platform lacks taken from proven pages elsewhere, then from guests."""
    info = dict(info)
    for page in pages:
        if page.get("state", "ok") != "ok":
            continue
        # A verified listing is evidence of this branch's hours, not of a
        # reservation, a menu, or a price. Keep that provenance separate.
        if ((page.get("same_place") is True or page.get("proven") is True)
                and page.get("provider") and page.get("url")
                and any(page.get(key) for key in ("hours", "some_hours", "dated_hours", "closed"))):
            source = {k: page[k] for k in ("provider", "url", "hours", "some_hours", "dated_hours", "closed") if page.get(k)}
            info["counterpart_hours"] = [s for s in info.get("counterpart_hours", ())
                                         if s["url"] != source["url"]] + [source]
        if not page.get("proven"):
            continue
        if not info.get("average_price_text") and page.get("average_price_text") and page.get("provider"):
            info.update(average_price_text=page["average_price_text"], average_provider=page["provider"])
        for key in ("price_text", "official_menu_url", "telephone", "hours", "address"):
            if page.get(key) and not info.get(key):
                info[key] = page[key]
                if key == "price_text" and page.get("provider"):
                    info["price_provider"] = page["provider"]
                if key == "hours" and page.get("provider"):
                    info["hours_provider"] = page["provider"]
        if page.get("photo_urls") and len(restaurant_photos(info)) < 5:
            info["additional_photo_urls"] = [*(info.get("additional_photo_urls") or []), *page["photo_urls"][:5]]
        if page.get("photo_url") and not info.get("photo_url"):
            info["photo_url"] = page["photo_url"]  # a cover, used only when no page has photos of the restaurant itself
        elif page.get("photo_url"):
            info["cover_urls"] = [*(info.get("cover_urls") or []), page["photo_url"]]
        if page.get("cover_urls"):
            info["cover_urls"] = [*(info.get("cover_urls") or []), *page["cover_urls"]]
        platform = facts(page.get("provider"))
        if platform.partner_waitlist and page.get("remote_waitlist_url") == page.get("url") and page.get("url"):
            info["remote_waitlist_url"] = page["url"]
        if (platform.partner_menu and page.get("menu") and not page.get("_menu_failed")
                and not page.get("menu_hints_only") and page.get("menu_source") != "popular_dishes"
                and (not any(info.get(k) for k in ("menu", "dishes"))
                     or info.get("menu_hints_only") or info.get("menu_source") == "popular_dishes")):
            # Photo-only books or unverified dish hints must not prevent a proven
            # partner's text menu. Keep the photos separate from that source.
            for key in ("menu", "menus", "dishes", "menu_hints_only", "menu_source", "_menu_failed"):
                info.pop(key, None)
            for key in ("menu", "menus", "dishes"):
                if page.get(key):
                    info[key] = list(page[key])
            info.update(menu_status=page.get("menu_status") or "loaded",
                        menu_provider=page["provider"], menu_source_url=page.get("url"),menu_scope=page.get("menu_scope") or "provider_menu")
        # Keep independently sourced verified menu assets without blending
        # price rows. Each URL stays attributable to the exact partner.
        added_assets=False
        source_map=dict(info.get("menu_asset_sources") or {})
        for key in ("menu_photos","menu_board_urls","menu_links","menu_files"):
            incoming=page.get(key) or []
            if not isinstance(incoming,list): continue
            held=list(info.get(key) or [])
            # Do not append an unattributed partner asset to an existing
            # source. Exact proven provider + branch URL permits attribution.
            if held and not (page.get("provider") and page.get("url")):
                continue
            def url_of(v): return v.get("url") if isinstance(v,dict) else v
            prior_urls={url_of(v) for v in held if isinstance(url_of(v),str)}
            for value in incoming:
                url=url_of(value)
                if not isinstance(url,str) or not url.startswith("https://") or url in prior_urls: continue
                held.append(value);prior_urls.add(url);added_assets=True
                source_map[url] = _menu_asset_attribution(page, url)
            if held: info[key]=held
        if source_map: info["menu_asset_sources"]=source_map
        if added_assets and not info.get("menu") and not info.get("lunch_menu"):
            info["menu_status"]=page.get("menu_status") or ("image_only" if page.get("menu_photos") or page.get("menu_board_urls") else "link_only")
            info["menu_scope"]=page.get("menu_scope") or info.get("menu_scope") or "menu_link"
    if info.get("guest_price_text") and not info.get("price_text"):
        info["price_text"] = info["guest_price_text"]
    return with_map_photos(info, {}, {"photos": info.get("map_photo_urls"), "covers": info.get("map_covers")})


CARD_PHOTOS = 5


def with_map_photos(info, row, found):
    """A card with fewer than five photos, filled up from the map. Those of the platforms, covers too, always lead.

    The restaurant's uploads on the map come first, then those that others added to the place outside reviews. The
    storefront is for a place without any photo."""
    platforms = info.get("platform_photos")
    if platforms is None:
        platforms = restaurant_photos(info, row.get("photo_url"))
    else:
        platforms = restaurant_photos({**info, "hero_photo_url": None, "hero_photo_urls": platforms,
                                       "additional_photo_urls": [], "photo_url": None, "cover_urls": []})
    if not found or len(platforms) >= CARD_PHOTOS:
        return info
    # The place's own page may have been read before its album.
    before = [url for url in info.get("hero_photo_urls") or [] if url not in platforms] if "platform_photos" in info else []
    more = [card_size(url) for url in (*(found.get("photos") or []), *before, *(found.get("covers") or []))]
    if not (platforms or more) and found.get("street_url"):
        more = [found["street_url"]]
    if not more:
        return info
    shown = restaurant_photos({"hero_photo_urls": [*platforms, *more]})[:CARD_PHOTOS]
    if not shown:
        return info
    return {**info, "hero_photo_url": shown[0], "hero_photo_urls": shown, "additional_photo_urls": [], "platform_photos": platforms}


def with_own_photos(catalog, row, info, locale, waiting=None):
    """The place with the photos that its page left for later. `waiting` is a read of them that already started."""
    if not info.get("_photos_deferred"):
        return info
    source = catalog.of(row.get("provider")) if isinstance(catalog, Routed) else catalog
    try:
        photos = waiting.result() if waiting else source.own_photos(row, locale)
    except (OSError, ValueError, RuntimeError):
        photos = []
    # The list row may show a guest's photo, so the restaurant's own leads.
    return {**info, "hero_photo_url": next(iter(photos), None), "hero_photo_urls": photos, "_photos_deferred": False}


class Routed:
    """The main catalog, with the other providers' own rows read by them."""

    def __init__(self, main, others, sources=None):
        self._main, self._others, self._sources = main, others, sources

    def of(self, provider):
        """The catalog that reads the pages of this provider."""
        return self._others.get(provider, self._main)

    def matched_menu(self, page, locale):
        """Only route a verified secondary page to its own catalog."""
        catalog = self._others.get(page.get("provider"))
        read = getattr(catalog, "menus", None)
        if callable(read):
            return read(dict(page), locale, dict(page))
        return {}

    def order_shop_reads(self, rows):
        """Reserve the requested order for catalogs that serialize shop reads."""
        for provider in ORDERED_READS:
            order = getattr(self._others.get(provider), "order_shop_reads", None)
            if callable(order):
                order(rows)

    def finish_shop_reads(self, rows):
        """Release canceled reads so the next shop can run."""
        for provider in ORDERED_READS:
            done = getattr(self._others.get(provider), "finish_shop_read", None)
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
            if name == "availability_slots" and not (callable(getattr(other, name, None)) and getattr(other, "lists_times", True)):
                unread = ValueError("This provider shows no times")
                unread.payload = {"reason": "times_not_shown"}  # nothing failed
                raise unread
            try:
                found = getattr(other, name)(row, *args, **kwargs)
                if self._sources:
                    self._sources.operation(row["provider"], name, "ok")
            except Exception as error:
                if self._sources:
                    self._sources.note(row["provider"], error, name)
                if name == "menus" and _state(error) not in ("refused", "paused"):
                    failed = (args[1] if len(args) > 1 else {}).get("read_failed", ())
                    return {"_menus_deferred": False, "read_failed": [*failed, "menu"]}  # the rest stands
                raise
            if name.startswith("enrich") and not (found.get("courses") or found.get("available_times")):
                found = {**found, "online_booking": None}  # a page there is not proof that it takes bookings
            return found

        return read
