"""Discover and qualify candidates, scheduling speculative reads only for promising rows."""

import time
from concurrent.futures import TimeoutError as NotReady
from dataclasses import dataclass
from typing import Callable

from tabetai.domain.platforms import DEFAULT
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
from tabetai.domain.discovery_rank import FEW, diversify, reputation, variation
from tabetai.domain.market_food import listing_matcher, search_word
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
    PREF_BONUS_CAP,
    _allergy_list,
    _avoid_list,
    _avoid_penalty,
    _no_raw,
    _pref_list,
    _quality_tags,
    _raw_penalty,
    DIET_SEARCHES,
    says_diet,
    sells_sweets,
)
from tabetai.domain.venue import distance_m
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
    quality_band: Callable
    matches_slot: Callable
    slot_rank: Callable
    tier: Callable
    read_slots: Callable
    confirmed_days: Callable
    selection_time: float
    discovery_elapsed: float
    summary: dict


def group(row):
    """What a confirmed seat never outweighs in the list for the host: cuisine, budget and the asked dish."""
    return (bool(row.get("category_unclear")), bool(row.get("over_budget")), row.get("dish_rank", NO_DISH),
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
    days = (getattr(args, "availability_days", None) or 2) if probe else 1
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
    if args.budget:
        fixed.add("price_band")
    return variation(*values, mode=os.environ.get("TABETAI_VARIATION", "shipped"), fixed=fixed, report=report)


def discover(run: Run):
    args = run.args
    catalog = run.catalog
    selector = run.selector
    chosen = run.chosen
    others = run.others
    background = run.background
    _t0 = run.started
    availability = run.availability
    plan = plan_recommendation(args, catalog)
    shortlist, meal = plan.shortlist, plan.meal
    page_limit, target_count = plan.page_limit, plan.target_count
    rating_floor = getattr(args, "min_rating", None)
    reviews_floor = getattr(args, "min_reviews", None)
    base_rating = DEFAULT_RATING if rating_floor is None else rating_floor
    base_reviews = DEFAULT_REVIEWS if reviews_floor is None else reviews_floor
    buffered_rating = 3.4 if rating_floor is None else rating_floor
    buffered_reviews = 80 if reviews_floor is None else reviews_floor
    ayce_mode = getattr(args, "ayce", None) or "any"
    primary_name = getattr(args, "provider", None) or DEFAULT
    market = getattr(args, "market", None) or "JP"
    discovery_query = plan.discovery_query(args, catalog)

    def cuisine_match(row):
        if row.get("dish_listed"):
            return True
        if args.genre in ("shabu", "sukiyaki", "steak", "seafood"):
            return bool(row.get("genre_listed")) or args.genre in {
                _token_category(token) for token in _genre_tokens(row)
            }
        return not args.genre or _genre_class(row, args.genre)["strict_ok"]

    def qualified(rows, rating=base_rating, reviews=base_reviews):
        return [
            row for row in rows if (row.get("rating") or 0) >= rating and (row.get("reviews") or 0) >= reviews
        ]

    skipped = getattr(args, "skip_urls", None) or []

    def unseen(rows):
        return [row for row in rows if row["url"] not in skipped]

    def strict_rows(rows):
        return qualified(row for row in unseen(rows) if cuisine_match(row))

    def buffer_rows(rows):
        return qualified(
            (row for row in unseen(rows) if cuisine_match(row)), buffered_rating, buffered_reviews
        )

    def quality_band(row):
        if qualified([row]):
            return "standard"
        if qualified([row], buffered_rating, buffered_reviews):
            return "near_threshold"
        return "local_alternative"

    combined = getattr(args, "muse_once", False)
    ranks_ten = combined and getattr(args, "next_batch", False)
    if combined and dietary.needs(args):
        background.submit(dietary.load_names)
    unread = []
    requested_meal = meal if args.meal or args.time else None
    speculative = {}
    reader = Reader(run, plan, combined=combined, requested_meal=requested_meal, details=speculative)
    lookup = getattr(catalog, "prefetch_detail", None)

    def start_details(intent, rows):
        """Well-reviewed originals lead the shortlist whatever the other lists return."""
        certain = [
            r
            for r in unseen(rows)
            if strong(r)
            and intent.matches(r)
            and plan.budget_rank(r) == 0
            and qualified([r], rating_floor or 0, reviews_floor or 0)
            and meal_compatible(r, requested_meal)
        ]
        for r in likely_rows(certain, [])[: args.limit + 2]:
            speculative[r["url"]] = background.submit(lookup, r, args.locale)

    def drop_details(kept):
        """Early reads of places that did not make the shortlist would hold up the others."""
        lost = [{"url": url} for url in speculative.keys() - {r["url"] for r in kept}]
        for row in lost:
            speculative.pop(row["url"]).cancel()
        if lost and (forget := getattr(catalog, "forget_details", None)):
            forget(lost, args.locale)

    def instead(error):
        """Without the main list, the other providers answer alone."""
        return bool(others and rating_floor is None and others.fallback(primary_name, error))

    diet_searches = []
    if args.area and not chosen:
        # Few such places are rated high enough to be on the first pages.
        diet_searches = [(diet, background.submit(catalog.search, SearchQuery(
            area=args.area, keyword=word, genre=args.genre, pages=1, limit=20, locale=args.locale, market=market,
            destination=getattr(args, "destination", None))))
            for diet in _pref_list(args) if diet in DIET_SEARCHES
            for word in (DIET_SEARCHES[diet] if market == "JP" else (f"{diet} {search_word(args.genre, market) or 'restaurant'}",))]

    pool_all, page_history, direction, regional_rows, regional = discover_with_region(
        catalog,
        discovery_query,
        plan,
        strict_rows,
        buffer_rows,
        args,
        ayce_mode,
        on_primary=start_details if combined and lookup else None,
        instead=instead if others else None,
    )
    if others:
        others.primary_result(primary_name, page_history, regional, plan.page_limit)
    known = {r["url"]: r for r in pool_all}
    for diet, search in diet_searches:
        try:
            found = [r for r in search.result() if says_diet(r, diet) and meal_compatible(r, requested_meal)
                     and not (requested_meal and sells_sweets(r))]
        except (OSError, ValueError):
            found = []
        # Most halal places have no rating yet. Many vegetarian ones do.
        for r in found if diet == "halal" else qualified(found, 3.0, 20):
            if r["url"] not in known:
                known[r["url"]] = {**r, "available_times": []}
                pool_all.append(known[r["url"]])
            known[r["url"]].update(diet_listed=diet, dish_rank=0)
    if skipped:
        pool_all, regional_rows = unseen(pool_all), unseen(regional_rows)
        if not pool_all and not regional_rows and not (others and others.new_places([], skipped)):
            error = ValueError("Every matching restaurant was already shown")
            error.payload = {
                "error": str(error),
                "next_step": "Nothing new matches these conditions. Judge from the chat what helps most: the web for "
                "the same wish (references/errors.md), or another area, cuisine or budget. Do not show the earlier "
                "places again as new.",
            }
            raise error
    if not args.genre and not getattr(args, "dish", None):
        # Other platforms leave these out as well. A cuisine the user named, or an empty list, says otherwise.
        pool_all = [r for r in pool_all if not built_around(r, args)] or pool_all
    if selector and not direction:
        raise ValueError(
            "Host selection requires flexible discovery in a known area without menu constraints or backups"
        )
    search_pages = len(page_history)
    # Landmark sub-areas can be sparse (Osaka Castle sukiyaki: 1 result);
    # widen to the parent area so the ranking can fill, and disclose it.
    _landmark = getattr(catalog, "landmark", lambda a: None)(args.area) if args.area else None
    if _landmark and not direction and sum(cuisine_match(row) for row in pool_all) < plan.output_count:
        parent = "/".join(_landmark["area_path"].split("/")[:2])
        try:
            extra = candidate_pool(
                catalog,
                SearchQuery(
                    area=parent, market=market, destination=getattr(args, "destination", None),
                    keyword=args.keyword,
                    genre=args.genre,
                    vacancy_date=args.date,
                    vacancy_time=args.time,
                    people=args.people,
                    pages=search_pages,
                    limit=20 * search_pages,
                    locale=args.locale,
                    ayce_food=ayce_mode == "only",
                ),
                args.limit,
            )
        except (OSError, ValueError):
            extra = []
        seen = {r.get("id") or r["url"] for r in pool_all}
        for row in unseen(extra):
            key = row.get("id") or row["url"]
            if key not in seen:
                pool_all.append(row)
                seen.add(key)
        if extra:
            _landmark = {**_landmark, "widened_to": parent}
    if ayce_mode == "only" and getattr(catalog, "filters_ayce", False):
        pool_all = [{**row, "_ayce_candidate": True} for row in pool_all]
    if ayce_mode == "only" and sum(bool(r.get("_ayce_candidate")) and cuisine_match(r) for r in pool_all) < target_count:
        # food-AYCE places are a minority: widen with a 食べ放題 keyword
        # search in the same area/genre so the hard filter can fill ranks
        try:
            extra = catalog.search(
                SearchQuery(
                    area=args.area,
                    keyword="食べ放題" if market == "JP" else f"all you can eat {search_word(args.genre, market) or ''}".strip(),
                    genre=args.genre,
                    market=market, destination=getattr(args, "destination", None),
                    pages=search_pages,
                    limit=20 * search_pages,
                    locale=args.locale,
                )
            )
        except (OSError, ValueError):
            extra = []
        seen = {r.get("id") or r["url"] for r in pool_all}
        for row in unseen(extra):
            key = row.get("id") or row["url"]
            if key not in seen:
                pool_all.append({**row, "available_times": [], "_ayce_candidate": True})
                seen.add(key)
    # strict cuisine: sibling cuisines (yakitori/Korean/churrasco/gyutan
    # specialists/buffets for yakiniku) are excluded, not down-ranked;
    # relax only when the strict pool cannot fill top5 + backups, noted.
    genre_excluded = []
    if args.genre:
        strict = []
        for r in pool_all:
            (strict if cuisine_match(r) else genre_excluded).append(r)
        genre_relaxed = not direction and len(strict) < target_count
        pool_all = strict + (
            sorted(genre_excluded, key=lambda r: -(r.get("rating") or 0)) if genre_relaxed else []
        )
    else:
        genre_relaxed = False
    # Use the same tolerance for paging and ranking. Explicit floors never relax.
    ladder = [(base_rating, base_reviews), (buffered_rating, buffered_reviews)]
    for rating, reviews in ((3.3, 50), (3.0, 20), (0.0, 0)):
        ladder.append(
            (
                rating if rating_floor is None else rating_floor,
                reviews if reviews_floor is None else reviews_floor,
            )
        )
    ladder = list(dict.fromkeys(ladder))
    threshold, reviews_threshold, pool = base_rating, base_reviews, []
    for th, rv in ladder:
        pool = qualified(pool_all, th, rv)
        near = [r for r in pool if plan.near_budget(r)]
        threshold, reviews_threshold = th, rv
        # AYCE-only: food-AYCE places rate lower; keep relaxing until the
        # pool holds enough AYCE candidates, else the hard filter starves
        _ayce_pot = sum(
            1
            for r in pool
            if r.get("_ayce_candidate")
            or "吃到飽" in (r.get("name") or "")
            or "食べ放題" in (r.get("name") or "")
        )
        if (
            len(pool) >= min(target_count, len(pool_all))
            and len(near) >= min(args.limit, len(pool_all))
            and (ayce_mode != "only" or _ayce_pot >= target_count)
        ):
            break
    if not pool:
        threshold, reviews_threshold = base_rating, base_reviews
    threshold_relaxed = (threshold, reviews_threshold) != (base_rating, base_reviews)
    if rating_floor is None and reviews_floor is None:
        pool += [r for r in pool_all if r.get("diet_listed") and r not in pool]
    if others and primary_name != DEFAULT:
        reputation(pool_all, primary_name, others.scales)  # the plain score reads a rating as Tabelog's
    ctx = _score_ctx(pool_all, meal)
    compared = []  # every place that competed, for as long as this choice lasts
    lists_at_choice = {}  # a list that came after the choice reads "ok" later on, so it is noted here

    # no-raw: penalize raw-focused places in the first sort (even high-rated sushi
    # does not enter candidates first) and widen the pool so cooked places fill in
    def list_rank(r, ctx=ctx):
        return -(
            _score(r, args, ctx=ctx)
            - _raw_penalty(r, None, None, args)[0]
            - _avoid_penalty(r, None, None, args)
        )

    direct_food = listing_matcher(getattr(args, "keyword", None) or args.genre, market)
    pool.sort(key=list_rank)
    if direct_food:
        # A single catalog can bypass mix(). Keep strong matches in the detail batch.
        pool.sort(key=lambda row: not direct_food(row))
    if ayce_mode == "only":
        # enrich AYCE candidates first (final ranking still by score)
        pool.sort(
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
    def matches_slot(row):
        return classify_slot([row], args.time)[0] == "available"

    def slot_rank(row):
        return seat_rank(row, matches_slot(row)) if not getattr(args, "now", False) else int(not matches_slot(row))

    watch_pool = []
    if args.date:
        watch_pool = sorted(
            (row for row in pool_all if cuisine_match(row) and not matches_slot(row) and _quality_tags(row)),
            key=lambda row: (row.get("rating") or 0, row.get("reviews") or 0),
            reverse=True,
        )
        # Preserve one standout that would otherwise disappear behind slot matches.
        standout = next(
            (
                row
                for row in watch_pool
                if "excellent" in _quality_tags(row) and row in pool and plan.near_budget(row)
            ),
            None,
        )
        pool.sort(key=slot_rank)
        if (
            standout
            and args.limit > 1
            and not plan.menu_required
            and standout not in pool[: args.limit]
            and standout["rating"] > max((r.get("rating") or 0 for r in pool[: args.limit]), default=0)
        ):
            pool.remove(standout)
            pool.insert(args.limit - 1, standout)
    # A local fallback should never displace a qualifying restaurant.
    if threshold_relaxed:
        pool.sort(key=lambda row: quality_band(row) == "local_alternative")

    def tier(r):
        # A cuisine without label rules matches every row, so an alternative of another cuisine is told by
        # its mark. The host flow has settled each label by then.
        other = not cuisine_match(r) or bool(r.get("regional_dish")) or (combined and r.get("category_unclear", False))
        # Someone who goes now is better off with a cafe bar that has a seat than with a bar that may be full.
        seated_now = getattr(args, "now", False) and matches_slot(r)
        if direction and (other or direction.on_the_side(r) and not seated_now):
            other = max(1, direction.nearness(r))
        budget = plan.budget_rank(r)
        # Another cuisine within the budget does not replace the asked one a little over it.
        return max(1, budget), r.get("dish_rank", NO_DISH), int(other), budget, slot_rank(r) if args.date else 0, bool(direct_food and not direct_food(r))

    additions = set()

    def mix(rows):
        if not others or chosen:
            return rows

        def gathered():
            """Everything that competes with the lists that have arrived, and the prices to compare."""
            extra = [
                r
                for r in others.new_places(pool_all + regional_rows, skipped)
                if (rating_floor is None or (r.get("source_rating") or 0) >= rating_floor)
                and (reviews_floor is None or (r.get("source_reviews") or 0) >= reviews_floor)
                and not built_around(r, args)
                and meal_compatible(r, requested_meal)
                and (combined or not args.genre or cuisine_match(r))
            ]
            serving = [r for r in extra if listed_as(r, getattr(args, "dish", None) or ())]
            for r in serving:
                r["dish_rank"] = 0 if direction and direction.matches({**r, "dish_listed": False}) else 1
                r["dish_listed"] = True
            # A site files many izakaya under a dish. A few lead, after places of the asked cuisine.
            for r in sorted(serving, key=lambda r: r["dish_rank"])[DISH_FIRST:]:
                r["dish_rank"] = NO_DISH
            if combined:
                # The same label settles the cuisine on every platform.
                for r in extra:
                    r["category_unclear"] = not (direction and direction.matches(r))
            places = [dict(r) for r in rows] + extra
            reputation(places, primary_name, others.scales)
            # Share the comparison price distribution while keeping the original score context intact.
            prices = {k: v for k, v in _score_ctx(places, meal).items() if k in ("prices", "price_median")}
            return places, extra, prices

        def start_certain(missing):
            """Read the pages of places that stay chosen even if every list still to come is a strong one."""
            places, extra, prices = gathered()
            if not extra:
                return
            shared = {**ctx, **prices}
            best = max(-list_rank(r, shared) for r in extra)
            rivals = [
                {"rival": True, "url": f"{name}/{n}", "reputation": {"source": name}}
                for name in missing
                for n in range(args.limit)
            ]
            order = diversify(
                places + rivals,
                lambda r: r,
                lambda r: best if r.get("rival") else -list_rank(r, shared),
                lambda r: (1, 0, 0, 0, False, False) if r.get("rival") else tier(r),
                args.limit,
            )
            for r in order[: args.limit]:
                if not r.get("rival"):
                    reader.start(r)

        # The host flow starts its own reads, and other orders are not settled by this score alone.
        guess = not combined and not selector and plan.shortlist and ayce_mode == "any"
        # Going now, a list carrying opening hours is worth a longer wait:
        # without it every place on it is unconfirmed and left out.
        others.arrived(4.5 if getattr(args, "now", False) else SHORT_LIST_S,
                       meanwhile=start_certain if guess else None)
        others.dish_arrived(DISH_LIST_S)
        others.freeze()
        lists_at_choice.update(others.report())
        places, extra, prices = gathered()
        additions.update(r["url"] for r in extra)
        if not extra:
            return rows
        ctx.update(prices)
        compared[:] = places
        # Spares come from the rest, so that is ranked too. The host flow reads its rest in list order.
        ranked = args.limit + 2 if combined else len(places)
        order = diversify(places, lambda r: r, lambda r: -list_rank(r), tier, max(plan.candidate_count, ranked))
        if guess:
            reader.keep_only({r["url"] for r in order[: plan.candidate_count]})
        return order

    def learn(read):
        """Let a rating or position that only the page shows count.

        Ratings are measured against the places first compared. Every platform's page has a position."""
        found = False
        for row, info in read:
            if compared and others.near:
                row["from_place_m"] = distance_m(others.near, info.get("geo") or row.get("geo"))
            if row.get("unrated") and not row.get("source_rating") and info.get("rating") and info.get("reviews"):
                row.update(source_rating=info["rating"], source_reviews=info["reviews"])
                found = True
        if found and compared:
            reputation(compared, primary_name, others.scales)

    selection_time = 0.0
    if direction:

        def accepted(row):
            return quality_band(row) != "local_alternative" or bool(row.get("diet_listed"))

        if selector:

            def accepted(row):
                return bool(
                    row.get("rating")
                    and row.get("reviews")
                    and qualified([row], rating_floor or 0, reviews_floor or 0)
                )

        options = local_candidates(
            direction, regional_rows, pool_all, accepted, requested_meal, host=bool(selector)
        )
        if selector:
            primary = [
                r
                for r in pool_all
                if direction.matches(r) and accepted(r) and meal_compatible(r, requested_meal)
            ]
            if combined:
                if ranks_ten:
                    # Only a place built around refused food goes without asking the host.
                    regional["removed"] = [r["name"] for r in primary + options if built_around(r, args)]
                    primary, options = (
                        [r for r in rows if not built_around(r, args)] for rows in (primary, options)
                    )
                pool = sorted(likely_rows(primary, options), key=lambda r: (plan.budget_rank(r), r.get("dish_rank", NO_DISH)))
                for row in pool:
                    if plan.over_budget(row):
                        row["over_budget"] = True
                if ranks_ten and rating_floor is None:
                    rated = [r for r in pool if (r.get("rating") or 0) >= 3.0 or r.get("diet_listed")]
                    pool = rated if len(rated) >= args.limit else pool
                if ranks_ten:
                    # Labels alone cannot settle what a place serves. The host decides.
                    listed = {r["url"] for r in primary + options}
                    unclear = {
                        r["url"]: r
                        for r in pool_all + genre_excluded + regional_rows
                        if r["url"] not in listed
                        and not built_around(r, args)
                        and accepted(r)
                        and meal_compatible(r, requested_meal)
                        and (rating_floor is not None or (r.get("rating") or 0) >= 3.0 or r.get("diet_listed"))
                    }
                    pool += [
                        {**r, "category_unclear": True}
                        for r in sorted(
                            unclear.values(), key=lambda r: (plan.budget_rank(r), -(r.get("rating") or 0), -(r.get("reviews") or 0))
                        )
                    ]
                    regional["unclear"] = len(unclear)
                mixed = mix(pool)
                if mixed is pool and args.date:
                    pool.sort(key=lambda row: (group(row), slot_rank(row)))
                pool = mixed
                if not getattr(args, "all_candidates", False):
                    unread, pool = pool[args.limit + 2 :] if ranks_ten else [], pool[: args.limit + 2]
                    drop_details(pool)
                regional["eligible_total"] = len(primary) + len(options)
            else:
                start = time.monotonic()
                pool, regional["selection"], speculative, started = select_with_prefetch(
                    primary,
                    options,
                    args.limit,
                    direction,
                    selector,
                    lambda row: lookup(row, args.locale),
                    getattr(args, "prefetch_limit", 4) if lookup else 0,
                )
                reader.details = speculative
                regional["prefetch"] = {"started": started, "matched": len(speculative)}
                selection_time = time.monotonic() - start
        else:
            primary = sorted((r for r in pool if meal_compatible(r, requested_meal)), key=plan.budget_rank)
            pool = list(chosen) if chosen else compose(primary, options, args.limit, accepted)
        regional.update(eligible=len(options), primary_candidates=len(primary))
        if any(r.get("regional_dish") for r in pool) and not any(r.get("reputation") for r in pool):
            ctx = _score_ctx(pool_all + options, meal)
    available_only = bool(getattr(args, "available_only", False))
    if not selector and not available_only:
        pool = mix(pool)
    if not selector and not chosen:
        pool.sort(key=lambda r: not r.get("diet_listed"))
    probes = []
    if args.date and others and not selector and not chosen and not available_only:
        # Their lists carry no seats, so an unchecked time would always lose to a listed one.
        probes = [
            row
            for row in pool[plan.candidate_count :]
            if row.get("unrated")
            and others.lists_times(row["provider"])
            and plan.budget_rank(row) == 0
            and cuisine_match(row)
        ][:SLOT_PROBES]
    # Tiny vacancy reads overlap the detail pages. They confirm slots that the
    # filtered lists missed, and never turn an empty answer into "sold out".
    slot_reads = {}
    filtered_no_vacancy = 0

    def read_slots(rows):
        if args.date and getattr(catalog, "availability_slots", None):
            pending = [row for row in rows if row.get("id") and row["url"] not in slot_reads]
            batch = getattr(catalog, "batch_availability_status", None)

            def overview():
                try:
                    return batch([row["id"] for row in pending], args.locale) or {}
                except (OSError, ValueError) as error:
                    if getattr(error, "code", None) in (401, 403, 429):
                        raise  # reaches whoever reads the seats, and stops the run
                    return {}

            # Queued before the reads that wait for it, so they cannot take every worker first.
            # Batch IDs belong only to the primary catalog.
            days = background.submit(overview) if (callable(batch) and len(pending) >= 2
                    and all((r.get("provider") or primary_name) == primary_name for r in pending)) else None

            def seats(row):
                if known := days and days.result().get(str(row["id"])):
                    row["_day_statuses"] = known
                return availability(row, args, catalog)

            for row in pending:
                slot_reads[row["url"]] = background.submit(seats, row)

    def confirmed_days(row, wait=None):
        """Return the vacancy reads, at most `wait` seconds from now, and record the target-day slots."""
        future = slot_reads.get(row["url"])
        try:
            days = future.result(wait) if future else None
        except NotReady:
            return None
        if days and days[0]["times"] and days[0].get("date", args.date) == args.date:
            row["available_times"] = days[0]["times"]
        return days

    if available_only:
        if selector or not (args.date and args.time):
            raise ValueError("--available-only needs --date and --time, and cannot use host selection")
        # Relax the rating floor only as far as confirmed seats require.
        checked, pool = [], []
        extra_seats = []
        if others:
            extra_seats = [r for r in mix([]) if others.lists_times(r["provider"]) and r.get("id")]
            for row in extra_seats:
                row["available_times"] = []  # require a fresh check, never a directory hint
        for threshold, reviews_threshold in ladder:
            level = sorted(
                (r for r in qualified(pool_all, threshold, reviews_threshold) if r not in checked),
                key=lambda r: (plan.budget_rank(r), list_rank(r)),
            )[: 30 - len(checked)]
            if extra_seats and not checked:
                # Reserve probes for independent listings without relaxing the exact slot.
                probes = extra_seats[:min(10, plan.target_count)]
                level = level[:30 - len(probes)] + probes
            read_slots(level)
            for row in level:
                confirmed_days(row)
            checked += level
            pool += [row for row in level if matches_slot(row)]
            if len(pool) >= plan.target_count or len(checked) >= 30:
                break
        threshold_relaxed = (threshold, reviews_threshold) != (base_rating, base_reviews)
        filtered_no_vacancy = len(checked) - len(pool)
        if extra_seats:
            reputation(pool, primary_name, others.scales)
            pool = diversify(pool, lambda r: r, lambda r: -list_rank(r), tier, plan.target_count)
        pool = pool[: plan.target_count]
    elif not combined:
        read_slots(pool[: plan.candidate_count] + probes)
    discovery_elapsed = round(time.monotonic() - _t0 - selection_time, 3)

    prefs = _pref_list(args)
    summary = {
        "stage": "full",
        "query": {
            "lang": _lang(args),
            "area": args.area,
            "destination": getattr(args, "destination", None),
            "genre": args.genre,
            **({"dish": args.dish[0]} if getattr(args, "dish", None) else {}),
            "date": args.date,
            "time": args.time,
            "people": args.people,
            "budget": args.budget,
            "prefer_view": bool(getattr(args, "prefer_view", False)),
            "preferences": prefs,
            "allergies": _allergy_list(args),
            "no_raw": _no_raw(args),
            "avoid_foods": _avoid_list(args),
            "ayce": ayce_mode,
            "area_fallback": bool(
                args.area and not getattr(catalog, "area_known", lambda a: True)(args.area)
            ),
            "landmark": _landmark,
            **({"skipped": skipped} if skipped else {}),
            **({"shown_places": args.shown_places} if getattr(args, "shown_places", None) else {}),
            "assumed": [
                k
                for k, v in (
                    ("people", getattr(args, "people_assumed", False)),
                    ("time", getattr(args, "time_assumed", False)),
                )
                if v
            ],
        },
        "genre_filter": {
            "strict": not genre_relaxed,
            "relaxed": genre_relaxed,
            "excluded": [
                {
                    "name": r["name"],
                    "primary_genre": _genre_class(r, args.genre)["primary"],
                    "sibling": _genre_class(r, args.genre)["sibling"],
                }
                for r in genre_excluded
            ],
            "note": (
                "strict cuisine pool could not fill ranks; sibling cuisines mixed in and must be disclosed"
                if genre_relaxed
                else "sibling cuisines excluded from ranking"
            ),
        },
        "ayce_filter": {
            "mode": ayce_mode,
            "note": {
                "only": "hard filter: only food all-you-can-eat (食べ放題) places; drink-only does not count",
                "exclude": "hard filter: food all-you-can-eat places excluded; drink-only may remain and is labeled",
                "any": "mixed display; AYCE places labeled in summary pills (eat/drink/both)",
            }[ayce_mode],
        },
        "more_restaurants": [],
        "rating_threshold_used": threshold,
        "reviews_threshold_used": reviews_threshold,
        "threshold_default": {"min_rating": base_rating, "min_reviews": base_reviews},
        "threshold_relaxed": threshold_relaxed,
        "threshold_note": (
            f"default {base_rating} stars/{base_reviews} reviews not met; relaxed to {threshold} stars/{reviews_threshold} reviews"
            if threshold_relaxed
            else f"applied {base_rating} stars/{base_reviews} reviews"
        ),
        "score_ctx": {
            "mean_rating": round(ctx["mean_rating"], 3),
            "price_median": ctx["price_median"],
            "bayes_m": 100,
            "view_bonus": VIEW_BONUS if getattr(args, "prefer_view", False) else 0,
            "preference_bonus_cap": PREF_BONUS_CAP,
        },
        "restaurants": [],
    }
    summary["available_only"] = available_only
    summary["filtered_no_vacancy"] = filtered_no_vacancy
    summary["discovery"] = {
        "area": args.area,
        "genre": args.genre,
        "keyword": args.keyword,
        "search_pages_per_pass": search_pages,
        "pool_size": len(pool_all),
        "search_page_limit": page_limit,
        "page_history": page_history,
        "selection": "host"
        if selector
        else "list_rank_then_full_finalists"
        if shortlist
        else "enriched_candidate_rank",
    }
    if others and not chosen and not lists_at_choice:
        others.freeze()
        lists_at_choice.update(others.report())
    if others and not chosen:
        summary["discovery"]["additional_listings"] = len(additions)
        summary["discovery"]["coverage"] = others.freeze()
    if lists_at_choice:
        summary["discovery"]["lists_at_choice"] = lists_at_choice
    if callable(getattr(catalog, "discovery_filters", None)):
        summary["discovery"]["upstream_filters"] = catalog.discovery_filters(discovery_query)

    return Candidates(
        plan=plan,
        pool=pool,
        pool_all=pool_all,
        unread=unread,
        probes=probes,
        regional_rows=regional_rows,
        regional=regional,
        direction=direction,
        ctx=ctx,
        reader=reader,
        learn=learn,
        watch_pool=watch_pool,
        combined=combined,
        ranks_ten=ranks_ten,
        requested_meal=requested_meal,
        ayce_mode=ayce_mode,
        primary_name=primary_name,
        cuisine_match=cuisine_match,
        quality_band=quality_band,
        matches_slot=matches_slot,
        slot_rank=slot_rank,
        tier=tier,
        read_slots=read_slots,
        confirmed_days=confirmed_days,
        selection_time=selection_time,
        discovery_elapsed=discovery_elapsed,
        summary=summary,
    )
