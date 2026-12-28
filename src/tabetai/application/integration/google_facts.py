"""Google's own rating and reviews beside the platforms' ones. Never mixed into them or the ranking."""
import hashlib
import json
import os
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait

from tabetai.application.integration.combined import identity
from tabetai.domain.google_place import country_from_latlng, find_place
from tabetai.domain.google_reviews import aggregate_union

SHOWN = ("place_id", "url", "rating", "reviews", "about")
UNION_CACHE_TTL = 7 * 24 * 3600  # derived aggregates only, never raw reviews


def _union_cache_dir():
    return os.environ.get("TABETAI_CACHE_DIR") or os.path.expanduser("~/.cache/tabetai")


def _union_cache_path(feature, lang):
    digest = hashlib.sha256(f"{feature} {lang}".encode()).hexdigest()  # topic labels follow the language
    return os.path.join(_union_cache_dir(), "google-newest", digest + ".json")


def _union_cache_get(feature, lang):
    if os.environ.get("TABETAI_NO_CACHE") == "1":
        return None
    try:
        with open(_union_cache_path(feature, lang), encoding="utf-8") as handle:
            entry = json.load(handle)
        if time.time() - entry["saved_at"] <= UNION_CACHE_TTL:
            return entry["result"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _union_cache_put(feature, lang, result):
    if os.environ.get("TABETAI_NO_CACHE") == "1":
        return
    try:
        path = _union_cache_path(feature, lang)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"saved_at": time.time(), "result": result}, handle)
    except OSError:
        pass


def _record_yield(country, union):
    """Local per-variant yield, so language order can be tuned from data."""
    if os.environ.get("TABETAI_NO_CACHE") == "1":
        return
    try:
        os.makedirs(_union_cache_dir(), exist_ok=True)
        with open(os.path.join(_union_cache_dir(), "google-union-yield.jsonl"),
                  "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"country": country, "variants": [
                {"sort": v.get("sort"), "language": v.get("language"), "new": v.get("new")}
                for v in union.get("variants") or []]}) + "\n")
    except OSError:
        pass


class GoogleFacts:
    """Looks places up in the background. A late or failed lookup only leaves its line out."""

    def __init__(self, search, highlights, reviews=None, union=None, lang="ja"):
        self._search, self._highlights, self._reviews = search, highlights, reviews
        self._union_reader, self._lang = union, lang
        self._pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="google")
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
        self._countries[url] = country_from_latlng(found[0].get("lat"), found[0].get("lng"))
        # Every rating comes before the first review lines / reviews.
        reader = self._reviews or self._highlights
        self._lines[url] = self._submit(reader, feature)
        return {key: found[0][key] for key in SHOWN if found[0].get(key) is not None}

    def start_union(self, url):
        """Run signed-out review union for one already-selected place (counts only)."""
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
                inner = self._submit(self._read_union, feature, self._countries.get(url))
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

    def _read_union(self, feature, country=None):
        cached = _union_cache_get(feature, self._lang)
        if cached is not None:
            return cached
        found = self._union_reader(feature, country=country)
        if not isinstance(found, dict):
            return None
        result = {
            **{key: found[key] for key in ("rating", "reviews", "histogram", "topics")
               if key in found},
            "union": found.get("union") or {},
            "aggregates": aggregate_union(found.get("items") or [], histogram=found.get("histogram")),
            "raw_reviews_stored": False,
        }
        # A partial answer would hide the real one for a week.
        whole = "histogram" in result and not any(v.get("failed") for v in result["union"].get("variants") or [])
        if found.get("items") and whole:
            _union_cache_put(feature, self._lang, result)
        _record_yield(country, result["union"])
        return result

    def settle_union(self, urls, timeout):
        """Start union for selected places and wait up to `timeout` s."""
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
