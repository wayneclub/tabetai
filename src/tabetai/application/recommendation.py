"""Tabetai recommendation."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError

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
    if isinstance(exc, HTTPError):
        return exc.code in _RETRYABLE_HTTP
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

from tabetai.application.discovery import candidate_pool, meal_window, preview
from tabetai.ports.catalog import Catalog, SearchQuery
from tabetai.localization.i18n import _lang, _t, _translate_text
from tabetai.localization.translate import (collect_pending, glossary,
    lint_text, parse_access, render_access, render_station)
from tabetai.domain.values import _dedup_photos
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
    query = SearchQuery(area=args.area, vacancy_date=args.date,
                        vacancy_time=args.time or "12:00", people=args.people, locale=args.locale)
    days = getattr(args, "availability_days", 2) if probe else 1
    return preview(catalog, r, query, days=days, probe=probe)


def _pool_sufficient(pool_all, args):
    """Page 1 of both searches (vacancy + unfiltered, ~40 rows) usually
    holds enough strict candidates to fill top-5 + backups. Widening to
    pages 2-3 (+4 search requests, ~1.4s) only helps when the merged pool
    cannot fill the ranks, or budget/AYCE conditions starve it. Dense
    low-rated areas (Shinjuku yakiniku) never meet the default threshold
    on any page; the threshold-relaxation ladder already handles them and
    discloses it, so sufficiency no longer requires above-threshold rows."""
    good = [r for r in pool_all
            if not args.genre or _genre_class(r, args.genre)["strict_ok"]]
    if len(good) < args.limit + 5:
        return False
    if args.budget:
        near = [r for r in good
                if (r.get("budget_lunch_low") or 10**9) <= args.budget * 2]
        if len(near) < args.limit:
            return False
    if (getattr(args, "ayce", None) or "any") == "only":
        ayce = [r for r in good if "食べ放題" in (r.get("name") or "")]
        if len(ayce) < args.limit + 5:
            return False
    return True


def _adaptive_pool(catalog, query, args):
    """candidate_pool with 1 search page first, widening to 3 (page 1 is
    cache-hot) only when the pool cannot fill the ranks."""
    from dataclasses import replace as _replace
    pool = candidate_pool(catalog, _replace(query, pages=1), args.limit)
    # Preview ranking is explicitly provisional: page 1 of both searches is
    # enough for first paint; the full run widens only if the pool cannot
    # fill the ranks (see _pool_sufficient).
    if getattr(args, "preview_only", False) or _pool_sufficient(pool, args):
        return pool
    return candidate_pool(catalog, _replace(query, pages=3), args.limit)


def recommend(args, *, catalog: Catalog, render_card, write_compare):
    """Fixed pipeline: search -> default 3.6 stars + 200 reviews filter (auto-relax
    stepwise with a note when short) -> overall ranking -> fetch top cards ->
    fixed-template card HTML + compact summary. The agent only reads the
    summary and presents it; it does not process restaurants one by one."""
    import os
    _t0 = time.monotonic()
    meal = args.meal or ("lunch" if (args.time or "12:00") < "15:00" else "dinner")
    pool_all = _adaptive_pool(catalog, SearchQuery(
        area=args.area, keyword=args.keyword, genre=args.genre,
        vacancy_date=args.date, vacancy_time=args.time, people=args.people,
        pages=1, limit=60, locale=args.locale), args)
    # Landmark sub-areas can be sparse (Osaka Castle sukiyaki: 1 result);
    # widen to the parent area so the ranking can fill, and disclose it.
    _landmark = (getattr(catalog, "landmark", lambda a: None)(args.area)
                 if args.area else None)
    if _landmark and len(pool_all) < args.limit + 5:
        parent = "/".join(_landmark["area_path"].split("/")[:2])
        try:
            extra = _adaptive_pool(catalog, SearchQuery(
                area=parent, keyword=args.keyword, genre=args.genre,
                vacancy_date=args.date, vacancy_time=args.time,
                people=args.people, pages=1, limit=60, locale=args.locale),
                args)
        except (OSError, ValueError):
            extra = []
        seen = {r.get("id") or r["url"] for r in pool_all}
        for row in extra:
            key = row.get("id") or row["url"]
            if key not in seen:
                pool_all.append(row); seen.add(key)
        if extra:
            _landmark = {**_landmark, "widened_to": parent}
    ayce_mode = getattr(args, "ayce", None) or "any"
    if ayce_mode == "only":
        # food-AYCE places are a minority: widen with a 食べ放題 keyword
        # search in the same area/genre so the hard filter can fill ranks
        try:
            extra = catalog.search(SearchQuery(
                area=args.area, keyword="食べ放題", genre=args.genre,
                pages=3, limit=60, locale=args.locale))
        except (OSError, ValueError):
            extra = []
        seen = {r.get("id") or r["url"] for r in pool_all}
        for row in extra:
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
            gc = _genre_class(r, args.genre)
            (strict if gc["strict_ok"] else genre_excluded).append(r)
        genre_relaxed = len(strict) < args.limit + 5
        pool_all = strict + (sorted(genre_excluded, key=lambda r: -(r.get("rating") or 0))
                             if genre_relaxed else [])
    else:
        genre_relaxed = False
    # default thresholds, rating first: 3.6+ stars and 200+ reviews; relax stepwise with a note when short
    base_rating = getattr(args, "min_rating", None) or 3.6
    base_reviews = getattr(args, "min_reviews", None)
    base_reviews = 200 if base_reviews is None else base_reviews
    ladder = [(base_rating, base_reviews), (base_rating, 100), (3.5, 100),
              (3.5, 0), (3.4, 0), (3.3, 0), (3.2, 0), (3.0, 0), (0.0, 0)]
    ladder = [x for i, x in enumerate(ladder)
              if x[0] <= base_rating and x[1] <= base_reviews and x not in ladder[:i]]
    threshold, reviews_threshold, pool = base_rating, base_reviews, []
    for th, rv in ladder:
        pool = [r for r in pool_all if (r.get("rating") or 0) >= th
                and (r.get("reviews") or 0) >= rv]
        near = [r for r in pool if not args.budget or
                (r.get("budget_lunch_low") or 10**9) <= args.budget * 2]
        threshold, reviews_threshold = th, rv
        # AYCE-only: food-AYCE places rate lower; keep relaxing until the
        # pool holds enough AYCE candidates, else the hard filter starves
        _ayce_pot = sum(1 for r in pool if r.get("_ayce_candidate")
                        or "吃到飽" in (r.get("name") or "") or "食べ放題" in (r.get("name") or ""))
        if len(pool) >= args.limit + 5 and len(near) >= args.limit and (ayce_mode != "only" or _ayce_pot >= args.limit + 5): break
    threshold_relaxed = (threshold, reviews_threshold) != (base_rating, base_reviews)
    ctx = _score_ctx(pool_all, meal)
    # no-raw: penalize raw-focused places in the first sort (even high-rated sushi
    # does not enter candidates first) and widen the pool so cooked places fill in
    pool.sort(key=lambda r: -(_score(r, args, ctx=ctx) - _raw_penalty(r, None, None, args)[0] - _avoid_penalty(r, None, None, args)))
    if ayce_mode == "only":
        # enrich AYCE candidates first (final ranking still by score)
        pool.sort(key=lambda r: 0 if (r.get("_ayce_candidate") or "吃到飽" in (r.get("name") or "")
                                      or "食べ放題" in (r.get("name") or "")) else 1)
    # ---- progressive first paint (<3s target) ----
    # Search-list data alone (name/rating/reviews/photo/budget/target-day
    # slots) is enough for a real, tappable preview card. Write preview
    # cards + preview-summary.json immediately, then enrich in the
    # background (details/photos/menu/reviews/7-day availability) and
    # overwrite with full cards. Preview rank is provisional: enrichment
    # may re-rank. --preview-only returns here so the agent can present
    # the first card while the full run continues in the background.
    import os as _os
    _os.makedirs(args.out_dir, exist_ok=True)
    _preview = []
    for _i, _r in enumerate(pool[:args.limit], 1):
        _path = _os.path.join(args.out_dir, f"preview-card-{_i}.html")
        _avail = [{"date": args.date, "times": _r.get("available_times") or [],
                   "status": "available" if _r.get("available_times") else "unknown",
                   "reason": None if _r.get("available_times") else "not_checked"}] if args.date else []
        try:
            with open(_path, "w", encoding="utf-8") as _f:
                _f.write(render_card(_i, _r, {}, None, args, _t(args, "closest"), None, _avail))
        except Exception:
            _path = None
        _preview.append({"rank": _i, "name": _r["name"], "rating": _r.get("rating"),
            "reviews": _r.get("reviews"), "price_jpy": _r.get("budget_lunch_low"),
            "available_times": _r.get("available_times") or [], "url": _r["url"],
            "card_html": _path, "hero_photo_url": _r.get("photo_url"),
            "online_booking": True if _r.get("online_booking") else None,
            "score": round(_score(_r, args, ctx=ctx), 1), "stage": "preview"})
    _preview_summary = {"stage": "preview", "provisional_ranking": True,
        "elapsed_s": round(time.monotonic() - _t0, 3),
        "pending": ["details", "photos", "menu", "reviews", "availability_7d", "compare"],
        "rating_threshold_used": threshold, "reviews_threshold_used": reviews_threshold,
        "threshold_relaxed": threshold_relaxed,
        "query": {"lang": _lang(args), "area": args.area, "genre": args.genre,
                  "keyword": args.keyword, "date": args.date, "time": args.time,
                  "people": args.people, "budget": args.budget, "ayce": ayce_mode, "area_fallback": bool(args.area and not getattr(catalog, 'area_known', lambda a: True)(args.area)), "landmark": _landmark, "assumed": [k for k, v in (("people", getattr(args, "people_assumed", False)), ("time", getattr(args, "time_assumed", False))) if v]},
        "genre_filter": {"strict": not genre_relaxed, "relaxed": genre_relaxed,
            "excluded": [{"name": r["name"], "sibling": _genre_class(r, args.genre)["sibling"]} for r in genre_excluded]},
        "restaurants": _preview}
    with open(_os.path.join(args.out_dir, "preview-summary.json"), "w", encoding="utf-8") as _f:
        json.dump(_preview_summary, _f, ensure_ascii=False, indent=2)
    if getattr(args, "preview_only", False):
        return _preview_summary
    _t_search = time.monotonic()
    # fetch cards for the top candidates first, re-rank with real course prices, keep the top limit
    enriched = []
    prefs = _pref_list(args)
    _avail_only = bool(getattr(args, 'available_only', False) and args.date and args.time)
    _cand = 30 if _avail_only else args.limit + 5  # available-only widens so filtering still fills top5+backups
    # AYCE hard filter (only/exclude) needs course data, so enrich in
    # batches until enough matching places are found (food AYCE only;
    # drink-only never counts as food). any = single batch as before.
    # Menu page is the 4th enrich request per candidate. It only decides
    # the card when there is no priced course (menu-set fallback), or when
    # menu text feeds a hard signal (AYCE filter, allergy/avoid/no-raw,
    # preference matching). Default queries fetch it fallback-only.
    _menu_always = (ayce_mode != "any" or bool(prefs) or _no_raw(args)
                    or bool(_avoid_list(args)) or bool(_allergy_list(args)))
    _with_gallery = bool(getattr(args, "with_gallery", False))
    def _enrich(r):
        try:
            return catalog.enrich(r, args.locale, include_gallery=False, meal=meal,
                                  menu_mode="always" if _menu_always else "fallback")
        except TypeError:  # provider without menu_mode support
            try:
                return catalog.enrich(r, args.locale, include_gallery=False, meal=meal)
            except Exception:
                return {"_enrich_failed": True}
        except Exception:
            return {"_enrich_failed": True}
    _want = args.limit + 5
    # Overlap: target-day slots fetch concurrently with enrichment instead
    # of waiting for the stage barrier. Gallery pages (food/interior/
    # exterior = 20 requests) are deferred by default: the detail page
    # already embeds up to 8 hero photos for the strip, and the standalone
    # `gallery` command fetches the rest for a selected restaurant.
    # --with-gallery restores the old in-recommend gallery fetch.
    _food_gallery, _day0_slots, _extra_slots = {}, {}, {}
    _overlap = None
    if ayce_mode == "any" and pool:
        def _food(r):
            try:
                return catalog.gallery(r, args.locale, categories=(1,))
            except Exception:
                return None
        def _day0(r):
            if r.get("available_times"):
                return None  # vacancy search already seeded target-day slots
            if not args.date or not r.get("id") or not getattr(catalog, "availability_slots", None):
                return None
            try:
                return meal_window(catalog.availability_slots(r, args.date, args.people, args.locale), args.time)
            except Exception:
                return None
        def _extra_days(r):
            # Speculative: final top-5 are a subset of these candidates, so
            # probing days 2..N for all of them during enrichment removes
            # the post-ranking availability stage barrier (~2s tail) at the
            # cost of a few tiny JSON probes for backups.
            _days = getattr(args, "availability_days", 2)
            if _days <= 1 or not args.date or not r.get("id") or not getattr(catalog, "availability_slots", None):
                return None
            from datetime import date as _date, timedelta as _td
            out = {}
            for _off in range(1, _days):
                _day = (_date.fromisoformat(args.date) + _td(days=_off)).isoformat()
                try:
                    out[_day] = meal_window(catalog.availability_slots(r, _day, args.people, args.locale), args.time)
                except Exception:
                    out[_day] = None
            return out
        _overlap = ThreadPoolExecutor(max_workers=12)
        _cands = pool[:_cand]
        _extra_futs = {r.get("id") or r["url"]: _overlap.submit(_extra_days, r) for r in _cands}
        _food_futs = ({r.get("id") or r["url"]: _overlap.submit(_food, r) for r in _cands}
                      if _with_gallery else {})
        _day0_futs = {r.get("id") or r["url"]: _overlap.submit(_day0, r) for r in _cands}
    _batch_starts = list(range(0, min(len(pool), 48), 12)) if (ayce_mode != "any" or _avail_only) else [0]
    _kept = 0
    for _bs in _batch_starts:
        candidates = pool[_bs:_bs + (_cand if (ayce_mode == "any" and not _avail_only) else 12)]
        if not candidates:
            break
        with ThreadPoolExecutor(max_workers=12) as ex:
            infos = list(ex.map(_enrich, candidates))
        for r, info in zip(candidates, infos):
            _offer = _ayce_offer(info, None, r.get("name"))
            if ayce_mode == "only" and not _offer["food"]:
                continue  # hard filter: ranking contains ONLY food-AYCE places
            if ayce_mode == "exclude" and (_offer["food"] or info.get("_enrich_failed")):
                continue  # hard filter; unknown (enrich failed) is not compliant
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
            price = (course.get("price_jpy") if course else None) or r.get("budget_lunch_low")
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
            enriched.append((r, info, course, price, _sc, _matches, _bonus, _raw_pen, _raw_ri, _avoid_infos, _nb_pen))
        if ayce_mode != "any" and not _avail_only and len(enriched) >= _want:
            break
    # relaxed sibling cuisines only fill ranks after strict places, never
    # outrank them (spec: excluded from top 10, disclosed when mixed in)
    enriched.sort(key=lambda x: (0 if not args.genre or _genre_class(x[0], args.genre)["strict_ok"] else 1, -x[4]))
    if _overlap is not None:
        _food_gallery = {k: f.result() for k, f in _food_futs.items()}
        _day0_slots = {k: f.result() for k, f in _day0_futs.items()}
        _extra_slots = {k: f.result() for k, f in _extra_futs.items()}
        _overlap.shutdown()
    _t_enrich = time.monotonic()
    summaries = _load_summaries(getattr(args, "review_summaries", None))
    os.makedirs(args.out_dir, exist_ok=True)
    summary = {"stage": "full", "preview_elapsed_s": _preview_summary["elapsed_s"], "query": {"lang": _lang(args), "area": args.area, "genre": args.genre, "date": args.date,
               "time": args.time, "people": args.people, "budget": args.budget, "prefer_view": bool(getattr(args, "prefer_view", False)), "preferences": prefs, "allergies": _allergy_list(args), "no_raw": _no_raw(args), "avoid_foods": _avoid_list(args), "ayce": ayce_mode, "area_fallback": bool(args.area and not getattr(catalog, 'area_known', lambda a: True)(args.area)), "landmark": _landmark, "assumed": [k for k, v in (("people", getattr(args, "people_assumed", False)), ("time", getattr(args, "time_assumed", False))) if v]},
               "genre_filter": {"strict": not genre_relaxed, "relaxed": genre_relaxed,
                   "excluded": [{"name": r["name"], "primary_genre": _genre_class(r, args.genre)["primary"],
                                 "sibling": _genre_class(r, args.genre)["sibling"]} for r in genre_excluded],
                   "note": ("strict cuisine pool could not fill ranks; sibling cuisines mixed in and must be disclosed"
                            if genre_relaxed else "sibling cuisines excluded from ranking")},
               "ayce_filter": {"mode": ayce_mode,
                   "note": {"only": "hard filter: only food all-you-can-eat (食べ放題) places; drink-only does not count",
                            "exclude": "hard filter: food all-you-can-eat places excluded; drink-only may remain and is labeled",
                            "any": "mixed display; AYCE places labeled in summary pills (eat/drink/both)"}[ayce_mode]},
               "more_restaurants": [], "rating_threshold_used": threshold, "reviews_threshold_used": reviews_threshold, "threshold_default": {"min_rating": base_rating, "min_reviews": base_reviews}, "threshold_relaxed": threshold_relaxed,  "threshold_note": (f"default {base_rating} stars/{base_reviews} reviews not met; relaxed to {threshold} stars/{reviews_threshold} reviews" if threshold_relaxed else f"meets default {base_rating} stars/{base_reviews} reviews"), "score_ctx": {"mean_rating": round(ctx["mean_rating"],3), "price_median": ctx["price_median"], "bayes_m": 100, "view_bonus": VIEW_BONUS if getattr(args, "prefer_view", False) else 0, "preference_bonus_cap": PREF_BONUS_CAP}, "restaurants": []}
    _filtered_no_vacancy = 0
    if _avail_only:
        def _has_slot(item):
            r = item[0]; key = r.get("id") or r["url"]
            times = r.get("available_times") or _day0_slots.get(key) or []
            return args.time in times
        _before = len(enriched); enriched = [x for x in enriched if _has_slot(x)]
        _filtered_no_vacancy = _before - len(enriched)
    summary["available_only"] = _avail_only
    summary["filtered_no_vacancy"] = _filtered_no_vacancy
    emitted = enriched[:args.limit + 5]
    # Layer 2: free text is translated by the agent in ONE batch, never by
    # trusting Tabelog's machine translation. Collect every visible string
    # not already in the seed/local cache into strings-to-translate.json;
    # SKILL.md requires translating it before full cards are presented.
    _items = []
    for _r, _info, _course, *_rest in emitted:
        if _course: _items.append((_course.get("name"), "course"))
        for _c in (_info.get("courses") or [])[:10]: _items.append((_c.get("name"), "course"))
        for _m in ((_info.get("lunch_menu") or [])[:10] + (_info.get("menu") or [])[:10]):
            _items.append((_m.get("name"), "menu_item"))
        for _x in (_info.get("reviews_recent") or [])[:3]:
            _items.append((_x.get("title"), "review_title"))
    _pending, _tstats = collect_pending(_items, _lang(args))
    _lint = []
    for _r, _info, _course, *_rest in emitted:
        _lint += lint_text(render_access(_info.get("access"), _lang(args)), _lang(args), "access")
        _lint += lint_text(render_station((_r.get("area_genre") or "").split("/")[0], _lang(args)), _lang(args), "station")
    _pending_path = os.path.join(args.out_dir, "strings-to-translate.json")
    with open(_pending_path, "w", encoding="utf-8") as _f:
        json.dump({"lang": _lang(args), "glossary": glossary(_lang(args)),
                   "instructions": "Translate every source into lang in one batch; "
                   "proper nouns (place/station/line/restaurant names) stay in "
                   "original kanji. Return {source: translation} or {id: translation} "
                   "and run render-translations before presenting full cards.",
                   "stats": _tstats, "strings": _pending}, _f, ensure_ascii=False, indent=2)
    # Availability (2-day preview) does not change ranking and is independent
    # per restaurant: prefetch concurrently before rendering. Gallery is
    # deferred by default (see above).
    def _prefetch(item):
        idx, (r, info, *_rest) = item
        gallery_status = "loaded" if _with_gallery else "deferred"
        _key = r.get("id") or r["url"]
        _pre = _food_gallery.get(_key)
        photos = {}
        try:
            if not _with_gallery:
                pass  # hero photos from detail fill the strip; gallery on demand
            elif idx <= args.limit:
                photos = catalog.gallery(
                    r, args.locale,
                    categories=(3, 4) if _pre else (1, 3, 4))
                if _pre:
                    photos = {**_pre, **{k: v for k, v in photos.items()
                                         if k != "food_photo_urls"}}
            elif _pre:
                photos = _pre
            else:
                photos = catalog.gallery(r, args.locale, categories=(1,))
            info = {**info, **{key: photos[key] for key in (
                "food_photo_urls", "restaurant_photo_url", "interior_photo_urls", "exterior_photo_urls")
                if key in photos}}
        except (OSError, ValueError):
            gallery_status = "unavailable" if _with_gallery else "deferred"
            if _pre:
                info = {**info, **{key: _pre[key] for key in (
                    "food_photo_urls",) if key in _pre}}
        if _day0_slots.get(_key):
            r["available_times"] = _day0_slots[_key]
        online = _online_booking(info, r)
        _spec = _extra_slots.get(_key)
        if idx <= args.limit and online is not False and _spec is not None and args.date:
            from datetime import date as _date, timedelta as _td
            _days = getattr(args, "availability_days", 2)
            avail7 = []
            for _off in range(_days):
                _day = (_date.fromisoformat(args.date) + _td(days=_off)).isoformat()
                if _off == 0:
                    _times = r.get("available_times") or []
                    _probed = _day0_slots.get(_key) is not None
                    avail7.append({"date": _day, "times": _times,
                                   "status": "available" if _times else "unknown",
                                   "reason": None if _times else
                                   ("no_slots_listed" if _probed else "not_checked")})
                else:
                    _times = _spec.get(_day)
                    avail7.append({"date": _day, "times": _times or [],
                                   "status": "available" if _times else "unknown",
                                   "reason": None if _times else
                                   ("provider_error" if _times is None else "no_slots_listed")})
        else:
            avail7 = _availability_7d(r, args, catalog, probe=idx <= args.limit and online is not False)
        if online is False:
            avail7 = [{**a, "times": [], "status": "unsupported", "reason": "no_online_booking"}
                      for a in avail7]
        return info, gallery_status, avail7
    with ThreadPoolExecutor(max_workers=12) as ex:
        prefetched = list(ex.map(_prefetch, enumerate(emitted, 1)))
    _t_prefetch = time.monotonic()
    for i, ((r, info, course, price, score, pref_matches, pref_bonus, raw_pen, raw_ri, avoid_infos, nb_pen),
            (info, gallery_status, avail7)) in enumerate(zip(emitted, prefetched), 1):
        reasons = []
        if args.budget and price and price <= args.budget: reasons.append(_t(args, "within"))
        if args.time and args.time in (r.get("available_times") or []): reasons.append(_t(args, "bookable", t=args.time))
        if (r.get("rating") or 0) >= 3.6: reasons.append(_t(args, "rating35"))
        reason = "、".join(reasons) or _t(args, "closest")
        path = os.path.join(args.out_dir, f"recommend-card-{i}.html")
        online_booking = _online_booking(info, r)
        with open(path, "w", encoding="utf-8") as f:
            f.write(render_card(i, r, info, course, args, reason, summaries.get(str(i)) or summaries.get(r['name']), avail7))
        (summary["restaurants"] if i <= args.limit else summary["more_restaurants"]).append({
            "rank": i, "name": r["name"], "rating": r.get("rating"), "reviews": r.get("reviews"),
            "price_jpy": price, "plan": course["name"] if course else None, "recommended_plan": course["name"] if course else None, "booking_plan_default": "seat_only", "plan_source": (course.get("source") if course else None) or ("online_course" if course else None),
            "available_times": [] if _online_booking(info, r) is False else (r.get("available_times") or []), "availability_7d": avail7,
            "score": max(0.0, min(100.0, score)), "enrich_failed": bool(info.get("_enrich_failed")), "online_booking": _online_booking(info, r), "online_booking_penalty": nb_pen, "quality_tags": _quality_tags(r), "weighted_rating": round(_bayes_rating(r, ctx["mean_rating"]),3),  "score_breakdown": {k: round(v,3) for k,v in _score_parts(r, args, (_meal_budget_low(r, meal) or price) if (course and course.get("source")=="menu_fallback") else price, ctx, info).items()}, "score_weights": SCORE_WEIGHTS, "awards": info.get("awards") or [], "reason": reason, "url": r["url"], "booking_url": info.get("booking_url"),
            "card_html": path, "gallery_status": gallery_status, "menu_url": info.get("menu_url"), "official_url": info.get("official_url"), "official_menu_url": info.get("official_menu_url"), "phone": info.get("telephone"), "access": render_access(info.get("access"), _lang(args)), "access_info": parse_access(info.get("access")),
            "photo_urls": _dedup_photos(([info.get("hero_photo_url")] if info.get("hero_photo_url") else []) + (info.get("food_photo_urls") or []))[:5],
            "all_you_can_eat": _ayce_offer(info, course, r.get("name"))["food"],
            "ayce": _ayce_offer(info, course, r.get("name")),
            "ayce_food": _ayce_offer(info, course, r.get("name"))["food"],
            "ayce_drink": _ayce_offer(info, course, r.get("name"))["drink"],
            "genre_primary": _genre_class(r, args.genre, info)["primary"],
            "genre_tokens": _genre_class(r, args.genre, info)["tokens"],
            "genre_sibling": _genre_class(r, args.genre, info)["sibling"],
            "child_warning": _child_warning(info, course), "courses": [{"name": c.get("name"), "price_jpy": c.get("price_jpy"), "all_you_can_eat": _is_ayce(c.get("name"), c.get("summary")), "ayce": _ayce_info(c.get("name"), c.get("summary"))} for c in (info.get("courses") or [])[:10]],
            "lunch_menu": [{"name": m.get("name"), "price_jpy": m.get("price_jpy")} for m in (info.get("lunch_menu") or [])[:10]],
            "review_excerpts": [{"title": x.get("title"), "rating": x.get("rating"),
                "visit": x.get("visit"), "excerpt": x.get("excerpt") or ""}
                for x in (info.get("reviews_recent") or [])[:3]],
            "address": info.get("address"), "station": render_station((r.get("area_genre") or "").split("/")[0].strip(), _lang(args)),
            "distance_m": _dist(r), "hero_photo_url": info.get("hero_photo_url") or r.get("photo_url"),
            "pills": _review_pills(info, course, prefs, r.get("name")), "view": _view_info(info, course), "vegetarian": _veg_info(info, course), "preferences_matched": pref_matches, "preference_bonus": pref_bonus, "allergy_warnings": _allergy_warnings(info, course, _allergy_list(args)), "allergy_booking_note_ja": _allergy_booking_note_ja(_allergy_list(args)), "raw_food": {**raw_ri, "penalty": raw_pen}, "no_raw_booking_note_ja": _no_raw_booking_note_ja(args), "avoid_foods": avoid_infos, "avoid_booking_note_ja": _avoid_booking_note_ja(args), "service_charge": _service_charge(info, course), "house_rules": _house_rules(info, course), "payment": _payment_info(info, args.genre, r.get("name")),
            "review_summary": _translate_text(summaries.get(str(i)) or summaries.get(r['name']), _lang(args)),
            "meal_service": _meal_service(r, info), "meal_match": _meal_service(r, info) not in ("only_lunch","only_dinner") or _meal_service(r, info) == "only_" + meal, "card_binding": "confirm_at_booking", "needs_jp_confirm": ([] if _online_booking(info, r) is False else ["card_binding_or_prepay", "cancellation_policy", "final_course_and_total", "meal_service"]) + (["allergy_confirmation"] if _allergy_list(args) else []) + (["raw_food_confirmation"] if _no_raw(args) else []) + (["avoided_ingredient_confirmation"] if _avoid_list(args) else []) + (["service_charge_confirmation"] if _service_charge(info, course)["has_service_charge"] is None else []) + (["house_rules_confirmation"] if _house_rules(info, course) else []) + (["payment_confirmation"] if _payment_info(info, args.genre, r.get("name"))["cash_warning"] else [])})
    summary["translation"] = {**_tstats, "pending_file": _pending_path,
        "lint_warnings": _lint,
        "note": "pending strings must be batch-translated by the agent and injected "
                "with render-translations before full cards are presented; cache "
                "(seed+local) only saves tokens, correctness comes from that step"}
    summary["elapsed_s"] = round(time.monotonic() - _t0, 3)
    summary["stage_elapsed_s"] = {
        "search_and_preview": round(_t_search - _t0, 3),
        "enrich": round(_t_enrich - _t_search, 3),
        "gallery_availability": round(_t_prefetch - _t_enrich, 3),
        "render": round(time.monotonic() - _t_prefetch, 3)}
    spath = os.path.join(args.out_dir, "recommend-summary.json")
    with open(spath, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    summary["summary_json"] = spath
    # Compare card is deferred by default (Wayne: put it in the options,
    # generate only when tapped). It is local rendering, so deferring
    # saves presentation/token cost, not network time; pick-for-me is
    # still computed here because the options need it immediately.
    summary["pick"] = pick_for_me(summary.get("restaurants"))
    summary["compare_html"] = None
    summary["compare_deferred"] = not bool(getattr(args, "with_compare", False))
    if getattr(args, "with_compare", False):
        try:
            summary["compare_html"], summary["pick"] = write_compare(summary, args.out_dir, args)
        except Exception:
            pass
    summary["deferred"] = {
        "gallery": not _with_gallery,
        "compare": summary["compare_deferred"],
        "availability_days": getattr(args, "availability_days", 2),
        "note": "gallery/compare/7-day availability are on-demand: "
                "`gallery --url <url>`, `compare --summary <summary>`, "
                "`vacancy --days 7` for the selected restaurant"}
    _stats = getattr(catalog, "http_stats", None)
    if callable(_stats):
        try:
            summary["http_stats"] = _stats()
        except Exception:
            pass
    # rewrite summary so deferred/pick/http_stats land in the file too
    with open(spath, "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in summary.items() if k != "summary_json"},
                  f, ensure_ascii=False, indent=2)
    return summary
