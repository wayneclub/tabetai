"""Prepare selected cards, overlapping menu, text, photo and availability reads."""

import os
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field

from tabetai.application.search.discovery import meal_window
from tabetai.domain.food_hours import restaurant_visit, with_seat
from tabetai.localization.card_text import from_entry
from tabetai.localization.menu_translation import canonical_locale
from tabetai.domain.local_calendar import destination_for, market_of
from tabetai.application.recommendation import review_stats
from tabetai.domain.platforms import DEFAULT, MAP_SOURCE
from tabetai.domain.review_distribution import NATIVE_HISTOGRAM, native_histogram, preferred_histogram
from tabetai.domain.venue import identity_conflict
from tabetai.application.dietary import needs
from tabetai.domain.signals.diet import confirmation_fields
from tabetai.application.host.card_assist import (
    TEXT_SHAPE,
    apply_text,
    asks_for_facts,
    fill_translations,
    known_text,
    text_request,
    request_ref,
    public_text_request,
    text_task,
    visible_items,
)
from tabetai.application.integration.combined import CARD_PHOTOS, OtherSources, Routed, completed, with_map_photos, with_own_photos
from tabetai.application.integration.records import card_data
from tabetai.domain.signals import (
    _online_booking,
    _raw_penalty,
    walk_in_only,
)
from tabetai.domain.values import card_photos, restaurant_photos, utc_now_iso
from tabetai.localization.i18n import _lang
from tabetai.localization.translate import (
    collect_pending,
    glossary,
    lint_text,
    place_label,
    render_access,
)
from tabetai.storage.summaries import _load_summaries
from tabetai.storage.private_file import save

from .branch_menus import supplement
from .candidates import Candidates
from .enrichment import Selection
from .plan import Run, is_preview


PARTNER_S = 6.0  # for photos, price and rating from the partners of a country
MAP_PHOTOS_S = 3.0  # only for a card with fewer than five photos from the platforms
REVIEWS_S = 1.5  # for the review page in the guest's language; it starts before the menus
GOOGLE_S = 4.0  # ratings, histogram and review lines; newest-review counts use whatever time is left


@dataclass
class Cards:
    emitted: list
    prefetched: list
    summaries: dict
    preserved: set
    stats: dict
    lint: list
    pending_path: str
    translations: dict = field(default_factory=dict)


def _ready(future: Future | None) -> bool:
    """Whether a background read has an answer that can be used."""
    return future is not None and future.done() and not future.cancelled() and not future.exception()


def _band_observation(r, info, bands):
    """Capture an existing Tabelog read without waiting or requesting another page."""
    if ((r.get("provider") or DEFAULT) == DEFAULT and NATIVE_HISTOGRAM not in info
            and not (info.get("review_counts_by_rating") or r.get("review_counts_by_rating"))):
        # A deferred detail can reveal the ratings link after the existing
        # scheduling budget; record that fact, do not add a late request.
        total = info.get("rating_vote_count") or info.get("reviews") or r.get("source_reviews") or r.get("reviews")
        if _ready(bands):
            raw = bands.result()
            state = "complete" if raw else "parse_empty"
        elif info.get("rating_half_bands"):
            raw, state = info["rating_half_bands"], "complete"
        elif bands:
            raw, state = None, "cancelled" if bands.cancelled() else "failed" if bands.done() else "pending"
        else:
            raw, state = None, ("deferred" if info.get("_has_rating_bands") and info.get("_detail_deferred") else
                                "not_started" if info.get("_has_rating_bands") and (type(total) is not int or total < 30) else
                                "reader_unavailable" if info.get("_has_rating_bands") else "not_offered")
        info = {**info, NATIVE_HISTOGRAM: native_histogram(raw, total, bands=True, state=state)}
        if raw:
            info["rating_half_bands"] = raw
    return info


def _left(deadline: float) -> float:
    return max(0, deadline - time.monotonic())


def _gallery_urls(page):
    return [u for u in page["photos"] if isinstance(u, str) and u.startswith("https://")]


@dataclass
class _Reads:
    """What is read in the background for the chosen places, by URL, and how each place uses it."""

    run: Run
    selection: Selection
    confirmed_days: object
    later: bool = False
    deadline: float = 0.0  # for the partners of a country
    details: dict = field(default_factory=dict)
    partial: dict = field(default_factory=dict)
    links: dict = field(default_factory=dict)
    guest_reviews: dict = field(default_factory=dict)
    distributions: dict = field(default_factory=dict)
    dining: dict = field(default_factory=dict)

    def _partners(self, row, info):
        options = {"courses": self.later, **({"preview": True} if is_preview(self.run.args, self.run.chosen) else {})}
        return self.run.background.submit(self.run.others.matches, row, info, self.run.args.locale, **options)

    def start(self, emitted, later):
        self.later = later
        run, args, catalog = self.run, self.run.args, self.run.catalog
        self.deadline = time.monotonic() + PARTNER_S

        def read_card(row):
            source = catalog.of(row.get("provider") or DEFAULT) if isinstance(catalog, Routed) else catalog
            options = {}
            if getattr(source, "progressive_detail", False) is True:
                options["on_details"] = lambda page: self.partial.update({row["url"]: page})
            # These catalogs already have photos in the same response as the menu.
            included = getattr(source, "detail_has_photos", False) is True
            page = catalog.enrich(row, args.locale, include_gallery=included, menu_mode="quick", **options)
            review_stats.remember(market_of(args), row, page)
            return page

        self.details = {
            r["url"]: run.background.submit(read_card, r)
            for r, info, *_ in emitted if info.get("_detail_deferred")
        }
        if run.others:  # overlaps the text and photos
            self.links = {
                r["url"]: self.selection.links.get(r["url"]) or self._partners(r, info)
                for r, info, *_ in emitted if not info.get("_detail_deferred")
            }
        if run.google:
            for r, info, *_ in emitted:
                run.google.start(r, info)
                # May arrive while the host writes about a place chosen from further down. Without a host nothing waits so long.
                run.google.start_union(r["url"], read=bool(run.assist))
        for r, info, *_ in emitted:
            source = catalog.of(r.get("provider") or DEFAULT) if isinstance(catalog, Routed) else catalog
            link = r.get("google_reserve_url") or info.get("google_reserve_url")
            if (r.get("provider") == MAP_SOURCE and link and not r.get("link_status")
                    and not info.get("link_status") and not info.get("_enrich_failed")
                    and getattr(args, "date", None) and args.people and args.time
                    and args.time not in (r.get("available_times") or ())
                    and _online_booking(info, r) is not False and callable(getattr(source, "linked_dining", None))
                    and len(self.dining) < args.limit and r["url"] not in self.dining):
                self.dining[r["url"]] = run.background.submit(
                    source.linked_dining, dict(r, google_reserve_url=link), args.date, args.time,
                    args.people, market_of(args), self.deadline)
            if (info.get("_has_rating_bands") and (r.get("reviews") or info.get("reviews") or 0) >= 30
                    and not info.get("rating_half_bands")):
                distribution = getattr(source, "rating_bands_for", None)
                if callable(distribution):
                    self.distributions[r["url"]] = run.background.submit(distribution, r, args.locale)
            read = getattr(source, "reviews_in", None)
            if callable(read) and _lang(args) in ("en", "ko") and info.get("reviews_recent"):
                self.guest_reviews[r["url"]] = run.background.submit(read, r, _lang(args))

    def _with_detail(self, item):
        """A place shown from its list row alone, with what its own page adds. Keep a completed partial read when optional details arrive late."""
        r, info, *rest = item
        if not info.get("_detail_deferred"):
            return item
        page = self.details.get(r["url"])
        try:
            page = page.result(timeout=_left(self.deadline)) if page else {}
        except Exception:
            page = self.partial.get(r["url"], {})
        if not page:
            if any(info.get(k) for k in ("menu","menu_url","menu_photos","menu_board_urls","menu_links","menu_files")):
                return item
            return (r, {**info, "_menu_failed": True}, *rest)
        if page.get("photos") and not page.get("additional_photo_urls"):
            page = dict(page, additional_photo_urls=_gallery_urls(page))
        r = {**r, **{k: page[k] for k in ("reviews", "rating") if r.get(k) is None and page.get(k) is not None}}
        added = {k: v for k, v in page.items() if v not in (None, "", [], {}) and k != "online_booking" and
                 (k == NATIVE_HISTOGRAM or not info.get(k))}
        if NATIVE_HISTOGRAM in added:
            added[NATIVE_HISTOGRAM] = preferred_histogram(added[NATIVE_HISTOGRAM],info.get(NATIVE_HISTOGRAM))
        return (r, {**info, **added, "address": page.get("address") or info.get("address")}, *rest)

    def finish_menu(self, item):
        """The deferred menu of a chosen place. The ranking proved that it cannot change the score or the course."""
        item = self._with_detail(item)
        r, info, course, *_ = item
        if info.get("_detail_deferred"):
            info = {**info, "_identity_ready": True}
            item = (r, info, course, *item[3:])
            if self.run.google:
                self.run.google.start(r, info)
                self.run.google.start_union(r["url"], read=bool(self.run.assist))
            if self.run.others:
                self.links[r["url"]] = self._partners(r, info)
        if not info.get("_menus_deferred"):
            return item
        args, waiting = self.run.args, self.selection.menu_reads.get(r["url"])
        try:
            info = {**info, **(waiting.result() if waiting else self.run.catalog.menus(r, args.locale, info))}
        except (OSError, ValueError):
            info = {**info, "_menu_failed": True}
        if waiting:
            # The course may come from this menu, so assess it again.
            return self.selection.assess(r, info)
        result = list(item)
        result[1] = info
        result[8] = _raw_penalty(r, info, course, args)[1]
        return tuple(result)

    def _days(self, idx, r, info, pages):
        run, args = self.run, self.run.args
        online = _online_booking(info, r)
        probe = idx <= args.limit and online is not False
        days = (self.confirmed_days(r) if probe else None) or run.availability(r, args, run.catalog, probe=probe)
        found = r.pop("seats_found", None) and list(r.get("available_times") or ())
        seller = r.pop("seats_from", None)
        if found and days:
            # `partner_days` kept these times, and says which platform sells them.
            days = [{**days[0], "times": []}, *days[1:]]
        if run.others and probe and args.date and args.people:
            clock = args.time or ("19:00" if getattr(args, "meal", None) == "dinner" else "12:00")
            seen = {page.get("url") for page in pages}  # a match by name may have come after `pages`
            pages = [*pages, *(page for page in run.others.ready_matches(r["url"]) if page.get("url") not in seen)]
            days = run.others.partner_days([{**r, "proven": True}, *pages], days, args.people, clock)
            if days and days[0].get("provider"):
                r["available_times"] = days[0]["times"]
        if found and days and not days[0].get("times"):  # the partner page came too late to be asked again
            days = [{**days[0], "times": found, "status": "available", "reason": None,
                     **({"provider": seller} if seller else {})}, *days[1:]]

        if probe and r.get("provider") == MAP_SOURCE:
            days = self._linked_days(r, info, days)
        if online is False:
            reason = "walk_in_only" if walk_in_only(info) else "no_online_booking"
            days = [{**day, "times": [], "status": "unsupported", "reason": reason} for day in days]
        elif probe and args.date:
            self._calendar(r, pages)
        return days

    def _calendar(self, r, pages):
        """Add the week that a platform told with its times: the state of each day and its discounts."""
        run, own, people = self.run, getattr(self.run.catalog, "calendar", None), self.run.args.people or 2
        known = own(r, run.args.date, people) if own else {}  # empty for a place of another platform
        if known:
            known = {**known, "provider": r.get("provider")}
        elif run.others:
            known = run.others.calendar([{**r, "proven": True}, *pages], run.args.date, people)
        told = getattr(self.run.catalog, "limits_of", None)
        limits = told(r) if told and not pages else run.others.limits_of([{**r, "proven": True}, *pages]) if run.others else {}
        if limits:
            r["booking_limits"] = limits
        if known.get("day_states"):
            r["day_states"] = known["day_states"] | (r.get("day_states") or {})
        if known.get("day_offers"):
            r["seat_offers"] = {"provider": known["provider"], "days": known["day_offers"], "times": known.get("time_offers") or {}}

    def _linked_days(self, r, info, days):
        dining = self.dining.get(r["url"])
        if dining and not dining.done():
            dining.cancel()
        if (_ready(dining) and days and days[0].get("date") == self.run.args.date
                and self.run.args.time not in (days[0].get("times") or ())
                and self.run.args.time not in (r.get("available_times") or ()) and dining.result()):
            times, link = dining.result()
            times = meal_window(times, self.run.args.time)
            if times and (self.run.args.time in times or not days[0].get("times")):
                days = [{"date": self.run.args.date, "times": times, "provider": MAP_SOURCE,
                         "status": "available", "reason": None, "checked_at": utc_now_iso()}, *days[1:]]
                r["available_times"] = times
                info.update(booking_url=link, online_booking=True)
        return days

    def card(self, numbered):
        """Photos, seats and partner facts of one place. None of them changes the ranking."""
        idx, (r, info, *_) = numbered
        if info.get("_photos_deferred"):
            info = with_own_photos(self.run.catalog, r, info, self.run.args.locale, self.selection.photo_reads.get(r["url"]))
            if self.run.prepare_photos:
                self.run.prepare_photos(card_photos(info, r.get("photo_url")))
        pages, found = [], self.links.get(r["url"])
        if self.run.others and self.run.others.partners and found:
            wait([found], timeout=_left(self.deadline))
            if _ready(found):
                pages = found.result()
        known = {}
        if self.run.google:  # checked below: some are pictures of the menu
            info = dict(info)
            known = {"photos": info.pop("map_photo_urls", None), "covers": info.pop("map_covers", None)}
        ready = card_photos(completed(info, []), r.get("photo_url"))
        info = completed(info, pages)
        if self.run.google and (missing := CARD_PHOTOS - len(restaurant_photos(info, r.get("photo_url")))) > 0:
            info = with_map_photos(info, r, self.run.google.photos(r["url"], MAP_PHOTOS_S, known, missing))
        if self.run.prepare_photos and (photos := card_photos(info, r.get("photo_url"))) != ready:
            self.run.prepare_photos(photos)
        if waiting := self.guest_reviews.get(r["url"]):
            wait([waiting], timeout=REVIEWS_S)  # a late page leaves the first excerpts
            if _ready(waiting) and waiting.result():
                info = {**info, "reviews_shown": waiting.result()}
        info = _band_observation(r, info, self.distributions.get(r["url"]))
        # The `gallery` command reads the rest on demand.
        gallery_status = "deferred" if len(restaurant_photos(info, r.get("photo_url"))) < 5 else "reused"
        return info, gallery_status, self._days(idx, r, info, pages)

    def partner_courses(self):
        """Course names of the other platforms, which the guest asked for. A late platform is left out."""
        wait(self.links.values(), timeout=6)
        self.links = {url: found for url, found in self.links.items() if _ready(found)}
        return [(course.get("name"), "course") for found in self.links.values()
                for source in found.result() for course in source.get("courses") or []]


def _watch_candidates(candidates, enriched):
    """Places without a proven seat that the guest may want to watch."""
    known = {row["url"]: _online_booking(info, row) for row, info, *_ in enriched}
    return [
        {
            "name": row["name"],
            "url": row["url"],
            "id": row.get("id"),
            "rating": row.get("rating"),
            "online_booking": known.get(row["url"]),
            "available_times": row.get("available_times") or [],
            "requested_slot": "unknown",
            "requires_verification": True,
        }
        for row in candidates.watch_pool
        if known.get(row["url"]) is not False
    ][:5]


def _write_pending(args, items):
    """Collect the visible text that no stored translation covers. The agent translates it in one batch.

    SKILL.md requires that before full cards are presented. A provider's machine translation is never trusted."""
    pending, stats = collect_pending(items, _lang(args))
    path = os.path.join(args.out_dir, "strings-to-translate.json")
    save(path,{
        "lang": _lang(args),
        "glossary": glossary(_lang(args)),
        "instructions": "Translate every pending source into lang in one batch; "
        "proper nouns (place/station/line/restaurant names) stay in original kanji. "
        "Return {id: translation} using only the pending IDs, and run render-translations "
        "before presenting full cards.",
        "stats": stats,
        "strings": pending,
    })
    return pending, stats, path


def _lint_labels(args, emitted):
    lang, lint = _lang(args), []
    for row, info, *_ in emitted:
        lint += lint_text(render_access(info.get("access"), lang), lang, "access")
        lint += lint_text(place_label(row, lang), lang, "station")
    return lint


def _with_google(google, emitted):
    """Wait for the rating lines. Newest-review counts take about 4 s and must not hold them."""
    urls = [row["url"] for row, *_ in emitted]
    settling = time.monotonic()
    google.settle(urls, GOOGLE_S)
    leftover = GOOGLE_S - (time.monotonic() - settling)
    if leftover > 0:
        google.settle_union(urls, leftover)
    return [
        (r, {**info, "google": found}, *rest) if (found := google.of(r["url"])) else (r, info, *rest)
        for r, info, *rest in emitted
    ]


def _unique_map_cards(items):
    """Collapse late cross-catalog duplicates before assigning review and file ranks."""
    kept, seen, additional = [], {}, {}
    for item in items:
        row, info = item[:2]
        place_id = (info.get("google") or {}).get("place_id")
        current = {**row, **info, "provider": row.get("provider") or DEFAULT, "url": row["url"]}
        prior = seen.get(place_id)
        if prior and prior["provider"] != current["provider"] and not identity_conflict(prior, current):
            if current["provider"] != MAP_SOURCE:
                link = {key: current[key] for key in ("url", "provider", "rating", "reviews", "rating_source",
                                                       "source_rating", "source_reviews", NATIVE_HISTOGRAM, "average_price_text",
                                                       "price_text", "price_range", "budget_range",
                                                       "address", "telephone", "hours", "access", "geo", "state",
                                                       "official_menu_url", "budget_lunch", "budget_dinner",
                                                       "hero_photo_urls", "menu_board_urls", "menu_photos", "menu_links", "menu_files", "menu_scope", "menu_status",
                                                       "menu_source", "menu_hints_only", "menu_asset_sources", "menu_asset_schedule",
                                                       "menu_current_assets", "menu_current_checked_at", "menu_checked_at",
                                                       "menu_assets_partial") if current.get(key) is not None}
                additional.setdefault(prior["url"], []).append({**link, "proven": True})
            continue
        if place_id:
            seen.setdefault(place_id, current)
        kept.append(item)
    return kept, additional


def _closed_then(args, row, info):
    visit = with_seat(restaurant_visit(row, info, args.date, args.time, destination_for(args)), row, args.time)
    return bool(visit) and visit["status"] == "closed"


class _HostText:
    """Labels and reviews that the host writes in the guest's language."""

    def __init__(self, run, candidates, selection, emitted, pending):
        self.run, self.selection, self.combined = run, selection, candidates.combined
        self.emitted, self.pending, self.asked_at = emitted, pending, None
        # Labels from late menus were never offered to the host. Show provider text.
        self.offered = [p for p in pending if (candidate:=from_entry(p)).renderable
                        and (not self.combined or candidate in selection.combined_reply.sources)]
        self.request = text_request(emitted, self.offered, _lang(run.args), run.first_rank, asks_for_facts(run.args))
        self.request.update(confirmation_fields(run.args))
        self.wanted = self.request["translations"] or self.request["summaries"]

    def ask(self):
        """Only when the reply to the ranking did not already hold the text."""
        if self.combined or self.selection.checked:
            return
        self.asked_at = time.monotonic()
        if not self.run.chosen or self.wanted:
            self.run.assist.publish(
                "text", {"stage": "text", "task": text_task(self.request), "reply_shape": TEXT_SHAPE, **public_text_request(self.request)}
            )

    def _reply(self, timings):
        if self.combined:
            return self.selection.combined_reply(self.request, [row["url"] for row, *_ in self.emitted])
        if self.selection.checked:
            return known_text(self.selection.checked, self.request, self.emitted, self.run.first_rank)
        waiting = time.monotonic()
        reply = fill_translations(self.request, self.run.assist.receive("reply", 262144) if self.wanted else {})
        timings["text_round_trip"] = round(time.monotonic() - self.asked_at, 3)
        timings["text_wait_after_gallery"] = round(time.monotonic() - waiting, 3)
        return reply

    def take(self, timings, stats):
        """The summaries, the warnings and the labels that the host kept as they are."""
        reply = self._reply(timings)
        summaries, warnings = apply_text(self.request, reply)
        preserved = {
            (canonical_locale(_lang(self.run.args)), request_ref(self.request,key))
            for key, value in reply["translations"].items()
            if self.request["translations"][key][1] == value.strip()
        }
        stats.update(
            pending=0,
            source_labels=len(self.pending) - len(self.offered),
            translated=len(self.offered) - len(preserved),
            host_kept=len(preserved),
        )
        if missing_scope:=sum(not from_entry(entry).renderable for entry in self.pending):
            stats["unresolved_scope"]=missing_scope
        translations = {(canonical_locale(_lang(self.run.args)), request_ref(self.request,key)): value.strip()
                        for key, value in reply["translations"].items()
                        if self.request["translations"][key][1] != value.strip()}
        return summaries, warnings, preserved, translations


def _in_parallel(work, items):
    """The results in order, and the seconds they took."""
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(work, items)), round(time.monotonic() - started, 3)


def prepare(run: Run, candidates: Candidates, selection: Selection):
    args, assist, google = run.args, run.assist, run.google
    summary, plan, enriched = candidates.summary, candidates.plan, selection.enriched
    summaries, preserved, translated = _load_summaries(getattr(args, "review_summaries", None)), set(), {}
    os.makedirs(args.out_dir, exist_ok=True)
    summary["expected"] = min(args.limit, len(enriched)) if needs(args) else args.limit
    emitted = enriched[: plan.output_count]
    if candidates.regional:
        candidates.regional["selected"] = sum(bool(item[0].get("regional_dish")) for item in emitted)
        summary["regional"] = candidates.regional
    summary["watch_candidates"] = _watch_candidates(candidates, enriched)
    if run.prepare_photos:
        for r, info, *_ in emitted:
            run.prepare_photos(card_photos(completed(info, []), r.get("photo_url")))

    # Every read that can overlap starts here.
    later = bool(run.chosen and getattr(args, "also_courses", False))
    reads = _Reads(run, selection, candidates.confirmed_days)
    reads.start(emitted, later)
    emitted, menus_elapsed = _in_parallel(reads.finish_menu, emitted)

    additional = {}
    if google:
        emitted = _with_google(google, emitted)
        if run.others and not run.chosen and not later:
            emitted, additional = _unique_map_cards(emitted)
    items = visible_items(emitted,scoped=True)
    if later and reads.links:
        items.extend(reads.partner_courses())
    pending, stats, pending_path = _write_pending(args, items)
    lint = _lint_labels(args, emitted)
    if google:
        if args.date and not run.chosen and not run.selector:  # only the map knew that some are closed then
            emitted.sort(key=lambda item: _closed_then(args, *item[:2]))
    text = _HostText(run, candidates, selection, emitted, pending) if assist and emitted else None
    if text:
        text.ask()

    # Every emitted card is complete when it is presented.
    prefetched, photos_elapsed = _in_parallel(reads.card, enumerate(emitted, 1))
    booked = {row["url"] for row, *_ in emitted if candidates.matches_slot(row)}
    summary["watch_candidates"] = [w for w in summary["watch_candidates"] if w["url"] not in booked]
    summary["timings_s"] = {
        "discovery": candidates.discovery_elapsed,
        "ranking_enrichment": round(selection.enrichment_elapsed, 3),
        "final_menus": menus_elapsed,
        "photos_availability": photos_elapsed,
    }
    if text:
        summaries, warnings, preserved, translated = text.take(summary["timings_s"], stats)
        lint.extend(warnings)
    if run.selector:
        summary["timings_s"]["host_selection"] = round(selection.selection_time, 3)
    if google:
        for idx, (row, *_) in enumerate(emitted):
            if found := google.of(row["url"]):
                info, *rest = prefetched[idx]
                prefetched[idx] = ({**info, "google": found}, *rest)
    dish = getattr(args, "keyword", None) or getattr(args, "genre", None)
    cold = os.environ.get("TABETAI_BRANCH_MENUS") == "1"
    if run.others and reads.links and not later:
        wait(reads.links.values(), timeout=0.3)
    for idx, (row, *rest) in enumerate(emitted):
        info, gallery, days = prefetched[idx]
        matches = []
        if run.others:
            found = reads.links.get(row["url"])
            if _ready(found):
                matches = found.result()
            elif found and isinstance(run.others, OtherSources):
                matches = run.others.ready_matches(row["url"])
            matches = [*matches, *additional.get(row["url"], ())]
            if isinstance(run.others, OtherSources) and idx < args.limit:
                matches = run.others.map_matches(row, info, matches)
            row, info = card_data(row, info, matches, args, candidates.primary_name, days)
            emitted[idx] = (row, *rest)
            prefetched[idx] = (info, gallery, days)
        if dish and row.get("provider") == MAP_SOURCE and idx < args.limit and not getattr(args, "strict_named_food", False):
            def read(provider, page):
                if provider == "official":
                    catalog = run.catalog.of(MAP_SOURCE) if isinstance(run.catalog, Routed) else run.catalog
                    return catalog.branch_menu(row, market_of(args))
                if isinstance(run.catalog, Routed):
                    return run.catalog.matched_menu(page, args.locale)
            if supplement(row, info, matches, market_of(args), args.locale, dish, read if cold else None):
                cold = False
    return Cards(emitted, prefetched, summaries, preserved, stats, lint, pending_path, translated)
