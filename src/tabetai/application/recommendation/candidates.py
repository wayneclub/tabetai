"""Discover and qualify candidates, scheduling speculative reads only for promising rows."""

import time
from concurrent.futures import TimeoutError as NotReady
from dataclasses import dataclass, replace
from typing import Callable

from tabetai.application.recommendation import review_stats
from tabetai.domain.platforms import DEFAULT, meets
from tabetai.application import dietary
from tabetai.application.dietary import built_around
from tabetai.application.recommendation.plan import plan_recommendation
from tabetai.application.search.dish import listed_as
from tabetai.application.search.discovery import candidate_pool, classify_slot, preview
from tabetai.application.integration.combined import DISH_LIST_S, SHORT_LIST_S
from tabetai.application.search.regional import (
    discover_with_region,
    likely_rows,
    select_with_prefetch,
    strong,
)
from tabetai.domain.closing_dates import shut_by_name
from tabetai.domain.cuisines import CUISINES, cuisine_id, sweet_shop
from tabetai.domain.discovery_rank import FEW, branches_last, diversify, reputation, variation
from tabetai.domain.market_food import BUNDLED, ranking_matcher, search_word
from tabetai.domain.market_trends import likely_shop
from tabetai.domain.ranking import (
    VIEW_BONUS,
    _genre_class,
    _genre_tokens,
    _score,
    _score_ctx,
    _token_category,
)
from tabetai.domain.regional import compose, local_candidates, meal_compatible
from tabetai.domain.signals import (
    AYCE_SEARCH,
    PREF_BONUS_CAP,
    _allergy_list,
    _avoid_list,
    _avoid_penalty,
    _is_ayce,
    _no_raw,
    _pref_list,
    _quality_tags,
    _raw_penalty,
    DIET_SEARCHES,
    says_diet,
    sells_sweets,
)
from tabetai.domain.signals.preferences import unknown_preferences
from tabetai.domain.venue import brand, distance_m
from tabetai.localization.i18n import _lang
from tabetai.ports.catalog import Catalog, SearchQuery

from .plan import RecommendationPlan, Run
from .reading import Reader


DEFAULT_RATING, DEFAULT_REVIEWS = 3.5, 100
DISH_FIRST = 3  # places of other platforms that lead because they serve the asked dish
NO_DISH = 2  # below places that serve the asked dish: 0 of the asked cuisine, 1 of another
SLOT_PROBES = 2  # places elsewhere whose requested time is checked before the final order


@dataclass(kw_only=True)
class Candidates:
    plan: RecommendationPlan
    pool: list
    pool_all: list
    unread: list
    probes: list
    regional_rows: list
    regional: dict | None
    direction: object
    ctx: dict
    reader: Reader
    learn: Callable
    watch_pool: list
    combined: bool
    ranks_ten: bool
    requested_meal: str | None
    ayce_mode: str
    primary_name: str
    cuisine_match: Callable
    price_tier: Callable
    sells_too: Callable
    quality_band: Callable
    matches_slot: Callable
    slot_rank: Callable
    tier: Callable
    near_misses: Callable
    relax_to_near: Callable
    read_slots: Callable
    confirmed_days: Callable
    selection_time: float
    discovery_elapsed: float
    summary: dict


def group(row):
    """What a confirmed seat never outweighs in the list for the host: cuisine and the asked dish."""
    return (int(row.get("category_unclear") or 0), row.get("dish_rank", NO_DISH),
            bool(row.get("regional_dish")))


FAINT, GOOD = 3.3, 3.5  # Tabelog ratings: hardly known below the first, liked by many from the second
FAINT_STANDING, GOOD_STANDING = -0.14, 0.14  # the same two points on the scale of any platform


def seat_rank(row, seat):
    """A confirmed seat comes first, but it does not lift a hardly known place above a good one.

    An unread seat is not a full house: many of the best bars take no bookings online."""
    known = row.get("reputation") or {}
    value, faint, good = known.get("standing"), FAINT_STANDING, GOOD_STANDING
    reviews = known.get("reviews") if value is not None else row.get("reviews")
    if value is None:
        value, faint, good = None if row.get("unrated") else row.get("rating"), FAINT, GOOD
    if seat:
        return 0 if value is None or value >= faint else 2
    return 1 if value is not None and value >= good and (reviews is None or reviews >= FEW) else 3


def _availability_7d(r, args, catalog: Catalog, *, probe=True):
    clock = args.time or ("19:00" if getattr(args, "meal", None) == "dinner" else "12:00")
    query = SearchQuery(
        market=getattr(args, "market", None) or "JP", destination=getattr(args, "destination", None),
        area=args.area, vacancy_date=args.date, vacancy_time=clock, people=args.people, locale=args.locale
    )
    days = (getattr(args, "availability_days", None) or getattr(catalog, "days_probed", 2)) if probe else 1
    # The list already answers a single day unless the vacancy API can add to it.
    # Prefer the official vacancy API for the queried day even when the list
    # seeded slots: the rstLst list shows only a window around the queried
    # time, so its times undercount. find_vacancy is authoritative.
    direct = probe and getattr(catalog, "availability_slots", None)
    if args.date and days == 1 and not direct:
        status, reason = classify_slot([r], args.time)
        return [
            {
                "date": args.date,
                "times": r.get("available_times") or [],
                "status": status,
                "reason": reason if probe else "not_checked",
            }
        ]
    return preview(catalog, r, query, days=days, probe=probe)


def order_candidates(args, *values, report=None):
    """Hold the admitted slate fixed. Apply only one final ranking penalty."""
    import os
    fixed = set()
    if args.genre or getattr(args, "dish", None) or getattr(args, "keyword", None):
        fixed.add("style")
    fixed.add("price_band")
    return variation(*values, mode=os.environ.get("TABETAI_VARIATION", "shipped"), fixed=fixed, report=report)


def discover(run: Run):
    return _Discovery(run).execute()


def _short_food_list(top, matches, size):
    return sum(bool(matches(r)) for r in top[:size]) < min(4, size)


class _Discovery:
    """State for one discover call. Only values used across stages survive a stage."""

    def __init__(self, run):
        self.run = run
        self._review_cutoff = time.time()
        self.args = self.run.args
        self.catalog = self.run.catalog
        self.others = self.run.others
        self.plan = plan_recommendation(self.args, self.catalog)
        assistant = getattr(self.args, "muse_once", False) or self.run.selector or self.run.chosen
        self.plan = replace(self.plan, prefers_budget=bool(self.args.budget) and not assistant)
        self.shortlist, self.meal = self.plan.shortlist, self.plan.meal
        self.page_limit, self.target_count = self.plan.page_limit, self.plan.target_count
        self.rating_floor = getattr(self.args, "min_rating", None)
        self.reviews_floor = getattr(self.args, "min_reviews", None)
        self.base_rating = DEFAULT_RATING if self.rating_floor is None else self.rating_floor
        self.base_reviews = DEFAULT_REVIEWS if self.reviews_floor is None else self.reviews_floor
        self.buffered_rating = 3.4 if self.rating_floor is None else self.rating_floor
        self.buffered_reviews = 80 if self.reviews_floor is None else self.reviews_floor
        self.ayce_mode = getattr(self.args, "ayce", None) or "any"
        self.primary_name = getattr(self.args, "provider", None) or DEFAULT
        self.market = getattr(self.args, "market", None) or "JP"
        self.discovery_query = self.plan.discovery_query(self.args, self.catalog)
        self.skipped = getattr(self.args, "skip_urls", None) or []
        self.additions = set()

    def execute(self):
        self.prepare_reader()
        self.search()
        self.widen()
        self.filter_pool()
        review_stats.attach(self.market, self.pool, before=self._review_cutoff)
        self.rank_pool()
        self.watch_seats()
        self.select_regional()
        self.plan_probes()
        self.require_availability()
        self.summarize()
        return self.result()

    def cuisine_match(self, row):
        if row.get("dish_listed"):
            return True
        if self.args.genre in ("shabu", "sukiyaki", "steak", "seafood"):
            return bool(row.get("genre_listed")) or self.args.genre in {
                _token_category(token) for token in _genre_tokens(row)
            }
        return not self.args.genre or _genre_class(row, self.args.genre)["strict_ok"]

    def sells_too(self, row):
        """An izakaya on a platform's list of the asked dish. It serves everything, so it only fills up a short list."""
        tokens = _genre_tokens(row)
        return bool(
            self.args.genre and cuisine_id(self.args.genre) != "izakaya" and row.get("genre_listed")
            and not (row.get("word_listed") or row.get("dish_listed"))
            and tokens and cuisine_id(tokens[0]) == "izakaya"
            and not any(word.casefold() in (row.get("name") or "").casefold()
                        for word in CUISINES.get(cuisine_id(self.args.genre), ()))
        )

    def qualified(self, rows, rating=None, reviews=None):
        rating = self.base_rating if rating is None else rating
        reviews = self.base_reviews if reviews is None else reviews
        return [
            row for row in rows if (row.get("rating") or 0) >= rating and (row.get("reviews") or 0) >= reviews
        ]

    def unseen(self, rows):
        return [row for row in rows if row["url"] not in self.skipped and not shut_by_name(row.get("name"))]

    def refused(self, row):
        """Built around food the user does not eat, unless they named the cuisine or dish. Such rows never fill a page."""
        return not self.args.genre and not getattr(self.args, "dish", None) and built_around(row, self.args)

    def strict_rows(self, rows):
        return self.qualified(row for row in self.unseen(rows) if self.cuisine_match(row) and not self.refused(row))

    def buffer_rows(self, rows):
        return self.qualified(
            (row for row in self.unseen(rows) if self.cuisine_match(row) and not self.refused(row)),
            self.buffered_rating, self.buffered_reviews
        )

    def near_misses(self, known):
        """Listed places just under the usual rating, best first, for when the ones above it are closed."""
        rows = [row for row in self.buffer_rows(self.pool_all)
                if row["url"] not in known and meal_compatible(row, self.requested_meal) and not built_around(row, self.args)]
        return sorted(rows, key=lambda row: (self.price_tier(row), self.list_rank(row)))

    def thresholds(self):
        return {
            "rating_threshold_used": self.threshold,
            "reviews_threshold_used": self.reviews_threshold,
            "threshold_default": {"min_rating": self.base_rating, "min_reviews": self.base_reviews},
            "threshold_relaxed": self.threshold_relaxed,
            "threshold_note": (
                f"default {self.base_rating} stars/{self.base_reviews} reviews not met; relaxed to {self.threshold} stars/{self.reviews_threshold} reviews"
                if self.threshold_relaxed
                else f"applied {self.base_rating} stars/{self.base_reviews} reviews"
            ),
        }

    def relax_to_near(self):
        """Say that near misses are among the cards."""
        self.threshold = min(self.threshold, self.buffered_rating)
        self.reviews_threshold = min(self.reviews_threshold, self.buffered_reviews)
        self.threshold_relaxed = (self.threshold, self.reviews_threshold) != (self.base_rating, self.base_reviews)
        if getattr(self, "summary", None):
            self.summary.update(self.thresholds())

    def quality_band(self, row):
        if self.qualified([row]):
            return "standard"
        if self.qualified([row], self.buffered_rating, self.buffered_reviews):
            return "near_threshold"
        return "local_alternative"

    def prepare_reader(self):
        self.combined = getattr(self.args, "muse_once", False)
        self.ranks_ten = self.combined and getattr(self.args, "next_batch", False)
        self.unread = []
        self.requested_meal = self.meal if self.args.meal or self.args.time else None
        self.speculative = {}
        self.reader = Reader(self.run, self.plan, combined=self.combined, requested_meal=self.requested_meal, details=self.speculative)
        if self.combined and dietary.needs(self.args):
            self.reader.background(dietary.load_names)
        self.lookup = getattr(self.catalog, "prefetch_detail", None)

    def start_details(self, intent, rows):
        """Well-reviewed originals lead the shortlist whatever the other lists return."""
        certain = [
            r
            for r in self.unseen(rows)
            if strong(r)
            and intent.matches(r)
            and self.price_tier(r) == 0
            and self.qualified([r], self.rating_floor or 0, self.reviews_floor or 0)
            and meal_compatible(r, self.requested_meal)
        ]
        for r in likely_rows(certain, [])[: self.args.limit + 2]:
            self.speculative[r["url"]] = self.reader.background(self.lookup, r, self.args.locale)

    def drop_details(self, kept):
        """Early reads of places that did not make the shortlist would hold up the others."""
        lost = [{"url": url} for url in self.speculative.keys() - {r["url"] for r in kept}]
        for row in lost:
            self.speculative.pop(row["url"]).cancel()
        if lost and (forget := getattr(self.catalog, "forget_details", None)):
            forget(lost, self.args.locale)

    def instead(self, error):
        """Without the main list, the other providers answer alone."""
        return bool(self.others and self.rating_floor is None and self.others.fallback(self.primary_name, error))

    def search(self):
        diet_searches = []
        if self.args.area and not self.run.chosen:
            # Few such places are rated high enough to be on the first pages.
            diet_searches = [(diet, self.reader.background(self.catalog.search, SearchQuery(
                area=self.args.area, keyword=word, genre=self.args.genre, pages=1, limit=20, locale=self.args.locale, market=self.market,
                destination=getattr(self.args, "destination", None))))
                for diet in _pref_list(self.args) if diet in DIET_SEARCHES
                for word in (DIET_SEARCHES[diet] if self.market == "JP" else (f"{diet} {search_word(self.args.genre, self.market) or 'restaurant'}",))]

        rooms = None
        self.wants_room = "private_room" in _pref_list(self.args)
        if self.wants_room and self.args.area and not self.run.chosen and getattr(self.catalog, "filters_rooms", False):
            rooms = self.reader.background(self.catalog.search, replace(self.discovery_query, private_room=True, pages=1, limit=20))

        within = None
        if self.plan.prefers_budget and self.args.area and getattr(self.catalog, "filters_prices", False):
            # The best-rated places of a dear area fill every page, so the ones within the budget are asked for too.
            within = self.reader.background(self.catalog.search, replace(
                self.discovery_query, listed_within=self.plan.budget, meal=self.plan.meal, pages=2, limit=40))

        self.pool_all, self.page_history, self.direction, self.regional_rows, self.regional = discover_with_region(
            self.catalog,
            self.discovery_query,
            self.plan,
            self.strict_rows,
            self.buffer_rows,
            self.args,
            self.ayce_mode,
            on_primary=self.start_details if self.combined and self.lookup else None,
            instead=self.instead if self.others else None,
        )
        if self.others:
            self.others.primary_result(self.primary_name, self.page_history, self.regional, self.plan.page_limit)
        known = {r["url"]: r for r in self.pool_all}
        try:
            with_room = rooms.result() if rooms else []
        except (OSError, ValueError):
            with_room = []
        try:
            affordable = within.result() if within else []
        except (OSError, ValueError):
            affordable = []
        for r in affordable:
            if r["url"] not in known:
                known[r["url"]] = r
                self.pool_all.append(r)
        for r in with_room:
            if r["url"] not in known:
                known[r["url"]] = r
                self.pool_all.append(r)
            known[r["url"]]["room_listed"] = True
        by_diet = {}
        for diet, search in diet_searches:
            found = by_diet.setdefault(diet, {})
            try:
                found.update((r["url"], r) for r in search.result() if says_diet(r, diet) and meal_compatible(r, self.requested_meal)
                             and not (self.requested_meal and sells_sweets(r)))
            except (OSError, ValueError):
                pass
        for diet, found in by_diet.items():
            rows = list(found.values())
            if diet == "vegetarian":
                # Outside the biggest cities few such places have many reviews, so those fill in after the well-known ones.
                rated = self.qualified(rows, 3.0, 20)
                rows = rated if len(rated) >= self.plan.output_count else [*rated, *(r for r in rows if r not in rated)]
            for r in rows:
                if r["url"] not in known:
                    known[r["url"]] = {**r, "available_times": []}
                    self.pool_all.append(known[r["url"]])
                known[r["url"]].update(diet_listed=diet, dish_rank=0)
        if self.skipped:
            self.pool_all, self.regional_rows = self.unseen(self.pool_all), self.unseen(self.regional_rows)
            if not self.pool_all and not self.regional_rows and not (self.others and self.others.new_places([], self.skipped)):
                error = ValueError("Every matching restaurant was already shown")
                error.payload = {
                    "error": str(error),
                    "next_step": "Nothing new matches these conditions. Judge from the chat what helps most: the web for "
                    "the same wish (references/errors.md), or another area, cuisine or budget. Do not show the earlier "
                    "places again as new.",
                }
                raise error
        if not self.args.genre and not getattr(self.args, "dish", None):
            # Other platforms leave these out as well. A cuisine the user named, or an empty list, says otherwise.
            self.pool_all = [r for r in self.pool_all if not self.refused(r)] or self.pool_all
        if self.run.selector and not self.direction:
            if not self.args.area:
                error = ValueError("A search needs an area")
                error.payload = {"error": str(error), "next_step": "Ask once which area or station, then run it again with --area. "
                                 "references/place.md tells how to find the area near the user."}
                raise error
            error = ValueError(
                "Host selection requires flexible discovery in a known area without menu constraints or backups"
            )
            error.payload = {"error": str(error), "next_step": "Run it again without --keyword: the food goes in --genre or --dish, "
                             "a wish about the place in --prefer."}
            raise error

    def widen(self):
        self.search_pages = len(self.page_history)
        # Landmark sub-areas can be sparse (Osaka Castle sukiyaki: 1 result);
        # widen to the parent area so the ranking can fill, and disclose it.
        self._landmark = getattr(self.catalog, "landmark", lambda a: None)(self.args.area) if self.args.area else None
        if (self._landmark and not any(getattr(self.args,key,False) for key in ("now", "context_selected", "strict_named_food"))
                and not self.direction and sum(self.cuisine_match(row) for row in self.pool_all) < self.plan.output_count):
            parent = "/".join(self._landmark["area_path"].split("/")[:2])
            try:
                extra = candidate_pool(
                    self.catalog,
                    SearchQuery(
                        area=parent, market=self.market, destination=getattr(self.args, "destination", None),
                        keyword=self.args.keyword,
                        genre=self.args.genre,
                        vacancy_date=self.args.date,
                        vacancy_time=self.args.time,
                        people=self.args.people,
                        pages=self.search_pages,
                        limit=20 * self.search_pages,
                        locale=self.args.locale,
                        ayce_food=self.ayce_mode == "only",
                    ),
                    self.args.limit,
                )
            except (OSError, ValueError):
                extra = []
            seen = {r.get("id") or r["url"] for r in self.pool_all}
            for row in self.unseen(extra):
                key = row.get("id") or row["url"]
                if key not in seen:
                    self.pool_all.append(row)
                    seen.add(key)
            if extra:
                self._landmark = {**self._landmark, "widened_to": parent}
        if self.ayce_mode == "only" and getattr(self.catalog, "filters_ayce", False):
            self.pool_all = [{**row, "_ayce_candidate": True} for row in self.pool_all]
        if self.ayce_mode == "only" and sum(bool(r.get("_ayce_candidate")) and self.cuisine_match(r) for r in self.pool_all) < self.target_count:
            # food-AYCE places are a minority: widen with a 食べ放題 keyword
            # search in the same area/genre so the hard filter can fill ranks
            try:
                extra = self.catalog.search(
                    SearchQuery(
                        area=self.args.area,
                        keyword="食べ放題" if self.market == "JP" else " ".join(filter(None, (
                            AYCE_SEARCH.get(self.market, "all you can eat"), search_word(self.args.genre, self.market)))),
                        genre=self.args.genre,
                        market=self.market, destination=getattr(self.args, "destination", None),
                        pages=self.search_pages,
                        limit=20 * self.search_pages,
                        locale=self.args.locale,
                    )
                )
            except (OSError, ValueError):
                extra = []
            seen = {r.get("id") or r["url"] for r in self.pool_all}
            for row in self.unseen(extra):
                key = row.get("id") or row["url"]
                if key not in seen:
                    self.pool_all.append({**row, "available_times": [], "_ayce_candidate": True})
                    seen.add(key)

    def filter_pool(self):
        # strict cuisine: sibling cuisines (yakitori/Korean/churrasco/gyutan
        # specialists/buffets for yakiniku) are excluded, not down-ranked;
        # relax only when the strict pool cannot fill top5 + backups, noted.
        self.genre_excluded = []
        if self.args.genre:
            strict = []
            for r in self.pool_all:
                (strict if self.cuisine_match(r) else self.genre_excluded).append(r)
            self.genre_relaxed = not self.direction and len(strict) < self.target_count
            self.pool_all = strict + (
                sorted(self.genre_excluded, key=lambda r: -(r.get("rating") or 0)) if self.genre_relaxed else []
            )
        else:
            self.genre_relaxed = False
        # Use the same tolerance for paging and ranking. Explicit floors never relax.
        self.ladder = [(self.base_rating, self.base_reviews), (self.buffered_rating, self.buffered_reviews)]
        for rating, reviews in ((3.3, 50), (3.0, 20), (0.0, 0)):
            self.ladder.append(
                (
                    rating if self.rating_floor is None else self.rating_floor,
                    reviews if self.reviews_floor is None else self.reviews_floor,
                )
            )
        self.ladder = list(dict.fromkeys(self.ladder))
        self.threshold, self.reviews_threshold, self.pool = self.base_rating, self.base_reviews, []
        for th, rv in self.ladder:
            self.pool = self.qualified(self.pool_all, th, rv)
            fitting = [r for r in self.pool if self.fits_budget(r)]
            self.threshold, self.reviews_threshold = th, rv
            # AYCE-only: food-AYCE places rate lower; keep relaxing until the
            # pool holds enough AYCE candidates, else the hard filter starves
            _ayce_pot = sum(
                1
                for r in self.pool
                if r.get("_ayce_candidate")
                or "吃到飽" in (r.get("name") or "")
                or "食べ放題" in (r.get("name") or "")
            )
            if (
                len(self.pool) >= min(self.target_count, len(self.pool_all))
                and len(fitting) >= min(self.args.limit, len(self.pool_all))
                and (self.ayce_mode != "only" or _ayce_pot >= self.target_count)
            ):
                break
        if not self.pool:
            self.threshold, self.reviews_threshold = self.base_rating, self.base_reviews
        self.threshold_relaxed = (self.threshold, self.reviews_threshold) != (self.base_rating, self.base_reviews)
        if self.rating_floor is None and self.reviews_floor is None:
            self.pool += [r for r in self.pool_all if r.get("diet_listed") and r not in self.pool]
        if self.others and self.primary_name != DEFAULT:
            reputation(self.pool_all, self.primary_name, self.others.scales)  # the plain score reads a rating as Tabelog's
        self.initial_context = self.ctx = _score_ctx(self.pool_all, self.meal)
        self.compared = []  # every place that competed, for as long as this choice lasts
        self.lists_at_choice = {}  # a list that came after the choice reads "ok" later on, so it is noted here

    # no-raw: penalize raw-focused places in the first sort (even high-rated sushi
    # does not enter candidates first) and widen the pool so cooked places fill in
    def list_rank(self, r, ctx=None):
        ctx = self.initial_context if ctx is None else ctx
        return -(
            _score(r, self.args, ctx=ctx, context_points=self.run.context_ranker.points(r) if self.run.context_ranker else None)
            - _raw_penalty(r, None, None, self.args)[0]
            - _avoid_penalty(r, None, None, self.args)
        )

    def food_tier(self, row):
        """0 names the asked dish, 1 may serve it, 2 is another kind of shop."""
        if not self.direct_food or self.direct_food(row):
            return 0
        return 1 if likely_shop(getattr(self.args, "keyword", None), self.market, row) else 2

    def rank_pool(self):
        self.direct_food = ranking_matcher(getattr(self.args, "keyword", None), self.args.genre, self.market)
        self.pool.sort(key=self.list_rank)
        if self.direct_food:
            # A single catalog can bypass mix(). Keep strong matches in the detail batch.
            self.pool.sort(key=self.food_tier)
        self.asked_first()
        self.spread_branches()
        if self.ayce_mode == "only":
            # enrich AYCE candidates first (final ranking still by score)
            self.pool.sort(
                key=lambda r: (
                    0
                    if (
                        r.get("_ayce_candidate")
                        or "吃到飽" in (r.get("name") or "")
                        or "食べ放題" in (r.get("name") or "")
                    )
                    else 1
                )
            )

    # Keep a separate path to high-rated venues, even outside the five cards.
    # Search results alone cannot establish that a restaurant accepts bookings.
    def matches_slot(self, row):
        return classify_slot([row], self.args.time)[0] == "available"

    def slot_rank(self, row):
        return seat_rank(row, self.matches_slot(row)) if not getattr(self.args, "now", False) else int(not self.matches_slot(row))

    def wishes_missed(self, row):
        """How many of the budget and the private room the list does not show for a place."""
        return min(1, self.price_tier(row)) + (self.wants_room and not row.get("room_listed"))

    def asked_first(self):
        """What the list already says about the budget and private rooms decides whose pages are read."""
        if self.plan.prefers_budget or self.wants_room:
            self.pool.sort(key=self.wishes_missed)

    def spread_branches(self):
        """The page of another restaurant is read before that of a second branch as good."""
        self.pool = branches_last(self.pool, lambda row: row, lambda row: (
            self.wishes_missed(row), self.quality_band(row) == "local_alternative", self.food_tier(row),
            self.slot_rank(row) if self.args.date else 0))
        count = self.plan.output_count
        chains = [brand(row.get("name")) for row in self.pool]
        missing = count - len(set(chains))
        if self.others or self.combined or missing <= 0 or len(chains) < count:
            return
        # Every good place is on the list already, so one just under the usual rating stands in for the branch.
        others = [row for row in self.near_misses({row["url"] for row in self.pool}) if brand(row.get("name")) not in chains][:missing]
        if others:
            first = [row for i, row in enumerate(self.pool) if chains[i] not in chains[:i]]
            self.pool = first + others + [row for row in self.pool if row not in first]
            self.relax_to_near()

    def watch_seats(self):
        self.watch_pool = []
        if self.args.date:
            self.watch_pool = sorted(
                (row for row in self.pool_all if self.cuisine_match(row) and not self.matches_slot(row) and _quality_tags(row)),
                key=lambda row: (row.get("rating") or 0, row.get("reviews") or 0),
                reverse=True,
            )
            # Preserve one standout that would otherwise disappear behind slot matches.
            standout = next(
                (
                    row
                    for row in self.watch_pool
                    if "excellent" in _quality_tags(row) and row in self.pool and self.fits_budget(row)
                ),
                None,
            )
            self.pool.sort(key=self.slot_rank)
            self.asked_first()
            self.spread_branches()
            if (
                standout
                and self.args.limit > 1
                and not self.plan.menu_required
                and standout not in self.pool[: self.args.limit]
                and standout["rating"] > max((r.get("rating") or 0 for r in self.pool[: self.args.limit]), default=0)
            ):
                self.pool.remove(standout)
                self.pool.insert(self.args.limit - 1, standout)
        # A local fallback should never displace a qualifying restaurant.
        if self.threshold_relaxed:
            self.pool.sort(key=lambda row: self.quality_band(row) == "local_alternative")
            self.asked_first()

    def price_tier(self, row, course=None):
        """0 within the named budget. A cake shop or a bar is no cheap meal: it follows places up to double."""
        tier = self.plan.price_tier(row, course)
        return max(2, tier) if self.plan.prefers_budget and (self.only_sweets(row) or self.only_drinks(row)) else tier

    def only_drinks(self, row):
        """A bar, when the user named no food."""
        labels = _genre_tokens(row)
        return bool(labels) and cuisine_id(labels[0]) in ("bar", "wine_bar", "beer_bar") and not (
            self.args.genre or getattr(self.args, "dish", None) or getattr(self.args, "keyword", None))

    def fits_budget(self, row):
        return self.price_tier(row) == 0

    def only_sweets(self, row):
        """A bakery or cake shop, and in the evening a cafe, when the user named no food and it is time for a meal."""
        asked, time = self.args, getattr(self.args, "time", None)
        if asked.genre or getattr(asked, "dish", None) or getattr(asked, "keyword", None):
            return False
        if time and not getattr(asked, "meal", None) and not ("11:00" <= time < "14:00" or time >= "17:00"):
            return False
        labels = _genre_tokens(row)
        dinner = getattr(asked, "meal", None) == "dinner" or not getattr(asked, "meal", None) and (time or "") >= "17:00"
        return bool(labels) and (sweet_shop(labels[0]) or dinner and cuisine_id(labels[0]) in ("cafe", "kissaten", "coffee"))

    def _unclear(self, r):
        """1 for a near kind, such as an Indian restaurant for curry, and more for any other. A free table does not make up for it."""
        return max(1, self.direction.nearness(r)) if self.direction else 1

    def tier(self, r):
        # A cuisine without label rules matches every row, so an alternative of another cuisine is told by
        # its mark. The host flow has settled each label by then.
        other = not self.cuisine_match(r) or self.sells_too(r) or bool(r.get("regional_dish")) or (self.combined and r.get("category_unclear", False))
        # Someone who goes now is better off with a cafe bar that has a seat than with a bar that may be full.
        seated_now = getattr(self.args, "now", False) and self.matches_slot(r)
        if self.direction and (other or self.direction.on_the_side(r) and not seated_now):
            other = max(1, self.direction.nearness(r))
        other = int(other) + (4 if self.only_sweets(r) else 0)  # after every meal place, whichever platform lists it
        # Only these are likely to pass the all-you-can-eat check, so they are read first.
        buffet = self.ayce_mode == "only" and not (r.get("_ayce_candidate") or _is_ayce(r.get("name")))
        budget = self.price_tier(r)
        # Another cuisine within the budget does not replace the asked one a little over it.
        return max(1, budget), buffet, r.get("dish_rank", NO_DISH), int(other), budget, self.wants_room and not r.get("room_listed"), self.slot_rank(r) if self.args.date else 0, self.food_tier(r)

    def mix(self, rows):
        if not self.others or self.run.chosen:
            return rows

        def gathered():
            """Everything that competes with the lists that have arrived."""
            extra = [
                r
                for r in self.others.new_places(self.pool_all + self.regional_rows, self.skipped)
                if (self.rating_floor is None or meets(r.get("provider"), r.get("source_rating"), self.rating_floor))
                and (self.reviews_floor is None or (r.get("source_reviews") or 0) >= self.reviews_floor)
                and not built_around(r, self.args)
                and meal_compatible(r, self.requested_meal)
                and (self.combined or not self.args.genre or self.cuisine_match(r))
            ]
            serving = [r for r in extra if listed_as(r, getattr(self.args, "dish", None) or ())]
            for r in serving:
                r["dish_rank"] = 0 if self.direction and self.direction.matches({**r, "dish_listed": False}) else 1
                r["dish_listed"] = True
            # A site files many izakaya under a dish. A few lead, after places of the asked cuisine.
            for r in sorted(serving, key=lambda r: r["dish_rank"])[DISH_FIRST:]:
                r["dish_rank"] = NO_DISH
            if self.combined:
                # The same label settles the cuisine on every platform.
                for r in extra:
                    r["category_unclear"] = self._unclear(r) if not (self.direction and self.direction.matches(r)) else False
            places = [dict(r) for r in rows] + extra
            reputation(places, self.primary_name, self.others.scales)
            return places, extra

        def start_certain(missing):
            """Read the pages of places that stay chosen even if every list still to come is a strong one."""
            places, extra = gathered()
            if not extra:
                return
            best = max(-self.list_rank(r) for r in extra)
            rivals = [
                {"rival": True, "url": f"{name}/{n}", "reputation": {"source": name}}
                for name in missing
                for n in range(self.args.limit)
            ]
            order = diversify(
                places + rivals,
                lambda r: r,
                lambda r: best if r.get("rival") else -self.list_rank(r),
                lambda r: (1, False, 0, 0, 0, False, False, False) if r.get("rival") else self.tier(r),
                self.args.limit,
            )
            for r in order[: self.args.limit]:
                if not r.get("rival"):
                    self.reader.start(r)

        # The host flow starts its own reads, and other orders are not settled by this score alone.
        guess = not self.combined and not self.run.selector and self.plan.shortlist and self.ayce_mode == "any"
        # Going now, a list carrying opening hours is worth a longer wait:
        # without it every place on it is unconfirmed and left out.
        self.others.arrived(4.5 if getattr(self.args, "now", False) else SHORT_LIST_S,
                       meanwhile=start_certain if guess else None)
        self.others.dish_arrived(DISH_LIST_S)
        self.others.freeze()
        self.lists_at_choice.update(self.others.report())
        places, extra = gathered()
        # Count after shared lists and directory supplements pass the normal filters.
        term = getattr(self.args, "keyword", None) or self.args.genre
        if (self.direct_food and term and BUNDLED.route_query(term, self.market) == "sushi"
                and not self.available_only):
            size = min(5, self.args.limit)
            top = diversify(places, lambda r: r, lambda r: -self.list_rank(r), self.tier, size)
            if _short_food_list(top, self.direct_food, size) and self.others.expand_food():
                places, extra = gathered()
        review_stats.attach(self.market, extra, before=self._review_cutoff)
        self.additions.update(r["url"] for r in extra)
        if not extra:
            return rows
        self.compared[:] = places
        # Spares come from the rest, so that is ranked too. The host flow reads its rest in list order.
        ranked = self.args.limit + 2 if self.combined else len(places)
        order = diversify(places, lambda r: r, lambda r: -self.list_rank(r), self.tier, max(self.plan.candidate_count, ranked))
        if guess:
            self.reader.keep_only({r["url"] for r in order[: self.plan.candidate_count]})
        return order

    def learn(self, read):
        """Let a rating or position that only the page shows count.

        Ratings are measured against the places first compared. Every platform's page has a position."""
        found = False
        for row, info in read:
            if self.compared and self.others.near:
                row["from_place_m"] = distance_m(self.others.near, info.get("geo") or row.get("geo"))
            if row.get("unrated") and not row.get("source_rating") and info.get("rating") and info.get("reviews"):
                row.update(source_rating=info["rating"], source_reviews=info["reviews"])
                found = True
            elif not row.get("unrated") and row.get("reviews") is None and isinstance(info.get("reviews"), int) and info["reviews"] > 0:
                row["reviews"] = info["reviews"]
                found = True
        if found and self.compared:
            reputation(self.compared, self.primary_name, self.others.scales)

    def select_regional(self):
        self.selection_time = 0.0
        if self.direction:

            def accepted(row):
                return self.quality_band(row) != "local_alternative" or bool(row.get("diet_listed"))

            if self.run.selector:

                def accepted(row):
                    return bool(
                        row.get("rating")
                        and row.get("reviews")
                        and self.qualified([row], self.rating_floor or 0, self.reviews_floor or 0)
                    )

            options = local_candidates(
                self.direction, self.regional_rows, self.pool_all, accepted, self.requested_meal, host=bool(self.run.selector)
            )
            if self.run.selector:
                primary = [
                    r
                    for r in self.pool_all
                    if self.direction.matches(r) and accepted(r) and meal_compatible(r, self.requested_meal)
                ]
                if self.combined:
                    if self.ranks_ten:
                        # Only a place built around refused food goes without asking the host.
                        self.regional["removed"] = [r["name"] for r in primary + options if built_around(r, self.args)]
                        primary, options = (
                            [r for r in rows if not built_around(r, self.args)] for rows in (primary, options)
                        )
                    self.pool = sorted(likely_rows(primary, options), key=lambda r: (self.price_tier(r), r.get("dish_rank", NO_DISH)))
                    if self.ranks_ten and self.rating_floor is None:
                        rated = [r for r in self.pool if (r.get("rating") or 0) >= 3.0 or r.get("diet_listed")]
                        self.pool = rated if len(rated) >= self.args.limit else self.pool
                    if self.ranks_ten:
                        # Labels alone cannot settle what a place serves. The host decides.
                        listed = {r["url"] for r in primary + options}
                        unclear = {
                            r["url"]: r
                            for r in self.pool_all + self.genre_excluded + self.regional_rows
                            if r["url"] not in listed
                            and not built_around(r, self.args)
                            and accepted(r)
                            and meal_compatible(r, self.requested_meal)
                            and (self.rating_floor is not None or (r.get("rating") or 0) >= 3.0 or r.get("diet_listed"))
                        }
                        self.pool += [
                            {**r, "category_unclear": self._unclear(r)}
                            for r in sorted(
                                unclear.values(), key=lambda r: (self.price_tier(r), self.direction.nearness(r), self.list_rank(r))
                            )
                        ]
                        self.regional["unclear"] = len(unclear)
                    mixed = self.mix(self.pool)
                    if mixed is self.pool and self.args.date:
                        self.pool.sort(key=lambda row: (group(row), self.slot_rank(row)))
                    self.pool = mixed
                    if not getattr(self.args, "all_candidates", False):
                        self.unread, self.pool = self.pool[self.args.limit + 2 :] if self.ranks_ten else [], self.pool[: self.args.limit + 2]
                        self.drop_details(self.pool)
                    self.regional["eligible_total"] = len(primary) + len(options)
                else:
                    start = time.monotonic()
                    self.pool, self.regional["selection"], self.speculative, started = select_with_prefetch(
                        primary,
                        options,
                        self.args.limit,
                        self.direction,
                        self.run.selector,
                        lambda row: self.lookup(row, self.args.locale),
                        getattr(self.args, "prefetch_limit", 4) if self.lookup else 0,
                    )
                    self.reader.details = self.speculative
                    self.regional["prefetch"] = {"started": started, "matched": len(self.speculative)}
                    self.selection_time = time.monotonic() - start
            else:
                primary = sorted((r for r in self.pool if meal_compatible(r, self.requested_meal)), key=self.price_tier)
                self.pool = compose(primary, options, self.args.limit, accepted)
            self.regional.update(eligible=len(options), primary_candidates=len(primary))
            if any(r.get("regional_dish") for r in self.pool) and not any(r.get("reputation") for r in self.pool):
                self.ctx = _score_ctx(self.pool_all + options, self.meal)
        if self.run.chosen:  # the host has decided already, also in a search without a cuisine
            self.pool = list(self.run.chosen)

    def plan_probes(self):
        self.available_only = bool(getattr(self.args, "available_only", False))
        if not self.run.selector and not self.available_only:
            self.pool = self.mix(self.pool)
        if not self.run.selector and not self.run.chosen:
            self.pool.sort(key=lambda r: not r.get("diet_listed"))
        self.probes = []
        if self.args.date and self.others and not self.run.selector and not self.run.chosen and not self.available_only:
            # Their lists carry no seats, so an unchecked time would always lose to a listed one.
            self.probes = [
                row
                for row in self.pool[self.plan.candidate_count :]
                if row.get("unrated")
                and self.others.lists_times(row["provider"])
                and self.price_tier(row) == 0
                and self.cuisine_match(row)
            ][:SLOT_PROBES]
        # Tiny vacancy reads overlap the detail pages. They confirm slots that the
        # filtered lists missed, and never turn an empty answer into "sold out".
        self.slot_reads = {}
        self.filtered_no_vacancy = 0

    def read_slots(self, rows):
        if self.args.date and getattr(self.catalog, "availability_slots", None):
            pending = [row for row in rows if row.get("id") and row["url"] not in self.slot_reads]
            batch = getattr(self.catalog, "batch_availability_status", None)

            def overview():
                try:
                    return batch([row["id"] for row in pending], self.args.locale) or {}
                except (OSError, ValueError) as error:
                    if getattr(error, "code", None) in (401, 403, 429):
                        raise  # reaches whoever reads the seats, and stops the run
                    return {}

            # Queued before the reads that wait for it, so they cannot take every worker first.
            # Batch IDs belong only to the primary catalog.
            days = self.reader.background(overview) if (callable(batch) and len(pending) >= 2
                    and all((r.get("provider") or self.primary_name) == self.primary_name for r in pending)) else None

            def seats(row):
                if known := days and days.result().get(str(row["id"])):
                    row["_day_statuses"] = known
                    row["day_states"] = self.catalog.day_states(known) if hasattr(self.catalog, "day_states") else {}
                return self.run.availability(row, self.args, self.catalog)

            for row in pending:
                self.slot_reads[row["url"]] = self.reader.background(seats, row)

    def confirmed_days(self, row, wait=None):
        """Return the vacancy reads, at most `wait` seconds from now, and record the target-day slots."""
        future = self.slot_reads.get(row["url"])
        try:
            days = future.result(wait) if future else None
        except NotReady:
            return None
        if days and days[0]["times"] and days[0].get("date", self.args.date) == self.args.date:
            row["available_times"] = days[0]["times"]
        return days

    def require_availability(self):
        if self.available_only:
            if self.run.selector or not (self.args.date and self.args.time):
                raise ValueError("--available-only needs --date and --time, and cannot use host selection")
            # Relax the rating floor only as far as confirmed seats require.
            checked, self.pool = [], []
            extra_seats = []
            if self.others:
                extra_seats = [r for r in self.mix([]) if self.others.lists_times(r["provider"]) and r.get("id")]
                for row in extra_seats:
                    row["available_times"] = []  # require a fresh check, never a directory hint
            for self.threshold, self.reviews_threshold in self.ladder:
                level = sorted(
                    (r for r in self.qualified(self.pool_all, self.threshold, self.reviews_threshold) if r not in checked),
                    key=lambda r: (self.price_tier(r), self.list_rank(r)),
                )[: 30 - len(checked)]
                if extra_seats and not checked:
                    # Reserve probes for independent listings without relaxing the exact slot.
                    self.probes = extra_seats[:min(10, self.plan.target_count)]
                    level = level[:30 - len(self.probes)] + self.probes
                self.read_slots(level)
                for row in level:
                    self.confirmed_days(row)
                checked += level
                self.pool += [row for row in level if self.matches_slot(row)]
                if len(self.pool) >= self.plan.target_count or len(checked) >= 30:
                    break
            self.threshold_relaxed = (self.threshold, self.reviews_threshold) != (self.base_rating, self.base_reviews)
            self.filtered_no_vacancy = len(checked) - len(self.pool)
            if extra_seats:
                reputation(self.pool, self.primary_name, self.others.scales)
                self.pool = diversify(self.pool, lambda r: r, lambda r: -self.list_rank(r), self.tier, self.plan.target_count)
            self.pool = self.pool[: self.plan.target_count]
        elif not self.combined:
            self.read_slots(self.pool[: self.plan.candidate_count] + self.probes)

    def summarize(self):
        self.discovery_elapsed = round(time.monotonic() - self.run.started - self.selection_time, 3)

        prefs = _pref_list(self.args)
        self.summary = {
            "stage": "full",
            "query": {
                "lang": _lang(self.args),
                "area": self.args.area,
                "destination": getattr(self.args, "destination", None),
                "genre": self.args.genre,
                **({"dish": self.args.dish[0]} if getattr(self.args, "dish", None) else {}),
                "date": self.args.date,
                "time": self.args.time,
                "people": self.args.people,
                "budget": self.args.budget,
                "prefer_view": bool(getattr(self.args, "prefer_view", False)),
                "preferences": prefs,
                **({"preferences_not_understood": unknown} if (unknown := unknown_preferences(self.args)) else {}),
                "allergies": _allergy_list(self.args),
                "no_raw": _no_raw(self.args),
                "avoid_foods": _avoid_list(self.args),
                "ayce": self.ayce_mode,
                "area_fallback": bool(
                    self.args.area and not getattr(self.catalog, "area_known", lambda a: True)(self.args.area)
                ),
                "landmark": self._landmark,
                **({"skipped": self.skipped} if self.skipped else {}),
                **({"shown_places": self.args.shown_places} if getattr(self.args, "shown_places", None) else {}),
                "assumed": [
                    k
                    for k, v in (
                        ("people", getattr(self.args, "people_assumed", False)),
                        ("time", getattr(self.args, "time_assumed", False)),
                    )
                    if v
                ],
            },
            "genre_filter": {
                "strict": not self.genre_relaxed,
                "relaxed": self.genre_relaxed,
                "excluded": [
                    {
                        "name": r["name"],
                        "primary_genre": _genre_class(r, self.args.genre)["primary"],
                        "sibling": _genre_class(r, self.args.genre)["sibling"],
                    }
                    for r in self.genre_excluded
                ],
                "note": (
                    "strict cuisine pool could not fill ranks; sibling cuisines mixed in and must be disclosed"
                    if self.genre_relaxed
                    else "sibling cuisines excluded from ranking"
                ),
            },
            "ayce_filter": {
                "mode": self.ayce_mode,
                "note": {
                    "only": "hard filter: only food all-you-can-eat (食べ放題) places; drink-only does not count",
                    "exclude": "hard filter: food all-you-can-eat places excluded; drink-only may remain and is labeled",
                    "any": "mixed display; AYCE places labeled in summary pills (eat/drink/both)",
                }[self.ayce_mode],
            },
            "more_restaurants": [],
            **self.thresholds(),
            "score_ctx": {
                "mean_rating": round(self.ctx["mean_rating"], 3),
                "price_median": self.ctx["price_median"],
                "bayes_m": 100,
                "view_bonus": VIEW_BONUS if getattr(self.args, "prefer_view", False) else 0,
                "preference_bonus_cap": PREF_BONUS_CAP,
            },
            "restaurants": [],
        }
        self.summary["available_only"] = self.available_only
        self.summary["filtered_no_vacancy"] = self.filtered_no_vacancy
        self.summary["discovery"] = {
            "area": self.args.area,
            "genre": self.args.genre,
            "keyword": self.args.keyword,
            "search_pages_per_pass": self.search_pages,
            "pool_size": len(self.pool_all),
            "search_page_limit": self.page_limit,
            "page_history": self.page_history,
            "selection": "host"
            if self.run.selector
            else "list_rank_then_full_finalists"
            if self.shortlist
            else "enriched_candidate_rank",
        }
        if self.others and not self.run.chosen and not self.lists_at_choice:
            self.others.freeze()
            self.lists_at_choice.update(self.others.report())
        if self.others and not self.run.chosen:
            self.summary["discovery"]["additional_listings"] = len(self.additions)
            self.summary["discovery"]["coverage"] = self.others.freeze()
        if self.lists_at_choice:
            self.summary["discovery"]["lists_at_choice"] = self.lists_at_choice
        if callable(getattr(self.catalog, "discovery_filters", None)):
            self.summary["discovery"]["upstream_filters"] = self.catalog.discovery_filters(self.discovery_query)

    def result(self):
        return Candidates(
            plan=self.plan,
            pool=self.pool,
            pool_all=self.pool_all,
            unread=self.unread,
            probes=self.probes,
            regional_rows=self.regional_rows,
            regional=self.regional,
            direction=self.direction,
            ctx=self.ctx,
            reader=self.reader,
            learn=self.learn,
            watch_pool=self.watch_pool,
            combined=self.combined,
            ranks_ten=self.ranks_ten,
            requested_meal=self.requested_meal,
            ayce_mode=self.ayce_mode,
            primary_name=self.primary_name,
            cuisine_match=self.cuisine_match,
            price_tier=self.price_tier,
            sells_too=self.sells_too,
            quality_band=self.quality_band,
            matches_slot=self.matches_slot,
            slot_rank=self.slot_rank,
            tier=self.tier,
            near_misses=self.near_misses,
            relax_to_near=self.relax_to_near,
            read_slots=self.read_slots,
            confirmed_days=self.confirmed_days,
            selection_time=self.selection_time,
            discovery_elapsed=self.discovery_elapsed,
            summary=self.summary,
        )
