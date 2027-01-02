"""Google's own rating and reviews beside the platforms' ones. Never mixed into them or the ranking."""
import json
import os
import time
from datetime import datetime, timezone
from concurrent.futures import Future, ThreadPoolExecutor, wait

from tabetai.application.integration.combined import identity
from tabetai.domain.dishes import extract_dishes, fruit_signals
from tabetai.domain.google_place import card_size, country_from_latlng, feature_id, find_place, linked_place
from tabetai.domain.google_reviews import aggregate_union
from tabetai.domain.review_integrity import audit as audit_reviews
from tabetai.domain.review_distribution import NATIVE_HISTOGRAM, native_histogram, preferred_histogram
from tabetai.storage.dish_mentions import named_dishes

SHOWN = ("place_id", "address", "url", "rating", "reviews", "about", "dated_hours", "hours", "some_hours", "telephone", "price_range")
NEWEST_S = 4.0  # Google never sends its newest reviews sooner, whatever the page size
KEPT_S = 0.2  # enough to read counts kept on disk
COUNTS_TTL = 7 * 24 * 3600  # derived aggregates only, never raw reviews


def _record_yield(country, union):
    """Local per-variant yield, so language order can be tuned from data."""
    if os.environ.get("TABETAI_NO_CACHE") == "1":
        return
    try:
        folder = os.environ.get("TABETAI_CACHE_DIR") or os.path.expanduser("~/.cache/tabetai")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "google-union-yield.jsonl"),
                  "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"country": country, "variants": [
                {"sort": v.get("sort"), "language": v.get("language"), "new": v.get("new")}
                for v in union.get("variants") or []]}) + "\n")
    except OSError:
        pass


def _listed(row, info):
    """The place itself when the row came from Google Maps, so it needs no search. None for other rows."""
    pid = linked_place(row["url"])
    known = {**row, **{key: value for key, value in info.items() if value is not None}}
    geo, feature = known.get("geo") or {}, feature_id(pid) if pid else None
    if not feature or geo.get("lat") is None:
        return None
    snapshots = []
    for value in (info,row):
        if value.get("id") == pid or value.get("provider_id") == "google_maps:" + pid:
            snapshots.append(value.get(NATIVE_HISTOGRAM) or native_histogram(value.get("histogram"),value.get("reviews")))
    bound = preferred_histogram(*snapshots) or native_histogram(None,None,state="unverified_branch")
    return {**known, NATIVE_HISTOGRAM: bound, "url": row["url"], "place_id": pid, "feature": feature, "lat": geo["lat"], "lng": geo.get("lng"),
            "about": known.get("description"), "price_range": known.get("price_text") or known.get("guest_price_text") or known.get("price_range")}


def _joined(first, second):
    """The photos and covers of two answers, each once and in the size of a card."""
    return {key: list(dict.fromkeys(card_size(url) for url in (*(first.get(key) or []), *(second.get(key) or []))))
            for key in ("photos", "covers")}


class GoogleFacts:
    """Looks places up in the background. A late or failed lookup only leaves its line out."""

    def __init__(self, search, highlights, reviews=None, union=None, stars=None, counts=None, album=None, is_menu=None, latin=None):
        """`counts` keeps review counts between commands: `read_json(feature)` and `write_json(feature, value, ttl)`."""
        self._counts = counts
        self._latin = latin
        self._search, self._highlights, self._reviews = search, highlights, reviews
        self._union_reader, self._stars_reader, self._album = union, stars, album
        self._is_menu, self._menus = is_menu, {}
        self._pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="google")
        # The newest reviews take 4 s each, so they never hold up the ratings.
        # Five at once left the sixth offered place waiting 4 s for a free worker.
        self._slow = ThreadPoolExecutor(max_workers=8, thread_name_prefix="google-newest")
        self._places, self._lines, self._features, self._unions = {}, {}, {}, {}
        self._countries, self._stars, self._asked = {}, {}, {}

    def start(self, row, info):
        if info.get("_detail_deferred") and not info.get("_identity_ready"):
            return  # a city-only listing must not consume the one lookup for this URL
        if row["url"] in self._places or info.get("_enrich_failed"):
            return
        self._places[row["url"]] = self._submit(self._find, row["url"], identity(row, info), _listed(row, info))

    def _submit(self, *job, pool=None):
        try:
            return (pool or self._pool).submit(*job)
        except RuntimeError:
            return None  # the search has ended

    def _find(self, url, place, listed=None):
        state, found = ("found", [listed]) if listed else find_place(place, self._search, self._latin)
        if state != "found":
            return None
        feature = found[0]["feature"]
        self._features[url] = feature
        self._countries[url] = country_from_latlng(found[0].get("lat"), found[0].get("lng"))
        if self._stars_reader:
            self._stars[url] = self._submit(self._stars_reader, feature)
        # Every rating comes before the first review lines / reviews.
        reader = self._reviews or self._highlights
        self._lines[url] = self._submit(reader, feature)
        snapshot = found[0].get(NATIVE_HISTOGRAM)
        if not snapshot:
            snapshot = native_histogram(found[0].get("histogram"), found[0].get("reviews"))
        return {**{key: found[0][key] for key in (*SHOWN, "histogram") if found[0].get(key) is not None},
                NATIVE_HISTOGRAM: snapshot}

    def start_union(self, url, *, read=True, ahead=False):
        """Run signed-out review union for one already-selected place (counts only).

        Without `read` only counts kept from an earlier search are used: a request that cannot arrive before the
        cards would still hold the command open until it ends. `ahead` sends it before the quick lookups: right while
        the host thinks, wrong once the cards wait for the ratings."""
        if not self._union_reader or url in self._unions or not self._places.get(url):
            return
        # The feature id is known only after the place match. Do not occupy a
        # worker while waiting, or review-line reads stall behind union jobs.
        place_job = self._places[url]
        ready = Future()
        self._unions[url] = ready

        def after_place(job):
            try:
                job.result()
                feature = self._features.get(url)
                if not feature:
                    ready.set_result(None)
                    return
                if not read:
                    ready.set_result(self._counts.read_json(feature) if self._counts else None)
                    return
                inner = self._submit(self._read_union, feature, self._countries.get(url), self._stars.get(url), ahead, pool=self._slow)
                if inner is None:
                    ready.set_result(None)
                    return

                def after_union(done):
                    try:
                        ready.set_result(done.result())
                    except Exception as error:
                        ready.set_exception(error)

                inner.add_done_callback(after_union)
            except Exception as error:
                ready.set_exception(error)

        place_job.add_done_callback(after_place)

    def _read_union(self, feature, country=None, stars=None, ahead=False):
        cached = self._counts.read_json(feature) if self._counts else None
        if cached is not None and "guest_dishes" in (cached.get("aggregates") or {}):  # counts of an older version lack them
            return cached
        self._asked[feature] = time.monotonic()
        found = self._union_reader(feature, country=country, **({"ahead": True} if ahead else {}))
        if not isinstance(found, dict):
            return None
        if stars:
            wait([stars], timeout=5)  # it began earlier and takes about 0.5 s
            found = {**found, **(self._done(stars) or {})}
        items = found.get("items") or []
        named = named_dishes([x.get("original_text") or x.get("text") for x in items], [x.get("rating") for x in items])
        result = {
            **{key: found[key] for key in ("rating", "reviews", "histogram") if key in found},
            "union": found.get("union") or {},
            "aggregates": {**aggregate_union(items, histogram=found.get("histogram")),
                           "guest_dishes": named[:12]},
            "raw_reviews_stored": False,
        }
        newest = found.get("sort") == "newest" and result["union"].get("sample") == "newest"
        if audit := audit_reviews(items, newest=newest, today=datetime.now(timezone.utc).date()):
            result["review_integrity"] = audit
            result["observed_at"] = time.time()
        # A partial answer would hide the real one for a week.
        whole = "histogram" in result and not any(v.get("failed") for v in result["union"].get("variants") or [])
        if self._counts and found.get("items") and whole:
            self._counts.write_json(feature, result, COUNTS_TTL)
        _record_yield(country, result["union"])
        return result

    def settle_union(self, urls, timeout):
        """Wait up to `timeout` s for the unions that have started and can still arrive by then."""
        end = time.monotonic() + max(0, timeout)
        jobs = {url: job for url in urls if (job := self._unions.get(url))}
        wait(jobs.values(), timeout=min(KEPT_S, max(0, timeout)))
        now = time.monotonic()  # one still in the queue is asked for now at the earliest
        wait([job for url, job in jobs.items() if self._asked.get(self._features.get(url), now) + NEWEST_S <= end],
             timeout=max(0, end - time.monotonic()))

    @staticmethod
    def _done(job):
        return job.result() if job and job.done() and not job.cancelled() and not job.exception() else None

    def opening(self, url):
        """The hours of the week and of single dates. Use only a finished branch match, without waiting for reviews."""
        found = self._done(self._places.get(url)) or {}
        detail = self._done(self._stars.get(url)) or {}
        hours = {key: found.get(key) or detail[key] for key in ("hours", "some_hours")
                 if found.get(key) or detail.get(key)}
        dates = dict(found.get("dated_hours") or {})
        for day, entry in (detail.get("dated_hours") or {}).items():
            dates[day] = ({"status": "uncertain", "conflicting_hours": True}
                          if day in dates and dates[day] != entry else entry)
        return {**hours, **({"dated_hours": dates} if dates else {})}

    def settle_places(self, urls, timeout):
        """Wait up to `timeout` s for the branch matches, which hold the hours of the coming days."""
        urls = tuple(urls)
        deadline = time.monotonic() + max(0, timeout)
        wait([job for url in urls if (job := self._places.get(url))], timeout=max(0, timeout))
        # Branch-matched metadata can carry a dated schedule absent from the listing.
        wait([job for url in urls if (job := self._stars.get(url))],
             timeout=max(0, deadline - time.monotonic()))

    def of(self, url):
        """What has arrived for this place, or None."""
        found = self._done(self._places.get(url))
        extra = self._done(self._lines.get(url))
        if not found:
            return None
        result = {**found, **{k: v for k, v in extra.items() if v is not None}} if isinstance(extra, dict) else (
            {**found, **({"highlights": extra} if extra else {})}
        )
        stars, union = self._done(self._stars.get(url)) or {}, self._done(self._unions.get(url)) or {}
        for key in ("telephone", "hours", "some_hours"):
            if not result.get(key) and stars.get(key):
                result[key] = stars[key]
        if not any(c.isdigit() for c in str(result.get("price_range") or "")) and stars.get("price_range"):
            result["price_range"] = stars["price_range"]
        result.update(self.opening(url))
        if union:
            result["review_union"] = union
        if not result.get("price_range") and stars.get("price_range"):  # a search by name leaves it out
            result["price_range"] = stars["price_range"]
        # The displayed rating may come from discovery; the histogram's native
        # denominator belongs only to its verified response. Union cache entries
        # from older versions carry no such binding and never supply one.
        stars_job = self._stars.get(url)
        star_observation = stars.get(NATIVE_HISTOGRAM)
        if not star_observation and stars_job is not None:
            state = ("cancelled" if stars_job.cancelled() else "failed" if stars_job.done() and stars_job.exception()
                     else "complete" if stars_job.done() else "pending")
            star_observation = native_histogram(None, None, state=state)
        result[NATIVE_HISTOGRAM] = preferred_histogram(star_observation, found.get(NATIVE_HISTOGRAM))
        for key in ("histogram", "topics"):
            if value := result.get(key) or stars.get(key) or union.get(key):
                result[key] = value
        mentions = list((union.get("aggregates") or {}).get("dish_mentions") or ())
        texts, ratings = [], []
        if isinstance(extra, dict):
            texts.extend(str(x.get("original_text") or x.get("text") or "") for x in extra.get("items") or ())
            ratings = [x.get("rating") for x in extra.get("items") or ()]
        elif extra:
            texts.extend(str(x.get("excerpt") or "") for x in extra)
        if texts:
            mentions.extend(extract_dishes(texts, ratings) + fruit_signals(texts, ratings))
        kept = {}
        for item in mentions:
            name = str(item.get("name") if isinstance(item, dict) else item or "").strip()
            if name and name not in kept:
                kept[name] = item if isinstance(item, dict) else {"name": name}
        if kept:
            result["dish_mentions"] = list(kept.values())[:10]
        return result

    def photos(self, url, timeout, known=None, wanted=5):
        """Up to about `wanted` photos of a place, without pictures of the menu. `known` was read with the place."""
        until = time.monotonic() + timeout
        self.settle_places([url], timeout)
        if stars := self._stars.get(url):
            wait([stars], timeout=max(0, until - time.monotonic()))
        page = self._done(stars) or {}
        found = self._without_menus(_joined(known or {}, page), wanted, until)
        if self._album and self._features.get(url) and sum(map(len, found.values())) < wanted:
            more = self._submit(self._album, self._features[url])
            wait([more] if more else [], timeout=max(0, until - time.monotonic()))
            found = self._without_menus(_joined(found, self._done(more) or {}), wanted, until)
        return {**found, "street_url": page.get("street_url")}

    def _without_menus(self, found, wanted, until):
        """Leaves out menus and notices. It checks no more than the card needs, and an unchecked photo goes last."""
        if not self._is_menu:
            return found
        urls = [*found["photos"], *found["covers"]]
        for start in range(0, len(urls), wanted):
            if sum(self._done(self._menus.get(url)) is False for url in urls) >= wanted or time.monotonic() >= until:
                break
            for url in urls[start:start + wanted]:
                if url not in self._menus:
                    self._menus[url] = self._submit(self._is_menu, url)
            wait([job for url in urls[start:start + wanted] if (job := self._menus[url])], timeout=max(0, until - time.monotonic()))
        menu = {url: self._done(self._menus.get(url)) for url in urls}
        return {key: [url for state in (False, None) for url in some if menu[url] is state] for key, some in found.items()}

    def settle(self, urls, timeout):
        """Wait for the ratings, their distribution and the review lines, up to `timeout` seconds together."""
        begun = time.monotonic()
        for jobs in (self._places, self._stars, self._lines):
            wait([job for url in urls if (job := jobs.get(url))], timeout=max(0, timeout - time.monotonic() + begun))

    def stop(self):
        for pool in (self._pool, self._slow):
            pool.shutdown(wait=False, cancel_futures=True)
