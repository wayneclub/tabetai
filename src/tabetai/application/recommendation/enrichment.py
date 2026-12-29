"""Read shortlist details, assess menus and apply one host choice."""

import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from typing import Callable

from tabetai.domain.platforms import MAP_SOURCE
from tabetai.application.dietary import needs
from tabetai.application.host.card_assist import MENTIONS_S, combined_choice, needs_check, screen, start_mentions, words_of
from tabetai.application.integration.combined import completed, distinct
from tabetai.application.search.discovery import classify_slot
from tabetai.domain.cuisines import dish_names
from tabetai.domain.context_fit import context_bonus
from tabetai.domain.course_rules import exclusion, pick_course
from tabetai.domain.food_hours import at_visit
from tabetai.domain.market_food import listing_matcher, menu_evidence
from tabetai.domain.ranking import (
    _meal_budget_low,
    _pick_menu_fallback,
    _score,
)
from tabetai.domain.awards import held, with_text_honours
from tabetai.domain.regional import meal_compatible
from tabetai.domain.signals import (
    _allergy_list,
    _avoid_info,
    _avoid_list,
    _ayce_info,
    _ayce_offer,
    _no_raw,
    _online_booking,
    _pref_bonus,
    _pref_list,
    DIET_SEARCHES,
    _pref_matches,
    _raw_penalty,
)
from tabetai.domain.values import budget_low, card_photos
from tabetai.localization.i18n import _lang

from .candidates import Candidates, order_candidates, group, seat_rank
from .plan import Run


OVER_BUDGET_SPARES = 2  # places read in one more round when a page shows only dearer courses
SLOT_WAIT_S = 1.0  # for seat calendars, after the detail pages have arrived
SEATS_S = 2.0  # for seats still missing once the pages are read. The lookups start with the lists, long before
SEATS_ASKED = 15  # places whose booking pages are asked, about twice the ones read


@dataclass
class Selection:
    enriched: list
    checked: object
    assess: Callable
    menu_reads: dict
    combined_reply: object
    selection_time: float
    enrichment_elapsed: float
    links: dict


def _batch_options(args, pool, read_urls, unread, load):
    """Keep late backups in pool order without waiting or overriding visit and diet priorities."""
    order = {}
    if not args.date and not needs(args) and any(r["url"] not in read_urls for r in pool):
        order = {r["url"]: i for i, r in enumerate(pool[args.limit:])}
    return {"listed": unread, "load": load, "backup_order": order}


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
    meal = plan.meal
    pool, unread = candidates.pool, candidates.unread
    combined, ranks_ten = candidates.combined, candidates.ranks_ten
    requested_meal, ayce_mode = candidates.requested_meal, candidates.ayce_mode
    direction, regional = candidates.direction, candidates.regional
    ctx = candidates.ctx
    read_slots, matches_slot = candidates.read_slots, candidates.matches_slot
    cuisine_match, quality_band = candidates.cuisine_match, candidates.quality_band
    selection_time, combined_reply = candidates.selection_time, None
    read = []

    def diversify(*values):
        audit = {}
        result = order_candidates(args, *values, report=audit)
        if audit:
            candidates.summary["discovery"]["variation"] = audit
        return result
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

    reader = candidates.reader
    reader.on_photos = early_photos
    reader.leading = leading
    reader.photos_for = lambda row: not combined or row["url"] in leading
    causes, menus_can_wait, _enrich = reader.causes, reader.menus_can_wait, reader.read

    def _remaining(r, info):
        """Course and menu pages that load while the host decides."""
        found = {"menu_scope": "provider_menu"}
        if info.get("_courses_deferred"):
            found.update(
                courses=reader.course_result(r),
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
        return {**found, **reader.menu_result(r, {**info, **found})}

    mentions = {}  # by url: what reviews say about the wish

    def _order_shops(rows):
        """Keep the same mixed shops, and let Ikyu take those pages in mix-rank order."""
        if combined and callable(order := getattr(catalog, "order_shop_reads", None)):
            order(rows)

    def _finish_shops(rows):
        if combined and callable(done := getattr(catalog, "finish_shop_reads", None)):
            done(rows)

    def _read_candidates(rows):
        """Load the candidates. A stalled backup may miss the decision, the leading rows never do."""
        executor = ThreadPoolExecutor(max_workers=8)
        reads = []
        try:
            _order_shops(rows)
            reads = [executor.submit(_enrich, row) for row in rows]
            if combined and not mentions and (words := words_of(args)) and hasattr(catalog, "review_mentions"):
                listed = {row["url"]: row for row in [*pool, *unread]}
                mentions.update(start_mentions(
                    list(listed.values()), words, lambda url, words: catalog.review_mentions(url, args.locale, words)))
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
            _finish_shops([row for row, read in zip(rows, reads) if read.cancelled()])

    def _spares(count, tried, failed):
        """The next `count` places that no earlier batch tried."""
        return [r for r in pool if r["url"] not in tried and r.get("provider") not in failed][:count]

    def _read_spares(count, tried, failed):
        spare = _spares(count, tried, failed)
        if not spare:
            return []
        tried.update(r["url"] for r in spare)
        read_slots(spare)
        return _read_candidates(spare)

    def _assess(r, info):
        if info.get("courses"):  # what this visit can book comes first, wherever the list is cut
            info["courses"] = sorted(info["courses"], key=lambda c: bool(exclusion(c, *plan.visit)))
        _courses = info.get("courses") or []
        if ayce_mode == "only":
            _ac = [c for c in _courses if _ayce_info(c.get("name"), c.get("summary"))["food"]]
            _courses = _ac or _courses
        elif ayce_mode == "exclude":
            _nc = [c for c in _courses if not _ayce_info(c.get("name"), c.get("summary"))["food"]]
            _courses = _nc or _courses
        eats = {
            "allergy": _allergy_list(args),
            "avoid": _avoid_list(args),
            "no_raw": _no_raw(args),
            "vegetarian": "vegetarian" in prefs,
        }
        usual = budget_low(r.get(f"budget_{meal}"))
        course = pick_course(_courses, meal, args.budget, *plan.visit, usual=usual,
                             dish=getattr(args, "dish", None) or dish_names(args.genre),
                             drinks="ayce_drink" in prefs, **eats)
        if not course:  # no online course: menu-set fallback, handled for the user
            course = _pick_menu_fallback(
                info,
                meal,
                args.budget,
                _meal_budget_low(r, meal),
                **eats,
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
        _texts = " ".join(str(x) for x in [
            info.get("remarks"),
            *((rev.get("title"), rev.get("excerpt")) for rev in info.get("overview_reviews") or ()),
            *(c.get("name") for c in _courses),
        ] if x)
        info["honours"] = with_text_honours(held(r, info), _texts)
        _champion = any(h["kind"] in ("champion", "best_bars") for h in info["honours"] or ())
        info["champion_counted"] = _champion
        _sc = _score(r, args, _score_price, ctx, info)
        _matches = _pref_matches(info, course, prefs)
        _bonus = _pref_bonus(_matches)  # matched adds, unmatched never subtracts; no hard filter
        _raw_pen, _raw_ri = _raw_penalty(r, info, course, args)
        _avoid_infos = _avoid_info(r, info, course, _avoid_list(args))
        _avoid_pen = sum(x["penalty"] for x in _avoid_infos)
        # No-online-booking is not a score penalty: quality ranking stays
        # honest, the card warns, and pick-for-me already prefers a
        # bookable place. Demoting the score to keep it off the top
        # conflates how good a place is with how it takes reservations.
        # A competition title also adds a flat bonus: the awards component
        # alone (5% weight) would move it by about a point, invisible next
        # to the honour it represents.
        _sc = round(_sc + _bonus + (2.0 if _champion else 0) - _raw_pen - _avoid_pen, 1)
        return (r, info, course, price, _sc, _matches, _bonus, _raw_pen, _raw_ri, _avoid_infos)

    shown = getattr(args, "shown_places", None) or ()
    # A later batch asks again, because it also reads the courses there.
    links = {} if chosen and getattr(args, "also_courses", False) else reader.links

    def _look_elsewhere(found):
        """Look for the likely winners' other booking pages while seats and menus load.

        A shop page can take longer than the short wait at the end. A list that has
        not arrived yet could still hold a match, so then the search waits for the end."""
        found = list(found)
        if run.google and not chosen:
            # Muse may pick from further down the list. Start every read candidate
            # now, so a fast choice still has time for the rating and histogram.
            for r, info in found:
                run.google.start(r, info)
        # Other partner lookups start with the pages (Korea) or in preparation, after the final selection.
        if not run.others or chosen or getattr(run.others, "partners", None) or "late" in run.others.report().values():
            return
        for r, info in [x for x in found if not x[1].get("_enrich_failed")][: plan.output_count]:
            if r["url"] not in links:
                links[r["url"]] = background.submit(run.others.matches, r, info, args.locale)

    seats_asked, spare_rows = {}, []  # lookups by url, and the asked places below the ones read

    def _ask_seats(row, info):
        if args.date and args.people and run.others and not row.get("available_times") and row["url"] not in seats_asked:
            clock = args.time or ("19:00" if getattr(args, "meal", None) == "dinner" else "12:00")
            seats_asked[row["url"]] = run.seat_pool.submit(
                run.others.seat_times, row, info, args.locale, args.date, args.people, clock)

    def _fits(times):
        return classify_slot([{"available_times": times}], args.time)[0] == "available"

    def _start_seats():
        """Ask booking pages while the restaurant pages load, further down the list than those are read.

        Only rows that need nothing from their page: the platform sells the seats itself, or Google
        names the place exactly. A place below the ones read that has a seat gets its page read at once."""
        if not (args.date and args.people and run.others):
            return
        in_pool = {row["url"] for row in pool}
        below = sorted((row for row in unread if row["url"] not in in_pool),
                       key=lambda row: (candidates.tier(row), -(row.get("reputation") or {}).get("quality", 0)))
        rows = [row for row in [*pool, *below]
                if run.others.sells_seats(row) or run.others.partners and row.get("provider") == MAP_SOURCE]
        for row in rows[:SEATS_ASKED]:
            _ask_seats(row, {})
            if row["url"] in in_pool or row["url"] not in seats_asked:
                continue
            spare_rows.append(row)

            def read(done, row=row):
                if not done.cancelled() and not done.exception() and _fits(done.result()) and seat_rank(row, True) == 0:
                    try:
                        reader.start(row)
                    except RuntimeError:
                        pass  # the search has ended

            seats_asked[row["url"]].add_done_callback(read)

    def _seated_spares(room, deadline):
        """Places from further down that have a seat, with their pages, to fill the cards nobody else can."""
        found = []
        if room > 0:
            wait([seats_asked[row["url"]] for row in spare_rows], timeout=max(0, deadline - time.monotonic()))
        for row in spare_rows:
            if len(found) >= room:
                break
            asked = seats_asked[row["url"]]
            if not asked.done() or asked.exception() or not _fits(asked.result()) or seat_rank(row, True):
                continue
            info = reader.within(row, deadline - time.monotonic())
            if info is None or _online_booking(info, row) is False or direction and not meal_compatible(row, requested_meal, info):
                continue
            row.update(available_times=asked.result(), seats_found=True)
            if not _shut(row, info):
                found.append((row, info))
        return found

    def _find_seats(items):
        """Seats of places whose list shows none, so that a place with a seat can come first."""
        rows = [(row, info) for row, info, *_ in items
                if not info.get("_enrich_failed") and _online_booking(info, row) is not False]
        for row, info in rows:
            _ask_seats(row, info)
        # A late or failed answer stays unknown here. The card asks again for the places chosen.
        wait([seats_asked[row["url"]] for row, _ in rows if row["url"] in seats_asked], timeout=SEATS_S)
        for row, _ in rows:
            found = seats_asked.get(row["url"])
            if found and found.done() and not found.exception() and found.result():
                row.update(available_times=found.result(), seats_found=True)

    shut, unconfirmed = set(), {}

    def _labels(row):
        return [row.get("name"), row.get("area_genre"), row.get("cuisine"),
                *(row.get("categories") or ())]

    def _window(info, row=None):
        # A list row can carry the hours its detail page never repeats
        # (Yelp going now, Tripadvisor): either source confirms the visit.
        return at_visit(info.get("hours") or (row or {}).get("hours"), args.date, args.time,
                        getattr(args, "resolved_market", None) or getattr(args, "market", None))

    def _shut(row, info):
        """Not offered at the asked time: listed closed, or --now with hours
        nobody could confirm. A confirmed seat keeps the place either way.
        Unconfirmed places are remembered for the honest fallback below."""
        window = _window(info, row)
        if not window or matches_slot(row):
            return False
        if window["status"] == "closed":
            shut.add(row["url"])
            return True
        if window["status"] == "unknown" and getattr(args, "now", False):
            unconfirmed[row["url"]] = (row, info)
            return True
        return False

    def misses_diet(item):
        """Nothing says that it serves the vegetarian or halal food asked for."""
        return any(key in prefs and not (item[0].get("diet_listed") == key or _pref_matches(item[1], None, [key]))
                   for key in DIET_SEARCHES)

    direct_food = listing_matcher(getattr(args, "keyword", None) or args.genre, getattr(args, "market", "JP"))

    def food_rank(item):
        if not direct_food:
            return False
        row, info = item[:2]
        evidence = menu_evidence(direct_food, info) or row.get("food_match") or {}
        if evidence.get("basis") in {"menu", "item"}:
            return 0
        if evidence.get("basis") in {"section", "delivery_item", "pickup_item", "option"}:
            return 1
        return 2 if direct_food(row) or direct_food(info) else 3

    def seat_order(item):
        row, info = item[:2]
        return seat_rank(row, matches_slot(row) and _online_booking(info, row) is not False) if args.date else 0

    def _prefer(row):
        """Of one restaurant's pages: a confirmed seat first, then the main platform."""
        return bool(args.date and matches_slot(row)), not row.get("unrated")

    def _over_budget(items):
        """Only the page shows that a place has no course within the budget."""
        if not plan.budget or not pool[0].get("reputation"):
            return 0
        return min(OVER_BUDGET_SPARES, sum(plan.budget_rank(x[0], x[2]) > plan.budget_rank(x[0]) for x in items))

    def _start_spares(items, tried, failed):
        """Begin the reads that will replace repeated or dearer places, while the seats load."""
        items = [x for x in items if not direction or meal_compatible(x[0], requested_meal, x[1])]
        kept = [x for x in items if not _shut(*x[:2])]
        repeated = len(items) - len(distinct(kept, prefer=_prefer, shown=shown))
        spare = _spares(_over_budget(items) + repeated, tried, failed)
        read_slots(spare)
        for r in spare:
            reader.start(r)

    _want = plan.output_count  # the pool is in list order, so later pages seldom win a card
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
        if combined:
            _start_seats()
        read = _read_candidates(batch)
        if combined or chosen:
            # The choice waits for what reviews say about a wish, so every review page that arrives meanwhile counts.
            begun = time.monotonic()
            wait(mentions.values(), timeout=MENTIONS_S)
            read = reader.with_reviews(read, begun)
        failed, tried = set(), {r["url"] for r in batch}
        if not combined and not chosen and ayce_mode == "any":
            # A page that could not be read elsewhere must not take a card from the next place.
            failed = {r["provider"] for r, info in read if r.get("unrated") and info.get("_enrich_failed")}
            lost = sum(r.get("unrated", False) and bool(info.get("_enrich_failed")) for r, info in read)
            read += _read_spares(lost, tried, failed)
        if not combined and not chosen and ayce_mode == "any":
            assessed = [_assess(r, info) for r, info in read]
            if args.date:
                _start_spares(assessed, tried, failed)
            # By score: a page often lifts a place above the ones listed before it.
            _look_elsewhere(x[:2] for x in sorted(assessed, key=lambda x: -x[4]))
        if args.date and not combined and not chosen:
            # Order by the seat calendars. One that is still loading counts as unconfirmed.
            deadline = time.monotonic() + SLOT_WAIT_S
            for r, _ in read:
                candidates.confirmed_days(r, max(0, deadline - time.monotonic()))
        candidate_count += len(read)
        candidates.learn(read)
        for r, info in read:
            if direction and not meal_compatible(r, requested_meal, info):
                continue
            _offer = _ayce_offer(info, None, r.get("name"))
            if ayce_mode == "only" and not _offer["food"]:
                continue  # hard filter: ranking contains ONLY food-AYCE places
            if ayce_mode == "exclude" and (_offer["food"] or info.get("_enrich_failed")):
                continue  # hard filter; unknown (enrich failed) is not compliant
            enriched.append(_assess(r, info))
        if not combined and not chosen and ayce_mode == "any":
            spare = _read_spares(_over_budget(enriched), tried, failed)
            candidate_count += len(spare)
            candidates.learn(spare)
            enriched += [_assess(r, info) for r, info in spare
                         if not direction or meal_compatible(r, requested_meal, info)]
        if not chosen:
            found = len(enriched)
            enriched = distinct([x for x in enriched if not _shut(*x[:2])], prefer=_prefer, shown=shown)
            if not combined and ayce_mode == "any" and len(enriched) < found:
                # The next places fill the cards that a repeated or closed restaurant would have taken.
                spare = _read_spares(found - len(enriched), tried, failed)
                candidate_count += len(spare)
                candidates.learn(spare)
                enriched = distinct(
                    enriched + [_assess(r, info) for r, info in spare
                     if (not direction or meal_compatible(r, requested_meal, info)) and not _shut(r, info)],
                    prefer=_prefer,
                    shown=shown,
                )
        if ayce_mode != "any" and len(enriched) >= _want:
            break
    if combined and not chosen:
        deadline = time.monotonic() + SEATS_S
        _find_seats(enriched)
        seated = sum(matches_slot(row) for row, *_ in enriched)
        spare = _seated_spares(args.limit - seated, deadline)
        read += spare
        candidate_count += len(spare)
        candidates.learn(spare)
        enriched += [_assess(row, info) for row, info in spare]
        enriched = distinct(enriched, prefer=_prefer, shown=shown)  # a booking page just found may be in the list too
    # relaxed sibling cuisines only fill ranks after strict places, never
    # outrank them (spec: excluded from top 10, disclosed when mixed in)
    if not chosen and getattr(args, "now", False) and len(enriched) < args.limit and unread:
        # Confirmed-open places are scarce at this hour (many platforms list
        # no hours): read further down the list before settling for fewer.
        # A row that already lists its hours is screened before its page is
        # read, so the reads go to places confirmed open, then to unknowns;
        # a row listed closed is never read at all.
        tried = {row["url"] for row, *_ in enriched} | shut | set(unconfirmed)
        ranked = []
        for row in unread:
            if row["url"] in tried:
                continue
            window = _window({}, row)
            status = window["status"] if window else "unknown"
            if status == "closed":
                shut.add(row["url"])
                tried.add(row["url"])
            else:
                ranked.append((status != "open", row))
        # Confirmed open first; among the rest, the hour's kind of place
        # (a bar at 01:00) is likelier open than a tasting menu.
        ranked.sort(key=lambda item: (item[0], -context_bonus(_labels(item[1]), args)))
        queue = [row for _, row in ranked[:24]]
        for start in range(0, len(queue), 8):
            if len(enriched) >= args.limit:
                break
            batch = queue[start:start + 8]
            tried.update(row["url"] for row in batch)
            spare = _read_candidates(batch)
            read += spare
            candidate_count += len(spare)
            candidates.learn(spare)
            enriched = distinct(
                enriched + [_assess(row, info) for row, info in spare
                            if not info.get("_enrich_failed") and not _shut(row, info)],
                prefer=_prefer, shown=shown)
        unread = [row for row in unread if row["url"] not in tried]
    if not chosen and getattr(args, "now", False) and len(enriched) < args.limit and unconfirmed and run.others:
        # Its own platform lists no hours, but a proven page elsewhere may:
        # ask the partners (Yelp carries hours) before settling for fewer.
        # Bounded and parallel; a place still unconfirmed stays unconfirmed.
        asking = sorted(((row, info) for row, info in unconfirmed.values()
                         if not info.get("_enrich_failed")),
                        key=lambda pair: -context_bonus(_labels(pair[0]), args))[:12]

        def elsewhere(pair):
            row, info = pair
            try:
                return row, completed(info, run.others.matches(row, info, args.locale))
            except Exception:
                return row, info

        with ThreadPoolExecutor(max_workers=max(1, len(asking))) as asking_pool:
            answered = list(asking_pool.map(elsewhere, asking))
        rescued = []
        for row, info in answered:
            window = _window(info, row)
            if window and window["status"] == "open":
                unconfirmed.pop(row["url"], None)
                rescued.append(_assess(row, info))
            elif window and window["status"] == "closed":
                unconfirmed.pop(row["url"], None)
                shut.add(row["url"])
        if rescued:
            enriched = distinct(enriched + rescued, prefer=_prefer, shown=shown)
    hours_unconfirmed = False
    if not chosen and getattr(args, "now", False) and not enriched and unconfirmed:
        # Nothing could be confirmed open. Offer the unconfirmed places as
        # exactly that (open_then stays unknown), never as open, never empty.
        hours_unconfirmed = True
        enriched = distinct(
            [_assess(row, info) for row, info in unconfirmed.values()
             if not info.get("_enrich_failed")],
            prefer=_prefer, shown=shown)
    if chosen:
        enriched = [item for item in enriched if not item[1].get("_enrich_failed")]
        if not enriched:
            raise next(iter(causes.values()), OSError("Restaurant pages unavailable"))
        enriched = [item for item in enriched if not _shut(*item[:2])]
        if not enriched:
            raise ValueError(
                f"No remaining place is confirmed open at {args.time}"
                if getattr(args, "now", False)
                else f"The remaining places are closed at {args.time}")
        enriched = distinct(enriched, prefer=_prefer, shown=shown)
        if not enriched:
            raise ValueError("The remaining places were already shown")
        if assist and needs_check(chosen, args):
            enriched, _, checked = screen(
                enriched, args.limit, assist, args, _lang(args), "text", "reply", first_rank
            )
            if not enriched:
                raise ValueError("None of the remaining places fit what the user can eat")
    elif combined and enriched and all(x[0].get("reputation") for x in enriched):
        # The host takes the list in order, so what the pages showed has to count before it is asked.
        enriched = diversify(enriched, lambda x: x[0], lambda x: x[4], lambda x: candidates.tier(x[0]), len(enriched))
    elif combined:
        if any(x[0].get("seats_found") for x in enriched):
            enriched.sort(key=lambda x: (group(x[0]), candidates.slot_rank(x[0])))
    elif not selector and enriched and all(x[0].get("reputation") for x in enriched):
        enriched = diversify(
            enriched,
            lambda x: x[0],
            lambda x: x[4],
            lambda x: (
                bool(x[1].get("_enrich_failed")),
                plan.budget_rank(x[0], x[2]),
                misses_diet(x),
                not cuisine_match(x[0]),
                seat_order(x),
                food_rank(x),
            ),
            plan.output_count,
        )
    elif not selector:
        enriched.sort(
            key=lambda x: (
                bool(x[0].get("regional_dish")),
                0 if cuisine_match(x[0]) else 1,
                misses_diet(x),
                quality_band(x[0]) == "local_alternative",
                seat_order(x),
                food_rank(x),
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
            _order_shops(rows)
            with ThreadPoolExecutor(max_workers=8) as executor:
                found = reader.with_reviews(list(zip(rows, executor.map(_enrich, rows))))
            items = [_assess(row, info) for row, info in found]
            items = [item for item in items if not _shut(*item[:2])]
            start_rest(item for item in items if not item[1].get("_enrich_failed"))
            if run.google:
                for row, info, *_ in items:
                    if not info.get("_enrich_failed"):
                        run.google.start(row, info)
                        run.google.start_union(row["url"])
            return items

        if getattr(args, "now", False):
            # Known seats first, then places listed as open. Unclear hours come last of the asked cuisine.
            enriched.sort(key=lambda x: (
                group(x[0]), not matches_slot(x[0]),
                _window(x[1], x[0])["status"] != "open"))
        start_rest(enriched)
        _look_elsewhere([item[:2] for item in enriched])
        if early_photos is None and prepare_photos:
            for row, info, *_ in enriched[: args.limit]:
                prepare_photos(card_photos(info, row.get("photo_url")))
        # A backup that missed the decision is still a choice.
        read_urls = {row["url"] for row, _ in read}
        unread = [row for row in pool if row["url"] not in read_urls] + unread
        if args.date:
            # The host takes them in order, so places with a seat come first within each group.
            unread.sort(key=lambda row: (group(row), candidates.slot_rank(row)))
        enriched, combined_reply = combined_choice(
            enriched,
            args.limit,
            direction,
            assist,
            args,
            _lang(args),
            mentions=mentions,
            google=run.google,
            **(_batch_options(args, pool, read_urls, unread, load_choices) if ranks_ten else {}),
        )
        kept = {item[0]["url"] for item in enriched}
        kept.update(row["url"] for row in getattr(combined_reply, "later", ()) or ())
        reader.keep_courses(kept)
        regional["selection"] = "host_once"
        selection_time = time.monotonic() - start

    candidates.summary["discovery"].update(
        enriched_candidates=candidate_count,
        ranked_candidates=len(enriched),
        closed_at_visit=len(shut),
        hours_unconfirmed=hours_unconfirmed,
        deferred_menus=sum(bool(item[1].get("_menus_deferred")) for item in enriched),
    )
    return Selection(
        enriched, checked, _assess, menu_reads, combined_reply, selection_time, enrichment_elapsed, links
    )
