"""Read shortlist details, assess menus and apply one host choice."""

import time
from concurrent.futures import wait
from dataclasses import dataclass, field
from typing import Callable

from tabetai.domain.spend import with_detail_price
from tabetai.domain.local_calendar import destination_for
from tabetai.domain.platforms import MAP_SOURCE
from tabetai.application.dietary import needs
from tabetai.application.host.card_assist import MENTIONS_S, combined_choice, needs_check, screen
from tabetai.application.integration.combined import completed, distinct, with_own_photos
from tabetai.application.search.discovery import classify_slot
from tabetai.application.search.dish import found_in
from tabetai.domain.cuisines import dish_names
from tabetai.domain.context_fit import context_bonus
from tabetai.domain.course_rules import exclusion, pick_course
from tabetai.domain.food_hours import contradicts_seat, restaurant_visit
from tabetai.domain.visit_policy import assess_visit
from tabetai.domain.market_food import menu_evidence, ranking_matcher
from tabetai.domain.market_trends import likely_shop
from tabetai.domain.ranking import (
    _meal_budget_low,
    _pick_menu_fallback,
    _score,
)
from tabetai.domain.awards import held, with_text_honours
from tabetai.domain.discovery_rank import branches_last
from tabetai.domain.regional import meal_compatible
from tabetai.domain.signals import (
    _allergy_list,
    _avoid_info,
    _avoid_list,
    _ayce_info,
    _ayce_offer,
    guests_say_ayce,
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
from .plan import Run, is_preview


OVER_BUDGET_SPARES = 2  # places read in one more round when a page shows only dearer courses
SLOT_WAIT_S = 1.0  # for seat calendars, after the detail pages have arrived
SEATS_S = 2.0  # for seats still missing once the pages are read. The lookups start with the lists, long before
DATES_S = 2.5  # for the map's hours of the asked day. The lookups start with the detail pages
SEATS_ASKED = 15  # places whose booking pages are asked, about twice the ones read


@dataclass
class Selection:
    enriched: list
    checked: object
    assess: Callable
    menu_reads: dict
    photo_reads: dict
    combined_reply: object
    selection_time: float
    enrichment_elapsed: float
    links: dict
    visit_leads: list = field(default_factory=list)
    rejected_visits: list = field(default_factory=list)
    context_alternatives: list = field(default_factory=list)


def leading_filter(leading, combined):
    return lambda row: not combined or row["url"] in leading


def _batch_options(args, pool, read_urls, unread, load):
    """Keep late backups in pool order without waiting or overriding visit and diet priorities."""
    order = {}
    if not args.date and not needs(args) and any(r["url"] not in read_urls for r in pool):
        order = {r["url"]: i for i, r in enumerate(pool[args.limit:])}
    return {"listed": unread, "load": load, "backup_order": order}


def enrich(run: Run, candidates: Candidates):
    return _Enrichment(run, candidates).execute()


class _Enrichment:
    """State for one enrich call. Only values used across stages survive a stage."""

    def __init__(self, run, candidates):
        self.run = run
        self.candidates = candidates
        self.reader = candidates.reader
        self.args = self.run.args
        self.catalog = self.run.catalog
        self.plan = self.candidates.plan
        self.meal = self.plan.meal
        self.pool, self.unread = self.candidates.pool, self.candidates.unread
        self.combined, self.ranks_ten = self.candidates.combined, self.candidates.ranks_ten
        self.selection_time, self.combined_reply = self.candidates.selection_time, None
        self.read = []
        self.mentions = {}  # by url: what reviews say about the wish
        self.shown = getattr(self.args, "shown_places", None) or ()
        # A later batch asks again, because it also reads the courses there.
        self.links = {} if self.run.chosen and getattr(self.args, "also_courses", False) else self.reader.links
        self.seats_asked, self.spare_rows = {}, []  # lookups by url, and the asked places below the ones read
        self.shut, self.unconfirmed, self.rejected_visits = set(), {}, {}

    def execute(self):
        self.prepare_reader()
        self.match_food()
        self.assess_batches()
        self.check_selection()
        self.extend_open()
        self.confirm_hours()
        self.rank()
        context = self.run.context_ranker
        self.context_alternatives = []
        if context and context.selected:
            # Separate evidence-qualified results from flexible general
            # leads before handing any slate to the renderer or host.
            # General leads are never ranked/padded as the chosen food.
            strict, general = [], []
            if context.flexible:
                from .flexible import distinct_same_pool, eligible_same_pool
            for item in self.enriched:
                if context.selected_match(*item[:3]):
                    strict.append(item)
                    continue
                if not context.flexible:
                    continue
                row,info,course = item[:3]
                if not eligible_same_pool(self.run, self.candidates, row, info, course):
                    continue
                if (not meal_compatible(row,self.candidates.requested_meal,info)
                        or not self._ayce_fits(row,info) or self.misses_diet(item)):
                    continue
                if (lead:=context.general_alternative(row,info,course)):
                    general.append((lead,row,info))
            if context.flexible:
                self.context_alternatives = distinct_same_pool(strict, general)
            self.enriched = strict
        if getattr(self.args,"strict_named_food",False) and not (context and context.selected):
            from .named import separate
            self.enriched = separate(self)
        self.choose()
        return self.result()

    def diversify(self, *values):
        audit = {}
        result = order_candidates(self.args, *values, report=audit)
        if audit:
            self.candidates.summary["discovery"]["variation"] = audit
        return result

    def prepare_reader(self):
        self.enriched, self.checked = [], None
        self.enrichment_started = time.monotonic()
        self.candidate_count = 0
        self.prefs = _pref_list(self.args)
        # AYCE hard filter (only/exclude) needs course data, so enrich in
        # batches until enough matching places are found (food AYCE only;
        # drink-only never counts as food). any = single batch as before.
        # Keep the image queue available for the final five on large text batches.
        self.early_photos = (
            None if (self.combined or self.run.chosen) and len(self.pool) > self.args.limit + (2 if self.combined else 0) else self.run.prepare_photos
        )
        # The leading places are nearly always chosen. A spare gets photos once it is.
        leading = {r["url"] for r in self.pool[: self.args.limit]}

        self.reader.on_photos = self.early_photos
        self.reader.leading = leading
        self.reader.photos_for = leading_filter(leading, self.combined)
        self.causes, self.menus_can_wait = self.reader.causes, self.reader.menus_can_wait

    def _own_photos(self, r, info):
        """The photo addresses of one place, with the files of a leading place."""
        info = with_own_photos(self.run.catalog, r, info, self.args.locale)
        if self.run.prepare_photos and r["url"] in self.reader.leading:
            self.run.prepare_photos(card_photos(info, r.get("photo_url")))
        return info["hero_photo_urls"]

    def _remaining(self, r, info):
        """Course and menu pages that load while the host decides."""
        found = {"menu_scope": "provider_menu"}
        if info.get("_courses_deferred"):
            found.update(
                courses=self.reader.course_result(r),
                _courses_deferred=False,
                data_sources={**info.get("data_sources", {}), "courses": "course_list"},
            )
            if self.plan.can_defer_menu(r, {**info, **found}):
                return {
                    **found,
                    "_menus_deferred": False,
                    "menu_status": "loaded",
                    "menu_scope": "online_courses",
                }
        return {**found, **self.reader.menu_result(r, {**info, **found})}

    def _read_candidates(self, rows):
        return self.reader.batch(rows, self.pool, self.unread, self.mentions, self.ranks_ten)

    def _spares(self, count, tried, failed):
        """The next `count` places that no earlier batch tried."""
        return [r for r in self.pool if r["url"] not in tried and r.get("provider") not in failed][:count]

    def _read_spares(self, count, tried, failed):
        spare = self._spares(count, tried, failed)
        if not spare:
            return []
        tried.update(r["url"] for r in spare)
        self.candidates.read_slots(spare)
        return self._read_candidates(spare)

    def _assess(self, r, info):
        if self.args.budget:
            r = with_detail_price(r, info, getattr(self.args, "market", None) or "JP", self.meal)
        if info.get("courses"):  # what this visit can book comes first, wherever the list is cut
            info["courses"] = sorted(info["courses"], key=lambda c: bool(exclusion(c, *self.plan.visit, market=destination_for(self.args))))
        _courses = info.get("courses") or []
        if self.candidates.ayce_mode == "only":
            _ac = [c for c in _courses if _ayce_info(c.get("name"), c.get("summary"))["food"]]
            _courses = _ac or _courses
        elif self.candidates.ayce_mode == "exclude":
            _nc = [c for c in _courses if not _ayce_info(c.get("name"), c.get("summary"))["food"]]
            _courses = _nc or _courses
        eats = {
            "allergy": _allergy_list(self.args),
            "avoid": _avoid_list(self.args),
            "no_raw": _no_raw(self.args),
            "vegetarian": "vegetarian" in self.prefs,
        }
        usual = budget_low(r.get(f"budget_{self.meal}"))
        course = pick_course(_courses, self.meal, self.args.budget, *self.plan.visit, market=destination_for(self.args), usual=usual,
                             dish=getattr(self.args, "dish", None) or dish_names(self.args.genre),
                             drinks="ayce_drink" in self.prefs, **eats)
        if not course:  # no online course: menu-set fallback, handled for the user
            course = _pick_menu_fallback(
                info,
                self.meal,
                self.args.budget,
                _meal_budget_low(r, self.meal),
                **eats,
            )
        price = (course.get("price_jpy") if course else None) or _meal_budget_low(r, self.meal)
        _texts = " ".join(str(x) for x in [
            info.get("remarks"),
            *((rev.get("title"), rev.get("excerpt")) for rev in info.get("overview_reviews") or ()),
            *(c.get("name") for c in _courses),
        ] if x)
        info["honours"] = with_text_honours(held(r, info), _texts)
        _champion = any(h["kind"] in ("champion", "best_bars") for h in info["honours"] or ())
        info["champion_counted"] = _champion
        context_ranker = getattr(getattr(self, "run", None), "context_ranker", None)
        fit = context_ranker.assess(r, info, course) if context_ranker else None
        if fit:
            info["context_fit"] = fit
        elif context_ranker:
            info.pop("context_fit", None)
        context_points = context_ranker.points(r, info, course, assessment=fit) if context_ranker else None
        _sc = _score(r, self.args, ctx=self.candidates.ctx, info=info, context_points=context_points)
        _matches = _pref_matches(info, course, self.prefs)
        _bonus = _pref_bonus(_matches)  # matched adds, unmatched never subtracts; no hard filter
        _raw_pen, _raw_ri = _raw_penalty(r, info, course, self.args)
        _avoid_infos = _avoid_info(r, info, course, _avoid_list(self.args))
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

    def _look_elsewhere(self, found):
        """Look for the likely winners' other booking pages while seats and menus load.

        A shop page can take longer than the short wait at the end. A list that has
        not arrived yet could still hold a match, so then the search waits for the end."""
        found = list(found)
        if self.run.google and not self.run.chosen:
            # Muse may pick from further down the list. Start every read candidate
            # now, so a fast choice still has time for the rating and histogram.
            for r, info in found:
                self.run.google.start(r, info)
        # With partners this is asked only once the pages are read: before that it would delay them.
        if not self.run.others or self.run.chosen or "late" in self.run.others.report().values():
            return
        options = {"preview": True} if is_preview(self.args, self.run.chosen) else {}
        for r, info in [x for x in found if not x[1].get("_enrich_failed")][: self.plan.output_count]:
            if not info.get("_detail_deferred") and r["url"] not in self.links:
                self.links[r["url"]] = self.reader.background(self.run.others.matches, r, info, self.args.locale, **options)

    def _ask_seats(self, row, info):
        if self.args.date and self.args.people and self.run.others and not row.get("available_times") and row["url"] not in self.seats_asked:
            clock = self.args.time or ("19:00" if getattr(self.args, "meal", None) == "dinner" else "12:00")
            self.seats_asked[row["url"]] = self.reader.seat_times(row, info, clock)

    def _fits(self, times):
        return classify_slot([{"available_times": times}], self.args.time)[0] == "available"

    def _start_seats(self):
        """Ask booking pages while the restaurant pages load, further down the list than those are read.

        Only rows that need nothing from their page: the platform sells the seats itself, or Google
        names the place exactly. A place below the ones read that has a seat gets its page read at once."""
        if not (self.args.date and self.args.people and self.run.others):
            return
        in_pool = {row["url"] for row in self.pool}
        below = sorted((row for row in self.unread if row["url"] not in in_pool),
                       key=lambda row: (self.candidates.tier(row), -(row.get("reputation") or {}).get("quality", 0)))
        rows = [row for row in [*self.pool, *below]
                if self.run.others.sells_seats(row) or self.run.others.partners and row.get("provider") == MAP_SOURCE]
        for row in rows[:SEATS_ASKED]:
            self._ask_seats(row, {})
            if row["url"] in in_pool or row["url"] not in self.seats_asked:
                continue
            self.spare_rows.append(row)

            def read(done, row=row):
                if not done.cancelled() and not done.exception() and self._fits(done.result()) and seat_rank(row, True) == 0:
                    try:
                        self.reader.start(row)
                    except RuntimeError:
                        pass  # the search has ended

            self.seats_asked[row["url"]].add_done_callback(read)

    def _seated_spares(self, room, deadline):
        """Places from further down that have a seat, with their pages, to fill the cards nobody else can."""
        found = []
        if room > 0:
            wait([self.seats_asked[row["url"]] for row in self.spare_rows], timeout=max(0, deadline - time.monotonic()))
        for row in self.spare_rows:
            if len(found) >= room:
                break
            asked = self.seats_asked[row["url"]]
            if not asked.done() or asked.exception() or not self._fits(asked.result()) or seat_rank(row, True):
                continue
            info = self.reader.within(row, deadline - time.monotonic())
            if info is None or _online_booking(info, row) is False or self.candidates.direction and not meal_compatible(row, self.candidates.requested_meal, info):
                continue
            row.update(available_times=asked.result(), seats_found=True)
            if not self._shut(row, info):
                found.append((row, info))
        return found

    def _find_seats(self, items):
        """Seats of places whose list shows none, so that a place with a seat can come first."""
        rows = [(row, info) for row, info, *_ in items
                if not info.get("_enrich_failed") and _online_booking(info, row) is not False]
        for row, info in rows:
            self._ask_seats(row, info)
        # A late or failed answer stays unknown here. The card asks again for the places chosen.
        wait([self.seats_asked[row["url"]] for row, _ in rows if row["url"] in self.seats_asked], timeout=SEATS_S)
        for row, _ in rows:
            found = self.seats_asked.get(row["url"])
            if found and found.done() and not found.exception() and found.result():
                row.update(available_times=found.result(), seats_found=True)

    def _labels(self, row):
        return [value for value in (row.get("name"), row.get("area_genre"), row.get("cuisine"),
                                    *(row.get("categories") or ())) if isinstance(value, str)]

    def _visit_info(self, row, info):
        # Preserve a finished, verified identity's dated hours even when the
        # current row is revisited with only its listing during host selection.
        if row and self.args.date:
            if (previous := self.unconfirmed.get(row["url"])) and previous[1]:
                info = {**previous[1], **info}
            read = getattr(self.run.google, "opening", None)
            if read and (getattr(self.args, "now", False) or not info.get("google")) and (opening := read(row["url"])):
                info = {**info, "google": {**(info.get("google") or {}), **opening}}
        return info

    def _window(self, info, row=None):
        info = self._visit_info(row, info)
        if getattr(self.args, "now", False):
            return assess_visit(row or {}, info, self.args)["open_then"]
        return restaurant_visit(row or {}, info, self.args.date, self.args.time, destination_for(self.args))

    def _learn_dates(self, items):
        """Wait shortly for the hours that the map lists for the asked day. They can close a place whose page says nothing."""
        settle = getattr(self.run.google, "settle_places", None)
        if not self.args.date or not settle:
            return
        rows = [(row, info) for row, info, *_ in items if not info.get("_enrich_failed")]
        for row, info in rows:
            self.run.google.start(row, info)
        settle([row["url"] for row, _ in rows], DATES_S)

    def _shut(self, row, info):
        """Not offered at the asked time: listed closed, or --now with hours
        nobody could confirm. Explicit closures outrank a service-time hint.
        Unconfirmed places are retained separately from the ranking."""
        if getattr(self.args, "now", False):
            info = self._visit_info(row, info)
            assessment = assess_visit(row, info, self.args)
            window = assessment["open_then"] or {}
            if assessment["tier"] == "confirmed":
                self.unconfirmed.pop(row["url"], None)
                return False
            if (window.get("status") == "closed" or contradicts_seat(window)
                    or window.get("reason") == "drinks_only"
                    or any(reason in {"explicit_closure", "ordinary_hours_conflict"} for reason in assessment["reason_codes"])):
                self.shut.add(row["url"])
                self.rejected_visits[row["url"]] = (row, info)
                self.unconfirmed.pop(row["url"], None)
            else:
                # Keep candidates for the independent, positive-evidence-only
                # leads. They are never passed to the host's ranking.
                self.unconfirmed[row["url"]] = (row, info)
            return True
        window = self._window(info, row)
        if window and window["status"] == "closed" and not (self.candidates.matches_slot(row) and not contradicts_seat(window)):
            self.shut.add(row["url"])
            return True
        return False

    def misses_diet(self, item):
        """Nothing says that it serves the vegetarian or halal food asked for."""
        return any(key in self.prefs and not (item[0].get("diet_listed") == key or _pref_matches(item[1], None, [key]))
                   for key in DIET_SEARCHES)

    def match_food(self):
        self.direct_food = ranking_matcher(getattr(self.args, "keyword", None), self.args.genre, getattr(self.args, "market", "JP"))

    def food_rank(self, item):
        if not self.direct_food:
            return False
        row, info = item[:2]
        evidence = menu_evidence(self.direct_food, info) or row.get("food_match") or {}
        if evidence.get("basis") in {"menu", "item"}:
            return 0
        if evidence.get("basis") in {"section", "delivery_item", "pickup_item", "option"}:
            return 1
        if self.direct_food(row) or self.direct_food(info):
            return 2
        # Text search also gives an Indian restaurant for a chocolate. A shop of another kind comes last.
        return 3 if likely_shop(getattr(self.args, "keyword", None), self.args.market, row, info) else 4

    def unasked(self, item):
        """(private room, dish not seen): the pages settle both. A room is 0 confirmed, 1 unknown, 2 not offered."""
        row, info = item[:2]
        dish = getattr(self.args, "dish", None)
        room = 0
        if "private_room" in self.prefs:
            stated = (info.get("private_room") or "").strip()
            confirmed = _pref_matches(info, None, ["private_room"]) or row.get("room_listed") and not stated
            room = 0 if confirmed else 2 if stated else 1
        return room, bool(dish) and not found_in(row, info, dish)

    def seat_order(self, item):
        row, info = item[:2]
        return seat_rank(row, self.candidates.matches_slot(row) and _online_booking(info, row) is not False) if self.args.date else 0

    def _prefer(self, row):
        """Of one restaurant's pages: a confirmed seat first, then the main platform."""
        return bool(self.args.date and self.candidates.matches_slot(row)), not row.get("unrated")

    def _over_budget(self, items):
        """Only the page shows that a place has no course within the budget."""
        if not self.plan.prefers_budget or not self.pool[0].get("reputation"):
            return 0
        return min(OVER_BUDGET_SPARES, sum(self.candidates.price_tier(x[0], x[2]) > self.candidates.price_tier(x[0]) for x in items))

    def _start_spares(self, items, tried, failed):
        """Begin the reads that will replace repeated, closed or dearer places, while the seats load."""
        items = [x for x in items if not self.candidates.direction or meal_compatible(x[0], self.candidates.requested_meal, x[1])]
        kept = [x for x in items if not self._shut(*x[:2])]
        repeated = len(items) - len(distinct(kept, prefer=self._prefer, shown=self.shown))
        spare = self._spares(self._over_budget(items) + repeated, tried, failed)
        self.candidates.read_slots(spare)
        for r in spare:
            self.reader.start(r)

    def _ayce_fits(self, row, info):
        """The hard filter: all-you-can-eat has to be seen, or not be there. An unread page confirms neither."""
        mode = self.candidates.ayce_mode
        if mode == "any":
            return True
        # One guest is enough for a place that the platform listed for it. Anywhere else it takes two.
        food = (_ayce_offer(info, None, row.get("name"))["food"]
                or len(guests_say_ayce(info)) >= (1 if row.get("_ayce_candidate") else 2))
        return food if mode == "only" else not food and not info.get("_enrich_failed")

    def _ayce_likely(self, row):
        """Whether a place that nobody has read yet may be offered."""
        mode = self.candidates.ayce_mode
        named = mode != "any" and _ayce_offer({}, None, row.get("name"))["food"]
        return mode == "any" or (bool(named or row.get("_ayce_candidate")) if mode == "only" else not named)

    def assess_batches(self):
        _want = self.plan.output_count  # the pool is in list order, so later pages seldom win a card
        _batch_starts = [0] if self.combined or self.candidates.ayce_mode == "any" else list(range(0, min(len(self.pool), 48), 12))
        _kept = 0
        for _bs in _batch_starts:
            batch = (
                self.pool
                if self.combined or self.run.chosen
                else self.pool[_bs : _bs + (self.plan.candidate_count if self.candidates.ayce_mode == "any" else 12)]
            )
            if getattr(self.args, "strict_named_food", False):
                from .named import shortlist_native
                batch = shortlist_native(self, batch)
            if not batch:
                break
            if self.candidates.ayce_mode == "any":
                batch = batch + self.candidates.probes
            if self.combined:
                self._start_seats()
            self.read = self._read_candidates(batch)
            if self.combined or self.run.chosen:
                # The choice waits for what reviews say about a wish, so every review page that arrives meanwhile counts.
                begun = time.monotonic()
                wait(self.mentions.values(), timeout=MENTIONS_S)
                self.read = self.reader.with_reviews(self.read, begun)
            failed, tried = set(), {r["url"] for r in batch}
            if not self.combined and not self.run.chosen and self.candidates.ayce_mode == "any":
                # A page that could not be read elsewhere must not take a card from the next place.
                failed = {r["provider"] for r, info in self.read if r.get("unrated") and info.get("_enrich_failed")}
                lost = sum(r.get("unrated", False) and bool(info.get("_enrich_failed")) for r, info in self.read)
                self.read += self._read_spares(lost, tried, failed)
            if not self.combined and not self.run.chosen and self.candidates.ayce_mode == "any":
                assessed = [self._assess(r, info) for r, info in self.read]
                if self.args.date:
                    self._start_spares(assessed, tried, failed)
                # By score: a page often lifts a place above the ones listed before it.
                self._look_elsewhere(x[:2] for x in sorted(assessed, key=lambda x: -x[4]))
            if self.args.date and not self.combined and not self.run.chosen:
                # Order by the seat calendars. One that is still loading counts as unconfirmed.
                deadline = time.monotonic() + SLOT_WAIT_S
                for r, _ in self.read:
                    self.candidates.confirmed_days(r, max(0, deadline - time.monotonic()))
            self.candidate_count += len(self.read)
            self.candidates.learn(self.read)
            for r, info in self.read:
                if self.candidates.direction and not meal_compatible(r, self.candidates.requested_meal, info):
                    continue
                if not self._ayce_fits(r, info):
                    continue
                self.enriched.append(self._assess(r, info))
            if self.plan.prefers_budget and self.candidates.ayce_mode == "any":
                spare = self._read_spares(self._over_budget(self.enriched), tried, failed)
                self.candidate_count += len(spare)
                self.candidates.learn(spare)
                self.enriched += [self._assess(r, info) for r, info in spare
                                  if not self.candidates.direction or meal_compatible(r, self.candidates.requested_meal, info)]
            if not self.run.chosen:
                self._learn_dates(self.enriched)
                found = len(self.enriched)
                self.enriched = distinct([x for x in self.enriched if not self._shut(*x[:2])], prefer=self._prefer, shown=self.shown)
                if not self.combined and self.candidates.ayce_mode == "any" and len(self.enriched) < found:
                    # The next places fill the cards that a repeated or closed restaurant would have taken.
                    spare = self._read_spares(found - len(self.enriched), tried, failed)
                    self.candidate_count += len(spare)
                    self.candidates.learn(spare)
                    self._learn_dates(spare)
                    self.enriched = distinct(
                        self.enriched + [self._assess(r, info) for r, info in spare
                         if (not self.candidates.direction or meal_compatible(r, self.candidates.requested_meal, info)) and not self._shut(r, info)],
                        prefer=self._prefer,
                        shown=self.shown,
                    )
            if self.candidates.ayce_mode != "any" and len(self.enriched) >= _want:
                break

    def check_selection(self):
        if self.combined and not self.run.chosen:
            deadline = time.monotonic() + SEATS_S
            self._find_seats(self.enriched)
            seated = sum(self.candidates.matches_slot(row) for row, *_ in self.enriched)
            spare = self._seated_spares(self.args.limit - seated, deadline)
            self.read += spare
            self.candidate_count += len(spare)
            self.candidates.learn(spare)
            self.enriched += [self._assess(row, info) for row, info in spare]
            self.enriched = distinct(self.enriched, prefer=self._prefer, shown=self.shown)  # a booking page just found may be in the list too

    def extend_open(self):
        # relaxed sibling cuisines only fill ranks after strict places, never
        # outrank them (spec: excluded from top 10, disclosed when mixed in)
        now = getattr(self.args, "now", False)
        near = set()
        if self.shut and not now and not self.run.chosen and not self.run.selector and len(self.enriched) < self.args.limit:
            known = {row["url"] for row in [*self.pool, *self.unread]} | self.shut
            below = self.candidates.near_misses(known)
            near = {row["url"] for row in below}
            self.unread = [*self.unread, *below]
        if not self.run.chosen and (now or self.shut) and len(self.enriched) < self.args.limit and self.unread:
            # Places that turned out closed at the asked time leave gaps.
            # Confirmed-open places are scarce at this hour (many platforms list
            # no hours): read further down the list before settling for fewer.
            # A row that already lists its hours is screened before its page is
            # read, so the reads go to places confirmed open, then to unknowns;
            # a row listed closed is never read at all.
            tried = {row["url"] for row, *_ in self.enriched} | self.shut | set(self.unconfirmed)
            ranked = []
            for row in self.unread:
                if row["url"] in tried:
                    continue
                window = self._window({}, row)
                status = window["status"] if window else "unknown"
                if status == "closed":
                    self.shut.add(row["url"])
                    tried.add(row["url"])
                else:
                    ranked.append((status != "open", row))
            # Confirmed open first; among the rest, the hour's kind of place
            # (a bar at 01:00) is likelier open than a tasting menu.
            # On a later day hours are only a filter, so the order of the list stays.
            if now:
                ranked.sort(key=lambda item: (item[0], -context_bonus(self._labels(item[1]), self.args)))
            queue = [row for _, row in ranked[:24 if now else 8]]
            for start in range(0, len(queue), 8):
                if len(self.enriched) >= self.args.limit:
                    break
                batch = queue[start:start + 8]
                tried.update(row["url"] for row in batch)
                spare = self._read_candidates(batch)
                self.read += spare
                self.candidate_count += len(spare)
                self.candidates.learn(spare)
                self.enriched = distinct(
                    self.enriched + [self._assess(row, info) for row, info in spare
                                if not info.get("_enrich_failed") and not self._shut(row, info)],
                    prefer=self._prefer, shown=self.shown)
            self.unread = [row for row in self.unread if row["url"] not in tried]
        if any(row["url"] in near for row, *_ in self.enriched):
            self.candidates.relax_to_near()

    def confirm_hours(self):
        if not self.run.chosen and getattr(self.args, "now", False) and len(self.enriched) < self.args.limit and self.unconfirmed and (self.run.others or self.run.google):
            # Its own platform lists no hours, but a proven page elsewhere may:
            # ask the partners (Yelp carries hours) before settling for fewer.
            # Bounded and parallel; a place still unconfirmed stays unconfirmed.
            asking = sorted(((row, info) for row, info in self.unconfirmed.values()
                             if not info.get("_enrich_failed")),
                            key=lambda pair: -context_bonus(self._labels(pair[0]), self.args))[:12]

            for row, info in asking:
                url = row["url"]
                if self.run.others and url not in self.links:
                    self.links[url] = self.reader.background(self.run.others.matches, row, info, self.args.locale)
            jobs = [self.links[row["url"]] for row, _ in asking if row["url"] in self.links]
            wait(jobs, timeout=DATES_S)
            rescued = []
            for row, info in asking:
                job = self.links.get(row["url"])
                if job and job.done() and not job.cancelled() and job.exception() is None:
                    info = completed(info, job.result())
                elif hasattr(self.run.others, "ready_matches"):
                    info = completed(info, self.run.others.ready_matches(row["url"]))
                seat = self.seats_asked.get(row["url"])
                if seat and seat.done() and not seat.cancelled() and not seat.exception() and self._fits(seat.result()):
                    row.update(available_times=seat.result(), seats_found=True)
                info = self._visit_info(row, info)
                if not self._shut(row, info):
                    rescued.append(self._assess(row, info))
            if rescued:
                self.enriched = distinct(self.enriched + rescued, prefer=self._prefer, shown=self.shown)

    def rank(self):
        self.hours_unconfirmed = bool(getattr(self.args, "now", False) and self.unconfirmed
                                      and len(self.enriched) < self.args.limit)
        if not self.run.chosen and self.direct_food and any(self.food_rank(x) <= 2 for x in self.enriched):
            # Do not pad a specific food request with shops known to be another kind.
            self.enriched = [x for x in self.enriched if self.food_rank(x) < 4]
        if self.run.chosen:
            self.enriched = [item for item in self.enriched if not item[1].get("_enrich_failed")]
            if not self.enriched:
                raise next(iter(self.causes.values()), OSError("Restaurant pages unavailable"))
            self.enriched = [item for item in self.enriched if not self._shut(*item[:2])]
            if not self.enriched:
                raise ValueError(
                    f"No remaining place is confirmed open at {self.args.time}"
                    if getattr(self.args, "now", False)
                    else f"The remaining places are closed at {self.args.time}")
            self.enriched = distinct(self.enriched, prefer=self._prefer, shown=self.shown)
            if not self.enriched:
                raise ValueError("The remaining places were already shown")
            if self.run.assist and needs_check(self.run.chosen, self.args):
                self.enriched, _, self.checked = screen(
                    self.enriched, self.args.limit, self.run.assist, self.args, _lang(self.args), "text", "reply", self.run.first_rank
                )
                if not self.enriched:
                    raise ValueError("None of the remaining places fit what the user can eat")
        elif self.combined and self.enriched and all(x[0].get("reputation") for x in self.enriched):
            # The host takes the list in order, so what the pages showed has to count before it is asked.
            self.enriched = self.diversify(self.enriched, lambda x: x[0], lambda x: x[4], lambda x: self.candidates.tier(x[0]), len(self.enriched))
        elif self.combined:
            if any(x[0].get("seats_found") for x in self.enriched):
                self.enriched.sort(key=lambda x: (group(x[0]), self.candidates.slot_rank(x[0])))
        elif not self.run.selector and self.enriched and all(x[0].get("reputation") for x in self.enriched):
            self.enriched = self.diversify(
                self.enriched,
                lambda x: x[0],
                lambda x: x[4],
                lambda x: (
                    bool(x[1].get("_enrich_failed")),
                    self.candidates.price_tier(x[0], x[2]),
                    self.misses_diet(x),
                    not self.candidates.cuisine_match(x[0]) or self.candidates.sells_too(x[0]),
                    self.unasked(x),
                    self.seat_order(x),
                    self.food_rank(x),
                ),
                self.plan.output_count,
            )
        elif not self.run.selector:
            def tier(x):
                room, no_dish = self.unasked(x)
                return (
                    bool(x[0].get("regional_dish")),
                    0 if self.candidates.cuisine_match(x[0]) else 1,
                    self.misses_diet(x),
                    min(1, self.candidates.price_tier(x[0], x[2])) + room,
                    self.candidates.quality_band(x[0]) == "local_alternative",
                    no_dish,
                    self.seat_order(x),
                    self.food_rank(x),
                )

            self.enriched.sort(key=lambda x: (tier(x), -x[4]))
            self.enriched = branches_last(self.enriched, lambda x: x[0], tier)

    def choose(self):
        self.enrichment_elapsed = time.monotonic() - self.enrichment_started
        self.menu_reads, self.photo_reads = {}, {}
        if self.combined:
            start = time.monotonic()
            failures = [self.causes[row["url"]] for row, info, *_ in self.enriched if info.get("_enrich_failed")]
            if failures and len(failures) == len(self.enriched):
                for error in failures:
                    if getattr(error, "code", None) in (401, 403, 429):
                        raise error  # a block is a hard stop, never retried
                raise OSError(f"Restaurant pages unavailable. {type(failures[0]).__name__}: {failures[0]}"[:200])

            def start_rest(items):
                """Slots and menus overlap whatever the host does next."""
                items = list(items)
                self.candidates.read_slots(row for row, info, *_ in items if _online_booking(info, row) is not False)
                for row, info, *_ in items:
                    if self.menus_can_wait and info.get("_menus_deferred"):
                        self.menu_reads[row["url"]] = self.reader.background(self._remaining, row, info)
                for row, info, *_ in items:
                    if info.get("_photos_deferred"):
                        self.photo_reads[row["url"]] = self.reader.background(self._own_photos, row, info)

            def load_choices(rows):
                found = self.reader.choices(rows)
                items = [self._assess(row, info) for row, info in found]
                items = [item for item in items if not self._shut(*item[:2]) and self._ayce_fits(*item[:2])]
                start_rest(item for item in items if not item[1].get("_enrich_failed"))
                if self.run.google:
                    for row, info, *_ in items:
                        if not info.get("_enrich_failed"):
                            self.run.google.start(row, info)
                            self.run.google.start_union(row["url"])
                return items

            if getattr(self.args, "now", False):
                # Known seats first, then places listed as open. Unclear hours come last of the asked cuisine.
                self.enriched.sort(key=lambda x: (
                    group(x[0]), not self.candidates.matches_slot(x[0]),
                    self._window(x[1], x[0])["status"] != "open"))
            start_rest(self.enriched)
            self._look_elsewhere([item[:2] for item in self.enriched])
            if self.early_photos is None and self.run.prepare_photos:
                for row, info, *_ in self.enriched[: self.args.limit]:
                    self.run.prepare_photos(card_photos(completed(info, []), row.get("photo_url")))
            # A backup that missed the decision is still a choice.
            read_urls = {row["url"] for row, _ in self.read}
            self.unread = [row for row in [row for row in self.pool if row["url"] not in read_urls] + self.unread
                           if self._ayce_likely(row)]
            if self.args.date:
                # The host takes them in order, so places with a seat come first within each group.
                self.unread.sort(key=lambda row: (group(row), self.candidates.slot_rank(row)))
            if getattr(self.args, "now", False):
                # An unread row may be offered only when its listing already
                # confirms this visit. Unknown rows are not host candidates.
                self.unread = [r for r in self.unread if not self._shut(r, {})]
                if not self.enriched and not (self.ranks_ten and self.unread):
                    self.selection_time = time.monotonic() - start
                    return
            self.enriched, self.combined_reply = combined_choice(
                self.enriched,
                self.args.limit,
                self.candidates.direction,
                self.run.assist,
                self.args,
                _lang(self.args),
                mentions=self.mentions,
                google=self.run.google,
                **(_batch_options(self.args, self.pool, read_urls, self.unread, load_choices) if self.ranks_ten else {}),
            )
            kept = {item[0]["url"] for item in self.enriched}
            kept.update(row["url"] for row in getattr(self.combined_reply, "later", ()) or ())
            self.reader.keep_courses(kept)
            self.candidates.regional["selection"] = "host_once"
            self.selection_time = time.monotonic() - start

    def _visit_leads(self):
        """Lightweight candidates passing the original request, without widening it."""
        if not getattr(self.args, "now", False):
            return []
        conditions = needs(self.args)
        # Without the host's dietary assessment, do not present leads as
        # suitable for a hard dietary condition or a saved restriction.
        if any(conditions.get(key) for key in ("allergy", "avoid", "no_raw", "saved")) or any(
                value in DIET_SEARCHES for value in conditions.get("preferences", ())):
            return []
        leads = []
        for row, info in self.unconfirmed.values():
            if (info.get("_enrich_failed") or not self.candidates.cuisine_match(row)
                    or not meal_compatible(row, self.candidates.requested_meal, info)
                    or self.args.budget and self.candidates.price_tier(row) > 1
                    or not self._ayce_fits(row, info) or self.direct_food and self.food_rank((row, info)) > 2):
                continue
            info = self._visit_info(row, info)
            if self.run.others:
                ready = getattr(self.run.others, "ready_matches", None)
                if ready:
                    info = completed(info, ready(row["url"]))
            leads.append((row, info))
        # Preserve the same shortlist quality order; the public policy will
        # place likely leads before the ones that need a special-hours check.
        order = {row["url"]: i for i, row in enumerate([*self.pool, *self.unread])}
        leads.sort(key=lambda pair: order.get(pair[0]["url"], len(order)))
        return leads

    def result(self):
        self.candidates.summary["discovery"].update(
            enriched_candidates=self.candidate_count,
            ranked_candidates=len(self.enriched),
            closed_at_visit=len(self.shut),
            hours_unconfirmed=self.hours_unconfirmed,
            unconfirmed_at_visit=len(self.unconfirmed),
            deferred_menus=sum(bool(item[1].get("_menus_deferred")) for item in self.enriched),
        )
        return Selection(
            self.enriched, self.checked, self._assess, self.menu_reads, self.photo_reads, self.combined_reply, self.selection_time,
            self.enrichment_elapsed, self.links, self._visit_leads(), list(self.rejected_visits.values()),
            self.context_alternatives
        )
