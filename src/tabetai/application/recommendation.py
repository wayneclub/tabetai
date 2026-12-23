"""Tabetai recommendation."""

import json
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from tabetai.application.dietary import built_around, evidence, needs
from tabetai.application.card_assist import (
    TEXT_SHAPE, TEXT_TASK, apply_text, combined_choice, fill_translations, known_text, needs_check, screen, text_request, visible_items)
from tabetai.application.discovery import candidate_pool, classify_slot, preview
from tabetai.application.regional import select_with_prefetch, discover_with_region, likely_rows, strong
from tabetai.domain.regional import compose, local_candidates, meal_compatible
from tabetai.application.recommendation_plan import plan_recommendation
from tabetai.ports.catalog import Catalog, SearchQuery
from tabetai.localization.i18n import _lang, _t, _translate_text
from tabetai.localization.translate import (collect_pending, glossary,
    lint_text, preserve_labels, parse_access, place_label, render_access)
from tabetai.domain.values import card_photos, restaurant_photos
from tabetai.domain.ranking import (
    SCORE_WEIGHTS,
    VIEW_BONUS,
    _bayes_rating,
    _dist,
    _meal_budget_low,
    _meal_service,
    _pick_course,
    _pick_menu_fallback,
    _score,
    _score_ctx,
    _score_parts,
    _genre_class,
    _genre_tokens,
    _token_category,
)
from tabetai.domain.signals import (
    PREF_BONUS_CAP,
    _allergy_booking_note_ja,
    _allergy_list,
    _allergy_warnings,
    _avoid_booking_note_ja,
    _avoid_info,
    _avoid_list,
    _avoid_penalty,
    _child_warning,
    _house_rules,
    _ayce_info,
    _ayce_offer,
    _is_ayce,
    _no_booking_penalty,
    _no_raw,
    _no_raw_booking_note_ja,
    _online_booking,
    pick_for_me,
    _payment_info,
    _pref_bonus,
    _pref_list,
    _pref_matches,
    _quality_tags,
    _raw_penalty,
    _review_pills,
    _service_charge,
    _veg_info,
    _view_info,
)
from tabetai.storage.summaries import _load_summaries

# Recommendation lookups may be retried on transient failures, but never
# endlessly: at most 3 attempts in total (first try + up to 2 retries).
# After the 3rd failure the caller reports the failure reason to the user
# instead of trying again. 401/403/429 are a hard stop (rate limiting /
# blocked) and are never retried; neither are validation errors.
MAX_RECOMMEND_ATTEMPTS = 3
_RETRYABLE_HTTP = {408, 425, 500, 502, 503, 504}


class RecommendFailed(Exception):
    """Recommendation failed; ``payload`` is the CLI error JSON body."""

    def __init__(self, payload):
        super().__init__(payload["error"])
        self.payload = payload


def _is_retryable(exc):
    code = getattr(exc, "code", None)  # HTTPError, or a provider's own API error
    if code is not None:
        return code in _RETRYABLE_HTTP
    return isinstance(exc, OSError)  # network error / timeout / reset


def recommend_with_retry(run, *, max_attempts=MAX_RECOMMEND_ATTEMPTS,
                         sleep=time.sleep):
    """Run one recommendation lookup with a hard cap of 3 attempts.

    Transient failures (network errors, timeouts, HTTP 408/425/5xx) are
    retried with a short backoff; anything else fails immediately. On
    final failure raises RecommendFailed carrying the attempt count and
    every failure reason, so the agent can tell the user why it failed
    rather than retrying forever.
    """
    max_attempts = max(1, min(int(max_attempts), MAX_RECOMMEND_ATTEMPTS))
    errors = []
    for attempt in range(1, max_attempts + 1):
        try:
            return run()
        except Exception as exc:
            errors.append(str(exc) or exc.__class__.__name__)
            if attempt >= max_attempts or not _is_retryable(exc):
                raise RecommendFailed({
                    "error": errors[-1],
                    "failure_reason": errors[-1],
                    "attempts": attempt,
                    "max_attempts": max_attempts,
                    "retry_exhausted": attempt >= max_attempts
                                       and _is_retryable(exc),
                    "errors": errors,
                }) from exc
            sleep(float(attempt))  # 1s, then 2s backoff


# Single restaurant-record schema (recommend / favorite / booking flow share
# one JSON record; after picking, booking reads the record directly instead of
# re-fetching or rewriting it):
# {rank,name,rating,reviews,price_jpy,plan(=recommended reference only),recommended_plan,
#  booking_plan_default='seat_only' (book seat-only unless user explicitly pre-books a course),
#  available_times,availability_7d:[{date,times}],
#  score,reason,url,booking_url,card_html,address,phone,access,station,distance_m,
#  hero_photo_url,photo_urls,pills,review_summary,review_excerpts,courses,lunch_menu,
#  card_binding,needs_jp_confirm,query}
def _availability_7d(r, args, catalog: Catalog, *, probe=True):
    clock = args.time or ("19:00" if getattr(args, "meal", None) == "dinner" else "12:00")
    query = SearchQuery(area=args.area, vacancy_date=args.date,
                        vacancy_time=clock, people=args.people, locale=args.locale)
    days = (getattr(args, "availability_days", None) or 2) if probe else 1
    # The list already answers a single day unless the vacancy API can add to it.
    # Prefer the official vacancy API for the queried day even when the list
    # seeded slots: the rstLst list shows only a window around the queried
    # time, so its times undercount. find_vacancy is authoritative.
    direct = probe and getattr(catalog, "availability_slots", None)
    if args.date and days == 1 and not direct:
        status, reason = classify_slot([r], args.time)
        return [{"date": args.date, "times": r.get("available_times") or [],
                 "status": status, "reason": reason if probe else "not_checked"}]
    return preview(catalog, r, query, days=days, probe=probe)


# Seconds from the start of the search that other providers may use.
SHORT_LIST_S = 1.5
ALONE_S = 5.0


def recommend(args, *, catalog: Catalog, render_card, write_compare, prepare_photos=None, selector=None, assist=None,
              chosen=None, first_rank=1, others=None):
    """Fixed pipeline: search -> rating and review filters (auto-relax
    stepwise with a note when short) -> overall ranking -> fetch top cards ->
    fixed-template card HTML + compact summary. The agent only reads the
    summary and presents it; it does not process restaurants one by one.

    `chosen` continues an earlier run: those rows, in that order, become the
    cards from `first_rank` on. The searches then come from the cache.

    `others` is a combined search: more places for a short list, and their booking pages."""
    import os
    _t0 = time.monotonic()
    if (args.area or "").strip().casefold() in {"富士山", "富士山口", "mt fuji", "mt. fuji", "mount fuji"}:
        raise ValueError("Specify a Fuji area or station: 河口湖, 河口湖站, 富士吉田, 富士山站 or another exact area")
    plan = plan_recommendation(args, catalog)
    shortlist, meal = plan.shortlist, plan.meal
    page_limit, target_count = plan.page_limit, plan.target_count
    rating_floor = getattr(args, "min_rating", None)
    reviews_floor = getattr(args, "min_reviews", None)
    base_rating = 3.5 if rating_floor is None else rating_floor
    base_reviews = 100 if reviews_floor is None else reviews_floor
    buffered_rating = 3.4 if rating_floor is None else rating_floor
    buffered_reviews = 80 if reviews_floor is None else reviews_floor
    ayce_mode = getattr(args, "ayce", None) or "any"
    _prefs = set(_pref_list(args))
    _non_tabelog = getattr(args, "provider", "tabelog") != "tabelog"
    discovery_query = SearchQuery(
        area=args.area, keyword=args.keyword, genre=args.genre,
        vacancy_date=args.date, vacancy_time=args.time, people=args.people,
        pages=1, limit=20, locale=args.locale, sort="rating" if shortlist else None,
        **({
            "budget_max": getattr(args, "budget", None),
            "meal": _query_meal(args),
            "private_room": "private_room" in _prefs,
            "non_smoking": True if "non_smoking" in _prefs else None,
            "counter": "counter" in _prefs,
            "kid_friendly": "child_friendly" in _prefs,
            "ayce_food": ayce_mode == "only",
            "scene": "date" if "date" in _prefs else "anniversary" if "celebration" in _prefs else None,
        } if _non_tabelog else {}))

    def cuisine_match(row):
        if args.genre in ("shabu", "sukiyaki", "steak", "seafood"):
            return args.genre in {_token_category(token) for token in _genre_tokens(row)}
        return not args.genre or _genre_class(row, args.genre)["strict_ok"]

    def qualified(rows, rating=base_rating, reviews=base_reviews):
        return [row for row in rows if (row.get("rating") or 0) >= rating
                and (row.get("reviews") or 0) >= reviews]

    skipped = getattr(args, "skip_urls", None) or []

    def unseen(rows):
        return [row for row in rows if row["url"] not in skipped]

    def strict_rows(rows):
        return qualified(row for row in unseen(rows) if cuisine_match(row))

    def buffer_rows(rows):
        return qualified((row for row in unseen(rows) if cuisine_match(row)), buffered_rating, buffered_reviews)

    def quality_band(row):
        if qualified([row]):
            return "standard"
        if qualified([row], buffered_rating, buffered_reviews):
            return "near_threshold"
        return "local_alternative"

    combined = getattr(args, "muse_once", False)
    ranks_ten = combined and getattr(args, "next_batch", False)
    unread = []
    requested_meal = meal if args.meal or args.time else None
    speculative = {}
    background = ThreadPoolExecutor(max_workers=8)
    lookup = getattr(catalog, "prefetch_detail", None)

    def start_details(intent, rows):
        """Well-reviewed originals lead the shortlist whatever the other lists return."""
        certain = [r for r in unseen(rows) if strong(r) and intent.matches(r) and plan.budget_rank(r) == 0
                   and qualified([r], rating_floor or 0, reviews_floor or 0) and meal_compatible(r, requested_meal)]
        for r in likely_rows(certain, [])[:args.limit + 2]:
            speculative[r["url"]] = background.submit(lookup, r, args.locale)

    def instead(error):
        """Without the main list, the other providers answer alone."""
        if not others or rating_floor is not None or not others.arrived(ALONE_S):
            return False
        others.note("tabelog", "limited" if getattr(error, "code", None) in (401, 403, 429) else "failed")
        return True

    pool_all, page_history, direction, regional_rows, regional = discover_with_region(
        catalog, discovery_query, plan, strict_rows, buffer_rows, args, ayce_mode,
        on_primary=start_details if combined and lookup else None, instead=instead if ranks_ten or chosen else None)
    if skipped:
        pool_all, regional_rows = unseen(pool_all), unseen(regional_rows)
        if not pool_all and not regional_rows and not (others and others.new_places([], skipped)):
            error = ValueError("Every matching restaurant was already shown")
            error.payload = {"error": str(error), "next_step":
                             "Tell the user that nothing new matches these conditions. Offer another area, cuisine or "
                             "budget as options. Do not show the earlier places again as new."}
            raise error
    if selector and not direction:
        raise ValueError("Host selection requires flexible discovery in a known area without menu constraints or backups")
    search_pages = len(page_history)
    # Landmark sub-areas can be sparse (Osaka Castle sukiyaki: 1 result);
    # widen to the parent area so the ranking can fill, and disclose it.
    _landmark = (getattr(catalog, "landmark", lambda a: None)(args.area)
                 if args.area else None)
    if _landmark and not direction and sum(cuisine_match(row) for row in pool_all) < plan.output_count:
        parent = "/".join(_landmark["area_path"].split("/")[:2])
        try:
            extra = candidate_pool(catalog, SearchQuery(
                area=parent, keyword=args.keyword, genre=args.genre,
                vacancy_date=args.date, vacancy_time=args.time,
                people=args.people, pages=search_pages, limit=20 * search_pages, locale=args.locale),
                args.limit)
        except (OSError, ValueError):
            extra = []
        seen = {r.get("id") or r["url"] for r in pool_all}
        for row in unseen(extra):
            key = row.get("id") or row["url"]
            if key not in seen:
                pool_all.append(row); seen.add(key)
        if extra:
            _landmark = {**_landmark, "widened_to": parent}
    if ayce_mode == "only":
        # food-AYCE places are a minority: widen with a 食べ放題 keyword
        # search in the same area/genre so the hard filter can fill ranks
        try:
            extra = catalog.search(SearchQuery(
                area=args.area, keyword="食べ放題", genre=args.genre,
                pages=search_pages, limit=20 * search_pages, locale=args.locale))
        except (OSError, ValueError):
            extra = []
        seen = {r.get("id") or r["url"] for r in pool_all}
        for row in unseen(extra):
            key = row.get("id") or row["url"]
            if key not in seen:
                pool_all.append({**row, "available_times": [], "_ayce_candidate": True}); seen.add(key)
    # strict cuisine: sibling cuisines (yakitori/Korean/churrasco/gyutan
    # specialists/buffets for yakiniku) are excluded, not down-ranked;
    # relax only when the strict pool cannot fill top5 + backups, noted.
    genre_excluded = []
    if args.genre:
        strict = []
        for r in pool_all:
            (strict if cuisine_match(r) else genre_excluded).append(r)
        genre_relaxed = not direction and len(strict) < target_count
        pool_all = strict + (sorted(genre_excluded, key=lambda r: -(r.get("rating") or 0))
                             if genre_relaxed else [])
    else:
        genre_relaxed = False
    # Use the same tolerance for paging and ranking. Explicit floors never relax.
    ladder = [(base_rating, base_reviews), (buffered_rating, buffered_reviews)]
    for rating, reviews in ((3.3, 50), (3.0, 20), (0.0, 0)):
        ladder.append((rating if rating_floor is None else rating_floor,
                       reviews if reviews_floor is None else reviews_floor))
    ladder = list(dict.fromkeys(ladder))
    threshold, reviews_threshold, pool = base_rating, base_reviews, []
    for th, rv in ladder:
        pool = qualified(pool_all, th, rv)
        near = [r for r in pool if plan.near_budget(r)]
        threshold, reviews_threshold = th, rv
        # AYCE-only: food-AYCE places rate lower; keep relaxing until the
        # pool holds enough AYCE candidates, else the hard filter starves
        _ayce_pot = sum(1 for r in pool if r.get("_ayce_candidate")
                        or "吃到飽" in (r.get("name") or "") or "食べ放題" in (r.get("name") or ""))
        if len(pool) >= min(target_count, len(pool_all)) and len(near) >= min(args.limit, len(pool_all)) and (ayce_mode != "only" or _ayce_pot >= target_count): break
    if not pool:
        threshold, reviews_threshold = base_rating, base_reviews
    threshold_relaxed = (threshold, reviews_threshold) != (base_rating, base_reviews)
    ctx = _score_ctx(pool_all, meal)
    # no-raw: penalize raw-focused places in the first sort (even high-rated sushi
    # does not enter candidates first) and widen the pool so cooked places fill in
    def list_rank(r):
        return -(_score(r, args, ctx=ctx) - _raw_penalty(r, None, None, args)[0] - _avoid_penalty(r, None, None, args))

    pool.sort(key=list_rank)
    if ayce_mode == "only":
        # enrich AYCE candidates first (final ranking still by score)
        pool.sort(key=lambda r: 0 if (r.get("_ayce_candidate") or "吃到飽" in (r.get("name") or "")
                                      or "食べ放題" in (r.get("name") or "")) else 1)
    # Keep a separate path to high-rated venues, even outside the five cards.
    # Search results alone cannot establish that a restaurant accepts bookings.
    def matches_slot(row):
        return classify_slot([row], args.time)[0] == "available"

    watch_pool = []
    if args.date:
        watch_pool = sorted((row for row in pool_all if cuisine_match(row)
                             and not matches_slot(row) and _quality_tags(row)),
                            key=lambda row: (row.get("rating") or 0, row.get("reviews") or 0),
                            reverse=True)
        # Preserve one standout that would otherwise disappear behind slot matches.
        standout = next((row for row in watch_pool if "excellent" in _quality_tags(row)
                         and row in pool and plan.near_budget(row)), None)
        pool.sort(key=lambda row: not matches_slot(row))
        if (standout and args.limit > 1 and not plan.menu_required
                and standout not in pool[:args.limit]
                and standout["rating"] > max((r.get("rating") or 0 for r in pool[:args.limit]), default=0)):
            pool.remove(standout)
            pool.insert(args.limit - 1, standout)
    # A local fallback should never displace a qualifying restaurant.
    if threshold_relaxed:
        pool.sort(key=lambda row: quality_band(row) == "local_alternative")
    selection_time = 0.0
    combined_reply = None
    if direction:
        def accepted(row):
            return quality_band(row) != "local_alternative"

        if selector:
            def accepted(row):
                return bool(row.get("rating") and row.get("reviews")
                            and qualified([row], rating_floor or 0, reviews_floor or 0))
        options = local_candidates(direction, regional_rows, pool_all, accepted, requested_meal,
                                   host=bool(selector))
        if selector:
            primary = [r for r in pool_all if direction.matches(r) and accepted(r)
                       and meal_compatible(r, requested_meal)]
            if combined:
                if ranks_ten:
                    # Only a place built around refused food goes without asking the host.
                    regional["removed"] = [r["name"] for r in primary + options if built_around(r, args)]
                    primary, options = ([r for r in rows if not built_around(r, args)] for rows in (primary, options))
                pool = sorted(likely_rows(primary, options), key=plan.budget_rank)
                for row in pool:
                    if plan.over_budget(row):
                        row["over_budget"] = True
                if ranks_ten and rating_floor is None:
                    rated = [r for r in pool if r["rating"] >= 3.0]
                    pool = rated if len(rated) >= args.limit else pool
                if ranks_ten:
                    # Labels alone cannot settle what a place serves. The host decides.
                    listed = {r["url"] for r in primary + options}
                    unclear = {r["url"]: r for r in pool_all + genre_excluded + regional_rows
                               if r["url"] not in listed and not built_around(r, args) and accepted(r) and meal_compatible(r, requested_meal)
                               and (rating_floor is not None or r["rating"] >= 3.0)}
                    pool += [{**r, "category_unclear": True} for r in sorted(
                        unclear.values(), key=lambda r: (plan.budget_rank(r), -r["rating"], -r["reviews"]))]
                    regional["unclear"] = len(unclear)
                    if others and rating_floor is None:
                        # A full list goes on at once. Only a short one waits for more places.
                        if len(pool) < args.limit * 2:
                            others.arrived(SHORT_LIST_S)
                        new = others.new_places(pool_all + regional_rows, skipped)
                        pool += sorted((r for r in new if not built_around(r, args)),
                                       key=lambda r: (plan.budget_rank(r), not r.get("hero_photo_url")))
                if not getattr(args, "all_candidates", False):
                    unread, pool = pool[args.limit + 2:] if ranks_ten else [], pool[:args.limit + 2]
                regional["eligible_total"] = len(primary) + len(options)
            else:
                start = time.monotonic()
                pool, regional["selection"], speculative, started = select_with_prefetch(
                    primary, options, args.limit, direction, selector,
                    lambda row: lookup(row, args.locale), getattr(args, "prefetch_limit", 4) if lookup else 0)
                regional["prefetch"] = {"started": started, "matched": len(speculative)}
                selection_time = time.monotonic() - start
        else:
            primary = sorted((r for r in pool if meal_compatible(r, requested_meal)), key=plan.budget_rank)
            pool = list(chosen) if chosen else compose(primary, options, args.limit, accepted)
        regional.update(eligible=len(options), primary_candidates=len(primary))
        if any(r.get("regional_dish") for r in pool):
            ctx = _score_ctx(pool_all + options, meal)
    # Tiny vacancy reads overlap the detail pages. They confirm slots that the
    # filtered lists missed, and never turn an empty answer into "sold out".
    slot_reads = {}
    available_only = bool(getattr(args, "available_only", False))
    filtered_no_vacancy = 0

    def read_slots(rows):
        if args.date and getattr(catalog, "availability_slots", None):
            for row in rows:
                if row.get("id") and row["url"] not in slot_reads:
                    slot_reads[row["url"]] = background.submit(_availability_7d, row, args, catalog)

    def confirmed_days(row):
        """Return the finished vacancy reads and record the target-day slots."""
        future = slot_reads.get(row["url"])
        days = future.result() if future else None
        if days and days[0]["times"]:
            row["available_times"] = days[0]["times"]
        return days

    if available_only:
        if selector or not (args.date and args.time):
            raise ValueError("--available-only needs --date and --time, and cannot use host selection")
        # Relax the rating floor only as far as confirmed seats require.
        checked, pool = [], []
        for threshold, reviews_threshold in ladder:
            level = sorted((r for r in qualified(pool_all, threshold, reviews_threshold)
                            if r not in checked),
                           key=lambda r: (plan.budget_rank(r), list_rank(r)))[:30 - len(checked)]
            read_slots(level)
            for row in level:
                confirmed_days(row)
            checked += level
            pool += [row for row in level if matches_slot(row)]
            if len(pool) >= plan.target_count or len(checked) >= 30:
                break
        threshold_relaxed = (threshold, reviews_threshold) != (base_rating, base_reviews)
        filtered_no_vacancy = len(checked) - len(pool)
        pool = pool[:plan.target_count]
    elif not combined:
        read_slots(pool[:plan.candidate_count])
    discovery_elapsed = round(time.monotonic() - _t0 - selection_time, 3)
    # fetch cards for the top candidates first, re-rank with real course prices, keep the top limit
    enriched, checked = [], None
    enrichment_started = time.monotonic()
    candidate_count = 0
    prefs = _pref_list(args)
    # AYCE hard filter (only/exclude) needs course data, so enrich in
    # batches until enough matching places are found (food AYCE only;
    # drink-only never counts as food). any = single batch as before.
    # Keep the image queue available for the final five on large text batches.
    early_photos = None if (combined or chosen) and len(pool) > args.limit + (2 if combined else 0) else prepare_photos
    # The leading places are nearly always chosen. A spare gets photos once it is.
    leading = {r["url"] for r in pool[:args.limit]}

    # Menus on a page already in the user's language need no host translation,
    # so they load while the host decides. A meal filter needs them up front.
    # Diet evidence also comes from the menu.
    menus_can_wait = combined and not requested_meal and not plan.menu_required and _lang(args) in {
        "tw": ("zh-TW", "zh-CN"), "en": ("en",)}.get(args.locale, ())

    causes = {}

    def _enrich(r):
        try:
            if shortlist:
                future = speculative.get(r["url"])
                detail = future.result() if future else None
                reuse = {"detail": detail} if detail is not None else {}
                if menus_can_wait and not r.get("category_unclear"):
                    reuse["defer_courses"] = True
                photos_now = None if combined and r["url"] not in leading else early_photos
                info = catalog.enrich_shortlist(r, args.locale, on_photos=photos_now, **reuse)
                if not info.get("_courses_deferred") and plan.can_defer_menu(r, info):
                    # All online courses are already present. Do not request
                    # a separate a-la-carte menu just to decorate these cards.
                    info = {**info, "_menus_deferred": False, "menu_status": "loaded",
                            "menu_scope": "online_courses"}
                elif not menus_can_wait or r.get("category_unclear"):
                    info = {**info, **catalog.menus(r, args.locale, info),
                            "menu_scope": "provider_menu" if info.get("_directory_only") else "courses_and_menu"}
                if photos_now:
                    photos_now(card_photos(info, r.get("photo_url")))
                return info
            phased = getattr(catalog, "enrich_for_ranking", None)
            if callable(phased) and callable(getattr(catalog, "menus", None)):
                info = phased(r, args.locale)
                if info.get("_menus_deferred") and not plan.can_defer_menu(r, info):
                    info = {**info, **catalog.menus(r, args.locale, info)}
                return info
            return catalog.enrich(r, args.locale, include_gallery=False)
        except Exception as error:
            causes[r["url"]] = error
            return {"_enrich_failed": True}

    def _remaining(r, info):
        """Course and menu pages that load while the host decides."""
        found = {"menu_scope": "provider_menu"}
        if info.get("_courses_deferred"):
            found.update(courses=catalog.courses(r, args.locale), _courses_deferred=False,
                         data_sources={**info.get("data_sources", {}), "courses": "course_list"})
            if plan.can_defer_menu(r, {**info, **found}):
                return {**found, "_menus_deferred": False, "menu_status": "loaded", "menu_scope": "online_courses"}
        return {**found, **catalog.menus(r, args.locale, {**info, **found})}

    def _read_candidates(rows):
        """Load the candidates. A stalled backup may miss the decision, the leading rows never do."""
        executor = ThreadPoolExecutor(max_workers=8)
        try:
            reads = [executor.submit(_enrich, row) for row in rows]
            if combined and not args.date and args.limit + 1 < len(rows) <= args.limit + 2:
                wait(reads[:args.limit])
                backups = reads[args.limit:]
                failed = any(read.result().get("_enrich_failed") for read in reads[:args.limit])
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

    def _assess(r, info):
        _courses = info.get("courses") or []
        if ayce_mode == "only":
            _ac = [c for c in _courses if _ayce_info(c.get("name"), c.get("summary"))["food"]]
            _courses = _ac or _courses
        elif ayce_mode == "exclude":
            _nc = [c for c in _courses if not _ayce_info(c.get("name"), c.get("summary"))["food"]]
            _courses = _nc or _courses
        course = _pick_course(_courses, meal, args.budget, no_raw=_no_raw(args), avoid=_avoid_list(args))
        if not course:  # no online course: menu-set fallback, handled for the user
            course = _pick_menu_fallback(info, meal, args.budget, _meal_budget_low(r, meal), no_raw=_no_raw(args), avoid=_avoid_list(args))
        price = (course.get("price_jpy") if course else None) or _meal_budget_low(r, meal)
        # a menu-fallback price is an a-la-carte price (e.g. sirloin at 14,300 yen)
        # and does not represent lunch spend, so ranking uses the lunch-budget low
        # end instead of letting the fallback item drag a top-rated place down;
        # the card still shows the fallback item's real price
        _score_price = (_meal_budget_low(r, meal) or price) if (course and course.get("source") == "menu_fallback") else price
        _sc = _score(r, args, _score_price, ctx, info)
        _matches = _pref_matches(info, course, prefs)
        _bonus = _pref_bonus(_matches)  # matched adds, unmatched never subtracts; no hard filter
        _raw_pen, _raw_ri = _raw_penalty(r, info, course, args)
        _avoid_infos = _avoid_info(r, info, course, _avoid_list(args))
        _avoid_pen = sum(x["penalty"] for x in _avoid_infos)
        _nb_pen = _no_booking_penalty(info, r)
        _sc = round(_sc + _bonus - _raw_pen - _avoid_pen - _nb_pen, 1)  # raw/avoided/no-online-booking penalties
        return (r, info, course, price, _sc, _matches, _bonus, _raw_pen, _raw_ri, _avoid_infos, _nb_pen)
    _want = plan.target_count
    _batch_starts = [0] if ayce_mode == "any" else list(range(0, min(len(pool), 48), 12))
    _kept = 0
    for _bs in _batch_starts:
        candidates = pool if combined or chosen else pool[_bs:_bs + (plan.candidate_count if ayce_mode == "any" else 12)]
        if not candidates:
            break
        read = _read_candidates(candidates)
        candidate_count += len(read)
        for r, info in read:
            if direction and not meal_compatible(r, requested_meal, info):
                continue
            _offer = _ayce_offer(info, None, r.get("name"))
            if ayce_mode == "only" and not _offer["food"]:
                continue  # hard filter: ranking contains ONLY food-AYCE places
            if ayce_mode == "exclude" and (_offer["food"] or info.get("_enrich_failed")):
                continue  # hard filter; unknown (enrich failed) is not compliant
            enriched.append(_assess(r, info))
        if ayce_mode != "any" and len(enriched) >= _want:
            break
    # relaxed sibling cuisines only fill ranks after strict places, never
    # outrank them (spec: excluded from top 10, disclosed when mixed in)
    if chosen:
        enriched = [item for item in enriched if not item[1].get("_enrich_failed")]
        if not enriched:
            raise next(iter(causes.values()), OSError("Restaurant pages unavailable"))
        if assist and needs_check(chosen, args):
            enriched, _, checked = screen(enriched, args.limit, assist, args, _lang(args), "text", "reply", first_rank)
            if not enriched:
                raise ValueError("None of the remaining places fit what the user can eat")
    elif not selector:
        enriched.sort(key=lambda x: (bool(x[0].get("regional_dish")),
                                     0 if cuisine_match(x[0]) else 1,
                                     quality_band(x[0]) == "local_alternative",
                                     bool(args.date and (not matches_slot(x[0]) or _online_booking(x[1], x[0]) is False)),
                                     -x[4]))
    enrichment_elapsed = time.monotonic() - enrichment_started
    menu_reads = {}
    if combined:
        start = time.monotonic()
        failures = [causes[row["url"]] for row, info, *_ in enriched if info.get("_enrich_failed")]
        if failures and len(failures) == len(enriched):
            for error in failures:
                if getattr(error, "code", None) in (401, 403, 429):
                    raise error  # a block is a hard stop, never retried
            raise OSError(f"Restaurant pages unavailable. {type(failures[0]).__name__}: {failures[0]}"[:200])

        def start_rest(items):
            """Slots and menus overlap whatever the host does next."""
            items = list(items)
            read_slots(row for row, info, *_ in items if _online_booking(info, row) is not False)
            for row, info, *_ in items:
                if menus_can_wait and info.get("_menus_deferred"):
                    menu_reads[row["url"]] = background.submit(_remaining, row, info)

        def load_choices(rows):
            with ThreadPoolExecutor(max_workers=8) as executor:
                items = [_assess(row, info) for row, info in zip(rows, executor.map(_enrich, rows))]
            start_rest(item for item in items if not item[1].get("_enrich_failed"))
            return items

        start_rest(enriched)
        if early_photos is None and prepare_photos:
            for row, info, *_ in enriched[:args.limit]:
                prepare_photos(card_photos(info, row.get("photo_url")))
        # A backup that missed the decision is still a choice.
        read_urls = {row["url"] for row, _ in read}
        unread = [row for row in pool if row["url"] not in read_urls] + unread
        enriched, combined_reply = combined_choice(
            enriched, args.limit, direction, assist, args, _lang(args),
            **({"listed": unread, "load": load_choices} if ranks_ten else {}))
        regional["selection"] = "host_once"
        selection_time = time.monotonic() - start
    summaries = _load_summaries(getattr(args, "review_summaries", None))
    os.makedirs(args.out_dir, exist_ok=True)
    summary = {"stage": "full", "query": {"lang": _lang(args), "area": args.area, "genre": args.genre, "date": args.date,
               "time": args.time, "people": args.people, "budget": args.budget, "prefer_view": bool(getattr(args, "prefer_view", False)), "preferences": prefs, "allergies": _allergy_list(args), "no_raw": _no_raw(args), "avoid_foods": _avoid_list(args), "ayce": ayce_mode, "area_fallback": bool(args.area and not getattr(catalog, 'area_known', lambda a: True)(args.area)), "landmark": _landmark, **({"skipped": skipped} if skipped else {}), "assumed": [k for k, v in (("people", getattr(args, "people_assumed", False)), ("time", getattr(args, "time_assumed", False))) if v]},
               "genre_filter": {"strict": not genre_relaxed, "relaxed": genre_relaxed,
                   "excluded": [{"name": r["name"], "primary_genre": _genre_class(r, args.genre)["primary"],
                                 "sibling": _genre_class(r, args.genre)["sibling"]} for r in genre_excluded],
                   "note": ("strict cuisine pool could not fill ranks; sibling cuisines mixed in and must be disclosed"
                            if genre_relaxed else "sibling cuisines excluded from ranking")},
               "ayce_filter": {"mode": ayce_mode,
                   "note": {"only": "hard filter: only food all-you-can-eat (食べ放題) places; drink-only does not count",
                            "exclude": "hard filter: food all-you-can-eat places excluded; drink-only may remain and is labeled",
                            "any": "mixed display; AYCE places labeled in summary pills (eat/drink/both)"}[ayce_mode]},
               "more_restaurants": [], "rating_threshold_used": threshold, "reviews_threshold_used": reviews_threshold, "threshold_default": {"min_rating": base_rating, "min_reviews": base_reviews}, "threshold_relaxed": threshold_relaxed,  "threshold_note": (f"default {base_rating} stars/{base_reviews} reviews not met; relaxed to {threshold} stars/{reviews_threshold} reviews" if threshold_relaxed else f"applied {base_rating} stars/{base_reviews} reviews"), "score_ctx": {"mean_rating": round(ctx["mean_rating"],3), "price_median": ctx["price_median"], "bayes_m": 100, "view_bonus": VIEW_BONUS if getattr(args, "prefer_view", False) else 0, "preference_bonus_cap": PREF_BONUS_CAP}, "restaurants": []}
    summary["available_only"] = available_only
    summary["expected"] = min(args.limit, len(enriched)) if needs(args) else args.limit
    summary["filtered_no_vacancy"] = filtered_no_vacancy
    if regional:
        regional["selected"] = sum(bool(item[0].get("regional_dish")) for item in enriched[:plan.output_count])
        summary["regional"] = regional
    emitted = enriched[:plan.output_count]
    known = {row["url"]: _online_booking(info, row) for row, info, *_ in enriched}
    summary["watch_candidates"] = [
        {"name": row["name"], "url": row["url"], "id": row.get("id"),
         "rating": row.get("rating"), "online_booking": known.get(row["url"]),
         "available_times": row.get("available_times") or [],
         "requested_slot": "unknown", "requires_verification": True}
        for row in watch_pool if known.get(row["url"]) is not False][:5]
    summary["discovery"] = {"area": args.area, "genre": args.genre, "keyword": args.keyword,
                            "search_pages_per_pass": search_pages, "pool_size": len(pool_all),
                            "search_page_limit": page_limit, "page_history": page_history,
                            "selection": "host" if selector else "list_rank_then_full_finalists" if shortlist else "enriched_candidate_rank",
                            "enriched_candidates": candidate_count, "ranked_candidates": len(enriched),
                            "deferred_menus": sum(bool(item[1].get("_menus_deferred")) for item in enriched)}
    if callable(getattr(catalog, "discovery_filters", None)):
        summary["discovery"]["upstream_filters"] = catalog.discovery_filters(discovery_query)
    if prepare_photos:
        for r, info, *_ in emitted:
            prepare_photos(card_photos(info, r.get("photo_url")))
    # Finish only the winners' deferred menus before translation collection.
    # The gate above proves they cannot change the score or selected course.
    def _finish_menus(item):
        r, info, course, *_ = item
        if not info.get("_menus_deferred"):
            return item
        waiting = menu_reads.get(r["url"])
        try:
            info = {**info, **(waiting.result() if waiting else catalog.menus(r, args.locale, info))}
        except (OSError, ValueError):
            info = {**info, "_menu_failed": True}
        if waiting:
            # The course may come from this menu, so assess it again.
            return _assess(r, info)
        result = list(item)
        result[1] = info
        result[8] = _raw_penalty(r, info, course, args)[1]
        return tuple(result)
    links = {}
    if others:  # overlaps the text and photos below
        links = {r["url"]: background.submit(others.also_on, r, info, args.locale) for r, info, *_ in emitted}
    menus_started = time.monotonic()
    with ThreadPoolExecutor(max_workers=8) as ex:
        emitted = list(ex.map(_finish_menus, emitted))
    menus_elapsed = time.monotonic() - menus_started
    # Layer 2: free text is translated by the agent in ONE batch, never by
    # trusting Tabelog's machine translation. Collect every visible string
    # not already in the seed/local cache into strings-to-translate.json;
    # SKILL.md requires translating it before full cards are presented.
    _items = visible_items(emitted)
    _pending, _tstats = collect_pending(_items, _lang(args))
    _lint = []
    for _r, _info, _course, *_rest in emitted:
        _lint += lint_text(render_access(_info.get("access"), _lang(args)), _lang(args), "access")
        _lint += lint_text(place_label(_r, _lang(args)), _lang(args), "station")
    _pending_path = os.path.join(args.out_dir, "strings-to-translate.json")
    with open(_pending_path, "w", encoding="utf-8") as _f:
        json.dump({"lang": _lang(args), "glossary": glossary(_lang(args)),
                   "instructions": "Translate every source into lang in one batch; "
                   "proper nouns (place/station/line/restaurant names) stay in "
                   "original kanji. Return {source: translation} or {id: translation} "
                   "and run render-translations before presenting full cards.",
                   "stats": _tstats, "strings": _pending}, _f, ensure_ascii=False, indent=2)
    # Galleries + 7-day availability do not change ranking and are independent
    # per restaurant: prefetch all of them concurrently before rendering, so
    # every emitted card is complete when presented.
    def _prefetch(item):
        idx, (r, info, *_rest) = item
        gallery_status = "reused"
        with_gallery = bool(getattr(args, "with_gallery", False))
        photo_lookup = getattr(catalog, "recommendation_photos", None)
        short = len(restaurant_photos(info, r.get("photo_url"))) < 5
        if with_gallery or (short and callable(photo_lookup)):
            try:
                photos = (catalog.gallery(r, args.locale, categories=(1, 3, 4) if idx <= args.limit else (1,))
                          if with_gallery else photo_lookup(r, args.locale))
                info = {**info, **{key: photos[key] for key in (
                    "food_photo_urls", "restaurant_photo_url", "interior_photo_urls", "exterior_photo_urls",
                    "additional_photo_urls") if key in photos}}
                gallery_status = "loaded" if restaurant_photos(info) else "empty"
            except (OSError, ValueError):
                gallery_status = "unavailable"
        elif short:
            gallery_status = "deferred"  # the `gallery` command fetches on demand
        online = _online_booking(info, r)
        probe = idx <= args.limit and online is not False
        avail7 = (confirmed_days(r) if probe else None) or _availability_7d(r, args, catalog, probe=probe)
        if online is False:
            avail7 = [{**a, "times": [], "status": "unsupported", "reason": "no_online_booking"}
                      for a in avail7]
        return info, gallery_status, avail7
    if assist:
        # Labels from late menus were never offered to the host. Show provider text.
        offered = [p for p in _pending if not combined or p["source"] in combined_reply.sources]
        request = text_request(emitted, offered, _lang(args), first_rank)
        if not combined and not checked:
            text_started = time.monotonic()
            if not chosen or request["translations"] or request["summaries"]:
                assist.publish("text", {"stage": "text", "task": TEXT_TASK, "reply_shape": TEXT_SHAPE, **request})
    photos_started = time.monotonic()
    with ThreadPoolExecutor(max_workers=8) as ex:
        prefetched = list(ex.map(_prefetch, enumerate(emitted, 1)))
    background.shutdown(wait=False, cancel_futures=True)
    booked = {row["url"] for row, *_ in emitted if matches_slot(row)}
    summary["watch_candidates"] = [w for w in summary["watch_candidates"] if w["url"] not in booked]
    summary["timings_s"] = {"discovery": discovery_elapsed,
                            "ranking_enrichment": round(enrichment_elapsed, 3),
                            "final_menus": round(menus_elapsed, 3),
                            "photos_availability": round(time.monotonic() - photos_started, 3)}
    if assist:
        if combined:
            reply = combined_reply(request)
        elif checked:
            reply = known_text(checked, request, emitted, first_rank)
        else:
            waiting = time.monotonic()
            reply = fill_translations(request, assist.receive("reply", 262144)
                                      if request["translations"] or request["summaries"] else {})
            summary["timings_s"]["text_round_trip"] = round(time.monotonic() - text_started, 3)
            summary["timings_s"]["text_wait_after_gallery"] = round(time.monotonic() - waiting, 3)
        summaries, warnings = apply_text(request, reply)
        _lint.extend(warnings)
        preserved = {(_lang(args), value.strip()) for key, value in reply["translations"].items()
                     if request["translations"][key][1] == value.strip()}
        _tstats.update(pending=0, source_labels=len(_pending) - len(offered), translated=len(offered) - len(preserved), host_kept=len(preserved))
    if selector:
        summary["timings_s"]["host_selection"] = round(selection_time, 3)
    if links:
        wait(links.values(), timeout=0.3)  # a late answer is left out, never waited for
        links = {url: future.result() for url, future in links.items() if future.done()}
        # A place known here only by its own page was never offered twice, so no card repeats.
        emitted = [({**r, "also_on": links[r["url"]]} if links.get(r["url"]) else r, *rest) for r, *rest in emitted]
    for i, ((r, info, course, price, score, pref_matches, pref_bonus, raw_pen, raw_ri, avoid_infos, nb_pen),
            (info, gallery_status, avail7)) in enumerate(zip(emitted, prefetched), first_rank):
        reasons = []
        if args.budget and price and price <= args.budget: reasons.append(_t(args, "within"))
        if args.time and args.time in (r.get("available_times") or []): reasons.append(_t(args, "bookable", t=args.time))
        if (r.get("rating") or 0) >= 3.6: reasons.append(_t(args, "rating35"))
        reason = "、".join(reasons) or _t(args, "closest")
        path = os.path.join(args.out_dir, f"recommend-card-{i}.html")
        online_booking = _online_booking(info, r)
        review = summaries.get(str(i)) or summaries.get(r["name"])
        with preserve_labels(preserved if assist else ()), open(path, "w", encoding="utf-8") as f:
            f.write(render_card(i, r, info, course, args, reason, review, avail7))
        (summary["restaurants"] if i < first_rank + args.limit else summary["more_restaurants"]).append({
            "rank": i, "name": r["name"], "venue_alias": info.get("venue_alias"), "rating": r.get("rating"), "reviews": r.get("reviews"),
            "price_jpy": price, "plan": course["name"] if course else None, "recommended_plan": course["name"] if course else None, "booking_plan_default": "seat_only", "plan_source": (course.get("source") if course else None) or ("online_course" if course else None),
            "quality_band": "unrated" if r.get("unrated") else quality_band(r),
            "provider": r.get("provider") or "tabelog", "also_on": r.get("also_on") or [],
            "food_evidence": r.get("food_evidence"),
            "regional_dish": r.get("regional_dish"), "category_evidence": r.get("category_evidence"),
            "requested_slot": ("unsupported" if online_booking is False else classify_slot([r], args.time)[0]) if args.date else "not_checked",
            "available_times": [] if _online_booking(info, r) is False else (r.get("available_times") or []), "availability_7d": avail7,
            "score": max(0.0, min(100.0, score)), "enrich_failed": bool(info.get("_enrich_failed")), "online_booking": _online_booking(info, r), "online_booking_penalty": nb_pen, "quality_tags": _quality_tags(r), "weighted_rating": round(_bayes_rating(r, ctx["mean_rating"]),3),  "score_breakdown": {k: round(v,3) for k,v in _score_parts(r, args, (_meal_budget_low(r, meal) or price) if (course and course.get("source")=="menu_fallback") else price, ctx, info).items()}, "score_weights": SCORE_WEIGHTS, "awards": info.get("awards") or [], "reason": reason, "url": r["url"], "booking_url": info.get("booking_url"),
            "card_html": path, "gallery_status": gallery_status, "menu_url": info.get("menu_url"), "official_url": info.get("official_url"), "official_menu_url": info.get("official_menu_url"), "phone": info.get("telephone"), "access": render_access(info.get("access"), _lang(args)), "access_info": parse_access(info.get("access")),
            "photo_urls": restaurant_photos(info, r.get("photo_url"))[:5],
            "menu_status": "unavailable" if info.get("_menu_failed") else info.get("menu_status", "loaded"),
            "menu_scope": info.get("menu_scope", "courses_and_menu"), "data_sources": info.get("data_sources", {}),
            "all_you_can_eat": _ayce_offer(info, course, r.get("name"))["food"],
            "ayce": _ayce_offer(info, course, r.get("name")),
            "ayce_food": _ayce_offer(info, course, r.get("name"))["food"],
            "ayce_drink": _ayce_offer(info, course, r.get("name"))["drink"],
            "genre_primary": _genre_class(r, args.genre, info)["primary"],
            "genre_tokens": _genre_class(r, args.genre, info)["tokens"],
            "genre_sibling": None if r.get("regional_dish") or cuisine_match(r) else _genre_class(r, args.genre, info)["sibling"],
            "child_warning": _child_warning(info, course), "courses": [{"name": c.get("name"), "price_jpy": c.get("price_jpy"), "all_you_can_eat": _is_ayce(c.get("name"), c.get("summary")), "ayce": _ayce_info(c.get("name"), c.get("summary"))} for c in (info.get("courses") or [])[:10]],
            "lunch_menu": [{"name": m.get("name"), "price_jpy": m.get("price_jpy")} for m in (info.get("lunch_menu") or [])[:10]],
            "review_excerpts": [{"title": x.get("title"), "rating": x.get("rating"),
                "visit": x.get("visit"), "excerpt": x.get("excerpt") or ""}
                for x in (info.get("reviews_recent") or [])[:3]],
            **({"diet": evidence(r, info, course, args)} if needs(args) else {}),
            "address": info.get("address"), "station": place_label(r, _lang(args)),
            "distance_m": _dist(r), "hero_photo_url": info.get("hero_photo_url") or r.get("photo_url"),
            "pills": _review_pills(info, course, prefs, r.get("name")), "view": _view_info(info, course), "vegetarian": _veg_info(info, course), "preferences_matched": pref_matches, "preference_bonus": pref_bonus, "allergy_warnings": _allergy_warnings(info, course, _allergy_list(args)), "allergy_booking_note_ja": _allergy_booking_note_ja(_allergy_list(args)), "raw_food": {**raw_ri, "penalty": raw_pen}, "no_raw_booking_note_ja": _no_raw_booking_note_ja(args), "avoid_foods": avoid_infos, "avoid_booking_note_ja": _avoid_booking_note_ja(args), "service_charge": _service_charge(info, course), "house_rules": _house_rules(info, course), "payment": _payment_info(info, args.genre, r.get("name")),
            "review_summary": review if assist else _translate_text(review, _lang(args)),
            **({"localized_summary": True} if assist else {}),
            "meal_service": _meal_service(r, info), "meal_match": _meal_service(r, info) not in ("only_lunch","only_dinner") or _meal_service(r, info) == "only_" + meal, "card_binding": "confirm_at_booking", "needs_jp_confirm": ([] if _online_booking(info, r) is False else ["card_binding_or_prepay", "cancellation_policy", "final_course_and_total", "meal_service"]) + (["allergy_confirmation"] if _allergy_list(args) else []) + (["raw_food_confirmation"] if _no_raw(args) else []) + (["avoided_ingredient_confirmation"] if _avoid_list(args) else []) + (["service_charge_confirmation"] if _service_charge(info, course)["has_service_charge"] is None else []) + (["house_rules_confirmation"] if _house_rules(info, course) else []) + (["payment_confirmation"] if _payment_info(info, args.genre, r.get("name"))["cash_warning"] else [])})
    summary["translation"] = {**_tstats, "pending_file": _pending_path,
        "lint_warnings": _lint,
        "note": "pending strings must be batch-translated by the agent and injected "
                "with render-translations before full cards are presented; cache "
                "(seed+local) only saves tokens, correctness comes from that step"}
    if assist:
        summary["translation"]["note"] = "Host text applied before rendering."
    summary["elapsed_s"] = round(time.monotonic() - _t0, 3)
    spath = os.path.join(args.out_dir, "recommend-summary.json")
    summary["summary_json"] = spath
    # The comparison is generated when the user asks for it. The pick is needed at once.
    summary["pick"] = pick_for_me(summary["restaurants"])
    summary["compare_html"] = None
    summary["compare_deferred"] = not getattr(args, "with_compare", False)
    if summary["restaurants"] and not summary["compare_deferred"]:
        summary["compare_html"], summary["pick"] = write_compare(summary, args.out_dir, args)
    summary["deferred"] = {
        "gallery": not getattr(args, "with_gallery", False), "compare": summary["compare_deferred"],
        "note": "On demand: `gallery --url <url>`, `compare --summary <summary>`, "
                "`vacancy --days 7` for the selected restaurant"}
    if callable(getattr(catalog, "http_stats", None)):
        summary["http_stats"] = catalog.http_stats()
    with open(spath, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    if ranks_ten:
        summary["next_rows"] = combined_reply.later
        chosen_rows = [item[0] for item in emitted] + combined_reply.later
        summary["listed"] = pool_all + regional_rows + [r for r in chosen_rows if r.get("unrated")]
    return summary
