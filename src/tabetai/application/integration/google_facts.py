"""Google's own rating and reviews beside the platforms' ones. Never mixed into them or the ranking."""
import time
from concurrent.futures import ThreadPoolExecutor, wait

from tabetai.application.integration.combined import identity
from tabetai.domain.google_place import find_place

SHOWN = ("place_id", "url", "rating", "reviews", "about")


class GoogleFacts:
    """Looks places up in the background. A late or failed lookup only leaves its line out."""

    def __init__(self, search, highlights, reviews=None):
        self._search, self._highlights, self._reviews = search, highlights, reviews
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="google")
        self._places, self._lines = {}, {}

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
        # Every rating comes before the first review lines / reviews.
        reader = self._reviews or self._highlights
        self._lines[url] = self._submit(reader, found[0]["feature"])
        return {key: found[0][key] for key in SHOWN if found[0].get(key) is not None}

    @staticmethod
    def _done(job):
        return job.result() if job and job.done() and not job.cancelled() and not job.exception() else None

    def of(self, url):
        """What has arrived for this place, or None."""
        found = self._done(self._places.get(url))
        extra = self._done(self._lines.get(url))
        if not found:
            return None
        if isinstance(extra, dict):
            return {**found, **{k: v for k, v in extra.items() if v is not None}}
        return {**found, **({"highlights": extra} if extra else {})}

    def settle(self, urls, timeout):
        """Wait for the ratings, then for the review lines, up to `timeout` seconds together."""
        begun = time.monotonic()
        for jobs in (self._places, self._lines):
            wait([job for url in urls if (job := jobs.get(url))], timeout=max(0, timeout - time.monotonic() + begun))

    def stop(self):
        self._pool.shutdown(wait=False, cancel_futures=True)
