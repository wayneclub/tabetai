"""Read the page of one candidate, once, whenever its place in the choice is clear enough."""

from concurrent.futures import FIRST_COMPLETED, CancelledError, ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from threading import Lock
from time import monotonic, sleep

from tabetai.application.recommendation import review_stats
from tabetai.domain.local_calendar import market_of
from tabetai.domain.review_integrity import audit as audit_reviews
from tabetai.domain.review_topics import for_venue as venue_topics, matches_venue
from tabetai.domain.review_capture import sample_capture
from tabetai.domain.review_observation import branch_key
from tabetai.application.dietary import needs
from tabetai.application.host.card_assist import start_mentions, words_of
from tabetai.domain.platforms import DEFAULT, facts
from tabetai.application.integration.combined import Routed
from tabetai.domain.regional import meal_compatible
from tabetai.domain.reviews import ENOUGH, digest, pages_wanted
from tabetai.domain.values import card_photos
from tabetai.localization.i18n import _lang, in_traditional_script

REVIEWS_S = 1.0  # for the newest list page of every place together, once the restaurant pages have arrived
OLDER_S = 0.5  # for the older pages, which only sharpen the sample
EXTRA_S = 0.15  # for other platforms and lists behind a page that already holds the newest reviews


def _provider(row):
    return row.get("provider") or DEFAULT


def _today():
    return datetime.now(timezone(timedelta(hours=9))).date()


class Reader:
    """`start` begins a read that a later `read` of the same row picks up.

    A failure is kept in `causes` and returned as `_enrich_failed`, never raised."""

    def __init__(self, run, plan, *, combined, requested_meal, details=None):
        self._run, self._plan, self._combined = run, plan, combined
        self.details = {} if details is None else details  # detail pages the host flow has started
        self.causes, self._started, self._dropped = {}, {}, set()
        self._review_sources = {}
        self._reviews = {}  # url -> {(provider, list page): its read}
        self._courses, self._course_dropped, self._course_lock = {}, set(), Lock()
        self._menus = {}
        self.links = {}  # url -> the search for its other booking pages, started with its page
        self.on_photos = run.prepare_photos
        self.photos_for = lambda row: True
        self.leading = frozenset()  # urls that are nearly always chosen
        # Menus on a page already in the user's language need no host translation,
        # so they load while the host decides. Dietary needs and all-you-can-eat are proven by them.
        self._meal = requested_meal
        self.menus_can_wait = (
            combined
            and not plan.dishes_decide
            and _lang(run.args) in {"tw": ("zh-TW", "zh-CN"), "en": ("en",)}.get(run.args.locale, ())
        )

    def _order_shops(self, rows):
        """Keep the same mixed shops, and let Ikyu take those pages in mix-rank order."""
        if self._combined and callable(order := getattr(self._run.catalog, "order_shop_reads", None)):
            order(rows)

    def _finish_shops(self, rows):
        if self._combined and callable(done := getattr(self._run.catalog, "finish_shop_reads", None)):
            done(rows)

    def batch(self, rows, pool, unread, mentions, ranks_ten):
        """Load the candidates. A stalled backup may miss the decision, the leading rows never do."""
        args, catalog = self._run.args, self._run.catalog
        executor = ThreadPoolExecutor(max_workers=8)
        reads = []
        try:
            self._order_shops(rows)
            reads = [executor.submit(self.read, row) for row in rows]
            if self._combined and not mentions and (words := words_of(args)) and hasattr(catalog, "review_mentions"):
                listed = {row["url"]: row for row in [*pool, *unread]}
                mentions.update(start_mentions(
                    list(listed.values()), words, lambda url, words: catalog.review_mentions(url, args.locale, words)))
            if self._combined and not args.date and args.limit + 1 < len(rows) <= args.limit + 2:
                wait(reads[: args.limit])
                backups = reads[args.limit :]
                failed = any(read.result().get("_enrich_failed") for read in reads[: args.limit])
                if failed or needs(args) or not ranks_ten:
                    # Only then is a backup likely to replace a leading place.
                    wait(backups, return_when=FIRST_COMPLETED)
                    wait(backups, timeout=0.15)
                kept = [(row, read.result()) for row, read in zip(rows, reads) if read.done()]
                if sum(not info.get("_enrich_failed") for _, info in kept) >= args.limit:
                    return kept
            return [(row, read.result()) for row, read in zip(rows, reads)]
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
            self._finish_shops([row for row, read in zip(rows, reads) if read.cancelled()])

    def choices(self, rows):
        self._order_shops(rows)
        with ThreadPoolExecutor(max_workers=8) as executor:
            return self.with_reviews(list(zip(rows, executor.map(self.read, rows))))

    def background(self, read, *args, **options):
        return self._run.background.submit(read, *args, **options)

    def seat_times(self, row, info, clock):
        args = self._run.args
        return self._run.seat_pool.submit(
            self._run.others.seat_times, row, info, args.locale, args.date, args.people, clock)

    def start(self, row):
        if row["url"] not in self._started:
            self._started[row["url"]] = self._run.background.submit(self._read, row)

    def within(self, row, seconds):
        """The page of a row that `start` began, or None when it takes longer or cannot be read."""
        read = self._started.get(row["url"])
        if not read or not wait([read], timeout=max(0, seconds)).done or read.cancelled():
            return None
        info = read.result()
        return None if info.get("_enrich_failed") else info

    def keep_only(self, urls):
        """Drop the reads that turned out to be needless. One under way stops after its current page."""
        for url, read in self._started.items():
            if url not in urls:
                self._dropped.add(url)
                read.cancel()
        self.keep_courses(urls)

    def keep_courses(self, urls):
        """Cancel unfinished course and menu reads for shops that lost the choice."""
        urls = set(urls)
        with self._course_lock:
            for url, job in self._courses.items():
                if url not in urls:
                    self._course_dropped.add(url)
                    job.cancel()
            for url, job in self._menus.items():
                if url not in urls:
                    self._course_dropped.add(url)
                    job.cancel()

    def course_result(self, row):
        """Courses already requested for this shop, or a fresh read if none was."""
        job = self._courses.get(row["url"])
        if job is not None:
            try:
                return job.result()
            except CancelledError:
                pass
        return self._run.catalog.courses(row, self._run.args.locale)

    def menu_result(self, row, info):
        """The menu already requested for this shop, or a fresh read if none was."""
        job = self._menus.get(row["url"])
        if job is not None:
            try:
                return job.result()
            except CancelledError:
                pass
        return self._run.catalog.menus(row, self._run.args.locale, info)

    def _start_course(self, row, info):
        """Ask for this shop's missing course page. The shop is already being read."""
        if not facts(_provider(row)).menu_page:
            return
        catalog = self._catalog(_provider(row))
        if not callable(getattr(catalog, "courses", None)):
            return
        url = row["url"]
        with self._course_lock:
            if url in self._dropped or url in self._course_dropped or url in self._courses:
                return
            try:
                job = self._run.background.submit(self._read_course, row)
            except RuntimeError:
                return  # the search has ended
            self._courses[url] = job
        job.add_done_callback(lambda done, row=row, info=info: self._course_ready(row, info, done))

    def _read_course(self, row):
        url = row["url"]
        if url in self._dropped or url in self._course_dropped:
            return []
        return self._run.catalog.courses(row, self._run.args.locale)

    def _course_ready(self, row, info, job):
        """Once the missing courses are in, start the menu only if the card still needs it."""
        if job.cancelled() or job.exception() or row["url"] in self._dropped or row["url"] in self._course_dropped:
            return
        found = {**info, "courses": job.result() or [], "_courses_deferred": False}
        if (facts(_provider(row)).menu_page and found.get("_menus_deferred")
                and not self._plan.can_defer_menu(row, found)):
            self._start_menu(row, found)

    def _start_menu(self, row, info):
        """Ask for the menu page the card needs. Courses that can fill the card skip it."""
        if not facts(_provider(row)).menu_page:
            return
        if not callable(getattr(self._catalog(_provider(row)), "menus", None)):
            return
        url = row["url"]
        with self._course_lock:
            if url in self._dropped or url in self._course_dropped or url in self._menus:
                return
            try:
                self._menus[url] = self._run.background.submit(self._read_menu, row, info)
            except RuntimeError:
                pass  # the search has ended

    def _read_menu(self, row, info):
        url = row["url"]
        if url in self._dropped or url in self._course_dropped:
            return {"_menus_deferred": False, "_menu_failed": True}
        return self._run.catalog.menus(row, self._run.args.locale, info)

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
        try:
            self._start_reviews(r)
            info = self._load_page(r)
            review_stats.remember(market_of(self._run.args), r, info)
            if facts(_provider(r)).traditional_text and _lang(self._run.args) == "zh-TW":
                # Preserve the source address for drivers and branch matching.
                address = info.get("address")
                r.update({key: in_traditional_script(r[key]) for key in ("name", "cuisine", "area_genre", "categories") if r.get(key)})
                info = in_traditional_script(info)
                if address:
                    info["address"] = address
            try:
                self._start_second(r, info.get("reviews_read"))
                self._start_elsewhere(r, info)
            except RuntimeError:
                pass  # the search has ended, and the page itself is still good
            return info
        finally:
            done = getattr(self._catalog(_provider(r)), "finish_shop_read", None)
            if callable(done):
                done(r)

    def with_reviews(self, items, begun=None):
        """Add the samples to (row, info) pairs, from the review lists that arrived in time.

        One restaurant may have reviews on several platforms. Without its own newest list or any
        other, it keeps the few reviews of its restaurant page. `begun` is when the wait for them
        started, if the caller has already waited for something else since."""
        begun = begun or monotonic()
        jobs = [self._reviews.get(row["url"], {}) for row, _ in items]
        newest = [job for (row, _), pages in zip(items, jobs) if (job := pages.get((_provider(row), 1)))]
        wait(newest, timeout=max(begun + OLDER_S - monotonic(), 0))
        older = []
        for (row, info), pages in zip(items, jobs):
            own = _provider(row)
            # Page 3 still loads when the dates ask for it. Once page 1 has enough
            # useful reviews, the choice does not wait for that later page.
            skip_third = self._enough_on_first(pages.get((own, 1)))
            for (name, page), job in list(pages.items()):
                if not (name == own and (own, 1) in pages or not info.get("reviews_recent")):
                    continue
                if skip_third and name == own and page >= 3:
                    continue
                older.append(job)
        wait(older, timeout=max(begun + OLDER_S - monotonic(), 0))
        wait([job for pages in jobs for job in list(pages.values())], timeout=max(begun + EXTRA_S - monotonic(), 0))
        wait(newest, timeout=max(begun + REVIEWS_S - monotonic(), 0))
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
        integrity = dict(info.get("review_integrity") or {})
        # A native detail reader may have aggregated an already-read source
        # before rendering excerpts. Reuse it, do not sum duplicate samples.
        matched_own = matches_venue(own, row, info)
        topics = {own: item for item in info.get("review_topics") or []
                  if matched_own and isinstance(item, dict) and item.get("source") == own}
        captures = {own: item for item in info.get("_review_capture") or []
                    if matched_own and isinstance(item, dict) and item.get("source") == own}
        for name in sorted(names):
            records = [r for (provider, _), batch in pages.items() if provider == name for r in batch]
            # Count only the received list of the exact own/matched branch.
            # Never combine syndicated feeds or the small selected display sample.
            listed = row if name == own else self._review_sources.get((row["url"], name))
            if listed:
                detail = info if name == own else {}
                verified = bool(branch_key(listed) and matches_venue(name, listed, detail))
                capture = sample_capture(name,records,basis="bounded_review_list",branch_verified=verified)
                if capture:
                    captures[name] = capture
                if summary := venue_topics(name, listed, detail, records):
                    # Prefer the larger eligible source sample; never combine overlapping pages from two captures.
                    previous = topics.get(name)
                    if not previous or summary["sample_size"] >= previous["sample_size"]:
                        topics[name] = summary
            if name == own and records and records[0].get("review_counts_by_rating"):
                info = dict(info, review_counts_by_rating=records[0]["review_counts_by_rating"])
            if name == DEFAULT:
                records = [dict(r, author_id=r.get("author")) for r in records]
            if audit := audit_reviews(records):
                integrity[name] = audit
                if name != own and (listed := self._review_sources.get((row["url"], name))):
                    review_stats.remember(market_of(self._run.args), listed, dict(review_integrity={name: audit}))
        info = dict(info, review_topics=[topics[k] for k in sorted(topics)], _review_capture=[captures[k] for k in sorted(captures)])
        if integrity:
            info = dict(info, review_integrity=integrity)
        if integrity or info.get("review_counts_by_rating"):
            review_stats.remember(market_of(self._run.args), row, info)
        if (own, 1) not in pages and info.get("reviews_recent"):
            return info
        items = [{**item, "source": name} if len(names) > 1 or name != own else item
                 for (name, _), found in pages.items() for item in found]
        samples, basis = digest(items, today, own if len(names) > 1 else None)
        return {**info, "reviews_recent": samples, "review_basis": basis} if samples else info

    def _enough_on_first(self, job):
        """True when the newest list page already has enough useful recent reviews."""
        if job is None or not job.done() or job.cancelled() or job.exception():
            return False
        return ((digest(job.result() or [], _today())[1] or {}).get("used") or 0) >= ENOUGH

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
        self._review_sources[url, provider] = row
        size, most = catalog.review_list
        pool = ThreadPoolExecutor(max_workers=most)

        def load(page, delay=0.0):
            sleep(delay)
            if url in self._dropped:
                return []
            try:
                return catalog.reviews_on(row, run.args.locale, page)
            except Exception as error:
                if run.others and provider != DEFAULT:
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
        if info.get("_detail_deferred"):
            return
        if getattr(run, "google", None) and url not in self._dropped and self.photos_for(row):
            run.google.start(row, info)
        partners = getattr(getattr(run, "others", None), "partners", None)
        if (partners and all(facts(name).early_partner for name in partners) and url in self.leading
                and url not in self._dropped and url not in self.links
                and "late" not in run.others.report().values()):
            self.links[url] = run.seat_pool.submit(run.others.matches, row, info, run.args.locale)
            return
        if (not getattr(run.args, "muse_assist", None) or not getattr(run, "others", None) or url in self._dropped
                or partners
                or url in self.links or not self.photos_for(row) or "late" in run.others.report().values()):
            return
        self.links[url] = found = run.background.submit(run.others.matches, row, info, run.args.locale)

        def read(done):
            if not done.cancelled() and not done.exception():
                for match in done.result():
                    self._start_reviews(match, match["provider"], of=row)
        found.add_done_callback(read)

    def _settles_the_meal(self, r, info, *unread):
        """True when one of these unread pages could change whether this place serves the asked meal."""
        now = meal_compatible(r, self._meal, info)
        return any(meal_compatible(r, self._meal, {**info, **page}) != now for page in unread)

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
            elif plan.menu_required and facts(_provider(r)).menu_page == "independent":
                self._start_menu(r, {})  # its dishes have a page of their own, needed whatever the others say
            photos_now = self.on_photos if self.photos_for(r) else None
            info = catalog.enrich_shortlist(r, locale, on_photos=photos_now, **reuse)
            if r["url"] in self._dropped:
                return info
            if (wait_for_menu and info.get("_courses_deferred")
                    and self._settles_the_meal(r, info, *({"courses": [{"meal": m}]} for m in ("lunch", "dinner")))):
                info = {**info, "courses": catalog.courses(r, locale), "_courses_deferred": False}
            if (wait_for_menu and (info.get("menu_counts") or {}).get("lunch") != 0
                    and self._settles_the_meal(r, info, {"lunch_menu": [{}]})):
                wait_for_menu = False
            if wait_for_menu and callable(put_off := getattr(self._catalog(_provider(r)), "put_off_menus", None)):
                put_off(r, locale)
            if wait_for_menu and info.get("_courses_deferred"):
                # The card may still need these courses. Start them while reviews load.
                self._start_course(r, info)
            if not dish_open and not info.get("_courses_deferred") and plan.can_defer_menu(r, info):
                # All online courses are already present. Do not request
                # a separate a-la-carte menu just to decorate these cards.
                info = {
                    **info,
                    "_menus_deferred": False,
                    "menu_status": "loaded",
                    "menu_scope": "online_courses",
                }
            elif (wait_for_menu and info.get("_menus_deferred") and not info.get("_courses_deferred")
                  and facts(_provider(r)).menu_page):
                # The shop page already shows that courses cannot fill the card.
                self._start_menu(r, info)
            elif not wait_for_menu:
                info = {
                    **info,
                    "menu_scope": "provider_menu" if info.get("_directory_only") else "courses_and_menu",
                    **self.menu_result(r, info),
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
