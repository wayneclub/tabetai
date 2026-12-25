"""Read the page of one candidate, once, whenever its place in the choice is clear enough."""

from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from time import monotonic, sleep

from tabetai.application.integration.combined import Routed
from tabetai.domain.reviews import digest, pages_wanted
from tabetai.domain.values import card_photos
from tabetai.localization.i18n import _lang

REVIEWS_S = 1.0  # for the newest list page of every place together, once the restaurant pages have arrived
OLDER_S = 0.5  # for the older pages, which only sharpen the sample
EXTRA_S = 0.15  # for other platforms and lists behind a page that already holds the newest reviews


def _provider(row):
    return row.get("provider") or "tabelog"


def _today():
    return datetime.now(timezone(timedelta(hours=9))).date()


class Reader:
    """`start` begins a read that a later `read` of the same row picks up.

    A failure is kept in `causes` and returned as `_enrich_failed`, never raised."""

    def __init__(self, run, plan, *, combined, requested_meal, details=None):
        self._run, self._plan, self._combined = run, plan, combined
        self.details = {} if details is None else details  # detail pages the host flow has started
        self.causes, self._started, self._dropped = {}, {}, set()
        self._reviews = {}  # url -> {(provider, list page): its read}
        self.links = {}  # url -> the search for its other booking pages, started with its page
        self.on_photos = run.prepare_photos
        self.photos_for = lambda row: True
        # Menus on a page already in the user's language need no host translation,
        # so they load while the host decides. A meal filter needs them up front.
        # Diet evidence also comes from the menu.
        self.menus_can_wait = (
            combined
            and not requested_meal
            and not plan.menu_required
            and _lang(run.args) in {"tw": ("zh-TW", "zh-CN"), "en": ("en",)}.get(run.args.locale, ())
        )

    def start(self, row):
        if row["url"] not in self._started:
            self._started[row["url"]] = self._run.background.submit(self._read, row)

    def keep_only(self, urls):
        """Drop the reads that turned out to be needless. One under way stops after its current page."""
        for url, read in self._started.items():
            if url not in urls:
                self._dropped.add(url)
                read.cancel()

    def read(self, row):
        started = self._started.get(row["url"])
        return started.result() if started and row["url"] not in self._dropped else self._read(row)

    def _read(self, r):
        try:
            return self._load(r)
        except Exception as error:
            self.causes[r["url"]] = error
            return {"_enrich_failed": True}

    def _load(self, r):
        self._start_reviews(r)
        info = self._load_page(r)
        try:
            self._start_second(r, info.get("reviews_read"))
            self._start_elsewhere(r, info)
        except RuntimeError:
            pass  # the search has ended, and the page itself is still good
        return info

    def with_reviews(self, items):
        """Add the samples to (row, info) pairs, from the review lists that arrived in time.

        One restaurant may have reviews on several platforms. Without its own newest list or any
        other, it keeps the few reviews of its restaurant page."""
        begun = monotonic()
        jobs = [self._reviews.get(row["url"], {}) for row, _ in items]
        newest = [job for (row, _), pages in zip(items, jobs) if (job := pages.get((_provider(row), 1)))]
        wait(newest, timeout=OLDER_S)
        older = [job for (row, info), pages in zip(items, jobs) for (name, _), job in list(pages.items())
                 if name == _provider(row) and (name, 1) in pages or not info.get("reviews_recent")]
        wait(older, timeout=max(begun + OLDER_S - monotonic(), 0))
        wait([job for pages in jobs for job in list(pages.values())], timeout=max(begun + EXTRA_S - monotonic(), 0))
        wait(newest, timeout=REVIEWS_S - OLDER_S)
        today = _today()
        return [(row, info if info.get("_enrich_failed") else self._sampled(row, info, today)) for row, info in items]

    def _sampled(self, row, info, today):
        own = _provider(row)
        pages = {key: job.result() for key, job in sorted(list(self._reviews.get(row["url"], {}).items()))
                 if job.done() and not job.cancelled() and not job.exception()}
        if info.get("reviews_read"):
            pages[own, 1] = info["reviews_read"]
        if (own, 1) not in pages and any(name == own for name, _ in pages):
            pages = {key: found for key, found in pages.items() if key[0] != own}  # older ones alone mislead
        names = {name for (name, _), found in pages.items() if found}
        if (own, 1) not in pages and info.get("reviews_recent"):
            return info
        items = [{**item, "source": name} if len(names) > 1 or name != own else item
                 for (name, _), found in pages.items() for item in found]
        samples, basis = digest(items, today, own if len(names) > 1 else None)
        return {**info, "reviews_recent": samples, "review_basis": basis} if samples else info

    def _catalog(self, provider):
        catalog = self._run.catalog
        return catalog.of(provider) if isinstance(catalog, Routed) else catalog

    def _start_reviews(self, row, provider=None, of=None):
        """The host writes from reviews, so its places get a recent, spread sample beside their pages.

        `row` is the page on `provider`, `of` the listed place when that is on another platform."""
        run, own = self._run, of is None
        if own and not getattr(run.args, "muse_assist", None):
            return
        provider = provider or _provider(row)
        catalog, url = self._catalog(provider), (of or row)["url"]
        wanted = getattr(catalog, "review_pages", None)
        jobs = self._reviews.setdefault(url, {})
        if not wanted or (provider, 1) in jobs or own and getattr(catalog, "reviews_on_page", False):
            return
        if not (at_once := wanted(row)):
            return
        size, most = catalog.review_list
        pool = ThreadPoolExecutor(max_workers=most)

        def load(page, delay=0.0):
            sleep(delay)
            if url in self._dropped:
                return []
            try:
                return catalog.reviews_on(row, run.args.locale, page)
            except Exception as error:
                if run.others and provider != "tabelog":
                    run.others.note(provider, error)
                raise

        def newest():
            try:
                found = load(1, 0.05 if own else 0.0)  # restaurant pages take the first request slots
                for page in range(at_once + 1, pages_wanted(found, _today(), size, most) + 1):
                    jobs[provider, page] = pool.submit(load, page)
                return found
            finally:
                pool.shutdown(wait=False)

        for page in range(2, at_once + 1):
            jobs[provider, page] = pool.submit(load, page, 0.15 if own else 0.05)
        jobs[provider, 1] = pool.submit(newest)

    def _start_second(self, row, first):
        """A platform whose restaurant page holds the newest reviews may have more on its list."""
        provider, args = _provider(row), self._run.args
        if not first or not getattr(args, "muse_assist", None) or row["url"] in self._dropped:
            return
        catalog = self._catalog(provider)
        if pages_wanted(first, _today(), *catalog.review_list) > 1:
            pool = ThreadPoolExecutor(max_workers=1)
            self._reviews.setdefault(row["url"], {})[provider, 2] = pool.submit(catalog.reviews_on, row, args.locale, 2)
            pool.shutdown(wait=False)

    def _start_elsewhere(self, row, info):
        """Find the same restaurant on the other platforms, and read what guests say there.

        Only for the leading places: a spare is looked up when it is chosen."""
        run, url = self._run, row["url"]
        if (not getattr(run.args, "muse_assist", None) or not getattr(run, "others", None) or url in self._dropped
                or url in self.links or not self.photos_for(row) or "late" in run.others.report().values()):
            return
        self.links[url] = found = run.background.submit(run.others.matches, row, info, run.args.locale)

        def read(done):
            if not done.cancelled() and not done.exception():
                for match in done.result():
                    self._start_reviews(match, match["provider"], of=row)
        found.add_done_callback(read)

    def _load_page(self, r):
        catalog, locale, plan = self._run.catalog, self._run.args.locale, self._plan
        if plan.shortlist:
            future = self.details.get(r["url"])
            detail = future.result() if future else None
            reuse = {"detail": detail} if detail is not None else {}
            # Only a menu shows who serves the asked dish, unless the list already said so.
            dish_open = bool(getattr(self._run.args, "dish", None)) and not r.get("dish_listed")
            wait_for_menu = self.menus_can_wait and not r.get("category_unclear") and not dish_open
            if wait_for_menu:
                reuse["defer_courses"] = True
            photos_now = self.on_photos if self.photos_for(r) else None
            info = catalog.enrich_shortlist(r, locale, on_photos=photos_now, **reuse)
            if r["url"] in self._dropped:
                return info
            if not dish_open and not info.get("_courses_deferred") and plan.can_defer_menu(r, info):
                # All online courses are already present. Do not request
                # a separate a-la-carte menu just to decorate these cards.
                info = {
                    **info,
                    "_menus_deferred": False,
                    "menu_status": "loaded",
                    "menu_scope": "online_courses",
                }
            elif not wait_for_menu:
                info = {
                    **info,
                    **catalog.menus(r, locale, info),
                    "menu_scope": "provider_menu" if info.get("_directory_only") else "courses_and_menu",
                }
            if photos_now:
                photos_now(card_photos(info, r.get("photo_url")))
            return info
        phased = getattr(catalog, "enrich_for_ranking", None)
        if callable(phased) and callable(getattr(catalog, "menus", None)):
            info = phased(r, locale)
            if info.get("_menus_deferred") and not plan.can_defer_menu(r, info):
                info = {**info, **catalog.menus(r, locale, info)}
            return info
        return catalog.enrich(r, locale, include_gallery=False)
