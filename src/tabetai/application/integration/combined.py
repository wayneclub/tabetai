"""Search other providers beside the main one, without slowing it down.

``OtherSources`` sends one list request per provider when it is built. A provider with
``listing_page`` is read further in the background. Lists that have arrived add
restaurants to the choice. Later ones only add booking pages to
restaurants already chosen. ``Routed`` sends each detail read to its provider.
"""

import time
from threading import Condition, Thread

from tabetai.application.integration.venue_lookup import confirmed_match
from tabetai.domain.values import utc_now_iso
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
}  # other providers return these with the detail page
SHORT_LIST_S = 1.5
ALONE_S = 5.0
MOST_PAGES = 10  # of one provider's list, for one search
PAGE_GAP_S = 1.0  # leaves the provider free for the chosen restaurants


def _state(error):
    reason = (getattr(error, "payload", None) or {}).get("reason")
    if reason in ("no_area", "no_cuisine"):
        return reason
    status = getattr(error, "code", None) or getattr(error, "status", None)
    return {401: "refused", 403: "refused", 429: "paused"}.get(status, "failed")


class OtherSources:
    def __init__(self, catalogs, query, *, states=None, skip=(), page_gap=PAGE_GAP_S):
        self._catalogs, self._states, self._skip, self._gap = (
            catalogs,
            dict(states or {}),
            set(skip),
            page_gap,
        )
        self._rows, self._changed, self._started = {}, Condition(), time.monotonic()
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
            state = "ok"
            try:
                rows, last = paged(query, page) if paged else (catalog.listing(query), 1)
                for row in rows:
                    if row.get("name") and row.get("url"):
                        found.setdefault(
                            row["url"],
                            {**row, "provider": name, "checked_at": row.get("checked_at") or utc_now_iso()},
                        )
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

    def _publish(self, name, rows, state):
        with self._changed:
            self._rows[name] = rows
            if self._states.get(name) not in ("refused", "paused"):
                self._states[name] = state
            self._changed.notify_all()

    def arrived(self, seconds):
        """Wait until `seconds` after the start for every provider. True when any place was found."""
        with self._changed:
            self._changed.wait_for(
                lambda: len(self._rows) == len(self._catalogs),
                max(0, self._started + seconds - time.monotonic()),
            )
            return any(self._rows.values())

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

    def _snapshot(self):
        with self._changed:  # Published lists are replaced, never extended in place.
            return [(name, self._rows.get(name, ())) for name in self._catalogs]

    def lists_times(self, name):
        """Whether this provider can confirm a requested time before booking."""
        catalog = self._catalogs.get(name)
        return callable(getattr(catalog, "availability_slots", None)) and getattr(catalog, "lists_times", True)

    def _listed(self):
        return (row for _, rows in self._snapshot() for row in rows)

    def new_places(self, listed, skip=(), *, short=False, limit=None):
        """Restaurants that are not in `listed` and were not shown before."""
        if short:
            self.arrived(SHORT_LIST_S)

        seen = set(skip)
        seen.update(r.get("url") for r in listed)
        new = []
        for row in self._listed():
            # A possible duplicate remains independent until the identity check succeeds.
            if (
                row.get("area_genre")
                and row["url"] not in seen
                and not any(same_place(row, known) is True for known in [*listed, *new])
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
        return [{"provider": m["provider"], "url": m["url"]} for m in self.matches(row, info, locale)]

    def matches(self, row, info, locale, *, courses=False):
        """Collect proof once. Only a subsequent batch may spend a course read."""
        place = {
            "name": row["name"],
            "geo": info.get("geo") or row.get("geo"),
            "telephone": info.get("telephone") or row.get("telephone"),
        }
        for key in ("branch", "floor", "ward", "venue_alias", "name_ja", "address"):
            place[key] = info.get(key) or row.get(key)
        matches = []
        for name, rows in self._snapshot():
            if name == row.get("provider") or not rows or self.report()[name] in ("paused", "refused"):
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
                state = _state(error)
                if state in ("refused", "paused"):
                    with self._changed:
                        self._states[name] = state
                if matches and matches[-1]["provider"] == name:
                    matches[-1]["read_failed"] = ["courses"]
        return matches


class Routed:
    """The main catalog, with the other providers' own rows read by them."""

    def __init__(self, main, others):
        self._main, self._others = main, others

    def __getattr__(self, name):
        main = getattr(self._main, name)
        if name not in ROW_READS:
            return main

        def read(row, *args, **kwargs):
            other = self._others.get(row.get("provider"))
            if other is None:
                return main(row, *args, **kwargs)
            if name in WITH_DETAIL:
                return {}
            if name == "availability_slots" and not getattr(other, "lists_times", True):
                raise ValueError("This provider shows open days, not times")
            found = getattr(other, name)(row, *args, **kwargs)
            if name.startswith("enrich") and not (found.get("courses") or found.get("available_times")):
                found = {**found, "online_booking": None}  # a page there is not proof that it takes bookings
            return found

        return read
