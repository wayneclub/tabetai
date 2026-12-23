"""Read shortlist details, assess menus and apply one host choice."""

import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from typing import Callable

from tabetai.application.dietary import needs
from tabetai.application.host.card_assist import combined_choice, needs_check, screen
from tabetai.application.integration.combined import distinct
from tabetai.domain.discovery_rank import diversify
from tabetai.domain.ranking import (
    _meal_budget_low,
    _pick_course,
    _pick_menu_fallback,
    _score,
)
from tabetai.domain.regional import meal_compatible
from tabetai.domain.signals import (
    _avoid_info,
    _avoid_list,
    _ayce_info,
    _ayce_offer,
    _no_booking_penalty,
    _no_raw,
    _online_booking,
    _pref_bonus,
    _pref_list,
    _pref_matches,
    _raw_penalty,
)
from tabetai.domain.values import card_photos
from tabetai.localization.i18n import _lang

from .candidates import Candidates
from .plan import Run


SLOT_WAIT_S = 1.0  # for seat calendars, after the detail pages have arrived


@dataclass
class Selection:
    enriched: list
    checked: object
    assess: Callable
    menu_reads: dict
    combined_reply: object
    selection_time: float
    enrichment_elapsed: float


def enrich(run: Run, candidates: Candidates):
    args = run.args
    catalog = run.catalog
    background = run.background
    selector = run.selector
    assist = run.assist
    chosen = run.chosen
    first_rank = run.first_rank
    prepare_photos = run.prepare_photos
    plan = candidates.plan
    shortlist, meal = plan.shortlist, plan.meal
    pool, unread = candidates.pool, candidates.unread
    combined, ranks_ten = candidates.combined, candidates.ranks_ten
    requested_meal, ayce_mode = candidates.requested_meal, candidates.ayce_mode
    direction, regional = candidates.direction, candidates.regional
    speculative, ctx = candidates.speculative, candidates.ctx
    read_slots, matches_slot = candidates.read_slots, candidates.matches_slot
    cuisine_match, quality_band = candidates.cuisine_match, candidates.quality_band
    selection_time, combined_reply = candidates.selection_time, None
    read = []
    enriched, checked = [], None
    enrichment_started = time.monotonic()
    candidate_count = 0
    prefs = _pref_list(args)
    # AYCE hard filter (only/exclude) needs course data, so enrich in
    # batches until enough matching places are found (food AYCE only;
    # drink-only never counts as food). any = single batch as before.
    # Keep the image queue available for the final five on large text batches.
    early_photos = (
        None if (combined or chosen) and len(pool) > args.limit + (2 if combined else 0) else prepare_photos
    )
    # The leading places are nearly always chosen. A spare gets photos once it is.
    leading = {r["url"] for r in pool[: args.limit]}

    # Menus on a page already in the user's language need no host translation,
    # so they load while the host decides. A meal filter needs them up front.
    # Diet evidence also comes from the menu.
    menus_can_wait = (
        combined
        and not requested_meal
        and not plan.menu_required
        and _lang(args) in {"tw": ("zh-TW", "zh-CN"), "en": ("en",)}.get(args.locale, ())
    )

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
                    info = {
                        **info,
                        "_menus_deferred": False,
                        "menu_status": "loaded",
                        "menu_scope": "online_courses",
                    }
                elif not menus_can_wait or r.get("category_unclear"):
                    info = {
                        **info,
                        **catalog.menus(r, args.locale, info),
                        "menu_scope": "provider_menu" if info.get("_directory_only") else "courses_and_menu",
                    }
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
            found.update(
                courses=catalog.courses(r, args.locale),
                _courses_deferred=False,
                data_sources={**info.get("data_sources", {}), "courses": "course_list"},
            )
            if plan.can_defer_menu(r, {**info, **found}):
                return {
                    **found,
                    "_menus_deferred": False,
                    "menu_status": "loaded",
                    "menu_scope": "online_courses",
                }
        return {**found, **catalog.menus(r, args.locale, {**info, **found})}

    def _read_candidates(rows):
        """Load the candidates. A stalled backup may miss the decision, the leading rows never do."""
        executor = ThreadPoolExecutor(max_workers=8)
        try:
            reads = [executor.submit(_enrich, row) for row in rows]
            if combined and not args.date and args.limit + 1 < len(rows) <= args.limit + 2:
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

    def _read_spares(count, tried, failed):
        """Read the next `count` places that no earlier batch tried."""
        spare = [r for r in pool if r["url"] not in tried and r.get("provider") not in failed][:count]
        if not spare:
            return []
        tried.update(r["url"] for r in spare)
        read_slots(spare)
        return _read_candidates(spare)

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
            course = _pick_menu_fallback(
                info,
                meal,
                args.budget,
                _meal_budget_low(r, meal),
                no_raw=_no_raw(args),
                avoid=_avoid_list(args),
            )
        price = (course.get("price_jpy") if course else None) or _meal_budget_low(r, meal)
        # a menu-fallback price is an a-la-carte price (e.g. sirloin at 14,300 yen)
        # and does not represent lunch spend, so ranking uses the lunch-budget low
        # end instead of letting the fallback item drag a top-rated place down;
        # the card still shows the fallback item's real price
        _score_price = (
            (_meal_budget_low(r, meal) or price)
            if (course and course.get("source") == "menu_fallback")
            else price
        )
        _sc = _score(r, args, _score_price, ctx, info)
        _matches = _pref_matches(info, course, prefs)
        _bonus = _pref_bonus(_matches)  # matched adds, unmatched never subtracts; no hard filter
        _raw_pen, _raw_ri = _raw_penalty(r, info, course, args)
        _avoid_infos = _avoid_info(r, info, course, _avoid_list(args))
        _avoid_pen = sum(x["penalty"] for x in _avoid_infos)
        _nb_pen = _no_booking_penalty(info, r)
        _sc = round(
            _sc + _bonus - _raw_pen - _avoid_pen - _nb_pen, 1
        )  # raw/avoided/no-online-booking penalties
        return (r, info, course, price, _sc, _matches, _bonus, _raw_pen, _raw_ri, _avoid_infos, _nb_pen)

    shown = getattr(args, "shown_places", None) or ()

    def _prefer(row):
        """Of one restaurant's pages: a confirmed seat first, then the main platform."""
        return bool(args.date and matches_slot(row)), not row.get("unrated")

    _want = plan.target_count
    _batch_starts = [0] if ayce_mode == "any" else list(range(0, min(len(pool), 48), 12))
    _kept = 0
    for _bs in _batch_starts:
        batch = (
            pool
            if combined or chosen
            else pool[_bs : _bs + (plan.candidate_count if ayce_mode == "any" else 12)]
        )
        if not batch:
            break
        if ayce_mode == "any":
            batch = batch + candidates.probes
        read = _read_candidates(batch)
        failed, tried = set(), {r["url"] for r in batch}
        if not combined and not chosen and ayce_mode == "any":
            # A page that could not be read elsewhere must not take a card from the next place.
            failed = {r["provider"] for r, info in read if r.get("unrated") and info.get("_enrich_failed")}
            lost = sum(r.get("unrated", False) and bool(info.get("_enrich_failed")) for r, info in read)
            read += _read_spares(lost, tried, failed)
        if args.date and not combined and not chosen:
            # Order by the seat calendars. One that is still loading counts as unconfirmed.
            deadline = time.monotonic() + SLOT_WAIT_S
            for r, _ in read:
                candidates.confirmed_days(r, max(0, deadline - time.monotonic()))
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
        if not chosen:
            found = len(enriched)
            enriched = distinct(enriched, prefer=_prefer, shown=shown)
            if not combined and ayce_mode == "any" and len(enriched) < found:
                # The next places fill the cards that a repeated restaurant would have taken.
                spare = _read_spares(found - len(enriched), tried, failed)
                candidate_count += len(spare)
                enriched = distinct(
                    enriched + [_assess(r, info) for r, info in spare
                     if not direction or meal_compatible(r, requested_meal, info)],
                    prefer=_prefer,
                    shown=shown,
                )
        if ayce_mode != "any" and len(enriched) >= _want:
            break
    # relaxed sibling cuisines only fill ranks after strict places, never
    # outrank them (spec: excluded from top 10, disclosed when mixed in)
    if chosen:
        enriched = [item for item in enriched if not item[1].get("_enrich_failed")]
        if not enriched:
            raise next(iter(causes.values()), OSError("Restaurant pages unavailable"))
        enriched = distinct(enriched, prefer=_prefer, shown=shown)
        if not enriched:
            raise ValueError("The remaining places were already shown")
        if assist and needs_check(chosen, args):
            enriched, _, checked = screen(
                enriched, args.limit, assist, args, _lang(args), "text", "reply", first_rank
            )
            if not enriched:
                raise ValueError("None of the remaining places fit what the user can eat")
    elif not selector and enriched and all(x[0].get("reputation") for x in enriched):
        enriched = diversify(
            enriched,
            lambda x: x[0],
            lambda x: x[4],
            lambda x: (
                bool(x[1].get("_enrich_failed")),
                plan.budget_rank(x[0]),
                not cuisine_match(x[0]),
                bool(args.date and (not matches_slot(x[0]) or _online_booking(x[1], x[0]) is False)),
            ),
            plan.output_count,
        )
    elif not selector:
        enriched.sort(
            key=lambda x: (
                bool(x[0].get("regional_dish")),
                0 if cuisine_match(x[0]) else 1,
                quality_band(x[0]) == "local_alternative",
                bool(args.date and (not matches_slot(x[0]) or _online_booking(x[1], x[0]) is False)),
                -x[4],
            )
        )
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
            for row, info, *_ in enriched[: args.limit]:
                prepare_photos(card_photos(info, row.get("photo_url")))
        # A backup that missed the decision is still a choice.
        read_urls = {row["url"] for row, _ in read}
        unread = [row for row in pool if row["url"] not in read_urls] + unread
        enriched, combined_reply = combined_choice(
            enriched,
            args.limit,
            direction,
            assist,
            args,
            _lang(args),
            **({"listed": unread, "load": load_choices} if ranks_ten else {}),
        )
        regional["selection"] = "host_once"
        selection_time = time.monotonic() - start

    candidates.summary["discovery"].update(
        enriched_candidates=candidate_count,
        ranked_candidates=len(enriched),
        deferred_menus=sum(bool(item[1].get("_menus_deferred")) for item in enriched),
    )
    return Selection(
        enriched, checked, _assess, menu_reads, combined_reply, selection_time, enrichment_elapsed
    )
