"""Search other providers beside the main one, without slowing it down.

``OtherSources`` sends one list request per provider when it is built. Lists that
have arrived add restaurants to the choice. Later ones only add booking pages to
restaurants already chosen. ``Routed`` sends each detail read to its provider.
"""
from threading import Condition, Thread
import time

from tabetai.domain.venue import same_place, similar_name

ROW_READS = {"enrich_shortlist", "enrich", "gallery", "availability_slots", "menus", "courses", "recommendation_photos"}
WITH_DETAIL = {"menus", "courses", "recommendation_photos"}  # other providers return these with the detail page
NEW_PLACES = 10


def _state(error):
    reason = (getattr(error, "payload", None) or {}).get("reason")
    if reason in ("no_area", "no_cuisine"):
        return reason
    status = getattr(error, "code", None) or getattr(error, "status", None)
    return {401: "refused", 403: "refused", 429: "paused"}.get(status, "failed")


class OtherSources:
    def __init__(self, catalogs, query, *, states=None):
        self._catalogs, self._states = catalogs, dict(states or {})
        self._rows, self._changed, self._started = {}, Condition(), time.monotonic()
        for name, catalog in catalogs.items():
            # A daemon thread cannot hold the finished cards back.
            Thread(target=self._read, args=(name, catalog, query), daemon=True).start()

    def _read(self, name, catalog, query):
        rows, state = [], "ok"
        try:
            rows = [r for r in catalog.listing(query) if r.get("name") and r.get("url")]
        except Exception as error:
            state = _state(error)
        with self._changed:
            self._rows[name], self._states[name] = rows, state
            self._changed.notify_all()

    def arrived(self, seconds):
        """Wait until `seconds` after the start for every provider. True when any place was found."""
        with self._changed:
            self._changed.wait_for(lambda: len(self._rows) == len(self._catalogs),
                                   max(0, self._started + seconds - time.monotonic()))
            return any(self._rows.values())

    def note(self, name, state):
        """Record what happened to a provider that is read elsewhere."""
        self._states[name] = state

    def report(self):
        with self._changed:
            return {**dict.fromkeys(self._catalogs, "late"), **self._states}

    def _listed(self):
        with self._changed:  # provider order, never arrival order
            return [row for name in self._catalogs for row in self._rows.get(name, ())]

    def new_places(self, listed, skip=()):
        """Restaurants that are not in `listed` and were not shown before."""
        new = []
        for row in self._listed():
            # A similar name is left out too: the user already sees that one.
            # Without a district and cuisine on the list, nothing says it fits.
            if row.get("area_genre") and row["url"] not in skip and not any(
                    same_place(row, known) is not False
                    and (same_place(row, known) or similar_name(row["name"], known["name"]))
                    for known in [*listed, *new]):
                new.append({**row, "category_unclear": True, "unrated": True})
        return new[:NEW_PLACES]

    def also_on(self, row, info, locale):
        """Booking pages of the same restaurant elsewhere. Only proven matches."""
        place = {"name": row["name"], "geo": info.get("geo") or row.get("geo"), "telephone": info.get("telephone")}
        links, read = [], set()
        for other in self._listed():
            name = other["provider"]
            if name == row.get("provider") or any(link["provider"] == name for link in links):
                continue
            same = same_place(place, other)
            if same is None and name not in read and not other.get("geo") and similar_name(other["name"], row["name"]):
                read.add(name)  # one page per provider and restaurant
                try:
                    same = same_place(place, {"name": other["name"], **self._catalogs[name].identity(other, locale)})
                except Exception:
                    same = None
            if same:
                links.append({"provider": name, "url": other["url"]})
        return links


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
