"""Prepare selected cards, overlapping menu, text, photo and availability reads."""

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass

from tabetai.domain.platforms import DEFAULT
from tabetai.application.dietary import needs
from tabetai.application.host.card_assist import (
    TEXT_SHAPE,
    apply_text,
    asks_for_facts,
    fill_translations,
    known_text,
    text_request,
    text_task,
    visible_items,
)
from tabetai.application.integration.combined import Routed, completed
from tabetai.application.integration.records import card_data
from tabetai.domain.signals import (
    _online_booking,
    _raw_penalty,
    walk_in_only,
)
from tabetai.domain.values import card_photos, restaurant_photos
from tabetai.localization.i18n import _lang
from tabetai.localization.translate import (
    collect_pending,
    glossary,
    lint_text,
    place_label,
    render_access,
)
from tabetai.storage.summaries import _load_summaries

from .candidates import Candidates
from .enrichment import Selection
from .plan import Run


PARTNER_S = 6.0  # for photos, price and rating from the partners of a country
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


def _preview(args, chosen):
    """Defer secondary seller searches only for the first undated US slate."""
    return (getattr(args, "market", None) == "US" and not chosen and not args.date
            and not getattr(args, "next_batch", False) and not getattr(args, "with_gallery", False))


def prepare(run: Run, candidates: Candidates, selection: Selection):
    args = run.args
    catalog = run.catalog
    background = run.background
    selector = run.selector
    assist = run.assist
    chosen = run.chosen
    first_rank = run.first_rank
    prepare_photos = run.prepare_photos
    others = run.others
    availability = run.availability
    summary, plan = candidates.summary, candidates.plan
    enriched, checked = selection.enriched, selection.checked
    regional, watch_pool = candidates.regional, candidates.watch_pool
    combined, combined_reply = candidates.combined, selection.combined_reply
    discovery_elapsed, enrichment_elapsed = candidates.discovery_elapsed, selection.enrichment_elapsed
    selection_time = selection.selection_time
    menu_reads, _assess = selection.menu_reads, selection.assess
    confirmed_days, matches_slot = candidates.confirmed_days, candidates.matches_slot
    preserved = set()
    summaries = _load_summaries(getattr(args, "review_summaries", None))
    os.makedirs(args.out_dir, exist_ok=True)
    summary["expected"] = min(args.limit, len(enriched)) if needs(args) else args.limit
    if regional:
        regional["selected"] = sum(
            bool(item[0].get("regional_dish")) for item in enriched[: plan.output_count]
        )
        summary["regional"] = regional
    emitted = enriched[: plan.output_count]
    known = {row["url"]: _online_booking(info, row) for row, info, *_ in enriched}
    summary["watch_candidates"] = [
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
        for row in watch_pool
        if known.get(row["url"]) is not False
    ][:5]
    if prepare_photos:
        for r, info, *_ in emitted:
            prepare_photos(card_photos(info, r.get("photo_url")))

    # Finish only the winners' deferred menus before translation collection.
    # The gate above proves they cannot change the score or selected course.
    def _finish_menus(item):
        item = _with_detail(item)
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

    def _with_detail(item):
        """A place shown from its list row alone, with what its own page adds. A late or failed page adds nothing."""
        r, info, *rest = item
        if not info.get("_detail_deferred"):
            return item
        page = details.get(r["url"])
        try:
            page = page.result(timeout=max(0, partner_deadline - time.monotonic())) if page else {}
        except Exception:
            page = {}
        added = {k: v for k, v in page.items() if v not in (None, "", [], {}) and k != "online_booking" and not info.get(k)}
        return (r, {**info, **added, "address": page.get("address") or info.get("address")}, *rest)

    links = {}
    later = bool(chosen and getattr(args, "also_courses", False))
    partner_deadline = time.monotonic() + PARTNER_S
    match_options = {"courses": later}
    if _preview(args, chosen):
        match_options["preview"] = True
    details = {
        r["url"]: background.submit(catalog.enrich, r, args.locale, include_gallery=False, menu_mode="quick")
        for r, info, *_ in emitted if info.get("_detail_deferred")
    }
    if others:  # overlaps the text and photos below
        links = {
            r["url"]: selection.links.get(r["url"])
            or background.submit(others.matches, r, info, args.locale, **match_options)
            for r, info, *_ in emitted
        }
    if run.google:
        for r, info, *_ in emitted:
            run.google.start(r, info)
            # May arrive while the host writes about a place chosen from further down. Without a host nothing waits so long.
            run.google.start_union(r["url"], read=bool(assist))
    guest_reviews = {}
    for r, info, *_ in emitted:
        source = catalog.of(r.get("provider") or DEFAULT) if isinstance(catalog, Routed) else catalog
        read = getattr(source, "reviews_in", None)
        if callable(read) and _lang(args) in ("en", "ko") and info.get("reviews_recent"):
            guest_reviews[r["url"]] = background.submit(read, r, _lang(args))
    menus_started = time.monotonic()
    with ThreadPoolExecutor(max_workers=8) as ex:
        emitted = list(ex.map(_finish_menus, emitted))
    menus_elapsed = time.monotonic() - menus_started
    # Layer 2: free text is translated by the agent in ONE batch, never by
    # trusting Tabelog's machine translation. Collect every visible string
    # not already in the seed/local cache into strings-to-translate.json;
    # SKILL.md requires translating it before full cards are presented.
    _items = visible_items(emitted)
    if later and links:
        wait(links.values(), timeout=6)
        links = {url: f for url, f in links.items() if f.done() and not f.cancelled() and not f.exception()}
        _items.extend(
            (course.get("name"), "course")
            for f in links.values()
            for source in f.result()
            for course in source.get("courses") or []
        )
    _pending, _tstats = collect_pending(_items, _lang(args))
    _lint = []
    for _r, _info, _course, *_rest in emitted:
        _lint += lint_text(render_access(_info.get("access"), _lang(args)), _lang(args), "access")
        _lint += lint_text(place_label(_r, _lang(args)), _lang(args), "station")
    _pending_path = os.path.join(args.out_dir, "strings-to-translate.json")
    with open(_pending_path, "w", encoding="utf-8") as _f:
        json.dump(
            {
                "lang": _lang(args),
                "glossary": glossary(_lang(args)),
                "instructions": "Translate every source into lang in one batch; "
                "proper nouns (place/station/line/restaurant names) stay in "
                "original kanji. Return {source: translation} or {id: translation} "
                "and run render-translations before presenting full cards.",
                "stats": _tstats,
                "strings": _pending,
            },
            _f,
            ensure_ascii=False,
            indent=2,
        )

    # Galleries + 7-day availability do not change ranking and are independent
    # per restaurant: prefetch all of them concurrently before rendering, so
    # every emitted card is complete when presented.
    def _prefetch(item):
        idx, (r, info, *_rest) = item
        pages = []
        if others and others.partners and (found := links.get(r["url"])):
            wait([found], timeout=max(0, partner_deadline - time.monotonic()))
            if found.done() and not found.cancelled() and not found.exception():
                pages = found.result()
        info = completed(info, pages)
        if waiting := guest_reviews.get(r["url"]):
            wait([waiting], timeout=REVIEWS_S)  # a late page leaves the first excerpts
            if waiting.done() and not waiting.cancelled() and not waiting.exception() and waiting.result():
                info = {**info, "reviews_shown": waiting.result()}
        gallery_status = "reused"
        with_gallery = bool(getattr(args, "with_gallery", False))
        photo_lookup = getattr(catalog, "recommendation_photos", None)
        short = len(restaurant_photos(info, r.get("photo_url"))) < 5
        if with_gallery or (short and callable(photo_lookup)):
            try:
                photos = (
                    catalog.gallery(r, args.locale, categories=(1, 3, 4) if idx <= args.limit else (1,))
                    if with_gallery
                    else photo_lookup(r, args.locale)
                )
                info = {
                    **info,
                    **{
                        key: photos[key]
                        for key in (
                            "food_photo_urls",
                            "restaurant_photo_url",
                            "interior_photo_urls",
                            "exterior_photo_urls",
                            "additional_photo_urls",
                        )
                        if key in photos
                    },
                }
                gallery_status = "loaded" if restaurant_photos(info) else "empty"
            except (OSError, ValueError):
                gallery_status = "unavailable"
        elif short:
            gallery_status = "deferred"  # the `gallery` command fetches on demand
        online = _online_booking(info, r)
        probe = idx <= args.limit and online is not False
        avail7 = (confirmed_days(r) if probe else None) or availability(r, args, catalog, probe=probe)
        if r.pop("seats_found", None) and avail7:
            # `partner_days` kept these times, and says which platform sells them.
            avail7 = [{**avail7[0], "times": []}, *avail7[1:]]
        if others and probe and args.date and args.people:
            clock = args.time or ("19:00" if getattr(args, "meal", None) == "dinner" else "12:00")
            avail7 = others.partner_days([{**r, "proven": True}, *pages], avail7, args.people, clock)
            if avail7 and avail7[0].get("provider"):
                r["available_times"] = avail7[0]["times"]
        if online is False:
            avail7 = [
                {**a, "times": [], "status": "unsupported", "reason": "walk_in_only" if walk_in_only(info) else "no_online_booking"} for a in avail7
            ]
        return info, gallery_status, avail7

    if run.google:
        selected_urls = [row["url"] for row, *_ in emitted]
        settling = time.monotonic()
        run.google.settle(selected_urls, GOOGLE_S)
        # Newest-review counts take about 4 s and must not hold the rating line.
        leftover = GOOGLE_S - (time.monotonic() - settling)
        if leftover > 0:
            run.google.settle_union(selected_urls, leftover)
        emitted = [
            (r, {**info, "google": found}, *rest) if (found := run.google.of(r["url"])) else (r, info, *rest)
            for r, info, *rest in emitted
        ]
    if assist:
        # Labels from late menus were never offered to the host. Show provider text.
        offered = [p for p in _pending if not combined or p["source"] in combined_reply.sources]
        request = text_request(emitted, offered, _lang(args), first_rank, asks_for_facts(args))
        if not combined and not checked:
            text_started = time.monotonic()
            if not chosen or request["translations"] or request["summaries"]:
                assist.publish(
                    "text", {"stage": "text", "task": text_task(request), "reply_shape": TEXT_SHAPE, **request}
                )
    photos_started = time.monotonic()
    with ThreadPoolExecutor(max_workers=8) as ex:
        prefetched = list(ex.map(_prefetch, enumerate(emitted, 1)))
    booked = {row["url"] for row, *_ in emitted if matches_slot(row)}
    summary["watch_candidates"] = [w for w in summary["watch_candidates"] if w["url"] not in booked]
    summary["timings_s"] = {
        "discovery": discovery_elapsed,
        "ranking_enrichment": round(enrichment_elapsed, 3),
        "final_menus": round(menus_elapsed, 3),
        "photos_availability": round(time.monotonic() - photos_started, 3),
    }
    if assist:
        if combined:
            reply = combined_reply(request)
        elif checked:
            reply = known_text(checked, request, emitted, first_rank)
        else:
            waiting = time.monotonic()
            reply = fill_translations(
                request,
                assist.receive("reply", 262144) if request["translations"] or request["summaries"] else {},
            )
            summary["timings_s"]["text_round_trip"] = round(time.monotonic() - text_started, 3)
            summary["timings_s"]["text_wait_after_gallery"] = round(time.monotonic() - waiting, 3)
        summaries, warnings = apply_text(request, reply)
        _lint.extend(warnings)
        preserved = {
            (_lang(args), value.strip())
            for key, value in reply["translations"].items()
            if request["translations"][key][1] == value.strip()
        }
        _tstats.update(
            pending=0,
            source_labels=len(_pending) - len(offered),
            translated=len(offered) - len(preserved),
            host_kept=len(preserved),
        )
    if selector:
        summary["timings_s"]["host_selection"] = round(selection_time, 3)
    if run.google:
        for idx, (row, *_) in enumerate(emitted):
            if found := run.google.of(row["url"]):
                info, *rest = prefetched[idx]
                prefetched[idx] = ({**info, "google": found}, *rest)
    if others:
        if links and not later:
            wait(links.values(), timeout=0.3)
        for idx, (row, *rest) in enumerate(emitted):
            info, gallery, days = prefetched[idx]
            future = links.get(row["url"])
            matches = (
                future.result()
                if future and future.done() and not future.cancelled() and not future.exception()
                else []
            )
            row, info = card_data(row, info, matches, args, candidates.primary_name, days)
            emitted[idx] = (row, *rest)
            prefetched[idx] = (info, gallery, days)
    return Cards(emitted, prefetched, summaries, preserved, _tstats, _lint, _pending_path)
