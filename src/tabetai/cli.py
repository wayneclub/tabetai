"""Tabetai cli."""

import argparse
import json
import os
import sys
from functools import partial

from tabetai.commands.arguments import COMMANDS, parse_args
from tabetai.providers import registry
from tabetai.providers.profiles import LABELS
from tabetai.providers.geography.tabelog_areas import require_one_place
from tabetai.providers.markets import HOME, resolve_destination, seat_readers, select_provider
from tabetai.providers.transport.cooldown import Cooldown, failure, refusal, wait


def _bookable(options, command, outcome="so there is nothing to check"):
    """The platform behind this page. One that lists no tables, or a link no platform owns, is refused with what to do next."""
    provider = registry.resolve(options.provider, options.url)
    known = options.provider or not options.url or registry.owner(options.url) or provider.name != registry.DEFAULT
    if known and provider.supports(command):
        return provider
    refused = ValueError(f"{LABELS[provider.name] if known else 'This link'} shows no seats, {outcome}")
    refused.payload = {"error": str(refused), "next_step": "Look for the same place on a booking platform with search "
                       "--name and its area, and use that page. Without one, say so and give its phone number."}
    raise refused


def _every_seat(options):
    """(country, platform that says which restaurant this is, the readers of its seats) for `--also all`.

    No readers: only the named platform can answer."""
    market = registry.seat_market(vars(options))
    if not market:
        error = ValueError("--also all needs --area for this page, to know the country")
        error.payload = {"error": str(error), "next_step": "Run it again at once with the city and its country in --area. Do not ask the user."}
        raise error
    if market == HOME:
        name = registry.resolve(options.provider, options.url).name
        sources = registry.booking_sources(name)
        return market, name, sources if name in sources else {}
    named = options.provider if options.url or registry.resolve(options.provider).supports("search") else None
    name = registry.resolve(named, options.url).name if named or options.url else registry.identity_source(market)
    sources = registry.booking_sources(name, market=market)
    if not sources:
        error = ValueError(f"No platform that this program can ask has seats in {market}")
        error.payload = {"error": str(error), "reason": "no_seat_source",
                         "next_step": "Give the restaurant's own page or phone. Never say that it is full."}
        raise error
    options.market = market
    return market, name, sources


def _site_readers():
    """Who reads the seats of each booking system that a restaurant's own site can link to."""
    from tabetai.application.integration.official_check import platform_reader
    from tabetai.providers.adapters import covermanager, dish, resdiary, resty, resy, toreta, zenchef
    readers = {name: platform_reader(provider.catalog, provider.booking_check)
               for name in ("tablecheck", "ikyu", "hotpepper", "sevenrooms", "thefork", "opentable",
                            "inline", "chope", "reztoran", "eatapp")
               for provider in (registry.resolve(name),)}
    return {**readers, "resty": resty.check, "toreta": toreta.check, "zenchef": zenchef.check,
            "covermanager": covermanager.check, "dish": dish.check, "resdiary": resdiary.check,
            "resy": platform_reader(resy.create_catalog, resy.booking_check)}


def _own_site(market):
    """Reads the own site of a restaurant abroad beside the platforms. In Japan it is asked after them, by `official-check`."""
    if market == HOME:
        return None
    from tabetai.application.integration.official_check import beside_platforms
    from tabetai.providers.adapters import official_site
    return partial(beside_platforms, find=official_site.booking_links, readers=_site_readers())


def _selected_menu_detail(row, provider, locale):
    """Read a single exact branch and its provider-owned complete menu hook."""
    with provider.limits():
        catalog=provider.catalog()
        menu_read = getattr(catalog, "menu_detail", None)
        data = (menu_read if callable(menu_read) else catalog.detail)(row["url"], locale)
        if not isinstance(data,dict): return {}
        place=row.get("place") or {}
        if data.get("id") and place.get("id") and str(data["id"])!=str(place["id"]): return {}
        if data.get("provider") not in (None,row["provider"]) or data.get("link_status"):return {}
        selected=getattr(catalog,"selected_menu",None)
        reader=selected if callable(selected) else getattr(catalog,"menus",None)
        # Explicit selection can fetch a separate, previously deferred menu.
        needs=callable(selected) or (callable(reader) and ("menu" not in data or
            row["provider"] in ("tabelog","hotpepper","ikyu","reztoran") or
            (getattr(catalog,"menus_apart",False) and not data.get("menu_sections"))))
        if needs:
            try:
                part=reader({**row,**place,"url":row["url"]},locale,data)
                expected_id=place.get("id") or data.get("id")
                valid=(isinstance(part,dict) and not part.get("link_status") and
                       part.get("provider") in (None,row["provider"]) and
                       not (part.get("id") and expected_id and str(part["id"])!=str(expected_id)))
                if not valid:
                    # The deferred reader is a second source read, so an
                    # explicit contradictory identity cannot replace the
                    # already verified branch's own menu.
                    data={**data,"menu_status":"partial" if data.get("menu") else "unavailable",
                          "menu_assets_partial":True}
                else:
                    if part.get("_menu_failed") and data.get("menu"):
                        data={**data,"menu_status":"partial","menu_assets_partial":True}
                    else:
                        data={**data,**{k:v for k,v in part.items() if k not in ("id","provider","url","name")}}
                    if callable(selected): data["_selected_menu_checked"]=True
                    if row["provider"]=="google_maps" and (part.get("official_menu_url") or part.get("menu") or part.get("menu_photos") or part.get("menu_files")):
                        data.update(menu_provider="official",menu_source="official_menu")
            except (OSError,ValueError,RuntimeError):
                data={**data,"menu_status":"partial" if data.get("menu") else "unavailable","_menu_failed":True}
        return data


class _Commands:
    """CLI wiring. Load each workflow only for its selected command."""

    def _provider(self, options, command=None):
        provider = registry.resolve(getattr(options, "provider", None), getattr(options, "url", None))
        if command and not provider.supports(command):
            raise ValueError(f"{provider.name} does not support {command}")
        return provider

    def lookup(self, options, command=None):
        """Send a shared command to its provider under that provider's limits."""
        command = command or options.cmd
        provider = self._provider(options, command)
        with provider.limits():
            return getattr(provider, command)(options)

    def _menu_prepare(self, options):
        from tabetai.application.menu_muse_workflow import prepare, continuation
        from tabetai.providers.transport.plain import fetch_menu_asset, fetch_menu_asset_response
        from tabetai.providers.official_menu import read_site, read_catalog_site, site_url
        from urllib.parse import urlsplit
        if options.run or options.continuation:
            if not options.run or not options.continuation or options.summary or options.index:
                raise ValueError("menu continuation needs only --run and --continue")
            return continuation(options.run, options.continuation)
        if not options.summary or not options.index:
            raise ValueError("menu preparation requires one selected --summary and --index")
        def detail(row):
            if registry.owner(row["url"])!=row["provider"]:
                return {}
            provider=registry.resolve(row["provider"],row["url"])
            if not provider.supports("detail"):
                return {}
            locale={"zh-TW":"tw","zh-CN":"cn","ja":"ja","ko":"kr","es":"es"}.get(options.lang,"en")
            return _selected_menu_detail(row,provider,locale)
        def official(row):
            place=row.get("place") or {}
            identity={**row,**place,"provider":row["provider"],"official_url":row.get("official_url")}
            if row["provider"]=="google_maps":
                return read_site(identity,market=row.get("market"))
            link=row.get("official_menu_url")
            if link and (known:=read_catalog_site(identity,link)):
                return known
            direct=site_url(link)
            home=site_url(identity.get("official_url"))
            # A provider may publish a direct first-party HTML menu without
            # a homepage. Prove the branch on that page, reject cross-host
            # links when a homepage is established, and leave PDFs/photos
            # to the bounded asset reader instead of fetching them twice.
            if (direct and direct!=home and not urlsplit(direct).path.lower().endswith(
                    (".pdf",".png",".jpg",".jpeg",".webp",".tif",".tiff")) and
                    (not home or urlsplit(direct).hostname==urlsplit(home).hostname)):
                try:
                    found=read_site({**identity,"official_url":direct},market=row.get("market"),selected=True)
                    if found: return {**found,"official_url":home or direct}
                except (OSError,ValueError,RuntimeError):
                    # The listed homepage is a separate, branch-verified lead.
                    pass
            return read_site(identity,market=row.get("market"),selected=True)
        return prepare(options.summary,options.index,options.lang,fetch=lambda url,row:fetch_menu_asset(url),
                       fetch_response=lambda url,row,conditional:fetch_menu_asset_response(url,conditional=conditional),
                       read_detail=detail,read_official=official)

    def _menu_save(self, options):
        from tabetai.application.menu_muse_workflow import finish, finish_translations, MAX_JSON, parse_menu_json
        raw=sys.stdin.buffer.read(MAX_JSON+1)
        if len(raw)>MAX_JSON: raise ValueError("menu response exceeds bound")
        payload=parse_menu_json(raw)
        return finish_translations(options.run,payload) if options.translations else finish(options.run,payload)

    def _menu_prune_generated(self, options):
        from tabetai.application.menu_muse_retention import prune_generated
        return prune_generated(parent=options.parent,run=options.run,apply=options.apply)

    def check_availability(self, options):
        from tabetai.application.search.availability import vacancy
        named = not options.url and not options.provider and options.name
        readers = seat_readers(options.market) if named and options.market != HOME else ()
        if readers:
            return self._seats_by_name(options, readers)
        provider = _bookable(options, "vacancy")
        with provider.limits():
            catalog = provider.catalog()
            result = vacancy(options, catalog=catalog)
        if getattr(catalog, "refused", None):
            result["limited"] = failure(catalog.refused)
        return result

    def _seats_by_name(self, options, readers):
        """Find the place on the platforms with seats, then ask each page found until one has the time."""
        from tabetai.application.search.by_name import find
        found = find(options.name, options.area, {name: registry.resolve(name).catalog() for name in readers},
                     locale=options.locale, market=options.market, destination=options.destination, late_s=10)  # Hungry Hub takes over 3 s
        first = limited = None
        for place in found["places"]:
            asked = argparse.Namespace(**{**vars(options), "url": place["url"], "provider": place["provider"]})
            try:
                result = {**self.check_availability(asked), "provider": place["provider"], "name": place["name"]}
                if others := list(dict.fromkeys(p["name"] for p in found["places"] if p["name"] != place["name"])):
                    result["other_places"] = others  # this answer is for one branch only
            except (OSError, ValueError) as error:  # a paused platform must not hide the next one
                limited = limited or error
                continue
            if result["available"]:
                return result
            first = first or result
        if limited and not first:
            raise limited
        return first or {**found, "date": options.date, "time": options.time, "people": options.people, "available": False,
                         "availability_status": "unknown", "availability_reason": "no_matching_result",
                         "note": "Not found on the platforms that show seats here. That is not proof of no seats."}

    def _search_name(self, options):
        from tabetai.providers.knowledge_index import named
        if hit := named(options):
            return {"name": options.name, "area": options.area, "found": True, "places": [hit],
                    "possible": [], "sources": {hit["provider"]: "directory"}, "identity_only": True}
        if (not options.explicit_provider and not options.live and options.provider == registry.DEFAULT and not options.vacancy_date
                and not options.vacancy_time and not options.people):
            from tabetai.providers.venue_index import lookup
            hit = lookup(options.name, options.area)
            if hit:
                return {"name": options.name, "area": options.area, "found": True, "places": [hit],
                        "possible": [], "sources": {hit["provider"]: "snapshot"}, "identity_only": True}
        if options.market == HOME and not options.explicit_provider and not options.live:
            # Preserve the original Tabelog index preference, then try the public V3 directory.
            from tabetai.providers.knowledge_index import start
            start(options, include_jp_name=True)
            if hit := named(options):
                return {"name": options.name, "area": options.area, "found": True, "places": [hit],
                        "possible": [], "sources": {hit["provider"]: "directory"}, "identity_only": True}
        from tabetai.application.search.by_name import find
        from tabetai.providers.geography.tabelog_areas import area_path
        main = options.provider
        catalogs, states = ({}, {}) if options.explicit_provider else registry.beside(
            main, market=options.market, task="name")
        catalogs = {main: registry.resolve(main).catalog(), **catalogs}
        path = area_path(options.area) or ""
        return find(options.name, options.area, catalogs, states=states, locale=options.locale, market=options.market,
                    destination=options.destination,
                    wider=path.split("/")[0] if "/" in path else None)

    def _search(self, options):
        result = self._search_unfiltered(options)
        from tabetai.domain.spend import filter_search
        result = filter_search(result, options)
        if result.get("results") and not getattr(options, "snapshot", None):
            from tabetai.providers.learned_menu import read
            from tabetai.domain.menu_release import apply
            if entries := read(options):
                apply(result["results"], options.market, options.keyword or options.genre, entries,
                      provider=result.get("provider"))
        from tabetai.domain.result_knowledge import annotate
        annotate(result, options)
        return result

    def _search_unfiltered(self, options):
        if options.name:
            return self._search_name(options)
        provider = self._provider(options)
        if provider.profile.snapshots:
            from tabetai.application.search.snapshot import run_search
            return {"provider": provider.name, **run_search(options, provider.search)}
        if options.snapshot or options.save_snapshot:
            raise ValueError("Directory snapshots are only supported for Tabelog.")
        try:
            return self.lookup(options, "search")
        except OSError as error:
            status = refusal(error)[0]
            fallback = {("KR", "naver", 429): "kakao", ("TH", "wongnai", 403): "google_maps"}
            target = fallback.get((options.market, provider.name, status))
            if (options.explicit_provider or not target or options.vacancy_date or options.vacancy_time or options.people):
                raise
            # A separate public catalog can answer an undated discovery query during cooldown.
            alternate = argparse.Namespace(**{**vars(options), "provider": target})
            result = self.lookup(alternate, "search")
            return {**result, "fallback_from": {"provider": provider.name, "status": status}}

    def _update_cards(self, options):
        from tabetai.application.host.updates import update_cards
        from tabetai.presentation.muse.compare import _write_compare
        from tabetai.presentation.muse.updates import edit_card, edit_translation_ids
        from tabetai.providers.transport.images import fetch_image
        return update_cards(options, fetch_image=fetch_image, edit_card=edit_card, edit_translation_ids=edit_translation_ids, write_compare=partial(_write_compare, provider_names=registry.card_labels()))

    def _compare(self, options):
        from tabetai.application.host.updates import compare
        from tabetai.presentation.muse.compare import _write_compare
        from tabetai.providers.transport.images import fetch_image
        return compare(options, write_compare=partial(_write_compare, provider_names=registry.card_labels()), fetch_image=fetch_image)

    def _export_translations(self, options):
        from tabetai.localization.translate import export_local_additions
        data = export_local_additions()
        if options.out:
            from tabetai.storage.private_file import save
            save(options.out,data)
        return {"exported_entries": sum(len(v) for v in data.values()),
                "out": options.out, "translations": data,
                "note": "Private unreviewed local translations are not exported."}

    def _points(self, options):
        from tabetai.providers.accounts.points import points
        return points(options)

    def _session_sync(self, options):
        from tabetai.providers.accounts.session_sync import session_sync
        return session_sync(options)

    def wait(self, options):
        return wait(Cooldown(options.provider))

    def recommend(self, options):
        from tabetai.commands.recommendation import run_recommendation
        return run_recommendation(options)

    def _finish(self, options):
        from tabetai.application.host.host_exchange import finish, read_reply
        return finish(options.dir, read_reply(sys.stdin), brief=options.brief)

    def _next(self, options):
        from tabetai.application.host.host_exchange import next_cards
        return next_cards(options.dir)

    def _embed(self, options):
        from tabetai.application.host.media import embed_images
        from tabetai.providers.transport.images import fetch_image
        return embed_images(options.summary, fetch_image=fetch_image)

    def _favorite(self, options):
        from tabetai.application.workspace import favorite
        from tabetai.presentation.muse.favorites import render_favorites
        from tabetai.providers.clients.google_places import search
        return favorite(options, render_favorites=partial(render_favorites, provider_names=registry.card_labels()), find_google=search)

    def _waitlist(self, options):
        from tabetai.application.integration.booking_compare import compare_booking
        from tabetai.application.workspace import waitlist
        from tabetai.application.workspace.waitlist import one_platform

        if options.wait_cmd == "add":
            if options.also == "all":
                _every_seat(argparse.Namespace(**vars(options)))  # a watch that can never be checked is refused now
            elif options.url:
                _bookable(options, "vacancy", "so this page cannot be watched. Nothing was saved")

        def _check_also(entry, locale):
            sub = argparse.Namespace(
                name=entry.get("name"),
                url=entry.get("url"),
                area=entry.get("area"),
                date=entry["date"],
                time=entry.get("time"),
                people=entry.get("people") or 2,
                locale=locale,
                place=entry.get("place"),
                provider=entry.get("provider"),
            )
            _, primary, sources = _every_seat(sub)
            return compare_booking(sub, providers=sources, primary=primary, witnesses=registry.witnesses(sub.market, primary),
                                   own_site=_own_site(sub.market))

        def _check(entry):
            """The booking check knows the time, a course-only seat and a day not on sale yet.

            A list knows less, so it answers only when that check could not be read."""
            provider = self._provider(entry)
            if entry.url and provider.supports("booking-check"):
                try:
                    checked = provider.booking_check(entry)
                except OSError as error:
                    if refusal(error)[0]:
                        raise
                    checked = {"availability_status": "failed"}
                if checked.get("availability_status") != "failed":
                    return one_platform(provider.name, checked, entry)
            return self.check_availability(entry)

        return waitlist(options, check_availability=_check,
                        check_also=_check_also, describe_failure=failure, zone=registry.zone)

    def _success_card(self, options):
        from pathlib import Path
        from tabetai.presentation.muse.receipt import success_card
        result = success_card(options, registry.owner, LABELS)
        out = Path(options.out)
        if "background-image:url('http" in out.read_text(encoding="utf-8"):  # Muse blocks remote photos
            from tabetai.application.host.media import inline_files
            from tabetai.providers.transport.images import fetch_image
            inline_files(out.parent, [out], fetch_image=fetch_image, photos=2)
        return result

    def _picker(self, options):
        from tabetai.presentation.muse.picker import write_picker
        return write_picker(options, registry.zone({"url": options.url, "area": options.area}))

    def _bookings(self, options):
        from tabetai.application.workspace import bookings
        return bookings(options, owner=registry.owner, zone=registry.zone)

    def _stats(self, options):
        from tabetai.application import stats
        return stats.status() if options.action == "status" else stats.set_enabled(options.action == "on")

    def _onboarding(self, options):
        from tabetai.application.onboarding import onboarding
        return onboarding(options)

    def _update(self, options):
        from tabetai.application import update_check
        if options.update_cmd == "later":
            return update_check.record_later(getattr(options, "lang", "en"), version=options.version)
        if options.update_cmd == "announce":
            return update_check.record_announcement(options.version, dry_run=options.dry_run)
        if options.update_cmd == "notices":
            if options.action == "status":
                return update_check.proactive_status()
            return update_check.set_proactive(options.action == "on")
        from tabetai.providers.transport import web
        return update_check.check_update(getattr(options, "lang", "en"), send=web.once)

    def _prewarm(self, options):
        from tabetai.commands.warmup import prewarm
        return prewarm(options.area, options.genre, options.keyword, options.locale, options.dish, options.market)

    def _booking_check(self, options):
        from tabetai.providers.transport import host_turn
        with host_turn.in_front():  # somebody waits for this one place, while a list may be read behind it
            return self._check_seats(options)

    def _check_seats(self, options):
        market, primary, sources = _every_seat(options) if getattr(options, "also", None) == "all" else (None, None, {})
        if market in (None, HOME):
            provider = _bookable(options, "booking-check")
        if sources:
            from tabetai.application.integration.booking_compare import compare_booking
            from tabetai.presentation.muse.sellers import write_sellers
            links = {}
            if options.summary and options.url:
                rows = json.loads(options.summary.read_text(encoding="utf-8"))
                rows = rows["restaurants"] + rows["more_restaurants"]
                picked = next((r for r in rows if r["url"] == options.url), {})
                options.place = picked.get("place")
                links = {link["provider"]: link["url"] for link in picked.get("also_on") or []}

            lookup = None
            if market == HOME and os.environ.get("TABETAI_ALLOW_CHROME") == "1" and os.environ.get("TABETAI_MAPS_FALLBACK") != "0":
                from tabetai.providers.clients.google_booking_menu import booking_links

                lookup = partial(booking_links, resolve=registry.resolve)
            found = compare_booking(options, providers=sources, primary=primary,
                                    link_lookup=lookup, links=links, witnesses=registry.witnesses(market, primary),
                                    own_site=_own_site(market))
            card = write_sellers(options, found, LABELS, options.card) if options.card else None
            found.pop("seat_grid", None)  # for the card only
            return {**found, "card": card} if card else found
        return provider.booking_check(options)

    def _official_check(self, options):
        from tabetai.application.integration.official_check import official_check
        from tabetai.providers.adapters import official_site
        return official_check(options, place=self.lookup(options, "detail"), find=official_site.booking_links,
                              readers=_site_readers())

    def _opentable_match(self, options):
        from tabetai.application.integration.opentable import match
        answer = json.loads(sys.stdin.read(262144))
        return match(self.lookup(options, "detail"), answer.get("candidates") if isinstance(answer, dict) else None, options.people)

    def _opentable_offer(self, options):
        from tabetai.application.integration.opentable import offer
        return offer(json.loads(sys.stdin.read(262144)), date=options.date, time=options.time, people=options.people)

    def _bug_report(self, options):
        from tabetai.application.bug_report import build_bug_report
        from tabetai.providers.transport import web
        return build_bug_report(options, send=web.once)

    def _food(self, options):
        from tabetai.commands.food import execute, run_history
        return run_history(options) if options.cmd == "history" else execute(options)

    def _itinerary(self, options):
        from tabetai.commands.itinerary import run_itinerary
        return run_itinerary(options)

    def _rednote_notes(self, options):
        from pathlib import Path
        from datetime import date, timedelta
        from tabetai.domain.social_notes import (
            as_review_excerpts,
            build_queries,
            card_links,
            parse_note_date,
        )
        from tabetai.localization.i18n import to_simplified

        def _extract_urls(items):
            out = []
            for item in items if isinstance(items, list) else ():
                if isinstance(item, str) and item.strip():
                    out.append(item.strip())
                elif isinstance(item, dict) and item.get("url"):
                    out.append(str(item["url"]).strip())
            return out

        def _run_one(name, area, aliases, urls):
            queries = build_queries(
                name,
                area,
                aliases=aliases,
                hashtags=options.hashtags,
                recency=options.recency,
                simplify=to_simplified,
            )
            if options.queries:
                return {"name": name, "area": area, "queries": queries}
            if not urls and getattr(options, "discover", False):
                from tabetai.providers.clients.rednote import discover_note_urls
                search_terms = [item["query"] for item in queries.get("google_search_urls") or ()]
                urls = discover_note_urls(search_terms)
            if not urls:
                return {"name": name, "area": area, "queries": queries, "fetched": 0, "skipped": [], "count": 0, "recent_count": 0, "selected": [], "reviews": [], "card_links": []}
            from tabetai.providers.clients.rednote import fetch_and_select_notes
            result = fetch_and_select_notes(
                urls,
                name=name,
                area=area,
                aliases=aliases,
                min_notes=max(0, options.min_notes),
                max_notes=max(0, options.max_notes),
                recent_days=max(0, options.recent_days),
                max_workers=max(1, options.workers),
                simplify=to_simplified,
            )
            today = date.today()
            cutoff = today - timedelta(days=max(0, options.recent_days))
            recent_count = sum(
                1
                for n in result["selected"]
                if (d := parse_note_date(n.get("date"), today=today)) is not None and d >= cutoff
            )
            return {
                "name": name,
                "area": area,
                "queries": queries,
                "fetched": result["fetched"],
                "skipped": result["skipped"],
                "count": len(result["selected"]),
                "recent_count": recent_count,
                "selected": result["selected"],
                "reviews": as_review_excerpts(result["selected"]),
                "card_links": card_links(result["selected"], limit=max(0, options.card_links)),
            }

        raw_stdin = sys.stdin.read(262144).strip() if getattr(options, "urls_stdin", False) else ""

        if getattr(options, "summary", None):
            manifest = Path(options.summary).resolve()
            data = json.loads(manifest.read_text(encoding="utf-8"))
            query_area = options.area or str((data.get("query") or {}).get("area") or "").strip()
            url_map = {}
            if raw_stdin:
                try:
                    parsed = json.loads(raw_stdin)
                except json.JSONDecodeError as error:
                    raise ValueError(f"Invalid JSON object on stdin for rednote-notes --summary: {error}") from error
                if not isinstance(parsed, dict):
                    raise ValueError("Expected a JSON object mapping rank or restaurant name to URL lists.")
                url_map = parsed
            entries = []
            for row in data.get("restaurants") or ():
                if not isinstance(row, dict) or not row.get("name"):
                    continue
                rank = row.get("rank")
                name = str(row["name"]).strip()
                area = str(row.get("area") or query_area).strip()
                aliases = list(dict.fromkeys(
                    str(row[k]).strip()
                    for k in ("name_zh", "name_en", "name_ja", "name_ko", "name_th", "name_fr", "venue_alias")
                    if row.get(k) and str(row[k]).strip() != name
                ))
                cand = url_map.get(str(rank)) if rank is not None else None
                if cand is None:
                    cand = url_map.get(name)
                entry = _run_one(name, area, aliases, _extract_urls(cand))
                entry["rank"] = rank
                entries.append(entry)
            return {"summary": str(manifest), "area": query_area, "restaurants": entries}

        if not options.name:
            raise ValueError("Provide either --name or --summary.")

        urls = list(options.urls or ())
        if raw_stdin:
            if raw_stdin.startswith("["):
                try:
                    urls.extend(_extract_urls(json.loads(raw_stdin)))
                except json.JSONDecodeError as error:
                    raise ValueError(f"Invalid JSON array on stdin for rednote-notes: {error}") from error
            else:
                urls.extend(line.strip() for line in raw_stdin.splitlines() if line.strip())
        return _run_one(options.name, options.area, options.aliases, urls)

    def _google_reviews(self, options):
        from tabetai.domain.google_reviews import aggregate_union, parse_review_envelope
        if options.newest or options.union:
            if not options.feature:
                raise ValueError("google-reviews --union/--newest needs --feature")
            from tabetai.providers.clients.google_places import reviews_chosen, reviews_union
            found = (reviews_chosen(options.feature, lang=options.lang, country=options.country)
                     if options.newest else
                     reviews_union(options.feature, lang=options.lang, country=options.country))
            return {
                "source": "google_maps",
                "purpose": "reviews_newest" if options.newest else "reviews_union",
                **{key: found[key] for key in ("rating", "reviews", "histogram", "topics")
                   if key in found},
                "union": found.get("union") or found.get("newest") or {},
                "aggregates": aggregate_union(found["items"], histogram=found.get("histogram")),
                "raw_reviews_stored": False,
            }
        if not options.envelope_stdin:
            raise ValueError("google-reviews needs --envelope-stdin, --newest --feature or --union --feature")
        return parse_review_envelope(sys.stdin.read(), target=options.target)


def main(argv=None):
    args = parse_args(argv)
    _, handler = COMMANDS[args.cmd]
    fn = getattr(_Commands(), handler)
    try:
        if args.cmd in ("recommend", "search", "prewarm", "vacancy"):  # before a background run starts
            args.explicit_provider = bool(getattr(args, "provider", None))
            if args.cmd == "recommend" and args.explicit_provider and args.also:
                raise ValueError("Choose one --provider or use --also all without --provider")
            args.destination = resolve_destination(args.area, getattr(args, "market", None))
            args.market, chosen = select_provider(args.destination["market"], args.area, command=args.cmd,
                                                  provider=getattr(args, "provider", None)
                                                  or (registry.owner(args.url) if args.cmd == "vacancy" and (args.area or args.market) else None))
            if not args.destination["timezone"] and (getattr(args, "date", None) or getattr(args, "vacancy_date", None)):
                error = ValueError("A city with a known time zone is required for a dated search")
                error.payload = {"error": str(error), "next_step": "Run the same command again at once with the city and its state, province "
                                 "or country in --area, e.g. 'Venice Beach, Los Angeles, CA'. Do not ask the user when you know the city."}
                raise error
            if getattr(args, "visit_utc", None):
                args.destination["visit_utc"] = args.visit_utc
            if args.cmd in ("recommend", "search"):
                args.provider = chosen
                if not (args.cmd=="recommend" and any(getattr(args,key,None)
                        for key in ("context_direction","occasion_id","meal_context"))
                        or args.cmd=="recommend" and any((getattr(args,"requested_food",{}) or {}).get(key)
                                                        for key in ("dish","keyword"))):
                    from tabetai.providers.knowledge_index import start
                    start(args)
            if args.cmd == "recommend":
                from tabetai.providers.learned_menu import read
                if entries := read(args):
                    args.menu_release = entries
            if args.market == HOME:
                require_one_place(args.area)
        compact = args.cmd in ("finish", "next") or getattr(args, "detach", False)
        answer = fn(args)
        if isinstance(answer, dict) and getattr(args, "destination", None):
            answer.setdefault("destination", args.destination)
        print(json.dumps(answer, ensure_ascii=False, separators=(",", ":") if compact else None,
                         indent=None if compact else 2))
    except Exception as e:
        if args.cmd == "recommend":
            from tabetai.commands.recommendation import recommendation_failure
            payload = recommendation_failure(args, e)
        else:
            payload = failure(e)
        print(json.dumps(payload, ensure_ascii=False)); sys.exit(1)
