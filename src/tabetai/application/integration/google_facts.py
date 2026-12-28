"""Google's own rating and reviews beside the platforms' ones. Never mixed into them or the ranking."""
import time
from concurrent.futures import ThreadPoolExecutor, wait

from tabetai.application.integration.combined import identity
from tabetai.domain.google_place import find_place
from tabetai.domain.google_reviews import aggregate_union

SHOWN = ("place_id", "url", "rating", "reviews", "about")


class GoogleFacts:
    """Looks places up in the background. A late or failed lookup only leaves its line out."""

    def __init__(self, search, highlights, reviews=None, union=None):
        self._search, self._highlights, self._reviews = search, highlights, reviews
        self._union_reader = union
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="google")
        self._places, self._lines, self._features, self._unions = {}, {}, {}, {}
        self._countries = {}

    def start(self, row, info):
        if row["url"] in self._places or info.get("_enrich_failed"):
            return
        self._places[row["url"]] = self._submit(self._find, row["url"], identity(row, info))

    def _submit(self, *job):
        try:
            return self._pool.submit(*job)
        except RuntimeError:
            return None  # the search has ended

    def _find(self, url, place):
        state, found = find_place(place, self._search)
        if state != "found":
            return None
        feature = found[0]["feature"]
        self._features[url] = feature
        from tabetai.providers.google_places import country_from_latlng
        self._countries[url] = country_from_latlng(found[0].get("lat"), found[0].get("lng"))
        # Every rating comes before the first review lines / reviews.
        reader = self._reviews or self._highlights
        self._lines[url] = self._submit(reader, feature)
        return {key: found[0][key] for key in SHOWN if found[0].get(key) is not None}

    def start_union(self, url):
        """Run signed-out review union for one already-selected place (counts only)."""
        if not self._union_reader or url in self._unions:
            return
        feature = self._features.get(url)
        if not feature:
            return
        self._unions[url] = self._submit(self._read_union, feature, self._countries.get(url))

    def _read_union(self, feature, country=None):
        found = self._union_reader(feature, country=country)
        if not isinstance(found, dict):
            return None
        return {
            **{key: found[key] for key in ("rating", "reviews", "histogram", "topics")
               if key in found},
            "union": found.get("union") or {},
            "aggregates": aggregate_union(found.get("items") or []),
            "raw_reviews_stored": False,
        }

    def settle_union(self, urls, timeout):
        """Start union for selected places whose feature is ready and wait up to `timeout` s."""
        if not self._union_reader:
            return
        for url in urls:
            self.start_union(url)
        wait([job for url in urls if (job := self._unions.get(url))], timeout=max(0, timeout))

    @staticmethod
    def _done(job):
        return job.result() if job and job.done() and not job.cancelled() and not job.exception() else None

    def of(self, url):
        """What has arrived for this place, or None."""
        found = self._done(self._places.get(url))
        extra = self._done(self._lines.get(url))
        if not found:
            return None
        result = {**found, **{k: v for k, v in extra.items() if v is not None}} if isinstance(extra, dict) else (
            {**found, **({"highlights": extra} if extra else {})}
        )
        union = self._done(self._unions.get(url))
        if union:
            result["review_union"] = union
            for key in ("histogram", "topics"):
                if key in union and key not in result:
                    result[key] = union[key]
        return result

    def settle(self, urls, timeout):
        """Wait for the ratings, then for the review lines, up to `timeout` seconds together."""
        begun = time.monotonic()
        for jobs in (self._places, self._lines):
            wait([job for url in urls if (job := jobs.get(url))], timeout=max(0, timeout - time.monotonic() + begun))

    def stop(self):
        self._pool.shutdown(wait=False, cancel_futures=True)
